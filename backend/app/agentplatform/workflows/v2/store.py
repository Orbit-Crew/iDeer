"""Persistence boundary for workflow v2 lifecycle data."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy import delete as sql_delete
from sqlalchemy.exc import OperationalError

from deerflow.persistence.models.workflow_v2 import (
    WorkflowCommandRow,
    WorkflowDefinitionVersionRow,
    WorkflowLeaseAuditRow,
    WorkflowTaskRow,
    WorkflowV2EventRow,
    WorkflowV2RunRow,
)

logger = logging.getLogger(__name__)


class WorkflowConcurrencyExceeded(RuntimeError):
    """The user or department concurrency limit rejects a new run.

    The message is the stable reason code (``workflow_user_concurrency_exceeded``
    / ``workflow_department_concurrency_exceeded``), so callers match on the
    type; it stays a ``RuntimeError`` subclass for the generic error path.
    """


def _canonical_run_evidence(
    snapshots,
    actor,
    workflow_resource_id: str,
    knowledge_scope: dict[str, str] | None = None,
    *,
    ready_document_ids: dict[str, list[str]] | None = None,
    revision_metadata: dict[str, dict] | None = None,
) -> dict:
    """Project immutable resource and caller identity into the Run snapshot.

    ``WorkflowV2RunRow.snapshot`` is also used for mutable recovery state, so
    the evidence projection is deliberately nested under ``run_evidence`` and
    preserved by :func:`_merge_recovery_snapshot`.  Only UUID/version/hash and
    caller authorization data cross this boundary; owner credentials never do.
    """

    resource_snapshots = [
        {
            "resource_id": snapshot.resource_id,
            "version": snapshot.version,
            "content_hash": snapshot.content_hash,
            "selection_role": snapshot.selection_role,
        }
        for snapshot in snapshots
    ]
    policy_revision = str(max(snapshot.authz_revision for snapshot in snapshots))
    allowed_tools = sorted(actor.tool_groups) if actor.tool_groups is not None else []
    knowledge_revisions = {
        snapshot.resource_id: {
            "revision_id": snapshot.knowledge_revision_id,
            "revision_no": snapshot.knowledge_revision_no,
            "manifest_hash": snapshot.manifest_hash,
            "retrieval_profile": snapshot.retrieval_profile_json,
            "embedding_profile": snapshot.embedding_profile_json,
        }
        for snapshot in snapshots
        if snapshot.knowledge_revision_id
    }
    # B1: dataset-keyed projections of the frozen scope next to the bindings,
    # so the compiled workflow scope keeps the frozen revision data instead of
    # degrading to bindings-only.  Only the effective bindings' datasets are
    # projected; the provider-keyed fields stay backend-only (the run payload
    # projection strips them like ``bindings``).
    bindings = dict(knowledge_scope or {})
    effective_datasets = set(bindings.values())
    retrieval_profiles: dict[str, dict] = {}
    for snapshot in snapshots:
        dataset = bindings.get(snapshot.resource_id)
        if dataset is None or getattr(snapshot, "provider_dataset_id", None) != dataset:
            continue
        profile = getattr(snapshot, "retrieval_profile_json", None)
        if isinstance(profile, dict) and profile:
            retrieval_profiles[dataset] = dict(profile)
    fingerprint_payload = {
        "workflow_resource_id": workflow_resource_id,
        "resource_snapshots": resource_snapshots,
        "allowed_tools": allowed_tools,
        "knowledge_scope": knowledge_scope or {},
    }
    runtime_assembly_fingerprint = hashlib.sha256(json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {
        "resource_snapshots": resource_snapshots,
        "authorization_context": {
            "caller_user_id": actor.user_id,
            "effective_agent_id": workflow_resource_id,
            "policy_revision": policy_revision,
            "allowed_tools": allowed_tools,
            "memory_scope": actor.user_id,
        },
        "policy_revision": policy_revision,
        "runtime_assembly_fingerprint": runtime_assembly_fingerprint,
        "knowledge_scope": {
            "bindings": dict(knowledge_scope or {}),
            "logical_selectors": sorted(knowledge_scope or {}),
            "revisions": knowledge_revisions,
            "ready_document_ids": {dataset: list(ids) for dataset, ids in (ready_document_ids or {}).items() if dataset in effective_datasets},
            "retrieval_profiles": retrieval_profiles,
            "revision_metadata": {dataset: dict(metadata) for dataset, metadata in (revision_metadata or {}).items() if dataset in effective_datasets},
        },
    }


async def _frozen_scope_fields(session, snapshots, bindings: dict[str, str]) -> tuple[dict[str, list[str]], dict[str, dict]]:
    """Freeze the document allowlist and revision attribution from KB revisions.

    B1/M1: mirrors canonical ``build_frozen_knowledge_bindings`` — only the
    documents frozen into each effective binding's published revision may be
    retrieved (``ready_document_ids``), and the revision's manifest supplies
    the provider-document → logical-document attribution recorded in
    ``revision_metadata['documents']``.  The manifest hash, revision identity
    and ``configuration_source`` match the canonical Run evidence contract.
    """

    from app.agentplatform.knowledge.models import KnowledgeRevision

    scoped = [snapshot for snapshot in snapshots if getattr(snapshot, "knowledge_revision_id", None) and snapshot.resource_id in bindings]
    revision_ids = {snapshot.knowledge_revision_id for snapshot in scoped}
    if not revision_ids:
        return {}, {}
    rows = (await session.execute(select(KnowledgeRevision).where(KnowledgeRevision.id.in_(sorted(revision_ids))))).scalars()
    snapshot_by_revision = {snapshot.knowledge_revision_id: snapshot for snapshot in scoped}
    ready: dict[str, list[str]] = {}
    metadata: dict[str, dict] = {}
    for revision in rows:
        snapshot = snapshot_by_revision.get(revision.id)
        if snapshot is None:
            continue
        provider_doc_map = revision.provider_doc_map_json if isinstance(revision.provider_doc_map_json, dict) else {}
        document_ids = sorted({str(value) for value in provider_doc_map.values()})
        if not document_ids:
            continue
        manifest = revision.manifest_json if isinstance(revision.manifest_json, list) else []
        documents = {
            str(provider_document_id): {
                "logical_document_id": str(document_id),
                "display_name": next(
                    (entry.get("filename") for entry in manifest if isinstance(entry, dict) and str(entry.get("document_id")) == str(document_id)),
                    None,
                ),
                "content_hash": next(
                    (entry.get("content_hash") for entry in manifest if isinstance(entry, dict) and str(entry.get("document_id")) == str(document_id)),
                    None,
                ),
            }
            for document_id, provider_document_id in provider_doc_map.items()
        }
        dataset = bindings[snapshot.resource_id]
        ready[dataset] = document_ids
        metadata[dataset] = {
            "knowledge_base_id": snapshot.resource_id,
            "revision_id": revision.id,
            "revision_no": revision.revision_no,
            "manifest_hash": revision.manifest_hash,
            "configuration_source": "frozen_run_revision",
            "documents": documents,
        }
    return ready, metadata


async def _frozen_run_scope(session, snapshots, actor) -> tuple[dict[str, str], dict[str, list[str]], dict[str, dict]]:
    """Freeze the complete effective workflow knowledge scope for one Run.

    M2: matches canonical Run preparation — a binding whose frozen revision
    has no usable provider document map is dropped from the effective scope
    (fail-closed) instead of permitting an unfiltered whole-dataset search.
    Legacy runs persisted before this freeze keep their bindings-only scope
    through the compiler's degradation path; this helper governs new Runs.
    """

    bindings = await _frozen_knowledge_scope(session, snapshots, actor)
    if not bindings:
        return {}, {}, {}
    ready_document_ids, revision_metadata = await _frozen_scope_fields(session, snapshots, bindings)
    bindings = {logical: dataset for logical, dataset in bindings.items() if ready_document_ids.get(dataset)}
    datasets = set(bindings.values())
    ready_document_ids = {dataset: ids for dataset, ids in ready_document_ids.items() if dataset in datasets}
    revision_metadata = {dataset: metadata for dataset, metadata in revision_metadata.items() if dataset in datasets}
    return bindings, ready_document_ids, revision_metadata


async def _frozen_knowledge_scope(session, snapshots, actor) -> dict[str, str]:
    """Freeze the KB bindings from the run's knowledge revision snapshots.

    Bindings come from the resolved published revisions recorded on the run
    snapshot, never from the mutable draft binding, so a Workflow Run keeps
    retrieving from the revision it started with.  :func:`_frozen_run_scope`
    applies the document-allowlist fail-closed filter on top of these.
    """

    from app.agentplatform.knowledge.scope import (
        calculate_effective_knowledge_scope,
        deployment_allowed_datasets,
    )
    from deerflow.config import get_app_config

    bindings = {snapshot.resource_id: snapshot.provider_dataset_id for snapshot in snapshots if snapshot.knowledge_revision_id and snapshot.provider_dataset_id}
    if not bindings:
        return {}
    try:
        tool_config = get_app_config().get_tool_config("knowledge_search")
    except Exception:
        tool_config = None
    return calculate_effective_knowledge_scope(
        bindings,
        caller_allowed=set(bindings),
        # Unread policy or undeclared tool denies; see deployment_allowed_datasets.
        deployment_allowed=deployment_allowed_datasets(tool_config),
    )


# Kernel-pinned snapshot keys (unified-kernel tickets 02/03): immutable at
# run creation and must survive every worker recovery merge, or a resumed
# run's completion judgment would treat it as a run without intake.
KERNEL_SNAPSHOT_KEYS = ("evidence_intake", "contract_version", "entry")


def _merge_recovery_snapshot(existing: dict | None, recovery: dict) -> dict:
    """Merge mutable checkpoint state without dropping immutable run evidence."""

    preserved_run_evidence = existing.get("run_evidence") if isinstance(existing, dict) else None
    merged = dict(recovery)
    if preserved_run_evidence is not None:
        merged["run_evidence"] = preserved_run_evidence
    for key in KERNEL_SNAPSHOT_KEYS:
        preserved = existing.get(key) if isinstance(existing, dict) else None
        if preserved is not None:
            merged[key] = preserved
    return merged


def _validated_canonical_inputs(definition: dict, submitted: dict, run_id: str, user_id: str, *, validate_roots: bool = True) -> dict:
    """Validate one frozen Workflow definition before its Run becomes claimable.

    ``validate_roots=False`` skips the creation-time read/write root
    validation for the paused canonical path: a paused run is precisely the
    case where a declared evidence root may not exist yet, while the
    declared input defaults (``output_base_dir`` and friends) must still be
    filled so the resumed run can render its write roots.
    """

    from app.agentplatform.workflows.v2.errors import WorkflowInvalidRootsError, WorkflowMissingInputRootsError
    from app.agentplatform.workflows.v2.file_roots import (
        make_host_resolver,
        validate_read_roots,
        validate_workflow_roots,
    )
    from app.agentplatform.workflows.v2.schema import WorkflowV2

    workflow = WorkflowV2.model_validate(definition)
    inputs = dict(submitted)
    expected_types = {
        "string": lambda value: isinstance(value, str),
        "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
        "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": lambda value: isinstance(value, bool),
        "object": lambda value: isinstance(value, dict),
        "array": lambda value: isinstance(value, list),
    }
    for name, parameter in workflow.inputs.items():
        if name not in inputs:
            if parameter.default is not None:
                inputs[name] = parameter.default
            elif parameter.required:
                raise ValueError(f"Missing required input: '{name}'")
            continue
        if not expected_types[parameter.type](inputs[name]):
            raise ValueError(f"Input '{name}' expects {parameter.type}, got {type(inputs[name]).__name__}")

    if not validate_roots:
        return inputs
    invalid_roots = validate_workflow_roots(workflow.nodes, inputs)
    if invalid_roots:
        raise WorkflowInvalidRootsError(invalid_roots)
    missing_roots = validate_read_roots(
        workflow.nodes,
        inputs,
        make_host_resolver(run_id, user_id),
    )
    if missing_roots:
        raise WorkflowMissingInputRootsError(missing_roots)
    return inputs


def _dialect_name(session) -> str:
    """Return a session's dialect name when inspectable, else an empty string."""

    bind = getattr(session, "bind", None)
    if bind is None:
        get_bind = getattr(session, "get_bind", None)
        if callable(get_bind):
            try:
                candidate = get_bind()
            except Exception:
                candidate = None
            # AsyncSession.get_bind() is synchronous in SQLAlchemy 2; if a
            # session returns an awaitable, this sync helper cannot use it.
            if candidate is not None and not hasattr(candidate, "__await__"):
                bind = candidate
    dialect = getattr(bind, "dialect", None)
    name = getattr(dialect, "name", None)
    return name if isinstance(name, str) else ""


