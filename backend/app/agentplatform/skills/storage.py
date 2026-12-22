"""Single enterprise offline skill policy.

Skills declaring ``requires-internet: true`` in their ``SKILL.md`` frontmatter
are hidden when ``IDEER_NETWORK_MODE=offline`` (see
:mod:`app.agentplatform.config.network_mode`). The filtering semantics live in
one function, :func:`apply_offline_skill_policy`, shared by the legacy
``/api/skills`` surface, legacy prompt/slash storage, canonical ``/api/resources``
reads, and frozen Run preparation.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.agentplatform.config.network_mode import is_offline
from deerflow.skills.storage.skill_storage import (
    apply_offline_skill_policy as _apply_offline_skill_policy,
)
from deerflow.skills.storage.skill_storage import skill_requires_internet
from deerflow.skills.types import Skill


def is_skill_blocked_offline(*, requires_internet: bool) -> bool:
    """Whether a skill with this network requirement is unavailable offline."""
    return bool(requires_internet) and is_offline()


def apply_offline_skill_policy(skills: Iterable[Skill]) -> list[Skill]:
    """Drop internet-dependent skills when running in offline (intranet) mode."""
    return _apply_offline_skill_policy(skills, offline=is_offline())


__all__ = [
    "apply_offline_skill_policy",
    "is_skill_blocked_offline",
    "skill_requires_internet",
]
