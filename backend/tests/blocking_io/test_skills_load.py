"""Regression test: skill loading must remain releasable to a worker thread.

Anchors the production offload from `subagents/executor.py:_load_skills`,
where both `get_or_new_skill_storage` and the sync `storage.load_skills(...)`
method are dispatched via `asyncio.to_thread`. That fix addressed #1917,
where `os.walk` inside `load_skills` blocked the LangGraph async event loop.

This test invokes the production `_load_skills()` call path under the strict
Blockbuster context against a real `LocalSkillStorage` instance pointed at
a tmp directory. If the production `asyncio.to_thread` offload is removed,
Blockbuster raises `BlockingError` and this test fails.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

# The import cycle that previously forced a sys.modules pop/restore around
# the real executor is broken (MAX_CONCURRENT_SUBAGENTS now lives in
# deerflow.config.subagents_config), so the real executor imports directly.
from deerflow.subagents.executor import SubagentExecutor

pytestmark = pytest.mark.asyncio


def _seed_skill(skills_root: Path) -> None:
    skill = skills_root / "public" / "demo"
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_text(
        "---\nname: demo\ndescription: regression-test skill\n---\n# demo\n",
        encoding="utf-8",
    )


async def test_load_skills_via_to_thread_does_not_block_event_loop(tmp_path: Path) -> None:
    from deerflow.config.skills_config import SkillsConfig
    from deerflow.subagents.config import SubagentConfig

    _seed_skill(tmp_path)

    executor = SubagentExecutor(
        config=SubagentConfig(
            name="demo",
            description="Loads skills through the production async path.",
        ),
        tools=[],
        app_config=SimpleNamespace(skills=SkillsConfig(path=str(tmp_path))),
        parent_model="test-model",
    )

    skills = await executor._load_skills()

    assert isinstance(skills, list)
    assert any(s.name == "demo" for s in skills)
