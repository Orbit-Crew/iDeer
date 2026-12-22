"""Contracts for the PublishedResourceReader seam — the single owner of published reads.

Covers the architecture-review candidate #2 invariants: one layout formula
with storage-key validation, degradable summary projections (skill/agent
fallback chains, corrupt/missing degradation), immutable version-keyed cache
reuse, and fail-closed definition reads that keep the existing error classes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.agentplatform.resource_models import Resource
from app.agentplatform.resource_runtime import (
    AgentConfigSummary,
    PublishedResourceReader,
    PublishedSkillDefinition,
    ResourceSummary,
    SummaryCache,
    default_summary_cache,
)
from app.agentplatform.resources.runtime import ResourceRuntimeError
from app.agentplatform.resources.storage import ResourceStorage, StorageValidationError

SKILL_ID = "11111111-1111-4111-8111-111111111111"
AGENT_ID = "22222222-2222-4111-8111-111111111111"
WORKFLOW_ID = "33333333-3333-4111-8111-111111111111"


def _resource(resource_type: str, resource_id: str, *, latest_version: int | None = 1) -> Resource:
    return Resource(
        id=resource_id,
        type=resource_type,
        slug="demo",
        display_name="Demo",
        owner_id="owner",
        visibility="private",
        lifecycle_status="active",
        latest_version=latest_version,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key=f"{'skills' if resource_type == 'skill' else 'agents'}/{resource_id}",
        system_owned=False,
        authz_revision=0,
    )


def _reader(storage: ResourceStorage) -> PublishedResourceReader:
    return PublishedResourceReader(storage, summaries=SummaryCache())


def _write_skill_md(storage: ResourceStorage, resource_id: str, content: str, *, version: int = 1) -> Path:
    root = storage.resources_root / f"skills/{resource_id}/versions/{version}"
    root.mkdir(parents=True, exist_ok=True)
    (root / "SKILL.md").write_text(content, encoding="utf-8")
    return root / "SKILL.md"


def _write_agent(storage: ResourceStorage, resource_id: str, config_text: str, *, soul: str | None = None, version: int = 1) -> None:
    root = storage.resources_root / f"agents/{resource_id}/versions/{version}"
    root.mkdir(parents=True, exist_ok=True)
    (root / "config.yaml").write_text(config_text, encoding="utf-8")
    if soul is not None:
        (root / "SOUL.md").write_text(soul, encoding="utf-8")


# --- layout ------------------------------------------------------------------


def test_published_path_is_the_single_layout_formula(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    reader = _reader(storage)

    skill_dir = reader.published_path("skill", SKILL_ID, 2, storage_key=f"skills/{SKILL_ID}/versions/2")
    agent_dir = reader.published_path("agent", AGENT_ID, 1, storage_key=f"agents/{AGENT_ID}/versions/1")
    assert skill_dir == storage.resources_root / f"skills/{SKILL_ID}/versions/2"
    assert agent_dir == storage.resources_root / f"agents/{AGENT_ID}/versions/1"
    # An omitted stored key resolves without validation (layout-only callers).
    assert reader.published_path("skill", SKILL_ID, 1) == storage.resources_root / f"skills/{SKILL_ID}/versions/1"


def test_published_path_fails_closed_on_invalid_storage_key(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    reader = _reader(storage)

    with pytest.raises(StorageValidationError, match="invalid storage key"):
        reader.published_path("skill", SKILL_ID, 1, storage_key=f"skills/{SKILL_ID}/versions/2")
    with pytest.raises(StorageValidationError, match="invalid storage key"):
        reader.published_path("agent", AGENT_ID, 1, storage_key="agents/other/versions/1")
    with pytest.raises(StorageValidationError, match="Unsupported filesystem resource type"):
        reader.published_path("workflow", WORKFLOW_ID, 1)


# --- skill summary projections ------------------------------------------------


def test_skill_summary_prefers_description_zh(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription: English description\ndescription_zh: 中文说明\n---\n# Body\n")

    summary = _reader(storage).summarize(_resource("skill", SKILL_ID))
    assert summary.description == "中文说明"
    assert summary.description_source == "English description"
    assert summary.description_zh == "中文说明"
    assert summary.agent is None


def test_skill_summary_falls_back_to_english_description(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription: English description\n---\n# Body\n")

    summary = _reader(storage).summarize(_resource("skill", SKILL_ID))
    assert summary.description == "English description"
    assert summary.description_source == "English description"
    assert summary.description_zh is None


def test_skill_summary_falls_back_to_first_non_heading_body_line(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\n---\n# Heading\n\n   \nSummarize documents into concise findings.\n")

    summary = _reader(storage).summarize(_resource("skill", SKILL_ID))
    assert summary.description == "Summarize documents into concise findings."
    assert summary.description_source == "Summarize documents into concise findings."
    assert summary.description_zh is None


def test_skill_summary_without_frontmatter_uses_body(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "# Heading\nFirst body line.\n")

    summary = _reader(storage).summarize(_resource("skill", SKILL_ID))
    assert summary.description == "First body line."
    assert summary.description_source == "First body line."
    assert summary.description_zh is None


def test_skill_summary_degrades_missing_or_malformed_content(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    # Missing published file degrades to nulls.
    assert _reader(storage).summarize(_resource("skill", SKILL_ID)) == ResourceSummary()
    # Malformed frontmatter YAML degrades to nulls (no body fallback).
    _write_skill_md(storage, SKILL_ID, "---\nnot: yaml: [\n---\nBody line.\n")
    assert _reader(storage).summarize(_resource("skill", SKILL_ID)) == ResourceSummary()


def test_skill_summary_blank_description_zh_falls_through(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription: English description\ndescription_zh: '   '\n---\n")

    summary = _reader(storage).summarize(_resource("skill", SKILL_ID))
    assert summary.description == "English description"
    assert summary.description_source == "English description"
    assert summary.description_zh is None


def test_skill_summary_with_only_description_zh_keeps_authored_source_null(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription_zh: 中文说明\n---\n")

    summary = _reader(storage).summarize(_resource("skill", SKILL_ID))
    assert summary.description == "中文说明"
    assert summary.description_source is None
    assert summary.description_zh == "中文说明"


def test_summarize_skips_non_file_types_and_unpublished_versions(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    reader = _reader(storage)
    assert reader.summarize(_resource("workflow", WORKFLOW_ID)) == ResourceSummary()
    assert reader.summarize(_resource("skill", SKILL_ID, latest_version=None)) == ResourceSummary()


# --- agent summary projections ------------------------------------------------


def test_agent_summary_uses_config_description_then_soul(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_agent(storage, AGENT_ID, "description: Config summary\n", soul="Soul summary\n")

    summary = _reader(storage).summarize(_resource("agent", AGENT_ID))
    assert summary.description == "Config summary"
    assert summary.description_source == "Config summary"
    assert summary.description_zh is None
    assert summary.agent == AgentConfigSummary()


def test_agent_summary_falls_back_to_first_non_empty_soul_line(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_agent(storage, AGENT_ID, "name: demo\n", soul="\n  \nFirst soul line.\nrest\n")

    summary = _reader(storage).summarize(_resource("agent", AGENT_ID))
    assert summary.description == "First soul line."
    assert summary.description_source == "First soul line."


def test_agent_summary_degrades_missing_config_and_badge_fields(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    # Missing config.yaml: description None and all badge fields null.
    summary = _reader(storage).summarize(_resource("agent", AGENT_ID))
    assert summary == ResourceSummary(description=None, agent=AgentConfigSummary())
    # Malformed config: badges degrade to null; description falls back to SOUL.
    _write_agent(storage, AGENT_ID, "not: yaml: [\n", soul="Soul saves the day\n")
    summary = _reader(storage).summarize(_resource("agent", AGENT_ID))
    assert summary.description == "Soul saves the day"
    assert summary.description_source == "Soul saves the day"
    assert summary.agent == AgentConfigSummary()


def test_agent_summary_keeps_only_well_typed_badge_fields(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_agent(
        storage,
        AGENT_ID,
        "model: gpt-4\ntool_groups: [file:read]\nskills: [tdd]\nbroken_list: [1, 2]\n",
    )
    _write_agent(
        storage,
        "44444444-4444-4111-8111-111111111111",
        "model: 7\ntool_groups: ['ok', 3]\nskills: not-a-list\n",
    )
    reader = _reader(storage)

    good = reader.summarize(_resource("agent", AGENT_ID))
    assert good.agent == AgentConfigSummary(model="gpt-4", tool_groups=["file:read"], skills=["tdd"])

    bad = reader.summarize(_resource("agent", "44444444-4444-4111-8111-111111111111"))
    assert bad.agent == AgentConfigSummary()


def test_agent_summary_payload_fields_keep_the_list_row_triple() -> None:
    fields = AgentConfigSummary(model="gpt-4", tool_groups=["bash"], skills=None).as_payload_fields()
    assert fields == {"model": "gpt-4", "tool_groups": ["bash"], "skills": None}


# --- cache --------------------------------------------------------------------


def test_summary_cache_reuses_the_immutable_version_projection(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    path = _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription: first\n---\n")
    cache = SummaryCache()
    reader = PublishedResourceReader(storage, summaries=cache)

    first = reader.summarize(_resource("skill", SKILL_ID))
    assert first.description == "first"
    assert len(cache) == 1
    # The published version is immutable: a second read must not touch the file.
    path.write_text("---\nname: demo\ndescription: second\n---\n", encoding="utf-8")
    assert reader.summarize(_resource("skill", SKILL_ID)).description == "first"
    assert len(cache) == 1


def test_summary_cache_is_version_and_root_keyed(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription: v1\n---\n")
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription: v2\n---\n", version=2)
    cache = SummaryCache()
    reader = PublishedResourceReader(storage, summaries=cache)

    assert reader.summarize_version("skill", SKILL_ID, 1).description == "v1"
    assert reader.summarize_version("skill", SKILL_ID, 2).description == "v2"
    assert len(cache) == 2
    # A different storage root never collides with a cached projection.
    other = PublishedResourceReader(ResourceStorage(tmp_path / "other"), summaries=cache)
    _write_skill_md(ResourceStorage(tmp_path / "other"), SKILL_ID, "---\nname: demo\ndescription: other\n---\n")
    assert other.summarize_version("skill", SKILL_ID, 1).description == "other"
    cache.clear()
    assert len(cache) == 0


def test_summary_cache_stays_bounded(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    cache = SummaryCache(max_entries=2)
    reader = PublishedResourceReader(storage, summaries=cache)
    for index in range(4):
        _write_skill_md(storage, SKILL_ID, f"---\nname: demo\ndescription: v{index}\n---\n", version=index + 1)
        reader.summarize_version("skill", SKILL_ID, index + 1)
    assert len(cache) == 2
    with pytest.raises(ValueError):
        SummaryCache(max_entries=0)


def test_default_summary_cache_is_shared_and_clearable() -> None:
    cache = default_summary_cache()
    assert isinstance(cache, SummaryCache)
    cache.put(("root", "id", 1), ResourceSummary(description="x"))
    assert cache.get(("root", "id", 1)) == ResourceSummary(description="x")
    cache.clear()
    assert cache.get(("root", "id", 1)) is None


# --- definition reads (fail closed) -------------------------------------------


def test_read_skill_definition_parses_once_with_read_projections(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    root = _write_skill_md(storage, SKILL_ID, "---\nname: research\ndescription: Research carefully\ndescription_zh: 认真调研\nrequires-internet: true\n---\n# Research\n")

    definition = _reader(storage).read_skill_definition(SKILL_ID, root.parent)
    assert isinstance(definition, PublishedSkillDefinition)
    assert definition.skill.name == "research"
    assert definition.skill.description == "Research carefully"
    assert definition.skill.requires_internet is True
    assert definition.skill.relative_path == Path(SKILL_ID)
    assert definition.description_zh == "认真调研"
    assert definition.skill_md == root.read_text(encoding="utf-8")


def test_read_skill_definition_returns_none_for_invalid_content(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    reader = _reader(storage)
    # Missing directory.
    assert reader.read_skill_definition(SKILL_ID, storage.resources_root / f"skills/{SKILL_ID}/versions/9") is None
    # Missing SKILL.md.
    empty = storage.resources_root / f"skills/{SKILL_ID}/versions/8"
    empty.mkdir(parents=True)
    assert reader.read_skill_definition(SKILL_ID, empty) is None
    # Invalid definition (no usable frontmatter contract).
    root = storage.resources_root / f"skills/{SKILL_ID}/versions/7"
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text("no frontmatter here\n", encoding="utf-8")
    assert reader.read_skill_definition(SKILL_ID, root) is None


def test_read_agent_source_preserves_unknown_config_fields_and_soul(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_agent(storage, AGENT_ID, "name: demo\ndescription: d\nfuture_field:\n  nested: [1, 2]\n", soul="Soul text\n")

    source = _reader(storage).read_agent_source(AGENT_ID, 1, storage_key=f"agents/{AGENT_ID}/versions/1")
    assert source.config == {"name": "demo", "description": "d", "future_field": {"nested": [1, 2]}}
    assert source.soul == "Soul text\n"


def test_read_agent_source_fails_closed_on_bad_key_bad_config_and_missing_soul(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    reader = _reader(storage)
    with pytest.raises(StorageValidationError, match="invalid storage key"):
        reader.read_agent_source(AGENT_ID, 1, storage_key="agents/other/versions/1")
    _write_agent(storage, AGENT_ID, "not: yaml: [\n", soul="s\n")
    with pytest.raises(StorageValidationError, match="Agent config is invalid"):
        reader.read_agent_source(AGENT_ID, 1)
    _write_agent(storage, AGENT_ID, "- just\n- a\n- list\n")
    with pytest.raises(StorageValidationError, match="must be a mapping"):
        reader.read_agent_source(AGENT_ID, 1)
    # Missing SOUL.md keeps the historical hard failure (update flows must not
    # silently republish an agent without its soul).
    _write_agent(storage, "55555555-5555-4111-8111-111111111111", "name: demo\n")
    with pytest.raises(OSError):
        reader.read_agent_source("55555555-5555-4111-8111-111111111111", 1)


def test_read_agent_source_failure_wording_carries_no_server_storage_path(tmp_path: Path) -> None:
    """Read failures on stored agent sources must not echo server filesystem paths.

    Same rule as the PR #189 fix for ``load_validated_agent_definition``:
    the read failure stays server-side in the exception chain only, and the
    client-visible wording carries no temp/storage locations.
    """
    storage = ResourceStorage(tmp_path)
    reader = _reader(storage)

    def assert_no_server_path(message: str) -> None:
        assert str(tmp_path) not in message
        assert str(storage.resources_root) not in message
        assert AGENT_ID not in message
        assert "config.yaml" not in message
        assert "SOUL.md" not in message

    # Missing config.yaml: fixed wording; the path only remains server-side in the chain.
    with pytest.raises(StorageValidationError) as excinfo:
        reader.read_agent_source(AGENT_ID, 1)
    assert str(excinfo.value) == "Agent config is missing or unreadable"
    assert_no_server_path(str(excinfo.value))

    root = storage.resources_root / f"agents/{AGENT_ID}/versions/1"
    root.mkdir(parents=True)

    # Undecodable config.yaml: the same fixed wording (a raw UnicodeError would leak the path).
    (root / "config.yaml").write_bytes(b"\xff\xfe\xfd not utf-8")
    with pytest.raises(StorageValidationError) as excinfo:
        reader.read_agent_source(AGENT_ID, 1)
    assert str(excinfo.value) == "Agent config is missing or unreadable"
    assert_no_server_path(str(excinfo.value))

    # Invalid YAML: the historical "invalid" wording stays; YAML parse errors never carry the path.
    (root / "config.yaml").write_text("not: yaml: [\n", encoding="utf-8")
    with pytest.raises(StorageValidationError) as excinfo:
        reader.read_agent_source(AGENT_ID, 1)
    assert str(excinfo.value).startswith("Agent config is invalid")
    assert_no_server_path(str(excinfo.value))

    # Missing SOUL.md: the historical hard failure keeps its OSError type, with fixed wording.
    _write_agent(storage, AGENT_ID, "name: demo\n")
    with pytest.raises(OSError) as excinfo:
        reader.read_agent_source(AGENT_ID, 1)
    assert str(excinfo.value) == "Agent SOUL is missing or unreadable"
    assert_no_server_path(str(excinfo.value))


def test_read_agent_definition_validates_credentials_fail_closed(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_agent(storage, AGENT_ID, "name: demo\nmodel: gpt-4\n")
    reader = _reader(storage)

    config, soul = reader.read_agent_definition(storage.resources_root / f"agents/{AGENT_ID}/versions/1", fallback_name="demo")
    assert config.name == "demo"
    assert soul == ""

    _write_agent(storage, "66666666-6666-4111-8111-111111111111", "name: demo\napi_key: plaintext\n")
    with pytest.raises(ResourceRuntimeError, match="credential"):
        reader.read_agent_definition(storage.resources_root / "agents/66666666-6666-4111-8111-111111111111/versions/1", fallback_name="demo")


def test_content_hash_verification_keeps_the_router_message(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    _write_skill_md(storage, SKILL_ID, "---\nname: demo\ndescription: d\n---\n")
    reader = _reader(storage)
    source = storage.resources_root / f"skills/{SKILL_ID}/versions/1"
    inspected = reader.inspect_published("skill", source)

    assert reader.require_content_hash(inspected, inspected.content_hash) is inspected
    with pytest.raises(StorageValidationError, match="Published resource content hash mismatch"):
        reader.require_content_hash(inspected, "0" * 64)
    with pytest.raises(StorageValidationError, match="runtime message"):
        reader.require_content_hash(inspected, "0" * 64, message="runtime message")
