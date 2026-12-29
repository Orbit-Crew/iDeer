"""Gateway trust-boundary checks for per-message knowledge scope."""

from __future__ import annotations

import logging
from collections.abc import Collection
from typing import Any

from fastapi import HTTPException
from langchain_core.messages import BaseMessage, HumanMessage
from pydantic import ValidationError

from deerflow.knowledge.providers import RAGFLOW_KNOWLEDGE_TOOL, get_knowledge_capabilities, validate_scope_capabilities
from deerflow.knowledge_scope import (
    KNOWLEDGE_SCOPE_KEY,
    canonicalize_knowledge_scope,
    execution_scope,
)

logger = logging.getLogger(__name__)
RAGFLOW_KNOWLEDGE_SEARCH_PROVIDER = RAGFLOW_KNOWLEDGE_TOOL  # Legacy import compatibility.


def _raw_scope_mode(raw_scope: object) -> str | None:
    if isinstance(raw_scope, dict):
        mode = raw_scope.get("mode")
        return mode if isinstance(mode, str) else None
    mode = getattr(raw_scope, "mode", None)
    return mode if isinstance(mode, str) else None


def scope_may_select_datasets(
    graph_input: dict[str, Any],
    *,
    agent_config: Any | None,
    recovery_scope: object | None = None,
    recovery: bool = False,
) -> bool:
    """Return whether admission may need Resource Governance visibility lookup."""
    if recovery:
        return _raw_scope_mode(recovery_scope) == "selected"
    messages = graph_input.get("messages")
    if isinstance(messages, list):
        for message in messages:
            if isinstance(message, HumanMessage) and KNOWLEDGE_SCOPE_KEY in message.additional_kwargs:
                return _raw_scope_mode(message.additional_kwargs[KNOWLEDGE_SCOPE_KEY]) == "selected"
    return _raw_scope_mode(getattr(agent_config, "knowledge_scope", None)) == "selected"


async def resolve_visible_knowledge_dataset_ids(
    request: Any,
    *,
    user_id: str | None,
) -> frozenset[str] | None:
    """Return provider dataset IDs visible to ``user_id`` via Resource Governance.

    Returns ``None`` when persistence is unconfigured, or an empty set when the
    visibility lookup fails, so callers always fail closed.
    """
    if not user_id:
        return frozenset()

    from sqlalchemy import select

    from app.agentplatform.knowledge.models import KnowledgeBase, KnowledgeRevision
    from app.agentplatform.rbac_models import UserModel
    from app.agentplatform.resource_models import Resource
    from app.agentplatform.resource_service import ResourceActor, ResourceService
    from app.agentplatform.resources.actors import actor_from_user, role_permissions
    from deerflow.persistence.engine import get_session_factory

    try:
        session_factory = get_session_factory()
        if session_factory is None:
            return None

        cached = getattr(getattr(request, "state", None), "_ideer_rbac_user", None)
        async with session_factory() as session:
            if isinstance(cached, dict) and cached.get("user_id") == str(user_id) and cached.get("role"):
                actor = ResourceActor(
                    user_id=cached["user_id"],
                    department_id=cached.get("department_id"),
                    role=cached["role"],
                    permissions=role_permissions(cached["role"]),
                    tool_groups=None,
                )
            else:
                user = (
                    await session.execute(
                        select(UserModel).where(
                            UserModel.id == str(user_id),
                            UserModel.disabled.is_not(True),
                        )
                    )
                ).scalar_one_or_none()
                if user is None:
                    return frozenset()
                actor = actor_from_user(user)

            visible_resources = (
                ResourceService(session, actor)
                ._visible_query()
                .where(
                    Resource.type == "knowledge_base",
                    Resource.lifecycle_status == "active",
                )
            )
            visible_ids_subquery = visible_resources.with_only_columns(Resource.id).subquery()

            kb_dataset_ids = (
                await session.execute(
                    select(KnowledgeBase.provider_dataset_id).where(
                        KnowledgeBase.resource_id.in_(select(visible_ids_subquery.c.id)),
                        KnowledgeBase.provider_dataset_id.is_not(None),
                    )
                )
            ).scalars()
            revision_dataset_ids = (
                await session.execute(
                    select(KnowledgeRevision.provider_dataset_id)
                    .join(KnowledgeBase, KnowledgeBase.active_revision_id == KnowledgeRevision.id)
                    .where(
                        KnowledgeBase.resource_id.in_(select(visible_ids_subquery.c.id)),
                        KnowledgeRevision.knowledge_base_id == KnowledgeBase.resource_id,
                        KnowledgeRevision.provider_dataset_id.is_not(None),
                    )
                )
            ).scalars()
            return frozenset(dataset_id for dataset_id in (*kb_dataset_ids, *revision_dataset_ids) if isinstance(dataset_id, str) and dataset_id)
    except Exception as exc:
        logger.warning(
            "Failed to resolve visible knowledge dataset IDs; failing closed (%s)",
            type(exc).__name__,
        )
        return frozenset()


