"""Enterprise config loader tests (Wave 0-D item 71, PATCH-004/023 retirement).

``knowledge``, ``workflow_runtime`` and ``run_skill_views`` are AgentPlatform
product configuration. After the PATCH-004/PATCH-023 retirement they are owned
by ``app.agentplatform.config.enterprise_config`` instead of the DeerFlow
harness ``AppConfig`` schema. These tests pin the loader's public seam:
section parsing, defaults, validation bounds, environment-variable
resolution, hot-reload on ``config.yaml`` edits, and the harness-restoration
guard (the harness schema must no longer declare the sections).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.agentplatform.config.enterprise_config import (
    EnterpriseConfig,
    KnowledgeConfig,
    RunSkillViewsConfig,
    WorkflowRuntimeConfig,
    get_enterprise_config,
    get_knowledge_config,
    get_run_skill_views_config,
    get_workflow_runtime_config,
    load_enterprise_config,
    reset_enterprise_config_cache,
)
from deerflow.config.app_config import AppConfig


@pytest.fixture
def enterprise_config_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolate the loader on a throwaway config.yaml with a clean cache."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text("models: []\n", encoding="utf-8")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_path))
    reset_enterprise_config_cache()
    yield config_path
    reset_enterprise_config_cache()


def test_defaults_match_the_retired_harness_contract() -> None:
    """The migrated models keep the exact defaults the harness schema shipped."""
    config = EnterpriseConfig()

    assert config.workflow_runtime.user_concurrency == 3
    assert config.workflow_runtime.department_concurrency == 10
    assert config.workflow_runtime.max_parallel_actions == 3
    assert config.workflow_runtime.node_timeout_seconds == 900
    assert config.workflow_runtime.max_events_per_run == 10_000
    assert config.workflow_runtime.lease_seconds == 30
    assert config.workflow_runtime.heartbeat_seconds == 10
    assert config.workflow_runtime.max_attempts == 3
    assert config.workflow_runtime.upload_max_file_size == 100 * 1024 * 1024
    assert config.workflow_runtime.upload_max_total_size == 200 * 1024 * 1024

    assert config.run_skill_views.gc_interval_seconds == 3600
    assert config.run_skill_views.grace_seconds == 86400
    assert config.run_skill_views.orphan_grace_seconds == 86400
    assert config.run_skill_views.staging_grace_seconds == 3600

    assert config.knowledge.publish_eval_required is False
    assert config.knowledge.reconciliation_interval_seconds == 0


@pytest.mark.parametrize(
    "field",
    [
        "user_concurrency",
        "department_concurrency",
        "max_parallel_actions",
        "node_timeout_seconds",
        "max_events_per_run",
        "lease_seconds",
        "heartbeat_seconds",
        "max_attempts",
        "upload_max_file_size",
        "upload_max_total_size",
    ],
)
def test_workflow_runtime_rejects_non_positive_values(field: str) -> None:
    with pytest.raises(ValidationError):
        WorkflowRuntimeConfig(**{field: 0})


@pytest.mark.parametrize("field", ["gc_interval_seconds", "grace_seconds", "orphan_grace_seconds", "staging_grace_seconds"])
def test_run_skill_views_rejects_negative_values(field: str) -> None:
    with pytest.raises(ValidationError):
        RunSkillViewsConfig(**{field: -1})


def test_knowledge_rejects_negative_reconciliation_interval() -> None:
    with pytest.raises(ValidationError):
        KnowledgeConfig(reconciliation_interval_seconds=-1)


def test_loader_reads_sections_from_config_yaml(enterprise_config_file: Path) -> None:
    enterprise_config_file.write_text(
        yaml.safe_dump(
            {
                "models": [],
                "knowledge": {"publish_eval_required": True, "reconciliation_interval_seconds": 1800},
                "workflow_runtime": {"user_concurrency": 5, "upload_max_file_size": 1024},
                "run_skill_views": {"gc_interval_seconds": 60, "grace_seconds": 120, "orphan_grace_seconds": 300, "staging_grace_seconds": 45},
            }
        ),
        encoding="utf-8",
    )

    config = get_enterprise_config()

    assert config.knowledge.publish_eval_required is True
    assert config.knowledge.reconciliation_interval_seconds == 1800
    assert config.workflow_runtime.user_concurrency == 5
    assert config.workflow_runtime.upload_max_file_size == 1024
    # Keys absent from a present section keep their defaults.
    assert config.workflow_runtime.lease_seconds == 30
    assert config.run_skill_views.gc_interval_seconds == 60
    assert config.run_skill_views.staging_grace_seconds == 45


def test_missing_sections_fall_back_to_defaults(enterprise_config_file: Path) -> None:
    # The fixture file declares no enterprise sections.
    assert get_enterprise_config() == EnterpriseConfig()


def test_null_sections_are_treated_as_absent(enterprise_config_file: Path) -> None:
    """A comment-only YAML key parses as None and must fall back to defaults.

    This mirrors the harness ``_drop_null_config_sections`` behavior the
    migrated sections relied on: ``workflow_runtime:`` with only comments
    beneath it is ``None``, not an empty mapping.
    """
    enterprise_config_file.write_text("models: []\nknowledge:\nworkflow_runtime:\nrun_skill_views:\n", encoding="utf-8")

    assert get_enterprise_config() == EnterpriseConfig()


def test_environment_variables_resolve_inside_sections(enterprise_config_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IDEER_TEST_WORKFLOW_CONCURRENCY", "7")
    enterprise_config_file.write_text("models: []\nworkflow_runtime:\n  user_concurrency: $IDEER_TEST_WORKFLOW_CONCURRENCY\n", encoding="utf-8")

    assert get_workflow_runtime_config().user_concurrency == 7


def test_invalid_section_values_fail_loudly(enterprise_config_file: Path) -> None:
    enterprise_config_file.write_text("models: []\nworkflow_runtime:\n  user_concurrency: 0\n", encoding="utf-8")

    with pytest.raises(ValidationError):
        get_enterprise_config()


def test_loader_hot_reloads_after_config_edit(enterprise_config_file: Path) -> None:
    assert get_run_skill_views_config().gc_interval_seconds == 3600

    enterprise_config_file.write_text("models: []\nrun_skill_views:\n  gc_interval_seconds: 30\n", encoding="utf-8")

    assert get_run_skill_views_config().gc_interval_seconds == 30


def test_accessors_expose_the_validated_sections(enterprise_config_file: Path) -> None:
    config = get_enterprise_config()

    assert get_workflow_runtime_config() == config.workflow_runtime
    assert get_run_skill_views_config() == config.run_skill_views
    assert get_knowledge_config() == config.knowledge


def test_load_enterprise_config_accepts_an_explicit_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEER_FLOW_CONFIG_PATH", raising=False)
    explicit = tmp_path / "explicit.yaml"
    explicit.write_text("models: []\nknowledge:\n  publish_eval_required: true\n", encoding="utf-8")

    config = load_enterprise_config(str(explicit))

    assert config.knowledge.publish_eval_required is True


def test_harness_app_config_no_longer_owns_the_enterprise_sections() -> None:
    """PATCH-004/023 retirement guard: the harness schema must stay clean."""
    retired = {"knowledge", "workflow_runtime", "run_skill_views"}

    assert retired.isdisjoint(AppConfig.model_fields)


def test_gc_settings_default_getter_uses_the_enterprise_loader(enterprise_config_file: Path) -> None:
    from app.agentplatform.resources.run_skill_views import RunSkillViewGcSettings, load_run_skill_view_gc_settings

    enterprise_config_file.write_text("models: []\nrun_skill_views:\n  gc_interval_seconds: 42\n", encoding="utf-8")
    assert load_run_skill_view_gc_settings().gc_interval_seconds == 42.0

    enterprise_config_file.write_text("models: []\n", encoding="utf-8")
    assert load_run_skill_view_gc_settings() == RunSkillViewGcSettings()
