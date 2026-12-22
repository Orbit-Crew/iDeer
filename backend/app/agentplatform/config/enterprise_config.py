"""AgentPlatform enterprise configuration owned outside the upstream harness.

The ``knowledge``, ``workflow_runtime`` and ``run_skill_views`` sections of
``config.yaml`` are AgentPlatform product configuration. They used to ride on
the DeerFlow harness ``AppConfig`` schema (UPSTREAM_PATCH_LEDGER PATCH-004 /
PATCH-023); after that retirement this module is their single owner: an
independent loader that resolves the same ``config.yaml`` file as the harness
(same ``DEER_FLOW_CONFIG_PATH`` / project-root / legacy-candidate priority),
applies the same ``$ENV_VAR`` resolution, validates the sections with the same
models, defaults and bounds, and hot-reloads them when the file changes so the
run-skill-view GC sweep keeps picking up edits without a restart.

The harness ``AppConfig`` no longer declares these fields; with its
``extra="allow"`` model config the YAML sections remain harmless extras there,
and no harness code reads them.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from deerflow.config.app_config import AppConfig
from deerflow.config.file_signature import ConfigSignature, get_config_signature

logger = logging.getLogger(__name__)


class WorkflowRuntimeConfig(BaseModel):
    """Admission, lease, and attachment limits for workflow runs."""

    user_concurrency: int = Field(default=3, ge=1)
    department_concurrency: int = Field(default=10, ge=1)
    max_parallel_actions: int = Field(default=3, ge=1)
    node_timeout_seconds: int = Field(default=900, ge=1)
    max_events_per_run: int = Field(default=10_000, ge=1)
    lease_seconds: int = Field(default=30, ge=1)
    heartbeat_seconds: int = Field(default=10, ge=1)
    max_attempts: int = Field(default=3, ge=1)
    upload_max_file_size: int = Field(
        default=100 * 1024 * 1024,
        ge=1,
        description="Maximum compressed size of one workflow attachment in bytes",
    )
    upload_max_total_size: int = Field(
        default=200 * 1024 * 1024,
        ge=1,
        description="Maximum total compressed size of workflow attachments in bytes",
    )


class RunSkillViewsConfig(BaseModel):
    """Run-scoped frozen Skill view TTL garbage-collection settings.

    Every value is read through :func:`get_run_skill_views_config` on each
    background sweep iteration (hot-reloadable; the loader re-reads ``config.yaml``
    when its content signature changes). No dedicated environment variables
    exist; configure this block in ``config.yaml``.
    """

    gc_interval_seconds: int = Field(
        default=3600,
        ge=0,
        description=("Interval in seconds between background run-skill-view GC sweeps; 0 disables the periodic sweeper. A just-started process runs its first enabled pass after a short initial delay."),
    )
    grace_seconds: int = Field(
        default=86400,
        ge=0,
        description=("Grace in seconds after a Chat (success/error/timeout) or Workflow (completed/cancelled/failed) run reaches a terminal status before the TTL sweep may reclaim its frozen Skill view."),
    )
    orphan_grace_seconds: int = Field(
        default=86400,
        ge=0,
        description=("Grace in seconds for a run-skill-view directory that has no database run record (orphan views, including the pre-commit window); also bounds a run row that disappears before cleanup."),
    )
    staging_grace_seconds: int = Field(
        default=3600,
        ge=0,
        description=("Grace in seconds before an abandoned staging directory (``.<run-key>-*``) or a leftover ``.trash-*`` directory may be removed by the TTL sweep."),
    )


class KnowledgeConfig(BaseModel):
    """Knowledge revision publishing and reconciliation settings."""

    publish_eval_required: bool = Field(default=False, description="Require matching evaluation evidence before publishing a knowledge revision.")
    reconciliation_interval_seconds: int = Field(default=0, ge=0, description="Scheduled knowledge reconciliation interval in seconds; 0 disables it.")


class EnterpriseConfig(BaseModel):
    """The AgentPlatform-owned sections of ``config.yaml``."""

    knowledge: KnowledgeConfig = Field(default_factory=KnowledgeConfig, description="Knowledge revision publishing and reconciliation configuration.")
    run_skill_views: RunSkillViewsConfig = Field(
        default_factory=RunSkillViewsConfig,
        description="Run-scoped frozen Skill view TTL garbage collection configuration (hot-reloadable sweep interval and graces).",
    )
    workflow_runtime: WorkflowRuntimeConfig = Field(
        default_factory=WorkflowRuntimeConfig,
        description="Durable workflow admission, lease, and attachment limits.",
    )


#: The ``config.yaml`` top-level keys owned by this loader.
_ENTERPRISE_SECTIONS = ("knowledge", "run_skill_views", "workflow_runtime")

_enterprise_config: EnterpriseConfig | None = None
_enterprise_config_path: Path | None = None
_enterprise_config_signature: ConfigSignature | None = None


def load_enterprise_config(config_path: str | None = None) -> EnterpriseConfig:
    """Load the enterprise sections from ``config.yaml`` without caching.

    Resolves the config file with the harness priority (explicit argument,
    ``DEER_FLOW_CONFIG_PATH``, project root, legacy backend/repository-root
    candidates), applies the same ``$ENV_VAR`` resolution as the harness
    loader, and treats a present-but-null section (a YAML key with only
    comments beneath it) as absent so each section's defaults apply.

    Raises ``FileNotFoundError`` when no config file exists and ``ValidationError``
    when a present section carries values outside the model bounds.
    """
    resolved_path = AppConfig.resolve_config_path(config_path)
    with open(resolved_path, encoding="utf-8") as f:
        config_data = yaml.safe_load(f) or {}

    config_data = AppConfig.resolve_env_variables(config_data)
    sections: dict[str, Any] = {name: config_data[name] for name in _ENTERPRISE_SECTIONS if config_data.get(name) is not None}
    return EnterpriseConfig.model_validate(sections)


def get_enterprise_config() -> EnterpriseConfig:
    """Return the cached enterprise config, reloading when ``config.yaml`` changes.

    Mirrors ``get_app_config()`` caching: the file path and content signature
    are checked on every call, so edits to the enterprise sections take effect
    on the next read (the run-skill-view GC loop relies on this for restartless
    tuning) without re-parsing the file on every access.
    """
    global _enterprise_config, _enterprise_config_path, _enterprise_config_signature

    resolved_path = AppConfig.resolve_config_path()
    current_signature = get_config_signature(resolved_path)
    if _enterprise_config is not None and _enterprise_config_path == resolved_path and _enterprise_config_signature == current_signature:
        return _enterprise_config

    if _enterprise_config_path == resolved_path and _enterprise_config_signature is not None and current_signature is not None:
        logger.info("config.yaml content signature changed, reloading AgentPlatform enterprise config")

    config = load_enterprise_config()
    _enterprise_config = config
    _enterprise_config_path = resolved_path
    _enterprise_config_signature = current_signature
    return config


def get_workflow_runtime_config() -> WorkflowRuntimeConfig:
    """Return the durable workflow admission/lease/attachment limits."""
    return get_enterprise_config().workflow_runtime


def get_run_skill_views_config() -> RunSkillViewsConfig:
    """Return the run-skill-view TTL GC settings (hot-reloadable)."""
    return get_enterprise_config().run_skill_views


def get_knowledge_config() -> KnowledgeConfig:
    """Return the knowledge revision publishing/reconciliation settings."""
    return get_enterprise_config().knowledge


def reset_enterprise_config_cache() -> None:
    """Clear the cached enterprise config (testing and config-path switches)."""
    global _enterprise_config, _enterprise_config_path, _enterprise_config_signature
    _enterprise_config = None
    _enterprise_config_path = None
    _enterprise_config_signature = None