def assistant_supports_knowledge_scope(
    *,
    assistant_id: str | None,
    app_config: Any,
    agent_config: Any | None,
    extensions: Any = None,
) -> bool:
    """Return whether this exact assistant/provider pairing is supported."""
    if not assistant_id:
        return False
    knowledge_base = getattr(app_config, "knowledge_base", None)
    if not getattr(knowledge_base, "enabled", False):
        return False
    if not get_knowledge_capabilities(app_config, extensions=extensions).supports("search"):
        return False
    # The main assistant has no custom-agent config row. Its knowledge tool is
    # controlled solely by the app-level provider configuration.
    if assistant_id == "lead_agent":
        return True
    if agent_config is None:
        return False
    tool_groups = getattr(agent_config, "tool_groups", None)
    return tool_groups is None or "knowledge" in tool_groups


def _replace_scope(message: HumanMessage, scope: dict[str, Any] | None) -> HumanMessage:
    additional_kwargs = dict(message.additional_kwargs or {})
    if scope is None:
        additional_kwargs.pop(KNOWLEDGE_SCOPE_KEY, None)
    else:
        additional_kwargs[KNOWLEDGE_SCOPE_KEY] = scope
    return message.model_copy(update={"additional_kwargs": additional_kwargs})


def admit_message_knowledge_scope(
    graph_input: dict[str, Any],
    *,
    assistant_id: str | None,
    app_config: Any,
    agent_config: Any | None,
    recovery_scope: object | None = None,
    recovery: bool = False,
    extensions: Any = None,
    authorized_dataset_ids: Collection[str] | None = None,
) -> dict[str, Any] | None:
    """Canonicalize the sole eligible HumanMessage and return execution scope.

    New turns without an explicit scope inherit the custom agent default.
    During regenerate/resume recovery, the server-resolved source snapshot is
    authoritative and replaces any client-supplied value.
    """
    messages = graph_input.get("messages")
    if not isinstance(messages, list):
        return None

    scoped_indexes: list[int] = []
    for index, message in enumerate(messages):
        if not isinstance(message, BaseMessage):
            continue
        additional_kwargs = message.additional_kwargs
        if KNOWLEDGE_SCOPE_KEY not in additional_kwargs:
            continue
        if not isinstance(message, HumanMessage):
            raise HTTPException(
                status_code=422,
                detail="knowledge_scope is allowed only on the current HumanMessage",
            )
        scoped_indexes.append(index)
    if len(scoped_indexes) > 1:
        raise HTTPException(
            status_code=422,
            detail="knowledge_scope is allowed on only one new HumanMessage",
        )

    target_indexes = [index for index, message in enumerate(messages) if isinstance(message, HumanMessage)]
    target_index = target_indexes[-1] if target_indexes else None
    if scoped_indexes and scoped_indexes[0] != target_index:
        raise HTTPException(
            status_code=422,
            detail="knowledge_scope is allowed only on the current HumanMessage",
        )
    if recovery:
        raw_scope = recovery_scope
    elif scoped_indexes:
        target_index = scoped_indexes[0]
        raw_scope = messages[target_index].additional_kwargs[KNOWLEDGE_SCOPE_KEY]
    else:
        # Resolve only new turns here. Recovery (including a legacy None
        # snapshot) must never pick up a subsequently edited agent default.
        raw_scope = getattr(agent_config, "knowledge_scope", None)
        if raw_scope is None:
            return None

    canonical: dict[str, Any] | None = None
    if raw_scope is not None:
        if not assistant_supports_knowledge_scope(
            assistant_id=assistant_id,
            app_config=app_config,
            agent_config=agent_config,
            extensions=extensions,
        ):
            raise HTTPException(
                status_code=422,
                detail="knowledge_scope is not supported by this assistant or knowledge provider",
            )
        try:
            canonical = canonicalize_knowledge_scope(raw_scope)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"Invalid knowledge_scope: {exc.errors()[0]['msg']}",
            ) from exc
        try:
            validate_scope_capabilities(canonical, get_knowledge_capabilities(app_config, extensions=extensions))
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        if canonical["mode"] == "selected":
            knowledge_base = getattr(app_config, "knowledge_base", None)
            if not getattr(knowledge_base, "scope_selection_enabled", False):
                raise HTTPException(
                    status_code=403,
                    detail="Knowledge scope selection is disabled",
                )
            if authorized_dataset_ids is None:
                raise HTTPException(
                    status_code=403,
                    detail="Knowledge dataset visibility could not be verified",
                )
            if any(dataset_id not in authorized_dataset_ids for dataset_id in canonical["dataset_ids"]):
                raise HTTPException(
                    status_code=403,
                    detail="One or more requested knowledge datasets are not accessible",
                )
    elif scoped_indexes and not recovery:
        raise HTTPException(status_code=422, detail="knowledge_scope must be an object")

    if target_index is not None:
        messages[target_index] = _replace_scope(messages[target_index], canonical)
    return execution_scope(canonical) if canonical is not None else None