class WorkflowV2Store:
    def __init__(self, session_factory) -> None:
        self.session_factory = session_factory
        # Serializes event appends: parallel fork branches emit concurrently,
        # and a cancelled branch must never leave an open write transaction
        # behind (SQLite would then block every later writer until the busy
        # timeout).  One lock per store instance is enough — a worker runs one
        # run at a time, so only intra-run fork branches contend.
        self._event_append_lock = asyncio.Lock()
        # Optional sink invoked after every persisted event (including the
        # max_attempts exhaustion event written inside claim_next_task), so the
        # worker can stream a run record to disk. Sink failures are logged and
        # never fail the run itself.
        self.event_sink: Callable[[WorkflowV2RunRow, WorkflowV2EventRow], Awaitable[None]] | None = None

    async def _notify_sink(self, run_id: str, event: WorkflowV2EventRow | None = None) -> None:
        if self.event_sink is None:
            return
        try:
            run = await self.get_run(run_id)
            if run is not None:
                await self.event_sink(run, event)
        except Exception:
            logger.exception("workflow event sink failed for run %s", run_id)

    async def save_definition(self, workflow_name: str, definition: dict, content_hash: str, created_by: str) -> WorkflowDefinitionVersionRow:
        async with self.session_factory() as session:
            result = await session.execute(select(func.coalesce(func.max(WorkflowDefinitionVersionRow.version), 0)).where(WorkflowDefinitionVersionRow.workflow_name == workflow_name))
            version = WorkflowDefinitionVersionRow(
                id=str(uuid4()),
                workflow_name=workflow_name,
                version=result.scalar_one() + 1,
                definition=definition,
                content_hash=content_hash,
                created_by=created_by,
            )
            session.add(version)
            await session.commit()
            return version

    async def get_definition(self, workflow_name: str, version: int) -> WorkflowDefinitionVersionRow | None:
        async with self.session_factory() as session:
            return (await session.execute(select(WorkflowDefinitionVersionRow).where(WorkflowDefinitionVersionRow.workflow_name == workflow_name, WorkflowDefinitionVersionRow.version == version))).scalar_one_or_none()

    async def get_latest_definition(self, workflow_name: str) -> WorkflowDefinitionVersionRow | None:
        async with self.session_factory() as session:
            result = await session.execute(select(WorkflowDefinitionVersionRow).where(WorkflowDefinitionVersionRow.workflow_name == workflow_name).order_by(WorkflowDefinitionVersionRow.version.desc()).limit(1))
            return result.scalar_one_or_none()

    async def list_latest_definitions(self, limit: int = 100, offset: int = 0) -> tuple[list[WorkflowDefinitionVersionRow], int]:
        async with self.session_factory() as session:
            # Latest-version selection runs in SQL (report 02-M4): loading every
            # version row and deduplicating in memory degrades to a full-table
            # scan once definition versions accumulate.
            latest = (
                select(
                    WorkflowDefinitionVersionRow.workflow_name,
                    func.max(WorkflowDefinitionVersionRow.version).label("max_version"),
                )
                .group_by(WorkflowDefinitionVersionRow.workflow_name)
                .subquery()
            )
            query = (
                select(WorkflowDefinitionVersionRow)
                .join(
                    latest,
                    (WorkflowDefinitionVersionRow.workflow_name == latest.c.workflow_name) & (WorkflowDefinitionVersionRow.version == latest.c.max_version),
                )
                .order_by(WorkflowDefinitionVersionRow.workflow_name)
            )
            total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
            rows = list((await session.execute(query.offset(offset).limit(limit))).scalars())
            return rows, int(total)

    async def delete_definition(self, workflow_name: str) -> int:
        """Hard-delete every definition version of a workflow.

        Run rows referencing the workflow are intentionally retained so
        historical run data survives a deletion; only the definition versions
        are removed. Returns the number of rows deleted.
        """
        async with self.session_factory() as session:
            result = await session.execute(sql_delete(WorkflowDefinitionVersionRow).where(WorkflowDefinitionVersionRow.workflow_name == workflow_name))
            await session.commit()
            return result.rowcount or 0

    async def create_run(
        self,
        run_id: str,
        workflow_name: str,
        definition_version: int,
        inputs: dict,
        created_by: str,
        *,
        snapshot: dict | None = None,
        department_id: str | None = None,
        user_concurrency: int | None = None,
        department_concurrency: int | None = None,
    ) -> WorkflowV2RunRow:
        """Enforce the concurrency limits as a documented soft quota (report 02-M7).

        The active-run count and the insert are not serialized against each
        other: two concurrent creations can both observe headroom and exceed
        the limit. SQLite's single-writer execution narrows the window to
        near-zero, and on PostgreSQL no unique constraint exists that could
        back a hard limit without a dedicated quota row. The limit is
        therefore advisory under concurrent creation by design.
        """
        run = WorkflowV2RunRow(
            run_id=run_id,
            workflow_name=workflow_name,
            definition_version=definition_version,
            checkpoint_thread_id=f"wf-{run_id}",
            status="queued",
            inputs=inputs,
            snapshot=snapshot or {},
            created_by=created_by,
            department_id=department_id,
        )
        task = WorkflowTaskRow(task_id=str(uuid4()), run_id=run_id, status="queued", attempts=0, cancel_requested=False)
        async with self.session_factory() as session:
            active = ("queued", "running", "paused")
            if user_concurrency is not None:
                user_count = (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowV2RunRow)
                        .where(
                            WorkflowV2RunRow.created_by == created_by,
                            WorkflowV2RunRow.status.in_(active),
                        )
                    )
                ).scalar_one()
                if user_count >= user_concurrency:
                    raise WorkflowConcurrencyExceeded("workflow_user_concurrency_exceeded")
            if department_id is not None and department_concurrency is not None:
                department_count = (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowV2RunRow)
                        .where(
                            WorkflowV2RunRow.department_id == department_id,
                            WorkflowV2RunRow.status.in_(active),
                        )
                    )
                ).scalar_one()
                if department_count >= department_concurrency:
                    raise WorkflowConcurrencyExceeded("workflow_department_concurrency_exceeded")
            session.add(run)
            # Flush before inserting the task: with SQLite foreign keys enabled
            # (production engine), the task row must reference an already
            # persisted run row. Relying on flush ordering alone is fragile.
            await session.flush()
            session.add(task)
            await session.commit()
        return run

    async def create_paused_run(
        self,
        run_id: str,
        workflow_name: str,
        definition_version: int,
        inputs: dict,
        created_by: str,
        *,
        snapshot: dict | None = None,
        department_id: str | None = None,
    ) -> WorkflowV2RunRow:
        """Create a run that starts (and stays) paused until a resume command.

        Unlike ``create_run`` the paired task row is parked in ``paused`` so
        no worker can claim it: the fault-zeroing kernel uses this to hold a
        run for explicit user confirmation before any model execution.
        """

        run = WorkflowV2RunRow(
            run_id=run_id,
            workflow_name=workflow_name,
            definition_version=definition_version,
            checkpoint_thread_id=f"wf-{run_id}",
            status="paused",
            inputs=inputs,
            snapshot=snapshot or {},
            created_by=created_by,
            department_id=department_id,
        )
        task = WorkflowTaskRow(task_id=str(uuid4()), run_id=run_id, status="paused", attempts=0, cancel_requested=False)
        async with self.session_factory() as session:
            session.add(run)
            await session.flush()
            session.add(task)
            await session.commit()
        return run

    async def create_canonical_run(
        self,
        run_id: str,
        workflow_resource_id: str,
        inputs: dict,
        actor,
        *,
        model_name: str | None = None,
        user_concurrency: int | None = None,
        department_concurrency: int | None = None,
        intake_snapshot: dict | None = None,
    ) -> WorkflowV2RunRow:
        """Freeze a canonical dependency closure before making the Run claimable.

        ``intake_snapshot`` carries kernel-pinned keys (evidence intake record,
        contract version, entry label) that must land with the run row itself:
        before a worker claims the task no lease exists, so a post-creation
        snapshot update would be silently dropped.
        """

        from app.agentplatform.resource_models import Resource, ResourceVersion
        from app.agentplatform.resources.service import ResourceConflict, ResourceService

        async with self.session_factory() as session:
            service = ResourceService(session, actor)
            snapshots = await service.create_run_snapshot(run_id, workflow_resource_id)
            resource = await session.get(Resource, workflow_resource_id)
            if resource is None or resource.type != "workflow":
                raise ResourceConflict(f"Resource {workflow_resource_id} is not a Workflow")
            root_snapshot = next(
                (snapshot for snapshot in snapshots if snapshot.resource_id == workflow_resource_id),
                None,
            )
            if root_snapshot is None:
                raise ResourceConflict("Canonical Workflow snapshot is missing its root")
            version = (
                await session.execute(
                    select(ResourceVersion).where(
                        ResourceVersion.resource_id == workflow_resource_id,
                        ResourceVersion.version == root_snapshot.version,
                    )
                )
            ).scalar_one()
            if not isinstance(version.content, dict):
                raise ResourceConflict("Canonical Workflow version has no definition content")
            inputs = _validated_canonical_inputs(
                version.content,
                inputs,
                run_id,
                actor.user_id,
            )
            knowledge_scope, ready_document_ids, revision_metadata = await _frozen_run_scope(session, snapshots, actor)

            # Soft quota, same semantics as create_run (report 02-M7): the
            # count and insert are not serialized, so concurrent creations may
            # exceed the configured limit; see create_run's docstring.
            active = ("queued", "running", "paused")
            if user_concurrency is not None:
                user_count = (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowV2RunRow)
                        .where(
                            WorkflowV2RunRow.created_by == actor.user_id,
                            WorkflowV2RunRow.status.in_(active),
                        )
                    )
                ).scalar_one()
                if user_count >= user_concurrency:
                    raise WorkflowConcurrencyExceeded("workflow_user_concurrency_exceeded")
            if actor.department_id is not None and department_concurrency is not None:
                department_count = (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowV2RunRow)
                        .where(
                            WorkflowV2RunRow.department_id == actor.department_id,
                            WorkflowV2RunRow.status.in_(active),
                        )
                    )
                ).scalar_one()
                if department_count >= department_concurrency:
                    raise WorkflowConcurrencyExceeded("workflow_department_concurrency_exceeded")

            run = WorkflowV2RunRow(
                run_id=run_id,
                workflow_name=resource.slug,
                workflow_resource_id=resource.id,
                definition_version=root_snapshot.version,
                checkpoint_thread_id=f"wf-{run_id}",
                status="queued",
                inputs=inputs,
                model_name=model_name,
                snapshot={**(intake_snapshot or {}), "run_evidence": _canonical_run_evidence(snapshots, actor, workflow_resource_id, knowledge_scope, ready_document_ids=ready_document_ids, revision_metadata=revision_metadata)},
                runner_tool_groups=sorted(actor.tool_groups) if actor.tool_groups is not None else None,
                created_by=actor.user_id,
                department_id=actor.department_id,
            )
            session.add(run)
            await session.flush()
            session.add(
                WorkflowTaskRow(
                    task_id=str(uuid4()),
                    run_id=run_id,
                    status="queued",
                    attempts=0,
                    cancel_requested=False,
                )
            )
            await session.commit()
            return run

    async def update_paused_run_snapshot(self, run_id: str, snapshot: dict) -> bool:
        """Persist a kernel snapshot update while the run is parked paused.

        The evidence confirmation records the confirmed intake onto the run
        before any worker lease exists (the paired task is paused), so this
        write is guarded by the paused status instead of a lease.  Once the
        run leaves ``paused`` the lease-guarded :meth:`update_snapshot` is the
        only snapshot writer again.
        """

        async with self.session_factory() as session:
            result = await session.execute(update(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id, WorkflowV2RunRow.status == "paused").values(snapshot=snapshot))
            if result.rowcount != 1:
                return False
            await session.commit()
            return True

    async def create_canonical_paused_run(
        self,
        run_id: str,
        workflow_resource_id: str,
        inputs: dict,
        actor,
        *,
        intake_snapshot: dict | None = None,
        model_name: str | None = None,
        user_concurrency: int | None = None,
        department_concurrency: int | None = None,
    ) -> WorkflowV2RunRow:
        """Freeze a canonical dependency closure but park the run paused.

        The fault-zeroing intake gate decides execute-vs-pause before any model
        execution; this variant gives that gate the canonical contract — the
        UUID/version/hash closure is frozen exactly like ``create_canonical_run``
        (so the worker only ever consumes the snapshot), but the paired task is
        parked in ``paused``. Declared input defaults are applied (the caller
        leaves optional inputs unset), while creation-time root validation is
        skipped: a paused run is precisely the case where a declared evidence
        root may not exist yet.  ``model_name`` is pinned like on the queued
        path so the later resume executes with the model the caller selected
        at launch, and the user/department concurrency limits apply exactly
        like on the queued path — a parked run occupies a launch slot too.
        """

        from app.agentplatform.resource_models import Resource, ResourceVersion
        from app.agentplatform.resources.service import ResourceConflict, ResourceService

        async with self.session_factory() as session:
            service = ResourceService(session, actor)
            snapshots = await service.create_run_snapshot(run_id, workflow_resource_id)
            resource = await session.get(Resource, workflow_resource_id)
            if resource is None or resource.type != "workflow":
                raise ResourceConflict(f"Resource {workflow_resource_id} is not a Workflow")
            root_snapshot = next(
                (snapshot for snapshot in snapshots if snapshot.resource_id == workflow_resource_id),
                None,
            )
            if root_snapshot is None:
                raise ResourceConflict("Canonical Workflow snapshot is missing its root")
            version = (
                await session.execute(
                    select(ResourceVersion).where(
                        ResourceVersion.resource_id == workflow_resource_id,
                        ResourceVersion.version == root_snapshot.version,
                    )
                )
            ).scalar_one()
            if not isinstance(version.content, dict):
                raise ResourceConflict("Canonical Workflow version has no definition content")
            # Declared input defaults apply to the paused path too (the gateway
            # and chat callers leave optional inputs unset); root validation is
            # skipped because a paused run is precisely the case where a
            # declared evidence root may not exist yet.
            inputs = _validated_canonical_inputs(
                version.content,
                inputs,
                run_id,
                actor.user_id,
                validate_roots=False,
            )
            knowledge_scope, ready_document_ids, revision_metadata = await _frozen_run_scope(session, snapshots, actor)

            active = ("queued", "running", "paused")
            if user_concurrency is not None:
                user_count = (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowV2RunRow)
                        .where(
                            WorkflowV2RunRow.created_by == actor.user_id,
                            WorkflowV2RunRow.status.in_(active),
                        )
                    )
                ).scalar_one()
                if user_count >= user_concurrency:
                    raise WorkflowConcurrencyExceeded("workflow_user_concurrency_exceeded")
            if actor.department_id is not None and department_concurrency is not None:
                department_count = (
                    await session.execute(
                        select(func.count())
                        .select_from(WorkflowV2RunRow)
                        .where(
                            WorkflowV2RunRow.department_id == actor.department_id,
                            WorkflowV2RunRow.status.in_(active),
                        )
                    )
                ).scalar_one()
                if department_count >= department_concurrency:
                    raise WorkflowConcurrencyExceeded("workflow_department_concurrency_exceeded")

            run = WorkflowV2RunRow(
                run_id=run_id,
                workflow_name=resource.slug,
                workflow_resource_id=resource.id,
                definition_version=root_snapshot.version,
                checkpoint_thread_id=f"wf-{run_id}",
                status="paused",
                inputs=dict(inputs),
                model_name=model_name,
                snapshot={**(intake_snapshot or {}), "run_evidence": _canonical_run_evidence(snapshots, actor, workflow_resource_id, knowledge_scope, ready_document_ids=ready_document_ids, revision_metadata=revision_metadata)},
                runner_tool_groups=sorted(actor.tool_groups) if actor.tool_groups is not None else None,
                created_by=actor.user_id,
                department_id=actor.department_id,
            )
            session.add(run)
            await session.flush()
            session.add(
                WorkflowTaskRow(
                    task_id=str(uuid4()),
                    run_id=run_id,
                    status="paused",
                    attempts=0,
                    cancel_requested=False,
                )
            )
            await session.commit()
            return run

    async def cancel_legacy_run(self, run_id: str, *, status: str = "cancelled", reason_code: str | None = None) -> bool:
        """Explicitly cancel one queued/paused run (legacy cutover support)."""

        async with self.session_factory() as session:
            run = (await session.execute(select(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id))).scalar_one_or_none()
            if run is None or run.status not in ("queued", "paused"):
                return False
            run.status = status
            run.error = reason_code
            await session.commit()
            await self._notify_sink(run_id)
            return True

    async def append_event(
        self,
        run_id: str,
        event_type: str,
        payload: dict,
        *,
        worker_id: str | None = None,
        max_events: int | None = None,
    ) -> WorkflowV2EventRow | None:
        async with self._event_append_lock:
            # The write must survive branch cancellation: langgraph cancels the
            # sibling of a failed fork branch mid-await, and an append killed
            # inside ``session.execute`` would leave an open write transaction
            # on the pooled connection — blocking every later writer for the
            # SQLite busy timeout. Shielding lets the write finish cleanly.
            event = await asyncio.shield(self._append_event_once(run_id, event_type, payload, worker_id=worker_id, max_events=max_events))
            if event is not None:
                await self._notify_sink(run_id, event)
            return event

    async def _append_event_once(
        self,
        run_id: str,
        event_type: str,
        payload: dict,
        *,
        worker_id: str | None,
        max_events: int | None,
    ) -> WorkflowV2EventRow | None:
        async with self.session_factory() as session:
            ownership = ()
            if worker_id is not None:
                ownership = (
                    select(WorkflowTaskRow.task_id)
                    .where(
                        WorkflowTaskRow.run_id == run_id,
                        WorkflowTaskRow.status == "running",
                        WorkflowTaskRow.lease_owner == worker_id,
                        WorkflowTaskRow.lease_expires_at > datetime.now(UTC),
                    )
                    .exists(),
                )
            limits = () if max_events is None else (WorkflowV2RunRow.event_seq < max_events,)
            result = await session.execute(update(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id, *ownership, *limits).values(event_seq=WorkflowV2RunRow.event_seq + 1).returning(WorkflowV2RunRow.event_seq))
            sequence = result.scalar_one_or_none()
            if sequence is None:
                return None
            event = WorkflowV2EventRow(
                id=str(uuid4()),
                run_id=run_id,
                seq=sequence,
                event_type=event_type,
                payload=payload,
            )
            session.add(event)
            await session.commit()
            return event

    async def get_run(self, run_id: str) -> WorkflowV2RunRow | None:
        async with self.session_factory() as session:
            return (await session.execute(select(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id))).scalar_one_or_none()

    async def list_runs(
        self,
        workflow_name: str,
        limit: int = 50,
        offset: int = 0,
        *,
        created_by: str | None = None,
    ) -> tuple[list[WorkflowV2RunRow], int]:
        async with self.session_factory() as session:
            # Count and pagination run in SQL (report 02-M4): slicing a
            # full load of every run row degrades as runs accumulate.
            conditions = [WorkflowV2RunRow.workflow_name == workflow_name]
            if created_by is not None:
                conditions.append(WorkflowV2RunRow.created_by == created_by)
            total = (await session.execute(select(func.count()).select_from(WorkflowV2RunRow).where(*conditions))).scalar_one()
            rows = list((await session.execute(select(WorkflowV2RunRow).where(*conditions).order_by(WorkflowV2RunRow.created_at.desc()).offset(offset).limit(limit))).scalars())
            return rows, int(total)

    async def update_snapshot(self, run_id: str, snapshot: dict, *, worker_id: str) -> bool:
        """Persist recovery state only while the caller still owns its lease."""
        async with self.session_factory() as session:
            now = datetime.now(UTC)
            owned_task = select(WorkflowTaskRow.task_id).where(
                WorkflowTaskRow.run_id == run_id,
                WorkflowTaskRow.status == "running",
                WorkflowTaskRow.lease_owner == worker_id,
                WorkflowTaskRow.lease_expires_at > now,
            )
            current = await session.get(WorkflowV2RunRow, run_id)
            if current is None:
                return False
            result = await session.execute(update(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id, owned_task.exists()).values(snapshot=_merge_recovery_snapshot(current.snapshot, snapshot)))
            if result.rowcount != 1:
                return False
            await session.commit()
            return True

    async def consume_cancel_request(self, run_id: str) -> bool:
        async with self.session_factory() as session:
            task = (await session.execute(select(WorkflowTaskRow).where(WorkflowTaskRow.run_id == run_id))).scalar_one_or_none()
            if task is None or not task.cancel_requested:
                return False
            task.cancel_requested = False
            task.status = "cancelled"
            run = (await session.execute(select(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id))).scalar_one_or_none()
            if run is not None:
                run.status = "cancelled"
            await session.commit()
            await self._notify_sink(run_id)
            return True

    async def is_cancel_requested(self, run_id: str) -> bool:
        async with self.session_factory() as session:
            task = (await session.execute(select(WorkflowTaskRow).where(WorkflowTaskRow.run_id == run_id))).scalar_one_or_none()
            return bool(task is not None and task.cancel_requested)

    async def list_events(self, run_id: str, after_seq: int = 0) -> list[WorkflowV2EventRow]:
        async with self.session_factory() as session:
            result = await session.execute(select(WorkflowV2EventRow).where(WorkflowV2EventRow.run_id == run_id, WorkflowV2EventRow.seq > after_seq).order_by(WorkflowV2EventRow.seq))
            return list(result.scalars().all())

    async def submit_command(self, command_id: str, run_id: str, command_type: str, payload: dict, created_by: str) -> WorkflowCommandRow:
        async with self.session_factory() as session:
            existing = (await session.execute(select(WorkflowCommandRow).where(WorkflowCommandRow.command_id == command_id))).scalar_one_or_none()
            if existing is not None:
                if existing.run_id != run_id:
                    raise ValueError(f"command_id '{command_id}' already belongs to {existing.run_id}")
                return existing
            command = WorkflowCommandRow(command_id=command_id, run_id=run_id, command_type=command_type, payload=payload, created_by=created_by)
            session.add(command)
            task = (await session.execute(select(WorkflowTaskRow).where(WorkflowTaskRow.run_id == run_id))).scalar_one_or_none()
            run = (await session.execute(select(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id))).scalar_one_or_none()
            became_cancelled = False
            if task is not None and run is not None:
                if command_type == "resume" and task.status in {"paused", "failed"}:
                    was_failed = task.status == "failed"
                    task.status = "queued"
                    task.resume_command_id = command.command_id
                    if was_failed:
                        # a failed run is revived from its last checkpoint: reset
                        # attempts (a max_attempts kill would otherwise re-trigger
                        # immediately) and clear the recorded error
                        task.attempts = 0
                    run.status = "queued"
                    run.error = None
                elif command_type == "cancel" and task.status in {"queued", "paused"}:
                    task.status = "cancelled"
                    run.status = "cancelled"
                    became_cancelled = True
                elif command_type == "cancel" and task.status == "running":
                    task.cancel_requested = True
            await session.commit()
            if became_cancelled:
                # Terminal observer parity with finish_task/consume_cancel_request:
                # a queued/paused cancel flips the run terminal without a worker.
                await self._notify_sink(run_id)
            return command

    async def latest_command(self, run_id: str, command_type: str) -> WorkflowCommandRow | None:
        async with self.session_factory() as session:
            result = await session.execute(select(WorkflowCommandRow).where(WorkflowCommandRow.run_id == run_id, WorkflowCommandRow.command_type == command_type).order_by(WorkflowCommandRow.created_at.desc()).limit(1))
            return result.scalar_one_or_none()

    async def get_command(self, command_id: str) -> WorkflowCommandRow | None:
        async with self.session_factory() as session:
            return (await session.execute(select(WorkflowCommandRow).where(WorkflowCommandRow.command_id == command_id))).scalar_one_or_none()

    async def clear_resume_command(self, task_id: str) -> None:
        """Consume a resume command once the worker has built its invocation.

        The attempt-budget exemption in ``claim_next_task`` only applies to the
        immediate resume execution; clearing the intent here means a later
        lease take-over after a crash counts as a fresh attempt again.
        """
        async with self.session_factory() as session:
            await session.execute(update(WorkflowTaskRow).where(WorkflowTaskRow.task_id == task_id).values(resume_command_id=None))
            await session.commit()

    async def claim_next_task(
        self,
        worker_id: str,
        *,
        now: datetime | None = None,
        lease_seconds: int = 30,
        max_attempts: int = 3,
    ) -> WorkflowTaskRow | None:
        now = now or datetime.now(UTC)
        claim_scope = or_(
            WorkflowTaskRow.status == "queued",
            and_(WorkflowTaskRow.status == "running", WorkflowTaskRow.lease_expires_at < now),
        )
        # Pick one candidate, then claim it with UPDATE ... RETURNING: the
        # candidate SELECT only labels the lease-audit row (taken_over vs
        # claimed); the UPDATE re-checks claim_scope by candidate_id. SQLite
        # takes the write lock up front (BEGIN IMMEDIATE) and PostgreSQL
        # locks the candidate row with SKIP LOCKED, so two workers can never
        # claim the same task. WAL mode does not invoke the busy handler for
        # snapshot conflicts (SQLITE_BUSY_SNAPSHOT), so a concurrent commit
        # can abort with "database is locked"; retrying re-runs the claim
        # against fresh state.
        for attempt in range(3):
            try:
                async with self.session_factory() as session:
                    if _dialect_name(session) == "sqlite":
                        # BEGIN IMMEDIATE must be the very first statement in
                        # the session: any earlier SELECT would open a deferred
                        # read transaction and SQLite would reject BEGIN with
                        # "cannot start a transaction within a transaction".
                        # Holding the write lock from the outset eliminates
                        # SQLITE_BUSY_SNAPSHOT upgrade races with the probe.
                        await session.execute(text("BEGIN IMMEDIATE"))
                        candidate = (await session.execute(select(WorkflowTaskRow.task_id, WorkflowTaskRow.lease_owner).where(claim_scope).order_by(WorkflowTaskRow.task_id).limit(1))).first()
                    else:
                        # PostgreSQL: lock the candidate row and skip rows a
                        # concurrent worker already locked, so two workers
                        # can never pick the same task.
                        candidate = (await session.execute(select(WorkflowTaskRow.task_id, WorkflowTaskRow.lease_owner).where(claim_scope).order_by(WorkflowTaskRow.task_id).limit(1).with_for_update(skip_locked=True))).first()
                    if candidate is None:
                        return None
                    candidate_id = candidate.task_id
                    claimed = await session.execute(
                        update(WorkflowTaskRow)
                        # Re-check claim_scope on the UPDATE itself: defense in
                        # depth against a row whose claimability changed
                        # between picking the candidate and updating it.
                        .where(WorkflowTaskRow.task_id == candidate_id, claim_scope)
                        .values(
                            status="running",
                            lease_owner=worker_id,
                            lease_expires_at=now + timedelta(seconds=lease_seconds),
                            heartbeat_at=now,
                        )
                        .returning(WorkflowTaskRow)
                    )
                    task = claimed.scalar_one_or_none()
                    if task is None:
                        return None
                    # The immediate execution of an operator resume is free:
                    # paused and failed runs may be resumed without consuming
                    # the attempt budget. Only fresh claims (and lease
                    # take-overs after a worker crash) increment attempts, so
                    # max_attempts still kills crash loops. The row is ours
                    # (fresh lease) while we settle attempts, so this is race-free.
                    if task.resume_command_id is None:
                        task.attempts += 1
                        if task.attempts > max_attempts:
                            task.status = "failed"
                            task.lease_owner = None
                            task.lease_expires_at = None
                            run = (await session.execute(select(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == task.run_id))).scalar_one_or_none()
                            if run is not None:
                                run.status = "failed"
                                run.error = "工作流执行失败：重试次数已达上限"
                                run.event_seq += 1
                                event = WorkflowV2EventRow(
                                    id=str(uuid4()),
                                    run_id=run.run_id,
                                    seq=run.event_seq,
                                    event_type="run_failed",
                                    payload={"code": "max_attempts", "summary": "工作流执行失败：重试次数已达上限", "error": "workflow_max_attempts_exceeded"},
                                )
                                session.add(event)
                            await session.commit()
                            if run is not None:
                                await self._notify_sink(run.run_id, event)
                            return None
                    run = (await session.execute(select(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == task.run_id))).scalar_one_or_none()
                    if run is not None:
                        run.status = "running"
                    previous_owner = candidate.lease_owner if candidate.task_id == task.task_id else None
                    session.add(
                        WorkflowLeaseAuditRow(
                            id=str(uuid4()),
                            run_id=task.run_id,
                            task_id=task.task_id,
                            event_type="taken_over" if previous_owner else "claimed",
                            worker_id=worker_id,
                            attempt=task.attempts,
                        )
                    )
                    await session.commit()
                    return task
            except OperationalError as exc:
                message = str(exc.orig).lower()
                if "busy" not in message and "locked" not in message and "snapshot" not in message:
                    raise
                logger.warning("claim_next_task hit a transient SQLite lock, retrying: %s", exc)
                await asyncio.sleep(0.05 * (attempt + 1))
        logger.error("claim_next_task exhausted retries for worker %s", worker_id)
        return None

    async def renew_lease(
        self,
        task_id: str,
        worker_id: str,
        *,
        now: datetime | None = None,
        lease_seconds: int = 30,
    ) -> bool:
        now = now or datetime.now(UTC)
        async with self.session_factory() as session:
            result = await session.execute(
                update(WorkflowTaskRow)
                .where(
                    WorkflowTaskRow.task_id == task_id,
                    WorkflowTaskRow.status == "running",
                    WorkflowTaskRow.lease_owner == worker_id,
                    WorkflowTaskRow.lease_expires_at > now,
                )
                .values(heartbeat_at=now, lease_expires_at=now + timedelta(seconds=lease_seconds))
            )
            if result.rowcount != 1:
                return False
            await session.commit()
            return True

    async def finish_task(self, task_id: str, status: str, error: str | None, worker_id: str) -> bool:
        """Atomically finalize only the task still leased to ``worker_id``."""
        async with self.session_factory() as session:
            now = datetime.now(UTC)
            task = (await session.execute(select(WorkflowTaskRow).where(WorkflowTaskRow.task_id == task_id))).scalar_one_or_none()
            if task is None:
                return False
            result = await session.execute(
                update(WorkflowTaskRow)
                .where(
                    WorkflowTaskRow.task_id == task_id,
                    WorkflowTaskRow.status == "running",
                    WorkflowTaskRow.lease_owner == worker_id,
                    WorkflowTaskRow.lease_expires_at > now,
                )
                .values(status=status, lease_owner=None, lease_expires_at=None)
                .returning(WorkflowTaskRow.run_id)
                .execution_options(synchronize_session=False)
            )
            run_id = result.scalar_one_or_none()
            if run_id is None:
                return False
            await session.execute(update(WorkflowV2RunRow).where(WorkflowV2RunRow.run_id == run_id).values(status=status, error=error))
            session.add(
                WorkflowLeaseAuditRow(
                    id=str(uuid4()),
                    run_id=run_id,
                    task_id=task_id,
                    event_type="released",
                    worker_id=worker_id,
                    attempt=task.attempts,
                )
            )
            await session.commit()
            # notify the sink after the status flip so terminal records finalize
            await self._notify_sink(run_id)
            return True
