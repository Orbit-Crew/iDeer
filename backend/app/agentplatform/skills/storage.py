"""Single enterprise offline skill policy (plus a deprecated storage alias).

Skills declaring ``requires-internet: true`` in their ``SKILL.md`` frontmatter
are hidden when ``IDEER_NETWORK_MODE=offline`` (see
:mod:`app.agentplatform.config.network_mode`). The filtering semantics live in
one function, :func:`apply_offline_skill_policy`, shared by the legacy
``/api/skills`` surface, legacy prompt/slash storage, canonical ``/api/resources``
reads, and frozen Run preparation.

:class:`EnterpriseSkillStorage` is a deprecated compatibility alias kept for one
release cycle so ``config.yaml`` files installed from older ``config.example.yaml``
files (which pinned ``use: app.agentplatform.skills.storage:EnterpriseSkillStorage``)
keep resolving after the policy moved into the harness ``SkillStorage`` base class.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from app.agentplatform.config.network_mode import is_offline
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage
from deerflow.skills.storage.skill_storage import (
    apply_offline_skill_policy as _apply_offline_skill_policy,
)
from deerflow.skills.storage.skill_storage import skill_requires_internet
from deerflow.skills.types import Skill

logger = logging.getLogger(__name__)

# One-shot flag so the deprecation warning fires at most once per process.
_enterprise_alias_warned = False


def is_skill_blocked_offline(*, requires_internet: bool) -> bool:
    """Whether a skill with this network requirement is unavailable offline."""
    return bool(requires_internet) and is_offline()


def apply_offline_skill_policy(skills: Iterable[Skill]) -> list[Skill]:
    """Drop internet-dependent skills when running in offline (intranet) mode."""
    return _apply_offline_skill_policy(skills, offline=is_offline())


class EnterpriseSkillStorage(LocalSkillStorage):
    """Deprecated compatibility alias for legacy ``config.yaml`` ``use:`` pins.

    The offline skill policy (hiding ``requires-internet: true`` skills when
    ``IDEER_NETWORK_MODE=offline``) now lives in the harness
    :class:`~deerflow.skills.storage.skill_storage.SkillStorage` base class, so
    this thin subclass behaves exactly like the default
    :class:`~deerflow.skills.storage.local_skill_storage.LocalSkillStorage`.
    Existing deployments whose ``config.yaml`` still pins
    ``use: app.agentplatform.skills.storage:EnterpriseSkillStorage`` (copied from
    older ``config.example.yaml`` files) upgrade without a config edit instead of
    failing with an ``ImportError`` from ``deerflow.reflection.resolve_class``.

    The pin is deprecated: remove the ``skills.use`` line from ``config.yaml`` at
    the next configuration upgrade (see ``config.example.yaml`` and
    ``backend/docs/CONFIGURATION.md``). Kept for one release cycle.
    """

    def __init__(self, *args, **kwargs) -> None:
        global _enterprise_alias_warned
        super().__init__(*args, **kwargs)
        if not _enterprise_alias_warned:
            _enterprise_alias_warned = True
            logger.warning(
                "config.yaml pins the deprecated skills storage "
                "'app.agentplatform.skills.storage:EnterpriseSkillStorage'; the offline skill "
                "policy is now built into the default storage. Remove the 'skills.use' line at "
                "your next configuration upgrade (the alias is kept for one release cycle)."
            )


__all__ = [
    "apply_offline_skill_policy",
    "EnterpriseSkillStorage",
    "is_skill_blocked_offline",
    "skill_requires_internet",
]
