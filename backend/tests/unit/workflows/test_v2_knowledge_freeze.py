"""Workflow v2 runs consume revision-frozen knowledge scopes (M4 ticket 03)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.agentplatform.resource_models import RunResourceSnapshot
from app.agentplatform.resources.service import ResourceAction, ResourceActor
from app.agentplatform.workflows.v2.store import (
    _canonical_run_evidence,
    _frozen_knowledge_scope,
    _frozen_run_scope,
    _frozen_scope_fields,
)
from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow


def _actor() -> ResourceActor:
    return ResourceActor(
        user_id="caller",
        department_id=None,
        role="user",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE}),
    )


def _kb_snapshot(run_id: str, resource_id: str, *, revision_no: int, dataset_id: str) -> RunResourceSnapshot:
    return RunResourceSnapshot(
        id=f"{run_id}-{resource_id}",
        run_id=run_id,
        root_resource_id="workflow-1",
        resource_id=resource_id,
        version=1,
        content_hash="a" * 64,
        authz_revision=1,
        selection_role="resolved",
        knowledge_revision_id=f"revision-{revision_no}",
        knowledge_revision_no=revision_no,
        manifest_hash=f"{revision_no}" * 64,
        provider_type="ragflow",
        provider_dataset_id=dataset_id,
        retrieval_profile_json={"top_k": 6},
        embedding_profile_json={"model": "bge-m3"},
    )


def _agent_snapshot(run_id: str) -> RunResourceSnapshot:
    return RunResourceSnapshot(
        id=f"{run_id}-workflow-1",
        run_id=run_id,
        root_resource_id="workflow-1",
        resource_id="workflow-1",
        version=1,
        content_hash="b" * 64,
        authz_revision=1,
        selection_role="root",
    )


@pytest.mark.asyncio
async def test_frozen_scope_binds_logical_kb_to_revision_dataset(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="published-dataset-1"),
    ]

    monkeypatch.setattr(
        "deerflow.config.get_app_config",
        lambda: SimpleNamespace(get_tool_config=lambda _name: SimpleNamespace(datasets=None)),
    )
    scope = await _frozen_knowledge_scope(MagicMock(), snapshots, _actor())

    assert scope == {"kb-1": "published-dataset-1"}


@pytest.mark.asyncio
async def test_frozen_scope_denies_when_knowledge_search_is_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="published-dataset-1"),
    ]

    monkeypatch.setattr(
        "deerflow.config.get_app_config",
        lambda: SimpleNamespace(get_tool_config=lambda _name: None),
    )
    scope = await _frozen_knowledge_scope(MagicMock(), snapshots, _actor())

    assert scope == {}


@pytest.mark.asyncio
async def test_frozen_scope_ignores_snapshots_without_revisions() -> None:
    snapshots = [_agent_snapshot("run-1")]

    scope = await _frozen_knowledge_scope(MagicMock(), snapshots, _actor())

    assert scope == {}


def test_run_evidence_records_revision_identities() -> None:
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=2, dataset_id="published-dataset-2"),
    ]

    evidence = _canonical_run_evidence(snapshots, _actor(), "workflow-1", {"kb-1": "published-dataset-2"})

    knowledge_scope = evidence["knowledge_scope"]
    assert knowledge_scope["bindings"] == {"kb-1": "published-dataset-2"}
    assert knowledge_scope["revisions"] == {
        "kb-1": {
            "revision_id": "revision-2",
            "revision_no": 2,
            "manifest_hash": "2" * 64,
            "retrieval_profile": {"top_k": 6},
            "embedding_profile": {"model": "bge-m3"},
        }
    }


def test_run_evidence_records_frozen_scope_fields_beside_bindings() -> None:
    """B1/M1: the run evidence carries the dataset-keyed scope projections
    (``ready_document_ids`` / ``retrieval_profiles`` / ``revision_metadata``)
    next to the bindings; only the effective bindings' datasets survive, and
    ``revision_metadata`` carries the canonical document attribution."""
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=2, dataset_id="published-dataset-2"),
        _kb_snapshot("run-1", "kb-2", revision_no=1, dataset_id="published-dataset-9"),
    ]
    bindings = {"kb-1": "published-dataset-2"}
    metadata = {
        "published-dataset-2": {
            "knowledge_base_id": "kb-1",
            "revision_id": "revision-2",
            "revision_no": 2,
            "manifest_hash": "2" * 64,
            "configuration_source": "frozen_run_revision",
            "documents": {
                "provider-doc-1": {
                    "logical_document_id": "doc-1",
                    "display_name": "Manual.pdf",
                    "content_hash": "a" * 64,
                }
            },
        },
        "published-dataset-9": {
            "knowledge_base_id": "kb-2",
            "revision_id": "revision-1",
            "revision_no": 1,
            "manifest_hash": "1" * 64,
            "configuration_source": "frozen_run_revision",
            "documents": {},
        },
    }

    evidence = _canonical_run_evidence(
        snapshots,
        _actor(),
        "workflow-1",
        bindings,
        ready_document_ids={
            "published-dataset-2": ["provider-doc-1", "provider-doc-2"],
            "published-dataset-9": ["provider-doc-vetoed"],
        },
        revision_metadata=metadata,
    )

    knowledge_scope = evidence["knowledge_scope"]
    assert knowledge_scope["bindings"] == bindings
    assert knowledge_scope["logical_selectors"] == ["kb-1"]
    # Only the effective bindings survive: kb-2 was vetoed out of the scope.
    assert knowledge_scope["ready_document_ids"] == {"published-dataset-2": ["provider-doc-1", "provider-doc-2"]}
    assert knowledge_scope["retrieval_profiles"] == {"published-dataset-2": {"top_k": 6}}
    assert knowledge_scope["revision_metadata"] == {"published-dataset-2": metadata["published-dataset-2"]}


def test_run_evidence_scope_fields_stay_empty_without_bindings() -> None:
    snapshots = [_agent_snapshot("run-1"), _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1")]

    evidence = _canonical_run_evidence(snapshots, _actor(), "workflow-1", {})

    knowledge_scope = evidence["knowledge_scope"]
    assert knowledge_scope["ready_document_ids"] == {}
    assert knowledge_scope["retrieval_profiles"] == {}
    assert knowledge_scope["revision_metadata"] == {}


class _CountingSession:
    """Fake session returning revision rows and counting revision queries."""

    def __init__(self, revisions: list[SimpleNamespace]) -> None:
        self._revisions = revisions
        self.calls = 0

    async def execute(self, _statement):
        self.calls += 1
        revisions = self._revisions

        class FakeResult:
            def scalars(self):
                return list(revisions)

        return FakeResult()


def _revision(
    revision_id: str,
    *,
    revision_no: int,
    dataset_id: str,
    manifest: list[dict] | None = None,
    doc_map: dict[str, str] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=revision_id,
        revision_no=revision_no,
        manifest_hash=f"{revision_no}" * 64,
        manifest_json=manifest or [],
        provider_doc_map_json=doc_map or {},
        provider_dataset_id=dataset_id,
    )


@pytest.mark.asyncio
async def test_frozen_scope_fields_freeze_ready_documents_and_attribution() -> None:
    """M1: the frozen revision supplies both the document allowlist and the
    canonical attribution mapping (provider doc -> logical doc/filename/hash),
    built only for effective bindings."""
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1"),
        _kb_snapshot("run-1", "kb-2", revision_no=2, dataset_id="ds-2"),
    ]
    # kb-2 was vetoed out of the effective bindings.
    bindings = {"kb-1": "ds-1"}
    revisions = [
        _revision(
            "revision-1",
            revision_no=1,
            dataset_id="ds-1",
            manifest=[
                {"document_id": "logical-a", "filename": "A.pdf", "content_hash": "a" * 64},
                {"document_id": "logical-b", "filename": "B.pdf", "content_hash": "b" * 64},
            ],
            doc_map={"logical-b": "provider-b", "logical-a": "provider-a"},
        ),
        # Out-of-scope revision: its KB binding was vetoed away.
        _revision("revision-2", revision_no=2, dataset_id="ds-2", manifest=[], doc_map={"logical-c": "provider-c"}),
    ]

    ready, metadata = await _frozen_scope_fields(_CountingSession(revisions), snapshots, bindings)

    assert ready == {"ds-1": ["provider-a", "provider-b"]}
    assert metadata == {
        "ds-1": {
            "knowledge_base_id": "kb-1",
            "revision_id": "revision-1",
            "revision_no": 1,
            "manifest_hash": "1" * 64,
            "configuration_source": "frozen_run_revision",
            "documents": {
                "provider-a": {
                    "logical_document_id": "logical-a",
                    "display_name": "A.pdf",
                    "content_hash": "a" * 64,
                },
                "provider-b": {
                    "logical_document_id": "logical-b",
                    "display_name": "B.pdf",
                    "content_hash": "b" * 64,
                },
            },
        }
    }


@pytest.mark.asyncio
async def test_frozen_scope_fields_skip_empty_doc_maps_and_skip_query_without_bindings() -> None:
    snapshots = [_agent_snapshot("run-1"), _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1")]
    session = _CountingSession([_revision("revision-1", revision_no=1, dataset_id="ds-1", doc_map={})])

    assert await _frozen_scope_fields(session, snapshots, {"kb-1": "ds-1"}) == ({}, {})
    assert session.calls == 1

    # No effective bindings → no revision query at all.
    empty_session = _CountingSession([])
    assert await _frozen_scope_fields(empty_session, snapshots, {}) == ({}, {})
    assert empty_session.calls == 0


@pytest.mark.asyncio
async def test_frozen_run_scope_fails_closed_for_bindings_without_document_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M2: like canonical Run preparation, a binding whose frozen revision has
    no provider document map is dropped from the effective scope instead of
    allowing an unfiltered whole-dataset search."""
    monkeypatch.setattr(
        "deerflow.config.get_app_config",
        lambda: SimpleNamespace(get_tool_config=lambda _name: SimpleNamespace(datasets=None)),
    )
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1"),
        _kb_snapshot("run-1", "kb-2", revision_no=2, dataset_id="ds-2"),
    ]
    session = _CountingSession(
        [
            _revision(
                "revision-1",
                revision_no=1,
                dataset_id="ds-1",
                manifest=[{"document_id": "doc-1", "filename": "A.pdf", "content_hash": "a" * 64}],
                doc_map={"doc-1": "provider-doc-1"},
            ),
            _revision("revision-2", revision_no=2, dataset_id="ds-2", manifest=[], doc_map={}),
        ]
    )

    bindings, ready, metadata = await _frozen_run_scope(session, snapshots, _actor())

    assert bindings == {"kb-1": "ds-1"}
    assert ready == {"ds-1": ["provider-doc-1"]}
    assert metadata == {
        "ds-1": {
            "knowledge_base_id": "kb-1",
            "revision_id": "revision-1",
            "revision_no": 1,
            "manifest_hash": "1" * 64,
            "configuration_source": "frozen_run_revision",
            "documents": {
                "provider-doc-1": {
                    "logical_document_id": "doc-1",
                    "display_name": "A.pdf",
                    "content_hash": "a" * 64,
                }
            },
        }
    }
    assert session.calls == 1

    # All bindings lacking a document allowlist → empty effective scope.
    only_empty = _CountingSession([_revision("revision-2", revision_no=2, dataset_id="ds-2", doc_map={})])
    assert await _frozen_run_scope(only_empty, [_agent_snapshot("run-1"), snapshots[2]], _actor()) == ({}, {}, {})

    # Denied/empty bindings never reach the revision query.
    no_bindings = _CountingSession([])
    assert await _frozen_run_scope(no_bindings, [_agent_snapshot("run-1")], _actor()) == ({}, {}, {})
    assert no_bindings.calls == 0


