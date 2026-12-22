"""Deprecated EnterpriseSkillStorage config alias keeps legacy upgrades working.

Existing deployments installed from older ``config.example.yaml`` files copied
``use: app.agentplatform.skills.storage:EnterpriseSkillStorage`` into their
``config.yaml``.  The Wave 0-F policy unification removed the class outright,
which broke those upgrades with an ``ImportError`` from
``deerflow.reflection.resolve_class`` at first storage construction.  The
deprecated alias keeps the pinned path resolvable and forwards to the unified
offline skill policy built into the harness ``SkillStorage`` base class.
"""

from __future__ import annotations

import logging

import pytest

from app.agentplatform.skills import storage as app_skill_storage
from app.agentplatform.skills.storage import EnterpriseSkillStorage
from deerflow.reflection import resolve_class
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage
from deerflow.skills.storage.skill_storage import SkillStorage
from deerflow.skills.types import SKILL_MD_FILE

LEGACY_USE_PATH = "app.agentplatform.skills.storage:EnterpriseSkillStorage"


def _write_public_skill(root, category: str, name: str, *, requires_internet: bool = False) -> None:
    skill_dir = root / category / name
    skill_dir.mkdir(parents=True)
    frontmatter = f"---\nname: {name}\ndescription: test skill\n"
    if requires_internet:
        frontmatter += "requires-internet: true\n"
    frontmatter += "---\n# Test\n"
    (skill_dir / SKILL_MD_FILE).write_text(frontmatter, encoding="utf-8")


@pytest.fixture(autouse=True)
def _reset_alias_warned_flag(monkeypatch):
    """Isolate the one-shot deprecation warning flag across tests."""
    monkeypatch.setattr(app_skill_storage, "_enterprise_alias_warned", False)


class TestLegacyEnterpriseStorageAlias:
    def test_legacy_use_path_resolves(self):
        """The pre-unification config.yaml ``use:`` pin must resolve (regression: ImportError)."""
        cls = resolve_class(LEGACY_USE_PATH, SkillStorage)

        assert cls is EnterpriseSkillStorage
        assert issubclass(cls, LocalSkillStorage)

    def test_alias_forwards_to_unified_offline_policy(self, tmp_path, monkeypatch):
        """The alias behaves like the default storage: offline hides internet skills."""
        _write_public_skill(tmp_path, "public", "online-skill", requires_internet=True)
        _write_public_skill(tmp_path, "public", "offline-skill")

        storage = resolve_class(LEGACY_USE_PATH, SkillStorage)(host_path=str(tmp_path))

        monkeypatch.setenv("IDEER_NETWORK_MODE", "offline")
        assert [s.name for s in storage.load_skills()] == ["offline-skill"]

        monkeypatch.setenv("IDEER_NETWORK_MODE", "online")
        assert sorted(s.name for s in storage.load_skills()) == ["offline-skill", "online-skill"]

    def test_alias_logs_deprecation_warning_once(self, tmp_path, caplog):
        """A legacy pin surfaces an actionable migration hint at most once per process."""
        with caplog.at_level(logging.WARNING, logger="app.agentplatform.skills.storage"):
            EnterpriseSkillStorage(host_path=str(tmp_path))
            EnterpriseSkillStorage(host_path=str(tmp_path))

        warnings = [record for record in caplog.records if "EnterpriseSkillStorage" in record.getMessage()]
        assert len(warnings) == 1
        assert "deprecated" in warnings[0].getMessage()
        assert "skills.use" in warnings[0].getMessage()
