"""Shared accessors for the ``knowledge`` config section.

The section is AgentPlatform-owned enterprise configuration loaded by
:mod:`app.agentplatform.config.enterprise_config` (the harness ``AppConfig``
no longer declares it after the PATCH-004/023 retirement); absent keys fall
back to the model defaults (``publish_eval_required=False``,
``reconciliation_interval_seconds=0``).
"""

from __future__ import annotations

from typing import Any

from app.agentplatform.config.enterprise_config import KnowledgeConfig, get_knowledge_config


def knowledge_config() -> KnowledgeConfig:
    """Return the validated ``knowledge`` config section."""
    return get_knowledge_config()


def config_value(name: str, default: Any = None) -> Any:
    """Read one key from the ``knowledge`` section, tolerating absence.

    Kept for the historical dict-style access path; the enterprise loader
    always yields a validated model, so a missing key returns *default*.
    """
    knowledge = knowledge_config()
    if knowledge is None:
        return default
    raw = knowledge.get(name) if isinstance(knowledge, dict) else getattr(knowledge, name, None)
    return default if raw is None else raw