def test_knowledge_scope_from_state_preserves_all_frozen_fields() -> None:
    """The compiler rebuilds the full frozen scope from the run evidence:
    bindings plus the dataset-keyed projections (B1)."""
    from app.agentplatform.workflows.v2.compiler import _knowledge_scope_from_state

    state = {
        "knowledge_scope": {
            "bindings": {"kb-1": "dataset-1"},
            "logical_selectors": ["kb-1"],
            "revisions": {"kb-1": {"revision_id": "revision-1"}},
            "ready_document_ids": {"dataset-1": ["doc-1"]},
            "retrieval_profiles": {"dataset-1": {"top_k": 6}},
            "revision_metadata": {"dataset-1": {"revision_id": "revision-1", "revision_no": 1}},
        }
    }

    scope = _knowledge_scope_from_state(state)

    assert scope is not None
    assert scope.bindings == (("kb-1", "dataset-1"),)
    assert scope.document_ids_for("dataset-1") == ("doc-1",)
    assert scope.retrieval_profile_for("dataset-1") == {"top_k": 6}
    assert scope.revision_metadata_for("dataset-1") == {"revision_id": "revision-1", "revision_no": 1}


def test_knowledge_scope_from_state_tolerates_legacy_bindings_only_evidence() -> None:
    """Evidence persisted before the B1 fix carries bindings only; the
    compiled scope degrades to the former bindings-only behavior."""
    from app.agentplatform.workflows.v2.compiler import _knowledge_scope_from_state

    state = {"knowledge_scope": {"bindings": {"kb-1": "dataset-1"}, "logical_selectors": ["kb-1"], "revisions": {}}}

    scope = _knowledge_scope_from_state(state)

    assert scope is not None
    assert scope.bindings == (("kb-1", "dataset-1"),)
    assert scope.ready_document_ids == ()
    assert scope.retrieval_profiles == ()
    assert scope.revision_metadata == ()


