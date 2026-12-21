"""Workflow v2 runs consume revision-frozen knowledge scopes (M4 ticket 03)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.agentplatform.resource_models import RunResourceSnapshot
from app.agentplatform.resources.service import ResourceAction, ResourceActor
from app.agentplatform.workflows.v2.store import _canonical_run_evidence, _frozen_knowledge_scope, _frozen_ready_document_ids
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
    """B1: the run evidence carries the dataset-keyed scope projections
    (``ready_document_ids`` / ``retrieval_profiles`` / ``revision_metadata``)
    next to the bindings, so the compiled workflow scope keeps the frozen
    revision data instead of degrading to bindings-only."""
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=2, dataset_id="published-dataset-2"),
        _kb_snapshot("run-1", "kb-2", revision_no=1, dataset_id="published-dataset-9"),
    ]
    bindings = {"kb-1": "published-dataset-2"}

    evidence = _canonical_run_evidence(
        snapshots,
        _actor(),
        "workflow-1",
        bindings,
        ready_document_ids={
            "published-dataset-2": ["provider-doc-1", "provider-doc-2"],
            "published-dataset-9": ["provider-doc-vetoed"],
        },
    )

    knowledge_scope = evidence["knowledge_scope"]
    assert knowledge_scope["bindings"] == bindings
    assert knowledge_scope["logical_selectors"] == ["kb-1"]
    # Only the effective bindings survive: kb-2 was vetoed out of the scope.
    assert knowledge_scope["ready_document_ids"] == {"published-dataset-2": ["provider-doc-1", "provider-doc-2"]}
    assert knowledge_scope["retrieval_profiles"] == {"published-dataset-2": {"top_k": 6}}
    assert knowledge_scope["revision_metadata"] == {
        "published-dataset-2": {
            "knowledge_base_id": "kb-1",
            "revision_id": "revision-2",
            "revision_no": 2,
            "manifest_hash": "2" * 64,
            "configuration_source": "frozen_run_snapshot",
        }
    }


def test_run_evidence_scope_fields_stay_empty_without_bindings() -> None:
    snapshots = [_agent_snapshot("run-1"), _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1")]

    evidence = _canonical_run_evidence(snapshots, _actor(), "workflow-1", {})

    knowledge_scope = evidence["knowledge_scope"]
    assert knowledge_scope["ready_document_ids"] == {}
    assert knowledge_scope["retrieval_profiles"] == {}
    assert knowledge_scope["revision_metadata"] == {}


@pytest.mark.asyncio
async def test_frozen_ready_document_ids_freeze_provider_doc_maps() -> None:
    """B1: the document allowlist is frozen from the revision's provider doc
    map at run creation, keyed by the effective binding's dataset; revisions
    without a usable doc map stay unlisted (unavailable, not empty)."""
    snapshots = [
        _agent_snapshot("run-1"),
        _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1"),
        _kb_snapshot("run-1", "kb-2", revision_no=2, dataset_id="ds-2"),
    ]
    # kb-2 was vetoed out of the effective bindings.
    bindings = {"kb-1": "ds-1"}

    class FakeRevision:
        def __init__(self, revision_id: str, doc_map: dict[str, str]) -> None:
            self.id = revision_id
            self.provider_doc_map_json = doc_map

    class FakeResult:
        def scalars(self):
            return [
                FakeRevision("revision-1", {"logical-b": "provider-b", "logical-a": "provider-a"}),
                # Out-of-scope revision: its KB binding was vetoed away.
                FakeRevision("revision-2", {"logical-c": "provider-c"}),
            ]

    class FakeSession:
        async def execute(self, _statement):
            return FakeResult()

    ready = await _frozen_ready_document_ids(FakeSession(), snapshots, bindings)

    assert ready == {"ds-1": ["provider-a", "provider-b"]}


@pytest.mark.asyncio
async def test_frozen_ready_document_ids_skips_empty_doc_maps_and_empty_bindings() -> None:
    snapshots = [_agent_snapshot("run-1"), _kb_snapshot("run-1", "kb-1", revision_no=1, dataset_id="ds-1")]

    class FakeRevision:
        id = "revision-1"
        provider_doc_map_json: dict = {}

    class FakeResult:
        def scalars(self):
            return [FakeRevision()]

    class FakeSession:
        async def execute(self, _statement):
            return FakeResult()

    assert await _frozen_ready_document_ids(FakeSession(), snapshots, {"kb-1": "ds-1"}) == {}
    # No effective bindings → no revision query at all.
    assert await _frozen_ready_document_ids(FakeSession(), snapshots, {}) == {}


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
    scope = payload["snapshot"]["run_evidence"]["knowledge_scope"]
    assert "bindings" not in scope
    assert "ready_document_ids" not in scope
    assert "retrieval_profiles" not in scope
    assert "revision_metadata" not in scope
    assert scope["logical_selectors"] == ["kb-1"]
    assert scope["revisions"]["kb-1"]["revision_no"] == 2
