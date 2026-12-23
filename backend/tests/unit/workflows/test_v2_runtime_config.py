"""Workflow V2 runtime config contract (item 71, PATCH-004 retired to the app layer).

The durable workflow admission/lease/attachment limits used to ride on the
DeerFlow harness schema (``deerflow/config/workflow_runtime_config.py`` plus
an ``AppConfig.workflow_runtime`` field, PATCH-004). They now live in the
AgentPlatform-owned ``app.agentplatform.config.enterprise_config`` loader;
the harness stays at its upstream baseline.
"""

from app.agentplatform.config.enterprise_config import WorkflowRuntimeConfig


def test_workflow_runtime_config_has_safe_phase_two_defaults() -> None:
    config = WorkflowRuntimeConfig()

    assert config.user_concurrency == 3
    assert config.department_concurrency == 10
    assert config.max_parallel_actions == 3
    assert config.node_timeout_seconds == 900
    assert config.max_events_per_run == 10_000
    assert config.lease_seconds == 30
    assert config.heartbeat_seconds == 10
    assert config.max_attempts == 3
    assert config.upload_max_file_size == 100 * 1024 * 1024
    assert config.upload_max_total_size == 200 * 1024 * 1024


def test_harness_app_config_no_longer_declares_workflow_runtime() -> None:
    """PATCH-004 retirement guard: the harness schema must stay at baseline."""
    from deerflow.config.app_config import AppConfig

    assert "workflow_runtime" not in AppConfig.model_fields