def test_run_payload_hides_provider_bindings_but_keeps_revision_identities() -> None:
    from app.gateway.routers.resources import _run_payload

    run = WorkflowV2RunRow(
        run_id="run-1",
        workflow_name="flow",
        workflow_resource_id="workflow-1",
        definition_version=1,
        checkpoint_thread_id="wf-run-1",
        status="queued",
        snapshot={
            "run_evidence": {
                "knowledge_scope": {
                    "bindings": {"kb-1": "published-dataset-2"},
                    "logical_selectors": ["kb-1"],
                    "revisions": {"kb-1": {"revision_id": "revision-2", "revision_no": 2, "manifest_hash": "2" * 64}},
                    # B1 dataset-keyed projections stay backend-only like bindings.
                    "ready_document_ids": {"published-dataset-2": ["provider-doc-1"]},
                    "retrieval_profiles": {"published-dataset-2": {"top_k": 6}},
                    "revision_metadata": {"published-dataset-2": {"revision_id": "revision-2"}},
                }
            }
        },
    )

    payload = _run_payload(run, "flow")
    assert payload["knowledge_scope_missing"] is False
    scope = payload["snapshot"]["run_evidence"]["knowledge_scope"]
    assert "bindings" not in scope
    assert "ready_document_ids" not in scope
    assert "retrieval_profiles" not in scope
    assert "revision_metadata" not in scope
    assert scope["logical_selectors"] == ["kb-1"]
    assert scope["revisions"]["kb-1"]["revision_no"] == 2


