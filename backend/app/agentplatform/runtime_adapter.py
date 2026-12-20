"""AgentPlatform adapter binding frozen canonical Agents into DeerFlow assembly.

Enterprise resource resolution stays in the control plane.  This adapter is
the only Gateway-facing seam that bridges a frozen canonical Agent closure
(UUID / version / hash) into the DeerFlow lead assembly via
``FrozenAgentInputs`` — the assembly builds the graph from that frozen closure
instead of mutable on-disk agent state, and withholds agent self-mutation.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from threading import Lock
from typing import Any

from agentplatform_extension.knowledge.runtime_adapter import adapt_knowledge_tools
from agentplatform_extension.knowledge.scope import KnowledgeScope
from agentplatform_extension.local_runtime import (
    LocalAuthorization,
    LocalToolExecutor,
    build_langchain_local_tools,
)

from deerflow.agents.lead_agent.agent import FrozenAgentInputs, assemble_lead_agent
from deerflow.skills.types import Skill as DeerflowSkill
from deerflow.skills.types import SkillCategory

_KNOWLEDGE_TOOL_ASSEMBLY_LOCK = Lock()


def _frozen_skill_for_assembly(skill: Any) -> Any:
    """Adapt a canonical Skill into the harness Skill contract.

    Canonical resource loaders emit the governance-aware ``app`` Skill model,
    while the harness prompt/middleware/slash code reads ``deerflow`` Skills.
    Canonical run views materialize every frozen skill under ``custom/<name>``
    (plus a root ``<name>`` alias), so the adapted skill advertises the D1
    mount's ``/mnt/skills/custom/<name>/SKILL.md`` path. Objects that already
    satisfy the harness contract (or test doubles) pass through unchanged.
    """

    if isinstance(skill, DeerflowSkill):
        return skill
    if not all(hasattr(skill, attr) for attr in ("name", "description", "skill_dir", "skill_file")):
        return skill
    allowed_tools = getattr(skill, "allowed_tools", None)
    return DeerflowSkill(
        name=str(skill.name),
        description=str(skill.description),
        license=getattr(skill, "license", None),
        skill_dir=Path(skill.skill_dir),
        skill_file=Path(skill.skill_file),
        relative_path=Path(str(skill.name)),
        category=SkillCategory.CUSTOM,
        allowed_tools=tuple(allowed_tools) if allowed_tools is not None else None,
        enabled=bool(getattr(skill, "enabled", True)),
    )


def build_canonical_agent_factory(
    definition: Any,
    skills: list[Any],
    *,
    runner_tool_groups: frozenset[str] | None,
    knowledge_scope: KnowledgeScope | None = None,
    local_knowledge_search: Any = None,
    local_authorization: LocalAuthorization | None = None,
    local_tool_executor: LocalToolExecutor | None = None,
    local_tool_descriptors: Mapping[str, Mapping[str, Any]] | None = None,
    requested_skill_name: str | None = None,
):
    """Return a factory bound to one immutable canonical resource snapshot.

    ``local_knowledge_search`` dispatches device-local dataset retrieval
    (#113) to the run's owning device; provider-backed datasets are unchanged.
    ``requested_skill_name`` is the frozen closure's display name for the
    Run's preferred Skill, used only as a prompt hint.
    """

    frozen = FrozenAgentInputs(
        agent_name=definition.resource_id,
        config=definition.config,
        soul=definition.soul,
        skills=[_frozen_skill_for_assembly(skill) for skill in skills],
        runner_tool_groups=runner_tool_groups,
        requested_skill_name=requested_skill_name,
        resource={
            "resource_id": definition.resource_id,
            "version": definition.version,
            "content_hash": definition.content_hash,
            **({"knowledge_scope": knowledge_scope.model_mapping()} if knowledge_scope is not None else {}),
        },
    )

    def factory(config: Any, app_config: Any = None):
        if knowledge_scope is None and local_tool_executor is None:
            return assemble_lead_agent(config, app_config=app_config, frozen=frozen).graph
        # The upstream assembly resolves tools before compiling the graph. A
        # short-lived module-level seam lets the extension replace only the
        # knowledge tool at that point, without changing the DeerFlow fork.
        import deerflow.tools as deerflow_tools

        with _KNOWLEDGE_TOOL_ASSEMBLY_LOCK:
            original = deerflow_tools.get_available_tools

            def scoped_tools(*args: Any, **kwargs: Any) -> list[Any]:
                tools = original(*args, **kwargs)
                if knowledge_scope is not None:
                    tools = adapt_knowledge_tools(tools, knowledge_scope, local_search=local_knowledge_search)
                if local_tool_executor is not None and local_authorization is not None:
                    tools = [
                        *tools,
                        *build_langchain_local_tools(
                            local_authorization,
                            local_tool_executor,
                            descriptors=local_tool_descriptors,
                        ),
                    ]
                return tools

            deerflow_tools.get_available_tools = scoped_tools
            try:
                return assemble_lead_agent(config, app_config=app_config, frozen=frozen).graph
            finally:
                deerflow_tools.get_available_tools = original

    factory.knowledge_scope = knowledge_scope.model_mapping() if knowledge_scope is not None else None
    return factory
