"""Canonical Chat skill prompt, requested-skill hint, and slash activation (D2).

Runs the real Gateway preparation + lead assembly over a flat ``resources/skills``
layout and verifies the system prompt and slash activation come from the run's
frozen skill closure rather than the legacy filesystem catalog.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from _agent_e2e_helpers import FakeToolCallingModel
from _gateway_e2e_env import (
    MINIMAL_CONFIG_YAML,
    auth_user_id,
    create_thread,
    preserve_process_config_singletons,
    register_user,
    reset_process_singletons,
    stage_isolated_home,
)
from langchain_core.messages import AIMessage
from starlette.testclient import TestClient

OWNER_EMAIL = "canonical-prompt-owner@example.com"
CALLER_EMAIL = "canonical-prompt-caller@example.com"
AGENT_SLUG = "data-analysis"
BOUND_SKILLS = {
    "data-report": "---\nname: data-report\ndescription: Render a data report\n---\n\n# Data Report\n\nFROZEN_REPORT_MARKER run xlsx_reader.py first.\n",
    "data-analysis": "---\nname: data-analysis\ndescription: Analyze uploaded tables\n---\n\n# Data Analysis\n",
}
UNBOUND_SKILL_SLUG = "unbound-skill"


def _flat_skills_yaml(skills_root: Path) -> str:
    return MINIMAL_CONFIG_YAML + "skills:\n" + f"  path: {skills_root}\n" + "  container_path: /mnt/skills\n" + "  deferred_discovery: false\n"


@pytest.fixture
def flat_skills_root(tmp_path: Path) -> Path:
    root = tmp_path / "flat-skills"
    for name in (*BOUND_SKILLS, UNBOUND_SKILL_SLUG):
        skill_dir = root / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        body = BOUND_SKILLS.get(name, f"---\nname: {name}\ndescription: Unbound skill\n---\n\n# {name}\n")
        (skill_dir / "SKILL.md").write_text(body, encoding="utf-8")
    return root


@pytest.fixture
def isolated_deer_flow_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flat_skills_root: Path) -> Path:
    return stage_isolated_home(tmp_path, monkeypatch, config_yaml=_flat_skills_yaml(flat_skills_root))


@pytest.fixture
def isolated_app(isolated_deer_flow_home: Path, monkeypatch: pytest.MonkeyPatch):
    preserve_process_config_singletons(monkeypatch)
    reset_process_singletons(monkeypatch)

    from deerflow.config import app_config as app_config_module

    cfg = app_config_module.get_app_config()
    cfg.database.sqlite_dir = str(isolated_deer_flow_home / "db")

    from app.gateway.app import create_app

    return create_app()


def _seed_agent_with_bound_skills(home: Path, owner_id: str) -> tuple[str, dict[str, str]]:
    agent_source = home / "staging" / AGENT_SLUG
    agent_source.mkdir(parents=True, exist_ok=True)
    (agent_source / "SOUL.md").write_text("You use the frozen data skills.", encoding="utf-8")
    (agent_source / "config.yaml").write_text("model: fake-test-model\n", encoding="utf-8")

    from app.agentplatform.resources.publisher import ResourcePublisher
    from app.agentplatform.resources.service import (
        ResourceAction,
        ResourceActor,
        ResourceService,
    )
    from app.agentplatform.resources.storage import ResourceStorage
    from deerflow.config.paths import get_paths
    from deerflow.persistence.engine import get_session_factory

    async def _seed() -> tuple[str, dict[str, str]]:
        actor = ResourceActor(
            user_id=owner_id,
            department_id=None,
            role="user",
            permissions=frozenset({ResourceAction.READ, ResourceAction.WRITE, ResourceAction.USE}),
            tool_groups=None,
        )
        storage = ResourceStorage(str(get_paths().base_dir))
        session_factory = get_session_factory()
        async with session_factory() as session:
            service = ResourceService(session, actor)
            publisher = ResourcePublisher(service, storage)

            skill_ids: dict[str, str] = {}
            for name, content in BOUND_SKILLS.items():
                source = home / "staging" / f"skill-{name}"
                source.mkdir(parents=True, exist_ok=True)
                (source / "SKILL.md").write_text(content, encoding="utf-8")
                skill = await service.create_resource(
                    resource_type="skill",
                    slug=name,
                    display_name=name,
                    storage_kind="filesystem",
                )
                await session.commit()
                await publisher.save_filesystem_draft(skill.id, source_dir=source, expected_revision=0)
                await publisher.publish_filesystem(skill.id, expected_draft_revision=1, scan_result={})
                skill.visibility = "public"
                skill_ids[name] = skill.id

            # A visible public Skill outside this Agent's dependency closure
            # must never leak into the frozen prompt.
            unbound_source = home / "staging" / f"skill-{UNBOUND_SKILL_SLUG}"
            unbound_source.mkdir(parents=True, exist_ok=True)
            (unbound_source / "SKILL.md").write_text(BOUND_SKILLS.get(UNBOUND_SKILL_SLUG, "---\nname: unbound-skill\ndescription: Unbound skill\n---\n\n# unbound\n"), encoding="utf-8")
            unbound = await service.create_resource(
                resource_type="skill",
                slug=UNBOUND_SKILL_SLUG,
                display_name=UNBOUND_SKILL_SLUG,
                storage_kind="filesystem",
            )
            await session.commit()
            await publisher.save_filesystem_draft(unbound.id, source_dir=unbound_source, expected_revision=0)
            await publisher.publish_filesystem(unbound.id, expected_draft_revision=1, scan_result={})
            unbound.visibility = "public"

            agent = await service.create_resource(
                resource_type="agent",
                slug=AGENT_SLUG,
                display_name="Data Analysis",
                storage_kind="filesystem",
            )
            await session.commit()
            await publisher.save_filesystem_draft(agent.id, source_dir=agent_source, expected_revision=0)
            await publisher.publish_filesystem(agent.id, expected_draft_revision=1, scan_result={})
            await service.replace_dependencies(agent.id, list(skill_ids.values()))
            agent.visibility = "public"
            await session.commit()
            return agent.id, skill_ids

    return asyncio.run(_seed())


def _drain(response) -> str:
    chunks: list[str] = []
    for chunk in response.iter_text():
        chunks.append(chunk)
        if "event: end" in chunk:
            break
    return "".join(chunks)


def _parse_sse(transcript: str) -> list[dict]:
    events: list[dict] = []
    for block in transcript.split("\n\n"):
        lines = [line for line in block.splitlines() if line.startswith("data: ")]
        name = next((line for line in block.splitlines() if line.startswith("event: ")), None)
        if name and lines:
            events.append(
                {
                    "event": name.removeprefix("event: ").strip(),
                    "data": json.loads(lines[0].removeprefix("data: ")),
                }
            )
    return events


def _submit_run(client: TestClient, thread_id: str, csrf_token: str, *, content: str, context: dict) -> tuple[str, str]:
    with client.stream(
        "POST",
        f"/api/threads/{thread_id}/runs/stream",
        json={"input": {"messages": [{"role": "user", "content": content}]}, "context": context},
        headers={"X-CSRF-Token": csrf_token},
    ) as stream:
        assert stream.status_code == 200, stream.read().decode()
        transcript = _drain(stream)
    events = _parse_sse(transcript)
    assert "error" not in [event["event"] for event in events], transcript
    run_id = next(event["data"]["run_id"] for event in events if event["event"] == "metadata")
    return run_id, transcript


def test_canonical_chat_prompt_renders_frozen_skills_and_requested_skill_over_flat_layout(
    isolated_app,
    isolated_deer_flow_home: Path,
    flat_skills_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deerflow.agents.lead_agent import agent as lead_agent_module
    from deerflow.skills.storage.local_skill_storage import LocalSkillStorage

    # Knowledge-scope admission loads a file-store agent config for the raw
    # agent_name slug; canonical frozen-skill resolution is covered here, not
    # that admission path (which cannot resolve a canonical slug).
    monkeypatch.setattr("app.gateway.services._load_scope_agent_config", AsyncMock(return_value=None))

    # Flat deployment layout: legacy discovery now finds the same flat skills,
    # while the frozen run still renders only its own closure.
    flat_names = {skill.name for skill in LocalSkillStorage(host_path=str(flat_skills_root), container_path="/mnt/skills").load_skills(enabled_only=False)}
    assert flat_names == {"data-report", "data-analysis", UNBOUND_SKILL_SLUG}

    real_apply_prompt_template = lead_agent_module.apply_prompt_template
    captured_prompts: list[str] = []

    def capturing_apply_prompt_template(*args, **kwargs):
        prompt = real_apply_prompt_template(*args, **kwargs)
        captured_prompts.append(prompt)
        return prompt

    fake_model = FakeToolCallingModel(responses=[AIMessage(content="report run done")])

    with (
        patch.object(lead_agent_module, "apply_prompt_template", capturing_apply_prompt_template),
        patch.object(lead_agent_module, "create_chat_model", new=lambda *args, **kwargs: fake_model),
        TestClient(isolated_app) as client,
    ):
        register_user(client, email=OWNER_EMAIL)
        owner_id = auth_user_id(client)
        agent_id, skill_ids = _seed_agent_with_bound_skills(isolated_deer_flow_home, owner_id)

        caller_csrf = register_user(client, email=CALLER_EMAIL)
        thread_id = create_thread(client, caller_csrf)
        run_id, transcript = _submit_run(
            client,
            thread_id,
            caller_csrf,
            content="请生成销售数据分析报告",
            context={
                "agent_name": AGENT_SLUG,
                "thinking_enabled": False,
                "is_plan_mode": False,
                "subagent_enabled": False,
                "skill_resource_id": skill_ids["data-report"],
                "skill_name": "data-report",
                "task_id": "data-report",
            },
        )

        run = client.get(f"/api/threads/{thread_id}/runs/{run_id}", headers={"X-CSRF-Token": caller_csrf})
        assert run.status_code == 200, run.text
        payload = run.json()
        assert payload["status"] == "success", transcript

        selection = (payload.get("metadata") or {}).get("selection_snapshot") or {}
        assert selection.get("agent", {}).get("slug") == AGENT_SLUG
        assert selection.get("preferred_skill", {}).get("slug") == "data-report"
        assert selection.get("preferred_skill", {}).get("resource_id") == skill_ids["data-report"]

        assert captured_prompts, "canonical run must render a system prompt"
        prompt = captured_prompts[-1]
        assert "<available_skills>" in prompt
        assert "data-report" in prompt
        assert "data-analysis" in prompt
        assert "/mnt/skills/custom/data-report/SKILL.md" in prompt
        assert "/mnt/skills/custom/data-analysis/SKILL.md" in prompt
        assert "<requested_skill>" in prompt
        assert "**data-report**" in prompt
        assert UNBOUND_SKILL_SLUG not in prompt
        assert "unbound-skill" not in prompt
        assert agent_id  # seeded closure root


def test_canonical_chat_slash_activates_frozen_skill_over_flat_layout(
    isolated_app,
    isolated_deer_flow_home: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deerflow.agents.lead_agent import agent as lead_agent_module

    monkeypatch.setattr("app.gateway.services._load_scope_agent_config", AsyncMock(return_value=None))

    captured_model_calls: list[list] = []

    class CapturingFakeToolCallingModel(FakeToolCallingModel):
        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            captured_model_calls.append(list(messages))
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

    fake_model = CapturingFakeToolCallingModel(responses=[AIMessage(content="slash run done")])

    with (
        patch.object(lead_agent_module, "create_chat_model", new=lambda *args, **kwargs: fake_model),
        TestClient(isolated_app) as client,
    ):
        register_user(client, email=OWNER_EMAIL)
        owner_id = auth_user_id(client)
        _seed_agent_with_bound_skills(isolated_deer_flow_home, owner_id)

        caller_csrf = register_user(client, email=CALLER_EMAIL)
        thread_id = create_thread(client, caller_csrf)
        run_id, transcript = _submit_run(
            client,
            thread_id,
            caller_csrf,
            content="/data-report 生成销售数据分析报告",
            context={
                "agent_name": AGENT_SLUG,
                "thinking_enabled": False,
                "is_plan_mode": False,
                "subagent_enabled": False,
            },
        )

        run = client.get(f"/api/threads/{thread_id}/runs/{run_id}", headers={"X-CSRF-Token": caller_csrf})
        assert run.status_code == 200, run.text
        assert run.json()["status"] == "success", transcript

        assert captured_model_calls, "the model must receive the activated slash context"
        rendered_messages = [str(message.content) for call in captured_model_calls for message in call]
        activation_text = next((text for text in rendered_messages if "<slash_skill_activation>" in text), None)
        assert activation_text is not None, rendered_messages[:2]
        assert "FROZEN_REPORT_MARKER" in activation_text
        assert 'path="/mnt/skills/custom/data-report/SKILL.md"' in activation_text
        assert "not installed" not in activation_text