def test_run_payload_marks_historical_runs_without_recorded_knowledge_scope() -> None:
    """A2: the Run payload exposes an explicit non-secret marker so the UI can
    explain why knowledge retrieval is unavailable on legacy Runs, while a
    normal Run with an empty recorded scope stays unmarked."""
    from app.gateway.routers.resources import _run_payload

    def _run(snapshot: dict | None) -> WorkflowV2RunRow:
        return WorkflowV2RunRow(
            run_id="run-marker",
            workflow_name="flow",
            workflow_resource_id="workflow-1",
            definition_version=1,
            checkpoint_thread_id="wf-run-marker",
            status="completed",
            snapshot=snapshot,
        )

    empty_recorded = {
        "run_evidence": {
            "knowledge_scope": {
                "bindings": {},
                "logical_selectors": [],
                "revisions": {},
                "ready_document_ids": {},
                "retrieval_profiles": {},
                "revision_metadata": {},
            }
        }
    }
    payload = _run_payload(_run(empty_recorded), "flow")
    assert payload["knowledge_scope_missing"] is False
    assert payload["snapshot"]["run_evidence"]["knowledge_scope_missing"] is False
    scope = payload["snapshot"]["run_evidence"]["knowledge_scope"]
    assert scope == {
        "logical_selectors": [],
        "revisions": {},
    }
    assert "bindings" not in scope

    legacy_bindings_only = {"run_evidence": {"knowledge_scope": {"bindings": {"kb-1": "dataset-1"}}}}
    payload = _run_payload(_run(legacy_bindings_only), "flow")
    assert payload["knowledge_scope_missing"] is False
    assert "bindings" not in payload["snapshot"]["run_evidence"]["knowledge_scope"]

    for snapshot in (
        None,
        {},
        {"state": {}},
        {"run_evidence": {}},
        {"run_evidence": {"knowledge_scope": None}},
        {"run_evidence": {"knowledge_scope": {"logical_selectors": ["kb-1"], "revisions": {}}}},
    ):
        payload = _run_payload(_run(snapshot), "flow")
        assert payload["knowledge_scope_missing"] is True
        if isinstance(snapshot, dict) and isinstance(snapshot.get("run_evidence"), dict):
            assert payload["snapshot"]["run_evidence"]["knowledge_scope_missing"] is True
        assert "dataset-1" not in str(payload)


