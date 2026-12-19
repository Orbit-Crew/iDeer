"""AgentPlatform adapter binding frozen canonical Agents into DeerFlow assembly.

Enterprise resource resolution stays in the control plane.  This adapter is
the only Gateway-facing seam that bridges a frozen canonical Agent closure
(UUID / version / hash) into the DeerFlow lead assembly via
``FrozenAgentInputs`` — the assembly builds the graph from that frozen closure
instead of mutable on-disk agent state, and withholds agent self-mutation.

The per-Run knowledge scope and local-tool pair travel through the
``ToolAssembler`` seam's ``bind_lead_tool_assembly`` ContextVar binding: the
registered provider applies them at the tail of the stock tool assembly.  No
module attribute is rewritten and no process-wide lock serializes concurrent
canonical assemblies (candidate #5, spec §5).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentplatform_extension.knowledge.scope import KnowledgeScope
from agentplatform_extension.local_runtime import (
    LocalAuthorization,
    LocalToolExecutor,
)

from app.agentplatform.tool_adapter import bind_lead_tool_assembly
from deerflow.agents.lead_agent.agent import FrozenAgentInputs, assemble_lead_agent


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
):
    """Return a factory bound to one immutable canonical resource snapshot.

    ``local_knowledge_search`` dispatches device-local dataset retrieval
    (#113) to the run's owning device; provider-backed datasets are unchanged.
    """

    frozen = FrozenAgentInputs(
        agent_name=definition.resource_id,
        config=definition.config,
        soul=definition.soul,
        skills=list(skills),
        runner_tool_groups=runner_tool_groups,
        resource={
            "resource_id": definition.resource_id,
            "version": definition.version,
            "content_hash": definition.content_hash,
            **({"knowledge_scope": knowledge_scope.model_mapping()} if knowledge_scope is not None else {}),
        },
    )

    def factory(config: Any, app_config: Any = None):
        # Bind only when something must be applied: a knowledge scope, or a
        # complete local-tool pair (authorization *and* executor — a partial
        # pair mounts nothing).  The binding wraps the whole assembly call so
        # the provider sees it at the stock assembly tail; ContextVar
        # propagation across the ``run_assembly`` thread-pool hop is
        # guaranteed by its explicit ``contextvars.copy_context()``.
        needs_binding = knowledge_scope is not None or (local_tool_executor is not None and local_authorization is not None)
        if not needs_binding:
            return assemble_lead_agent(config, app_config=app_config, frozen=frozen).graph
        with bind_lead_tool_assembly(
            knowledge_scope=knowledge_scope,
            local_knowledge_search=local_knowledge_search,
            local_authorization=local_authorization,
            local_tool_executor=local_tool_executor,
            local_tool_descriptors=local_tool_descriptors,
        ):
            return assemble_lead_agent(config, app_config=app_config, frozen=frozen).graph

    factory.knowledge_scope = knowledge_scope.model_mapping() if knowledge_scope is not None else None
    return factory
