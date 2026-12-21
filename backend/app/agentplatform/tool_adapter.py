"""AgentPlatform boundary for DeerFlow tool assembly.

This module is the ``ToolAssembler`` seam: the single owner of *which tools an
Agent or workflow node may see*. It bundles the tool-group intersection
(:func:`effective_tool_groups`), knowledge-scope narrowing and adaptation
(:func:`narrow_knowledge_scope`, :meth:`ToolAssembler.scope_tools`), local-tool
mounting (:meth:`ToolAssembler.mount_local_tools`) and the assembly entry
point (:meth:`ToolAssembler.assemble`).

Per-Run scoping travels through a ``ContextVar`` binding installed by
:func:`bind_lead_tool_assembly` (canonical lead),
:func:`bind_canonical_run_subagent_scope` (canonical Run fail-closed default
for native ``task`` subagents), or :func:`bind_workflow_tool_scope`
(workflow nodes); the ``ToolScopeAdapter`` implementation
:meth:`ToolAssembler.apply_tool_scopes` reads the binding at the end of the
stock ``get_available_tools`` assembly. :func:`install_tool_scopes` publishes
the module singleton :data:`TOOL_ASSEMBLER` as the process-default provider
(the gateway bootstrap and the workflow executor bridge both call it).  All
runtime call sites have migrated: the canonical factory binds through
``bind_lead_tool_assembly`` and the workflow adapter/registry route through
:data:`TOOL_ASSEMBLER` directly (candidate #5 T3/T4).

The legacy :func:`get_available_tools` pass-through below remains the
``/api/tools`` router entry point; runtime assembly does not depend on it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from agentplatform_extension.knowledge.runtime_adapter import adapt_knowledge_tools
from agentplatform_extension.knowledge.scope import KnowledgeScope
from agentplatform_extension.local_runtime import (
    LocalAuthorization,
    LocalToolExecutor,
    build_langchain_local_tools,
)

from deerflow.tools import get_available_tools as _get_available_tools


def get_available_tools(**kwargs: Any) -> list[Any]:
    """Thin pass-through to the DeerFlow stock tool factory for ``/api/tools``.

    The gateway deliberately does not pass its legacy AppConfig object; the
    DeerFlow factory resolves the active runtime config. This shim applies no
    enterprise visibility or authorization of its own: the tools router filters
    the assembled list by resource metadata, and runtime tool scoping
    (knowledge scope, local tools) lives in the ``ToolAssembler`` seam below,
    not here.
    """
    return _get_available_tools(**kwargs)


# --- Assembly request / per-Run scope binding ----------------------------------


@dataclass(frozen=True)
class ToolAssemblyRequest:
    """One caller's complete tool-assembly intent (candidate #5, spec §3).

    ``declared_groups`` describe what the resource may use and
    ``runner_allowed_groups`` what this caller may execute; the seam
    intersects them (:func:`effective_tool_groups`) before the stock factory
    is consulted. ``knowledge_scope`` is the already-narrowed final scope
    (see :func:`narrow_knowledge_scope`); local-tool fields mount device-local
    capabilities only when both ``local_authorization`` and
    ``local_tool_executor`` are present.
    """

    declared_groups: list[str] | None = None
    runner_allowed_groups: frozenset[str] | None = None
    model_name: str | None = None
    subagent_enabled: bool = False
    include_mcp: bool = True
    include_upload_tool: bool = True
    include_conversation_reader: bool = False
    app_config: Any = None
    knowledge_scope: KnowledgeScope | None = None
    local_knowledge_search: Callable[[str, str], Any] | None = None
    local_authorization: LocalAuthorization | None = None
    local_tool_executor: LocalToolExecutor | None = None
    local_tool_descriptors: Mapping[str, Mapping[str, Any]] | None = None


@dataclass(frozen=True)
class ToolScopeBinding:
    """Per-Run scope binding consumed by :meth:`ToolAssembler.apply_tool_scopes`.

    ``fail_closed_on_non_subagent`` marks workflow bindings: native task-tool
    delegation has no canonical child dependency declaration, so the child
    stays fail-closed with an empty ``KnowledgeScope`` instead of inheriting
    the parent's KB allowlist. Canonical lead bindings keep ``False``.
    """

    knowledge_scope: KnowledgeScope | None
    fail_closed_on_non_subagent: bool = False
    local_knowledge_search: Callable[[str, str], Any] | None = None
    local_authorization: LocalAuthorization | None = None
    local_tool_executor: LocalToolExecutor | None = None
    local_tool_descriptors: Mapping[str, Mapping[str, Any]] | None = None


#: The per-Run binding read by the ``ToolScopeAdapter`` implementation at the
#: end of the stock assembly. ``None`` (no binding) is the passthrough for
#: every non-assembly caller. ContextVar propagation across the assembly
#: thread-pool hop is guaranteed by ``run_assembly``'s explicit
#: ``contextvars.copy_context()`` (deerflow ``utils/assembly_io.py``).
_PENDING_TOOL_ASSEMBLY: ContextVar[ToolScopeBinding | None] = ContextVar("agentplatform_tool_assembly", default=None)


@contextmanager
def bind_lead_tool_assembly(
    *,
    knowledge_scope: KnowledgeScope | None = None,
    local_knowledge_search: Callable[[str, str], Any] | None = None,
    local_authorization: LocalAuthorization | None = None,
    local_tool_executor: LocalToolExecutor | None = None,
    local_tool_descriptors: Mapping[str, Mapping[str, Any]] | None = None,
) -> Iterator[None]:
    """Bind the canonical lead assembly scope for the current context.

    The canonical factory wraps its ``assemble_lead_agent`` call in this
    context manager so the knowledge adaptation and local-tool mounting apply
    to that Run's assembly only — no module attribute is rewritten and no
    process-wide lock serializes concurrent Runs.
    """
    token = _PENDING_TOOL_ASSEMBLY.set(
        ToolScopeBinding(
            knowledge_scope=knowledge_scope,
            fail_closed_on_non_subagent=False,
            local_knowledge_search=local_knowledge_search,
            local_authorization=local_authorization,
            local_tool_executor=local_tool_executor,
            local_tool_descriptors=local_tool_descriptors,
        )
    )
    try:
        yield
    finally:
        _PENDING_TOOL_ASSEMBLY.reset(token)


@contextmanager
def bind_canonical_run_subagent_scope() -> Iterator[None]:
    """Keep native task subagent assembly fail-closed for a canonical Run.

    ``bind_lead_tool_assembly`` covers only the ``assemble_lead_agent`` call
    and resets before ``graph.astream`` executes, so without an outer binding
    a canonical Run's native ``task`` tool observes ``_PENDING_TOOL_ASSEMBLY``
    as ``None`` and receives raw, unscoped ``knowledge_search``.

    Binding an empty ``KnowledgeScope()`` around the Run task closes that gap
    without breaking lead agents that run with ``subagent_enabled=False``:
    ``canonical_factory`` temporarily overrides this binding with
    ``bind_lead_tool_assembly`` during lead assembly (so the lead keeps its
    scoped ``knowledge_search`` and local tools), and restores this fail-closed
    binding on exit so every subsequent native ``task`` assembly drops
    ``knowledge_search`` and never inherits parent local tools.
    """
    token = _PENDING_TOOL_ASSEMBLY.set(ToolScopeBinding(knowledge_scope=KnowledgeScope(), fail_closed_on_non_subagent=True))
    try:
        yield
    finally:
        _PENDING_TOOL_ASSEMBLY.reset(token)


@contextmanager
def bind_workflow_tool_scope(scope: KnowledgeScope | None) -> Iterator[None]:
    """Bind the workflow-node knowledge scope for the current context.

    Workflow bindings are fail-closed for missing scopes and native
    non-subagent tool assembly: a ``None`` scope normalizes to an empty
    ``KnowledgeScope`` (legacy Runs without recorded scope must not expose the
    raw ``knowledge_search`` tool), and with ``subagent_enabled`` false even a
    bound scope is replaced by an empty ``KnowledgeScope`` (the
    ``knowledge_search`` tool is dropped), because native task delegation has
    no canonical child dependency declaration.
    """
    bound_scope = scope if scope is not None else KnowledgeScope()
    token = _PENDING_TOOL_ASSEMBLY.set(ToolScopeBinding(knowledge_scope=bound_scope, fail_closed_on_non_subagent=True))
    try:
        yield
    finally:
        _PENDING_TOOL_ASSEMBLY.reset(token)


# --- Pure assembly rules ---------------------------------------------------------


def effective_tool_groups(
    declared_groups: list[str] | None,
    runner_allowed_groups: frozenset[str] | None,
) -> list[str] | None:
    """Intersect a resource's declared tool groups with the caller's runner groups.

    Declared groups describe what the resource may use; runner groups describe
    what this caller may execute. ``None`` declared groups mean "all runner
    groups"; ``None`` runner groups mean no caller restriction. Identical
    rules to the harness lead-agent intersection
    (``deerflow.agents.lead_agent.agent._intersect_tool_groups``): dedup
    preserves the first occurrence, and ``None`` declared groups normalize
    the runner set into a sorted list. The resource-runtime entry point
    ``app.agentplatform.resources.runtime.intersect_tool_groups`` is a thin
    alias of this function (candidate #5 T5).
    """
    if declared_groups is None:
        return sorted(runner_allowed_groups) if runner_allowed_groups is not None else None
    if runner_allowed_groups is None:
        return list(dict.fromkeys(declared_groups))
    return list(dict.fromkeys(group for group in declared_groups if group in runner_allowed_groups))


def narrow_knowledge_scope(
    scope: KnowledgeScope | None,
    declared_ids: frozenset[str] | None,
) -> KnowledgeScope:
    """Restrict a workflow scope to the KBs declared by one Agent node.

    Migrated verbatim from the workflow adapters' ``_agent_knowledge_scope``:
    a missing (``None``) scope fails closed as an empty ``KnowledgeScope``;
    ``declared_ids is None`` means "do not narrow" (workflow tool nodes use
    the workflow-level scope as-is); an empty ``declared_ids`` fails closed
    with an empty ``KnowledgeScope``. Otherwise every scope field survives,
    filtered to the declared dependency range: bindings by the declared
    logical selectors, and ``ready_document_ids``, ``retrieval_profiles`` and
    ``revision_metadata`` by the datasets the kept bindings resolve to (B1 —
    narrowing restricts the declared range; it never drops scope fields the
    normal ``KnowledgeScope`` carries).
    """
    if scope is None:
        return KnowledgeScope()
    if declared_ids is None:
        return scope
    if not declared_ids:
        return KnowledgeScope()
    bindings = tuple((logical, dataset) for logical, dataset in scope.bindings if logical in declared_ids)
    datasets = {dataset for _, dataset in bindings}
    return KnowledgeScope.from_bindings(
        bindings,
        ready_document_ids={dataset: ids for dataset, ids in scope.ready_document_ids if dataset in datasets},
        retrieval_profiles={dataset: dict(profile) for dataset, profile in scope.retrieval_profiles if dataset in datasets},
        revision_metadata={dataset: dict(metadata) for dataset, metadata in scope.revision_metadata if dataset in datasets},
    )


def _resolve_stock_get_available_tools() -> Callable[..., list[Any]]:
    """Resolve the stock factory from ``deerflow.tools.tools`` at call time.

    The seam deliberately reads the stock module attribute on every assembly
    instead of the ``deerflow.tools`` package attribute: tests stub the stock
    module, and the package binding stays untouched (no monkey-patching).
    """
    from deerflow.tools import tools as tools_module

    return tools_module.get_available_tools


# --- The seam ---------------------------------------------------------------------


class ToolAssembler:
    """Single owner of AgentPlatform tool assembly (candidate #5).

    ``assemble`` runs the fixed seam order — stock factory (with the
    effective tool-group intersection) → knowledge-scope adaptation → local
    tool mounting — and ``apply_tool_scopes`` implements the existing
    ``deerflow_extension_api.ToolScopeAdapter`` protocol so the harness can
    consult the per-Run ``ContextVar`` binding at the end of its own assembly.
    Stateless by design: every Run carries its own scope through the binding,
    so one instance serves all concurrent assembly paths.
    """

    def assemble(self, request: ToolAssemblyRequest) -> list[Any]:
        """Assemble one caller's tool list in the fixed seam order.

        The stock factory is resolved dynamically (see
        :func:`_resolve_stock_get_available_tools`) and receives every request
        field explicitly, so the request stays the single source of truth for
        the assembly call.

        The stock factory consults the process-default ``ToolScopeAdapter`` at
        its assembly tail, so an explicit ``assemble`` call suspends whatever
        binding is already active in the current context for the duration of
        the stock call: an outer ``bind_lead_tool_assembly`` /
        ``bind_workflow_tool_scope`` binding must not adapt the stock list a
        second time (double-wrapped ``knowledge_search``, duplicated local
        tools) nor override the request's own scope. The outer binding is
        restored before ``assemble`` returns, so it keeps governing every
        assembly after this call.
        """
        groups = effective_tool_groups(request.declared_groups, request.runner_allowed_groups)
        stock_get_available_tools = _resolve_stock_get_available_tools()
        suspension = _PENDING_TOOL_ASSEMBLY.set(None)
        try:
            tools = stock_get_available_tools(
                groups=groups,
                include_mcp=request.include_mcp,
                model_name=request.model_name,
                subagent_enabled=request.subagent_enabled,
                include_upload_tool=request.include_upload_tool,
                include_conversation_reader=request.include_conversation_reader,
                app_config=request.app_config,
            )
        finally:
            _PENDING_TOOL_ASSEMBLY.reset(suspension)
        tools = self.scope_tools(tools, request.knowledge_scope, local_search=request.local_knowledge_search)
        return self.mount_local_tools(tools, request)

    def scope_tools(
        self,
        tools: Sequence[Any],
        knowledge_scope: KnowledgeScope | None,
        *,
        local_search: Callable[[str, str], Any] | None = None,
    ) -> list[Any]:
        """Adapt the assembled list to the Run's knowledge scope.

        ``knowledge_scope is None`` is the passthrough (a fresh list with the
        tools unchanged); otherwise the knowledge tool is replaced in place by
        the scope-enforcing wrapper — and dropped when the scope has no
        bindings — while every other tool is carried over untouched.
        """
        if knowledge_scope is None:
            return list(tools)
        return adapt_knowledge_tools(list(tools), knowledge_scope, local_search=local_search)

    def mount_local_tools(self, tools: Sequence[Any], request: ToolAssemblyRequest) -> list[Any]:
        """Append device-local tools at the end, only when fully authorized.

        Mounting requires both ``local_authorization`` and
        ``local_tool_executor``; a partial pair mounts nothing (the executor
        revalidates the frozen authorization before any dispatch).
        """
        if request.local_tool_executor is None or request.local_authorization is None:
            return list(tools)
        return [
            *tools,
            *build_langchain_local_tools(
                request.local_authorization,
                request.local_tool_executor,
                descriptors=request.local_tool_descriptors,
            ),
        ]

    def apply_tool_scopes(self, tools: Sequence[Any], *, subagent_enabled: bool) -> Sequence[Any]:
        """``ToolScopeAdapter`` implementation reading the per-Run binding.

        Matrix (workflow bindings extend the former
        ``WorkflowKnowledgeToolScopes`` provider with canonical local-tool
        mounting and A2 missing-scope fail-closed handling):

        - no binding → the input sequence unchanged;
        - lead binding with ``knowledge_scope is None`` and no complete local
          pair → the input sequence unchanged;
        - workflow binding (``fail_closed_on_non_subagent``) with a missing
          scope, or with ``subagent_enabled is False`` and a scope → adapt
          with an empty ``KnowledgeScope`` (fail-closed: ``knowledge_search``
          is dropped);
        - otherwise a bound scope adapts the list in place, and a bound
          ``local_authorization`` + ``local_tool_executor`` pair appends the
          local tools at the end.
        """
        binding = _PENDING_TOOL_ASSEMBLY.get()
        if binding is None:
            return tools
        has_local_tools = binding.local_tool_executor is not None and binding.local_authorization is not None
        if binding.knowledge_scope is None and not has_local_tools and not binding.fail_closed_on_non_subagent:
            return tools
        scoped = list(tools)
        scope = binding.knowledge_scope
        if scope is None:
            if binding.fail_closed_on_non_subagent:
                scope = KnowledgeScope()
        if scope is not None:
            if binding.fail_closed_on_non_subagent and subagent_enabled is False:
                scope = KnowledgeScope()
            scoped = adapt_knowledge_tools(scoped, scope, local_search=binding.local_knowledge_search)
        if has_local_tools:
            scoped = [
                *scoped,
                *build_langchain_local_tools(
                    binding.local_authorization,
                    binding.local_tool_executor,
                    descriptors=binding.local_tool_descriptors,
                ),
            ]
        return scoped


# --- Process-default provider registration (candidate #5, spec §3) -------------


#: The single ``ToolScopeAdapter`` provider instance this module publishes.
#: Module-level so every composition call (``agent_bootstrap.install()`` and
#: ``executor_bridge._install_workflow_seams()``) re-registers the identical
#: object: the harness seam's single-provider registration is same-object
#: idempotent, refuses a foreign provider, and re-arms itself when the process
#: default was cleared after an earlier composition installed it
#: (``reset_default_extension_seams`` test hygiene; a one-shot ``_installed``
#: flag would leave such a process silently on the stock assembly).
TOOL_ASSEMBLER = ToolAssembler()


def install_tool_scopes() -> None:
    """Publish :data:`TOOL_ASSEMBLER` as the process-default tool-scope provider.

    Idempotent and re-armable: registers this module's single instance through
    the harness extension seam (``deerflow.extensions.set_default_tool_scopes``)
    so the gateway composition and the workflow executor bridge can call it in
    any order. Registering the identical object is a no-op; a different provider
    already holding the seam is refused (single-provider registration).
    """
    from deerflow.extensions import set_default_tool_scopes

    set_default_tool_scopes(TOOL_ASSEMBLER, owner="agentplatform:tool_assembler")