@pytest.mark.asyncio
async def test_frozen_workflow_scope_attributes_retrieval_receipt_documents(monkeypatch: pytest.MonkeyPatch) -> None:
    """M1 runtime effect: the frozen workflow scope carries the revision's
    document attribution into retrieval receipts, and the tool dispatch uses
    the frozen document allowlist and retrieval profile."""
    from agentplatform_extension.evidence import AuthorizationContext, RunEvidenceBinding, bind_run_evidence, current_run_evidence
    from agentplatform_extension.knowledge.runtime_adapter import KnowledgeRuntimeAdapter

    from app.agentplatform.workflows.v2.compiler import _knowledge_scope_from_state

    monkeypatch.setattr(
        "deerflow.config.get_app_config",
        lambda: SimpleNamespace(get_tool_config=lambda _name: SimpleNamespace(datasets=None)),
    )
    snapshots = [_agent_snapshot("run-1"), _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1")]
    revisions = [
        _revision(
            "revision-1",
            revision_no=1,
            dataset_id="ds-1",
            manifest=[{"document_id": "doc-1", "filename": "Policy.pdf", "content_hash": "c" * 64}],
            doc_map={"doc-1": "provider-doc-1"},
        )
    ]
    bindings, ready, metadata = await _frozen_run_scope(_CountingSession(revisions), snapshots, _actor())
    evidence = _canonical_run_evidence(
        snapshots,
        _actor(),
        "workflow-1",
        bindings,
        ready_document_ids=ready,
        revision_metadata=metadata,
    )
    scope = _knowledge_scope_from_state({"knowledge_scope": evidence["knowledge_scope"]})
    assert scope is not None

    calls: list[tuple[list[str] | None, list[str] | None, dict | None]] = []

    async def provider(
        query: str,
        *,
        dataset_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        retrieval_profile: dict | None = None,
    ) -> dict:
        calls.append((dataset_ids, document_ids, retrieval_profile))
        return {
            "chunks": [
                {
                    "document_id": "provider-doc-1",
                    "chunk_id": "chunk-1",
                    "document_keyword": "Policy.pdf",
                    "content": "frozen evidence",
                    "similarity": 0.8,
                    "page": 2,
                }
            ]
        }

    binding = RunEvidenceBinding(
        [],
        AuthorizationContext("caller", "agent", "policy"),
        run_id="run-1",
        knowledge_scope=evidence["knowledge_scope"],
    )
    with bind_run_evidence(binding):
        result = await KnowledgeRuntimeAdapter(scope, provider).search_knowledge("vacation", logical_kb="kb-1")
        receipt = current_run_evidence().retrieval_receipts[0]

    assert result["chunks"]
    assert calls == [(["ds-1"], ["provider-doc-1"], {"top_k": 6})]
    assert receipt["knowledge_base_id"] == "kb-1"
    assert receipt["revision_id"] == "revision-1"
    assert receipt["revision_no"] == 1
    assert receipt["manifest_hash"] == "1" * 64
    assert receipt["configuration_source"] == "frozen_run_revision"
    assert receipt["items"][0]["document_id"] == "doc-1"
    assert receipt["items"][0]["display_name"] == "Policy.pdf"
    assert receipt["items"][0]["content_hash"] == "c" * 64
    assert "provider-doc-1" not in str(receipt)


@pytest.mark.asyncio
async def test_resume_carries_frozen_knowledge_scope_from_run_evidence(monkeypatch: pytest.MonkeyPatch) -> None:
    """H1 resume path: an intake-paused run has no checkpoint, so the first
    resumed node receives the frozen scope only if ``resume()`` carries it in
    the command update from the persisted run evidence."""
    from contextlib import asynccontextmanager

    from langgraph.checkpoint.memory import MemorySaver

    from app.agentplatform.workflows.v2.adapters import ActionAdapterRegistry
    from app.agentplatform.workflows.v2.parser import parse_workflow_v2
    from app.workflow_worker import run_session

    definition = parse_workflow_v2(
        """
schema_version: 2
name: resume-knowledge-scope
inputs: {}
state: {}
entrypoint: run
nodes:
  - id: run
    type: action
    action:
      kind: tool
      name: echo
edges: []
"""
    )
    seen: list = []

    class Adapter:
        async def run(self, context, params):
            seen.append(context.knowledge_scope)
            return {"ok": True}

    registry = ActionAdapterRegistry({("tool", "echo"): Adapter()})

    async def fake_assembly(run, store, config, adapters):
        return definition, registry

    monkeypatch.setattr(run_session, "_session_assembly", fake_assembly)
    monkeypatch.setattr(
        "deerflow.config.get_app_config",
        lambda: SimpleNamespace(get_tool_config=lambda _name: SimpleNamespace(datasets=None)),
    )
    snapshots = [_agent_snapshot("run-resume-scope"), _kb_snapshot("run-resume-scope", "kb-1", revision_no=1, dataset_id="ds-1")]
    revisions = [
        _revision(
            "revision-1",
            revision_no=1,
            dataset_id="ds-1",
            manifest=[{"document_id": "doc-1", "filename": "Policy.pdf", "content_hash": "c" * 64}],
            doc_map={"doc-1": "provider-doc-1"},
        )
    ]
    bindings, ready, metadata = await _frozen_run_scope(_CountingSession(revisions), snapshots, _actor())
    evidence = _canonical_run_evidence(
        snapshots,
        _actor(),
        "workflow-1",
        bindings,
        ready_document_ids=ready,
        revision_metadata=metadata,
    )
    run = SimpleNamespace(
        run_id="run-resume-scope",
        workflow_name="resume-knowledge-scope",
        workflow_resource_id="workflow-1",
        definition_version=1,
        checkpoint_thread_id="wf-run-resume-scope",
        inputs={},
        model_name=None,
        created_by="caller",
        status="running",
        snapshot={"run_evidence": evidence},
    )

    class FakeStore:
        async def clear_resume_command(self, task_id):
            return True

        async def append_event(self, run_id, event_type, payload, **kwargs):
            return SimpleNamespace(seq=1)

        async def is_cancel_requested(self, run_id):
            return False

        async def update_snapshot(self, run_id, snapshot, **kwargs):
            return True

        async def get_run(self, run_id):
            return run

    saver = MemorySaver()

    @asynccontextmanager
    async def checkpointer_factory(config):
        yield saver

    config = SimpleNamespace()
    # Item 71 (PATCH-004 retirement): the worker reads the durable-workflow
    # limits through the enterprise config loader; patch the seam to keep the
    # historic test values.
    monkeypatch.setattr(
        run_session,
        "get_workflow_runtime_config",
        lambda: SimpleNamespace(max_events_per_run=100, node_timeout_seconds=None, max_parallel_actions=2),
    )
    await run_session.resume(
        run,
        SimpleNamespace(payload={"confirmed": True}),
        task=None,
        store=FakeStore(),
        config=config,
        checkpointer_factory=checkpointer_factory,
    )

    assert len(seen) == 1
    passed = seen[0]
    assert passed is not None
    assert passed.bindings == (("kb-1", "ds-1"),)
    assert passed.document_ids_for("ds-1") == ("provider-doc-1",)
    assert passed.retrieval_profile_for("ds-1") == {"top_k": 6}
    assert passed.revision_metadata_for("ds-1")["documents"] == {
        "provider-doc-1": {
            "logical_document_id": "doc-1",
            "display_name": "Policy.pdf",
            "content_hash": "c" * 64,
        }
    }
    assert passed.revision_metadata_for("ds-1")["configuration_source"] == "frozen_run_revision"


@pytest.mark.asyncio
async def test_canonical_run_creation_freezes_document_attribution_and_drops_empty_doc_map(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Store → evidence end to end: both canonical run creation paths persist
    the revision-derived documents/profile/ready allowlist and fail closed on
    a binding whose revision has no provider document map (M1/M2/L2)."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
    import app.agentplatform.knowledge.models  # noqa: F401 - register knowledge tables
    import app.agentplatform.rbac_models  # noqa: F401 - register users_ext
    import app.agentplatform.resource_models  # noqa: F401 - register resource tables
    import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
    from app.agentplatform.knowledge.models import KnowledgeBase, KnowledgeRevision
    from app.agentplatform.resource_models import Resource, ResourceDependency, ResourceVersion
    from app.agentplatform.workflows.v2.store import WorkflowV2Store
    from deerflow.persistence.base import Base

    monkeypatch.setattr(
        "deerflow.config.get_app_config",
        lambda: SimpleNamespace(get_tool_config=lambda _name: SimpleNamespace(datasets=None)),
    )
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'knowledge-scope.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    def _resource(resource_id: str, resource_type: str, *, storage_kind: str) -> Resource:
        return Resource(
            id=resource_id,
            type=resource_type,
            slug=f"slug-{resource_id}",
            display_name=resource_id,
            owner_id="owner",
            visibility="public",
            scope_department_id=None,
            lifecycle_status="active",
            latest_version=1,
            draft_revision=0,
            storage_kind=storage_kind,
            storage_key=f"{resource_type}s/{resource_id}",
            system_owned=False,
            authz_revision=1,
        )

    workflow = _resource("workflow-id", "workflow", storage_kind="database")
    agent = _resource("agent-id", "agent", storage_kind="filesystem")
    kb = _resource("kb-1", "knowledge_base", storage_kind="database")
    kb_empty = _resource("kb-empty", "knowledge_base", storage_kind="database")
    workflow_definition = {
        "schema_version": 2,
        "name": workflow.slug,
        "inputs": {},
        "state": {},
        "entrypoint": "start",
        "nodes": [
            {
                "id": "start",
                "type": "action",
                "action": {"kind": "agent", "name": agent.id},
            }
        ],
        "edges": [],
    }
    try:
        async with factory() as session:
            session.add_all(
                [
                    workflow,
                    agent,
                    kb,
                    kb_empty,
                    ResourceVersion(
                        id="workflow-version",
                        resource_id=workflow.id,
                        version=1,
                        content_hash="w" * 64,
                        storage_key=f"workflows/{workflow.id}/versions/1",
                        scan_result={},
                        content=workflow_definition,
                        created_by="owner",
                    ),
                    ResourceVersion(
                        id="agent-version",
                        resource_id=agent.id,
                        version=1,
                        content_hash="a" * 64,
                        storage_key=f"agents/{agent.id}/versions/1",
                        scan_result={},
                        created_by="owner",
                    ),
                    ResourceDependency(id="dep-agent", source_resource_id=workflow.id, target_resource_id=agent.id),
                    ResourceDependency(id="dep-kb", source_resource_id=workflow.id, target_resource_id=kb.id),
                    ResourceDependency(id="dep-kb-empty", source_resource_id=workflow.id, target_resource_id=kb_empty.id),
                    KnowledgeBase(
                        resource_id=kb.id,
                        provider_type="ragflow",
                        provider_dataset_id="published-dataset-1",
                        retrieval_profile_json={"top_k": 4},
                        embedding_profile_json={"model": "bge"},
                        active_revision_id="revision-1",
                    ),
                    KnowledgeRevision(
                        id="revision-1",
                        knowledge_base_id=kb.id,
                        revision_no=1,
                        status="published",
                        manifest_hash="2" * 64,
                        manifest_json=[
                            {"document_id": "doc-1", "filename": "Manual.pdf", "content_hash": "a" * 64},
                            {"document_id": "doc-2", "filename": "Guide.pdf", "content_hash": "b" * 64},
                            {"knowledge_profiles": {"retrieval": {"top_k": 7}, "embedding": {"model": "bge-m3"}}},
                        ],
                        provider_doc_map_json={"doc-1": "provider-doc-1", "doc-2": "provider-doc-2"},
                        document_count=2,
                        provider_dataset_id="published-dataset-1",
                        created_by="owner",
                    ),
                    KnowledgeBase(
                        resource_id=kb_empty.id,
                        provider_type="ragflow",
                        provider_dataset_id="published-dataset-empty",
                        retrieval_profile_json={"top_k": 3},
                        embedding_profile_json={"model": "bge"},
                        active_revision_id="revision-empty",
                    ),
                    KnowledgeRevision(
                        id="revision-empty",
                        knowledge_base_id=kb_empty.id,
                        revision_no=1,
                        status="published",
                        manifest_hash="3" * 64,
                        manifest_json=[],
                        provider_doc_map_json={},
                        document_count=0,
                        provider_dataset_id="published-dataset-empty",
                        created_by="owner",
                    ),
                ]
            )
            await session.commit()

        actor = ResourceActor(
            user_id="runner",
            department_id=None,
            role="user",
            permissions=frozenset({ResourceAction.READ, ResourceAction.USE}),
        )
        store = WorkflowV2Store(factory)
        expected_scope = {
            "bindings": {kb.id: "published-dataset-1"},
            "logical_selectors": [kb.id],
            "ready_document_ids": {"published-dataset-1": ["provider-doc-1", "provider-doc-2"]},
            "retrieval_profiles": {"published-dataset-1": {"top_k": 7}},
            "revision_metadata": {
                "published-dataset-1": {
                    "knowledge_base_id": kb.id,
                    "revision_id": "revision-1",
                    "revision_no": 1,
                    "manifest_hash": "2" * 64,
                    "configuration_source": "frozen_run_revision",
                    "documents": {
                        "provider-doc-1": {
                            "logical_document_id": "doc-1",
                            "display_name": "Manual.pdf",
                            "content_hash": "a" * 64,
                        },
                        "provider-doc-2": {
                            "logical_document_id": "doc-2",
                            "display_name": "Guide.pdf",
                            "content_hash": "b" * 64,
                        },
                    },
                }
            },
        }

        queued = await store.create_canonical_run("run-kb-queued", workflow.id, {}, actor)
        queued_scope = queued.snapshot["run_evidence"]["knowledge_scope"]
        assert queued_scope["bindings"] == expected_scope["bindings"]
        assert queued_scope["logical_selectors"] == expected_scope["logical_selectors"]
        assert queued_scope["ready_document_ids"] == expected_scope["ready_document_ids"]
        assert queued_scope["retrieval_profiles"] == expected_scope["retrieval_profiles"]
        assert queued_scope["revision_metadata"] == expected_scope["revision_metadata"]
        assert "published-dataset-empty" not in str(queued_scope["bindings"])

        paused = await store.create_canonical_paused_run("run-kb-paused", workflow.id, {}, actor)
        paused_scope = paused.snapshot["run_evidence"]["knowledge_scope"]
        assert paused_scope["bindings"] == expected_scope["bindings"]
        assert paused_scope["ready_document_ids"] == expected_scope["ready_document_ids"]
        assert paused_scope["retrieval_profiles"] == expected_scope["retrieval_profiles"]
        assert paused_scope["revision_metadata"] == expected_scope["revision_metadata"]
    finally:
        await engine.dispose()
