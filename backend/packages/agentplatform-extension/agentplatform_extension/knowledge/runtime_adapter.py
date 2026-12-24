"""Tool-boundary enforcement for logical knowledge selectors."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from agentplatform_extension.knowledge.retrieval_receipts import (
    build_denied_retrieval_receipt,
    build_retrieval_receipt,
    model_facing_retrieval_result,
)
from agentplatform_extension.knowledge.scope import KnowledgeScope, is_local_dataset

KNOWLEDGE_ACCESS_DENIED = "KNOWLEDGE_ACCESS_DENIED"


class KnowledgeAccessDenied(PermissionError):
    """Raised when a Run requests a knowledge source outside its scope."""

    code = KNOWLEDGE_ACCESS_DENIED


class KnowledgeSearchInput(BaseModel):
    """Model-facing arguments for a run-scoped knowledge search."""

    query: str = Field(min_length=1)
    knowledge_base: str = Field(min_length=1, description="Logical knowledge base selector")
    model_config = ConfigDict(extra="forbid")


class KnowledgeRuntimeAdapter:
    """Resolve logical KB selectors and enforce the frozen dataset allowlist.

    A device-local dataset (#113) never reaches a knowledge provider: it is
    dispatched through ``local_search`` to the one owning device whose unique
    Runtime re-validates the frozen revision. Without that dispatch the
    search is denied — a local KB must not silently fall back to a provider.
    """

    def __init__(
        self,
        scope: KnowledgeScope,
        search: Callable[..., Any],
        *,
        local_search: Callable[[str, str], Any] | None = None,
    ) -> None:
        self.scope = scope
        self.search = search
        self.local_search = local_search

    async def search_knowledge(
        self,
        query: str,
        *,
        logical_kb: str | None = None,
        dataset_id: str | None = None,
    ) -> Any:
        if dataset_id is not None or logical_kb is None:
            _record_denied(query, logical_kb)
            raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
        try:
            resolved = self.scope.resolve(logical_kb)
        except KeyError as exc:
            _record_denied(query, logical_kb)
            raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED) from exc
        document_ids = self.scope.document_ids_for(resolved)
        if is_local_dataset(resolved):
            if self.local_search is None:
                _record_denied(query, logical_kb)
                raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
            result = self.local_search(query, resolved)
        elif _accepts_dataset_ids(self.search):
            if document_ids is not None and not _accepts_parameter(self.search, "document_ids"):
                raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
            search_options = {"dataset_ids": [resolved]}
            if document_ids is not None:
                search_options["document_ids"] = list(document_ids)
            profile = self.scope.retrieval_profile_for(resolved)
            if profile and _accepts_parameter(self.search, "retrieval_profile"):
                search_options["retrieval_profile"] = profile
            result = self.search(query, **search_options)
        else:
            result = _search_legacy_ragflow(self.search, query, resolved, document_ids=document_ids)
        result = await result if inspect.isawaitable(result) else result
        try:
            from agentplatform_extension.evidence import (
                current_delegation_evidence,
                current_receipt_archiver,
                current_run_evidence,
                current_tool_call_evidence,
                mark_retrieval_receipt_archive_status,
                record_retrieval_receipt,
            )

            binding = current_run_evidence()
            if binding is not None:
                delegation = current_delegation_evidence()
                receipt = build_retrieval_receipt(
                    query,
                    logical_kb,
                    self.scope,
                    result,
                    tool_call_id=current_tool_call_evidence(),
                    parent_tool_receipt_id=delegation.parent_tool_receipt_id if delegation else None,
                    run_id=binding.run_id,
                    caller_user_id=binding.authorization.caller_user_id,
                    effective_agent_id=binding.authorization.effective_agent_id,
                    child_agent_id=delegation.child_agent_id if delegation else None,
                )
                record_retrieval_receipt(receipt)
                archiver = current_receipt_archiver()
                if archiver is not None:
                    try:
                        archived = await archiver(receipt)
                    except Exception:
                        archived = False
                    mark_retrieval_receipt_archive_status(receipt["receipt_id"], "archived" if archived else "failed")
                    updated = current_run_evidence()
                    if updated is not None:
                        # Defensive on purpose: the binding cannot be None in
                        # the current call sequence, but a structural change
                        # (e.g. an exiting bind context) must degrade to the
                        # un-archived receipt instead of an AttributeError
                        # after a successful search (report 04-M4).
                        receipt = next(
                            (item for item in updated.retrieval_receipts if item.get("receipt_id") == receipt["receipt_id"]),
                            receipt,
                        )
                result = model_facing_retrieval_result(result, receipt)
        except (ImportError, KeyError, TypeError, ValueError):
            pass
        return result


def _record_denied(query: str, logical_kb: str | None) -> None:
    try:
        from agentplatform_extension.evidence import record_retrieval_receipt

        record_retrieval_receipt(build_denied_retrieval_receipt(query, logical_kb))
    except ImportError:
        pass


def _accepts_dataset_ids(search: Callable[..., Any]) -> bool:
    return _accepts_parameter(search, "dataset_ids")


def _accepts_parameter(search: Callable[..., Any], name: str) -> bool:
    try:
        parameters = inspect.signature(search).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(parameter.name == name or parameter.kind is parameter.VAR_KEYWORD for parameter in parameters)


async def _search_legacy_ragflow(
    search: Callable[..., Any],
    query: str,
    dataset_id: str,
    *,
    document_ids: tuple[str, ...] | None = None,
) -> Any:
    """Use the unmodified provider implementation while retaining its helpers."""

    if "ragflow" not in getattr(search, "__module__", "").lower():
        raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
    from agentplatform_extension.knowledge.ragflow_compat import build_document_scoped_client
    from deerflow.community.ragflow import tools as provider

    settings, error = provider._settings_or_error()
    if settings is None:
        return error or "Error: Invalid RAGFlow settings for knowledge_search; check config.yaml."
    # The harness client stays upstream read-only (no `document_ids`); the
    # compat client restores the frozen document allowlist parameter that
    # `_retrieve_dataset_groups` below passes through to `client.retrieve`.
    client = build_document_scoped_client(settings)
    try:
        scoped_settings = settings.model_copy(update={"datasets": [dataset_id]})
        datasets, resolution_error = await provider._resolve_datasets(client, scoped_settings)
        if resolution_error is not None:
            return resolution_error
        if not datasets:
            return "Error: No RAGFlow datasets could be resolved; check knowledge_search in config.yaml."
        groups = provider._group_searchable_datasets(datasets)
        if not groups:
            return provider._NO_RELEVANT_CONTENT
        result = await provider._retrieve_dataset_groups(
            client,
            settings,
            query,
            groups,
            document_ids_by_dataset={dataset_id: list(document_ids)} if document_ids is not None else None,
        )
        # Keep the structured provider response until the receipt has mapped
        # each chunk to the frozen logical document. Formatting first discards
        # provider document/chunk identity, making a complete source chain
        # impossible to reconstruct. Model-facing projection happens after
        # receipt construction and removes provider-only identifiers there.
        names_by_id = {dataset.dataset_id: dataset.name for dataset in datasets}
        formatted = provider.format_retrieval_result(
            result,
            dataset_names_by_id=names_by_id,
            max_chars_per_chunk=settings.max_chars_per_chunk,
            max_total_chars=settings.max_total_chars,
        )
        from deerflow.community.provider_credentials import redact_secret

        return {
            **result,
            "__agentplatform_model_text": redact_secret(formatted, provider._api_key(settings)),
        }
    except Exception as exc:
        return provider._tool_error(exc, settings)


def adapt_knowledge_tools(
    tools: list[Any],
    scope: KnowledgeScope,
    *,
    local_search: Callable[[str, str], Any] | None = None,
) -> list[Any]:
    """Replace a provider knowledge tool with a scope-enforcing wrapper.

    ``local_search`` receives ``(query, dataset_id)`` for device-local
    datasets and is awaited by the adapter when awaitable.
    """
    adapted: list[Any] = []
    for tool in tools:
        if getattr(tool, "name", None) != "knowledge_search":
            adapted.append(tool)
            continue
        if not scope.bindings:
            continue
        original = tool

        async def _async_search(query: str, knowledge_base: str) -> Any:
            provider = getattr(original, "coroutine", None)
            if provider is None:
                raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
            # No blanket TypeError→denied conversion here (report 04-L7): the
            # adapter resolves and binds arguments itself, so a TypeError past
            # that point is a provider bug and must surface as one instead of
            # being masked as a scope denial in the audit trail.
            return await KnowledgeRuntimeAdapter(scope, provider, local_search=local_search).search_knowledge(query, logical_kb=knowledge_base)

        def _sync_search(query: str, knowledge_base: str) -> Any:
            provider = getattr(original, "func", None)
            if provider is None:
                raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
            try:
                resolved = scope.resolve(knowledge_base)
                # Device-local retrieval is inherently async dispatch through
                # the device broker; a sync caller is denied instead of being
                # routed to a provider that cannot know this dataset.
                if is_local_dataset(resolved):
                    raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
                document_ids = scope.document_ids_for(resolved)
                if document_ids is not None and not _accepts_parameter(provider, "document_ids"):
                    raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED)
                search_options = {"dataset_ids": [resolved]}
                if document_ids is not None:
                    search_options["document_ids"] = list(document_ids)
                profile = scope.retrieval_profile_for(resolved)
                if profile and _accepts_parameter(provider, "retrieval_profile"):
                    search_options["retrieval_profile"] = profile
                return provider(query, **search_options)
            except KnowledgeAccessDenied:
                raise
            except (KeyError, TypeError) as exc:
                raise KnowledgeAccessDenied(KNOWLEDGE_ACCESS_DENIED) from exc

        adapted.append(
            StructuredTool.from_function(
                func=_sync_search,
                coroutine=_async_search,
                name="knowledge_search",
                description=getattr(original, "description", ""),
                args_schema=KnowledgeSearchInput,
            )
        )
    return adapted
