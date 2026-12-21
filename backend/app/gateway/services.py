"""Run lifecycle service layer.

Centralizes the business logic for creating runs, formatting SSE
frames, and consuming stream bridge events.  Router modules
(``thread_runs``, ``runs``) are thin HTTP handlers that delegate here.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import logging
import re
import threading
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import ExitStack, asynccontextmanager
from types import SimpleNamespace
from typing import Any

from deerflow_extension_api import PROVENANCE_KEYS
from fastapi import HTTPException, Request
from langchain_core.messages import BaseMessage, HumanMessage
from langchain_core.messages.utils import convert_to_messages
from langgraph.types import Command

# Canonical (Resource-catalog) bootstrap for in-run agent creation. The gateway
# composition owns the enterprise behavior, so the wrap is installed once at
# import — before any lead-agent graph can be assembled in this process.
from app.agentplatform.agent_bootstrap import (
    install as _install_canonical_agent_bootstrap,
)
from app.agentplatform.resources.canonical_sandbox import (
    install_run_skill_view_resolver as _install_run_skill_view_resolver,
)
from app.gateway.auth_disabled import AUTH_SOURCE_INTERNAL
from app.gateway.authz import _cached_rbac_identity
from app.gateway.deps import (
    get_checkpointer,
    get_local_provider,
    get_run_context,
    get_run_manager,
    get_stream_bridge,
)
from app.gateway.internal_auth import (
    INTERNAL_OWNER_USER_ID_HEADER_NAME,
    INTERNAL_SYSTEM_ROLE,
    get_internal_user,
    get_trusted_internal_owner_user_id,
)
from app.gateway.utils import sanitize_log_param
from app.mcp_tasks.errors import PermanentNotificationError
from deerflow.agents.human_input import read_human_input_response
from deerflow.agents.middlewares.dynamic_context_middleware import (
    _DYNAMIC_CONTEXT_REMINDER_KEY,
    _REMINDER_DATE_KEY,
)
from deerflow.agents.middlewares.input_sanitization_middleware import (
    frame_untrusted_text,
)
from deerflow.agents.middlewares.message_utils import _SUMMARY_MESSAGE_NAME
from deerflow.agents.middlewares.tool_receipt import (
    TOOL_RECEIPT_KEY,
    TOOL_RECEIPT_LEDGER_KEY,
)
from deerflow.agents.middlewares.tool_transform_meta import TOOL_TRANSFORMS_KEY
from deerflow.agents.middlewares.view_image_middleware import (
    _IMAGE_CONTEXT_MESSAGE_MARKER_KEY,
)
from deerflow.config import get_app_config
from deerflow.config.database_config import resolve_checkpoint_graph_cache_max
from deerflow.projects.context import PROJECT_CONTEXT_MESSAGE_MARKER, resolve_project_context
from deerflow.runtime import (
    END_SENTINEL,
    HEARTBEAT_SENTINEL,
    ORPHAN_RECOVERY_STOP_REASON,
    CheckpointStateAccessor,
    ConflictError,
    DisconnectMode,
    RunContext,
    RunManager,
    RunRecord,
    RunStatus,
    StreamBridge,
    StreamGap,
    ThreadOperationKind,
    UnsupportedStrategyError,
    build_state_mutation_graph,
    run_agent,
)
from deerflow.runtime.checkpoint_mode import (
    CheckpointModeMismatchError,
    checkpoint_tuple_uses_delta,
    inject_checkpoint_mode,
)
from deerflow.runtime.checkpoint_state import graph_state_schema
from deerflow.runtime.context_keys import PROJECT_CONTEXT_KEY
from deerflow.runtime.events.message_identity import MESSAGE_SEQ_KEY
from deerflow.runtime.goal import goal_thread_lock
from deerflow.runtime.journal import build_checkpoint_history_seed_events
from deerflow.runtime.keyed_lock import KeyedLockTable
from deerflow.runtime.runs.naming import resolve_root_run_name
from deerflow.runtime.secret_context import (
    LegacyRunMetadataSecretError,
    redact_config_secrets,
    validate_run_metadata_secrets,
)
from deerflow.runtime.user_context import reset_current_user, set_current_user
from deerflow.sandbox.lease import SANDBOX_SERVER_OWNED_CONTEXT_KEYS
from deerflow.subagents.status_contract import (
    SUBAGENT_ACCEPTANCE_VERDICT_KEY,
    SUBAGENT_RECEIPT_VERDICT_KEY,
    SUBAGENT_TOOL_RECEIPTS_KEY,
)
from deerflow.trace_context import (
    DEERFLOW_TRACE_METADATA_KEY,
    ensure_trace_context,
    ensure_trace_id,
)
from deerflow.utils.assembly_io import run_assembly
from deerflow.utils.messages import ORIGINAL_USER_CONTENT_KEY, UNTRUSTED_INPUT_KEY
from deerflow.utils.thread_id import validate_thread_id

_ACTIVE_CODE_PACKAGE_METADATA_KEY = "deerflow_code_package_id"

_install_canonical_agent_bootstrap()
# Canonical runs key their sandboxes on a run-scoped identity; teach the
# runtime's local provider to mount the run's frozen read-only skill view.
_install_run_skill_view_resolver()

logger = logging.getLogger(__name__)


@asynccontextmanager
async def reserve_checkpoint_write(
    request: Request,
    thread_id: str,
    *,
    user_id: str | None = None,
) -> AsyncIterator[None]:
    """Serialize an out-of-run checkpoint writer against thread operations."""
    run_manager = get_run_manager(request)
    async with goal_thread_lock(thread_id):
        async with run_manager.reserve_thread_operation(
            thread_id,
            kind=ThreadOperationKind.checkpoint_write,
            user_id=user_id,
        ):
            yield


_THREAD_METADATA_SETUP_TIMEOUT_SECONDS = 5.0
_SERVER_OWNED_MESSAGE_METADATA_KEYS = (
    frozenset(
        {
            _DYNAMIC_CONTEXT_REMINDER_KEY,
            _REMINDER_DATE_KEY,
            _IMAGE_CONTEXT_MESSAGE_MARKER_KEY,
            TOOL_RECEIPT_KEY,
            TOOL_RECEIPT_LEDGER_KEY,
            TOOL_TRANSFORMS_KEY,
            # Attached when a values frame is serialized, for display ordering only.
            # A replayed message carrying it back would write a thread-scoped seq
            # into the checkpoint, which a fork then re-seeds and reassigns (#4380).
            MESSAGE_SEQ_KEY,
            # The transient project-context request message marker (spec §12):
            # a client-supplied copy must never survive into a run, where the
            # renderer would treat the message as its own.
            PROJECT_CONTEXT_MESSAGE_MARKER,
            SUBAGENT_TOOL_RECEIPTS_KEY,
            SUBAGENT_RECEIPT_VERDICT_KEY,
            SUBAGENT_ACCEPTANCE_VERDICT_KEY,
            UNTRUSTED_INPUT_KEY,
        }
    )
    | PROVENANCE_KEYS
)


def prompt_template_hash(prompt_template: str) -> str:
    """Return the stable content hash stored with a Task Chip selection."""
    return hashlib.sha256(prompt_template.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# SSE formatting
# ---------------------------------------------------------------------------


def format_sse(event: str, data: Any, *, event_id: str | None = None) -> str:
    """Format a single SSE frame.

    Field order: ``event:`` -> ``data:`` -> ``id:`` (optional) -> blank line.
    This matches the LangGraph Platform wire format consumed by the
    ``useStream`` React hook and the Python ``langgraph-sdk`` SSE decoder.
    """
    payload = json.dumps(data, default=str, ensure_ascii=False)
    parts = [f"event: {event}", f"data: {payload}"]
    if event_id:
        parts.append(f"id: {event_id}")
    parts.append("")
    parts.append("")
    return "\n".join(parts)


_TERMINAL_RUN_STATUSES = {
    RunStatus.success,
    RunStatus.error,
    RunStatus.timeout,
    RunStatus.interrupted,
}


def _run_is_terminal(record: RunRecord) -> bool:
    return record.status in _TERMINAL_RUN_STATUSES


def _consume_task_result(task: asyncio.Task) -> None:
    """Retrieve a detached task's exception without propagating cancellation."""
    if not task.cancelled():
        task.exception()


def _log_thread_metadata_task_result(task: asyncio.Task, *, thread_id: str) -> None:
    """Log detached metadata setup failures while ignoring cancellation."""
    if task.cancelled():
        return
    try:
        task.result()
    except asyncio.CancelledError:
        return
    except Exception:
        logger.warning(
            "Failed to ensure thread_meta for %s after worker detached (non-fatal)",
            sanitize_log_param(thread_id),
            exc_info=True,
        )


# ---------------------------------------------------------------------------
# Input / config helpers
# ---------------------------------------------------------------------------


def normalize_stream_modes(raw: list[str] | str | None) -> list[str]:
    """Normalize the stream_mode parameter to a list.

    Default matches what ``useStream`` expects: values + messages-tuple.
    """
    if raw is None:
        return ["values"]
    modes = [raw] if isinstance(raw, str) else (raw if raw else ["values"])
    supported = {"values", "messages-tuple", "updates", "custom"}
    unsupported = [mode for mode in modes if mode not in supported]
    if unsupported:
        raise ValueError(f"Unsupported stream mode: {unsupported[0]}")
    return modes


def _skips_input_guardrail(additional_kwargs: dict[str, Any], name: Any) -> bool:
    """Whether these markers would make ``InputSanitizationMiddleware`` skip a message.

    Mirrors ``is_genuine_user_message`` exactly, truthiness included: a
    ``summary`` name, or a truthy ``hide_from_ui`` without a valid human-input
    reply. Keying off key presence instead would mark ``hide_from_ui: False``,
    which never skipped the guardrail and so needs no mark.
    """
    if name == _SUMMARY_MESSAGE_NAME:
        return True
    return bool(additional_kwargs.get("hide_from_ui")) and read_human_input_response(additional_kwargs) is None


def _mark_untrusted_framework_markers(additional_kwargs: dict[str, Any], name: Any) -> dict[str, Any]:
    """Mark a caller's message whose markers would skip the input guardrail.

    ``is_genuine_user_message`` reads ``hide_from_ui`` and a human
    ``name="summary"`` as proof the framework wrote the message, and the guardrail
    skips those — so a caller able to set either one placed raw
    ``<system-reminder>`` text outside the user-input boundary markers, which the
    lead-agent prompt declares trusted internal framework data.

    The markers are deliberately *kept*. ``hide_from_ui`` has a second,
    legitimate role: three frontend senders (quoted conversation context, sidecar
    context, the agent save command) set it purely to keep a context message out
    of the transcript, carry no ``human_input_response``, and are hidden by
    nothing else — removing it would render all three as chat bubbles. Only the
    guardrail-skipping role is a vulnerability, so the two are separated here
    instead: the message stays hidden, and ``requires_input_sanitization`` reads
    this mark and sanitizes it anyway. Marking rather than removing also keeps
    this boundary from silently changing behaviour that reads the marker for
    presentation, persistence, or memory filtering.

    HumanInputCard replies need no mark: a valid ``human_input_response`` already
    makes them genuine, so they are sanitized on that path.
    """
    if not _skips_input_guardrail(additional_kwargs, name):
        return additional_kwargs
    return {**additional_kwargs, UNTRUSTED_INPUT_KEY: True}


def _is_human_message_like(message: Any) -> bool:
    """Whether *message* is the human role ``is_genuine_user_message`` acts on.

    Only that role reads ``name`` as a framework marker, and ``name`` on a
    ToolMessage is the tool's own name — reserving it there would rename tools.

    Matched by ``isinstance``, exactly as the predicate this defends does: a
    ``HumanMessageChunk`` is a ``HumanMessage`` whose ``type`` is not ``"human"``,
    so a ``type``-based check would leave that subclass's marker settable.
    """
    if isinstance(message, BaseMessage):
        return isinstance(message, HumanMessage)
    if isinstance(message, dict):
        return (message.get("type") or message.get("role")) in {"human", "user"}
    return False


def _strip_external_message_metadata(message: Any) -> Any:
    """Remove server-owned metadata from an untrusted input message.

    Also stamps ``untrusted_input`` on a human message whose caller-owned markers
    would skip the input guardrail — see ``_mark_untrusted_framework_markers``.
    The stamp is applied after the strip loop, so a caller cannot preset it.
    """
    if not isinstance(message, BaseMessage):
        return message
    additional_kwargs = dict(message.additional_kwargs)
    additional_kwargs.pop(ORIGINAL_USER_CONTENT_KEY, None)
    additional_kwargs.pop(MESSAGE_SEQ_KEY, None)
    for key in _SERVER_OWNED_MESSAGE_METADATA_KEYS:
        additional_kwargs.pop(key, None)
    if _is_human_message_like(message):
        additional_kwargs = _mark_untrusted_framework_markers(additional_kwargs, message.name)
    if additional_kwargs == message.additional_kwargs:
        return message
    return message.model_copy(update={"additional_kwargs": additional_kwargs})


def _strip_external_metadata_from_message_like(item: Any) -> Any:
    """Strip server-owned keys from a message, in object or raw-dict form, and
    stamp ``untrusted_input`` where a caller's markers would skip the guardrail.

    Callers reach the checkpoint by two different routes and the message is a
    ``BaseMessage`` on one and a plain dict on the other, so both shapes have
    to be handled here rather than coercing — coercion would change what the
    caller asked to be written.
    """
    if isinstance(item, BaseMessage):
        return _strip_external_message_metadata(item)
    if not isinstance(item, dict):
        return item
    # A missing (or non-dict) ``additional_kwargs`` is the most natural request
    # shape, and it still needs the mark: the messages reducer coerces the dict
    # with ``convert_to_messages``, which supplies ``additional_kwargs={}``, so an
    # unmarked ``name="summary"`` would reach the model on the guardrail's
    # genuine-user fallback. Treat it as empty for both steps rather than
    # returning early.
    source_kwargs = item.get("additional_kwargs")
    source_kwargs = source_kwargs if isinstance(source_kwargs, dict) else {}
    additional_kwargs = {key: value for key, value in source_kwargs.items() if key not in _SERVER_OWNED_MESSAGE_METADATA_KEYS and key != ORIGINAL_USER_CONTENT_KEY}
    if _is_human_message_like(item):
        additional_kwargs = _mark_untrusted_framework_markers(additional_kwargs, item.get("name"))
    if additional_kwargs == source_kwargs:
        # Nothing to change — including the ordinary key-omitted message, which
        # must not gain an empty dict just by passing through here.
        return item
    return {**item, "additional_kwargs": additional_kwargs}


#: Server-owned verdict keys on a delegation-ledger entry: runtime-stamped
#: execution evidence (citation verdict PR2, acceptance checklist PR4) that a
#: caller must never supply.
_SERVER_OWNED_DELEGATION_VERDICT_KEYS = frozenset({"receipt_verdict", "acceptance_verdict"})


def _strip_external_delegation_verdict(entry: Any) -> Any:
    if isinstance(entry, dict):
        return {key: value for key, value in entry.items() if key not in {"receipt_verdict", "acceptance_verdict"}}
    return entry


def strip_server_owned_state_metadata(values: Mapping[str, Any]) -> dict[str, Any]:
    """Remove server-owned message metadata from caller-supplied state values,
    and mark messages whose caller-owned markers would skip the input guardrail.

    ``normalize_input`` does this for the run path. The thread-state mutation
    route writes its values straight into a checkpoint, so without the same
    treatment an authenticated client can persist forged provenance and
    transform trails — and those keys exist precisely so a later reader can
    treat them as facts about what the host did.

    Every channel is walked, not just ``messages``: middleware-contributed
    channels can carry messages too, and popping a key that was never there
    costs nothing.
    """
    stripped: dict[str, Any] = {}
    for channel, value in values.items():
        if channel == "delegations" and isinstance(value, list):
            stripped[channel] = [_strip_external_delegation_verdict(item) for item in value]
        elif isinstance(value, list):
            stripped[channel] = [_strip_external_metadata_from_message_like(item) for item in value]
        else:
            stripped[channel] = _strip_external_metadata_from_message_like(value)
    return stripped


def normalize_input(raw_input: dict[str, Any] | None, *, trusted_internal: bool = False) -> dict[str, Any]:
    """Convert LangGraph Platform input format to LangChain state dict.

    Delegates dict→message coercion to ``langchain_core.messages.utils.convert_to_messages``
    so that ``additional_kwargs`` (e.g. uploaded-file metadata — gh #3132), ``id``,
    ``name``, and non-human roles (ai/system/tool) survive unchanged.  An earlier
    hand-rolled version only forwarded ``content`` and collapsed every role to
    ``HumanMessage``, which silently stripped frontend-supplied attachments.

    Malformed message dicts (missing ``role``/``type``/``content``, unsupported
    role, etc.) raise ``HTTPException(400)`` with the offending index, instead
    of bubbling up as a 500.  The gateway is a system boundary, so per-entry
    validation errors are the right shape for clients to retry against.

    ``original_user_content``, dynamic-context reminder markers, the
    transient view-image context marker, tool receipts, delegated receipt
    metadata/verdicts, and ``untrusted_input`` are server-owned. External callers
    cannot supply them; trusted internal channel calls may preserve metadata they
    added before invoking this boundary. The same applies to the ``delegations``
    channel: a caller-supplied ledger entry's ``receipt_verdict`` is a forgery and
    is stripped before the graph runs.

    ``hide_from_ui`` and a human ``summary`` name are the exception: they stay
    caller-owned and are deliberately preserved, because ``hide_from_ui`` is also
    how three frontend senders (quoted conversation context, sidecar context, the
    agent save command) keep a context message out of the transcript, and nothing
    else hides those. What they must not do is tell
    ``is_genuine_user_message`` the framework authored the message, which would
    skip input sanitization — so a caller's message carrying either marker is
    stamped with ``untrusted_input`` instead, and
    ``requires_input_sanitization`` sanitizes it anyway. That key is stripped
    first, so a caller can neither forge nor clear it. HumanInputCard replies need
    no stamp: a valid ``human_input_response`` already makes them genuine.
    """
    if raw_input is None:
        return {}
    messages = raw_input.get("messages")
    if messages and isinstance(messages, list):
        converted: list[Any] = []
        for index, msg in enumerate(messages):
            if isinstance(msg, BaseMessage):
                converted.append(msg)
            elif isinstance(msg, dict):
                try:
                    converted.extend(convert_to_messages([msg]))
                except (ValueError, TypeError, NotImplementedError) as exc:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid message at input.messages[{index}]: {exc}",
                    ) from exc
            else:
                converted.append(msg)
        if not trusted_internal:
            converted = [_strip_external_message_metadata(message) for message in converted]
        result = {**raw_input, "messages": converted}
    else:
        result = raw_input
    if not trusted_internal and isinstance(result.get("delegations"), list):
        result = {
            **result,
            "delegations": [_strip_external_delegation_verdict(item) for item in result["delegations"]],
        }
    return result


def validate_evidence_selection(code_package_id: str | None) -> str | None:
    """Validate the optional Thread-private Code Evidence Package.

    The evidence mode is no longer a caller input: it is derived by the
    fault-zeroing intake (always ``hybrid`` for a run that continues), so
    this seam only normalizes the package identity.
    """

    return str(code_package_id) if code_package_id else None


_DEFAULT_ASSISTANT_ID = "lead_agent"


# Whitelist of run-context keys that the langgraph-compat layer forwards from
# ``body.context`` into the run config. ``config["context"]`` exists in
# LangGraph >=0.6, but these values must be written to both ``configurable``
# (for legacy ``_get_runtime_config`` consumers) and ``context`` because
# LangGraph >=1.1.9 no longer makes ``ToolRuntime.context`` fall back to
# ``configurable`` for consumers like ``setup_agent``.
_CONTEXT_CONFIGURABLE_KEYS: frozenset[str] = frozenset(
    {
        "model_name",
        "mode",
        "thinking_enabled",
        "reasoning_effort",
        "is_plan_mode",
        "subagent_enabled",
        "max_concurrent_subagents",
        "max_total_subagents",
        "agent_name",
        "agent_resource_id",
        "is_bootstrap",
        "skill_name",
        "skill_resource_id",
        "skill_names",
        "evidence_mode",
        "code_package_id",
        "code_evidence_source",
        "code_evidence_manifest",
    }
)

_CONTEXT_INTERNAL_CALLER_KEYS: frozenset[str] = frozenset({"non_interactive"})
# Server-owned authorization and sandbox lifecycle identity fields. These must
# never be accepted from client-supplied ``body.config.context`` or
# ``body.config.configurable``. They
# are either produced by Gateway auth state, admitted from a separately
# authenticated internal request channel, or reserved for LangGraph Server.
#   ``is_internal``             — derived from ``request.state.auth_source``
#   ``authz_attributes``        — Phase 1A has no Gateway-side producer; cleared.
#   ``channel_user_id``         — accepted only from trusted internal context.
#   ``langgraph_auth_user*``    — populated only by LangGraph Server auth.
#   ``sandbox_*_id``           — created only inside the run/subagent lifecycle.
_SERVER_OWNED_RUNTIME_CONTEXT_KEYS: frozenset[str] = (
    frozenset(
        {
            "is_internal",
            "authz_attributes",
            "channel_user_id",
            "is_subagent",
            "agent_id",
            "__run_loop_detection_recorder",
            "__run_tool_promotion_recorder",
            "__run_tool_progress_recorder",
            "langgraph_auth_user",
            "langgraph_auth_user_id",
            # Server-owned pinned project snapshot (spec §7.1): resolved once
            # at admission from threads_meta; a client-supplied value must
            # never survive in either run-config section.
            PROJECT_CONTEXT_KEY,
        }
    )
    | SANDBOX_SERVER_OWNED_CONTEXT_KEYS
)

# Keys forwarded from ``body.context`` into ``config['context']`` ONLY (the
# runtime context that becomes ``ToolRuntime.context`` / ``runtime.context``),
# never into ``config['configurable']``. These are read by tools and
# middlewares from ``runtime.context`` and have no reason to live in
# ``configurable`` — and ``configurable`` is persisted in checkpoints, so
# keeping secrets like ``github_token`` out of it avoids writing a
# short-lived installation token into the checkpoint store.
#
#   ``github_token``         — App installation token minted by the GitHub
#                              channel; the bash tool exposes it as
#                              ``GH_TOKEN``/``GITHUB_TOKEN`` so ``gh`` and
#                              ``git`` push as the bot, not the host user.
#   ``disable_clarification`` — set for non-interactive channels (GitHub
#                              webhooks) so ClarificationMiddleware proceeds
#                              instead of dead-ending the run.
#
# Both are produced server-side by the channel run policies
# (``ChannelManager._apply_channel_policy`` and ``app.gateway.github.run_policy``),
# which reach the Gateway over the internally-authenticated request channel, so
# they are internal-only as well — see :data:`_INTERNAL_ONLY_CONTEXT_KEYS`.
_CONTEXT_RUNTIME_ONLY_KEYS: frozenset[str] = frozenset({"github_token", "disable_clarification"})

# Every run-context key an external client may never supply, in either section.
# The two sets differ only in *where* a legitimate internal caller's value lands
# (both sections vs. ``context`` alone); their trust requirement is identical.
#
# ``disable_clarification`` is not a milder cousin of ``non_interactive``:
# ``ClarificationMiddleware`` answers every clarification — ``risk_confirmation``
# included — with "proceed without asking" instead of interrupting, and
# ``SandboxMiddleware`` reads the two keys as the same non-interactive signal.
# Accepting it from a client therefore reproduces the effect the
# ``non_interactive`` gate exists to prevent. ``github_token`` is a live
# credential that ``bash`` exports as ``GH_TOKEN``/``GITHUB_TOKEN``, and a copy
# smuggled through ``body.config['configurable']`` would be written to the
# checkpoint store.
_INTERNAL_ONLY_CONTEXT_KEYS: frozenset[str] = _CONTEXT_INTERNAL_CALLER_KEYS | _CONTEXT_RUNTIME_ONLY_KEYS | _SERVER_OWNED_RUNTIME_CONTEXT_KEYS


def merge_run_context_overrides(
    config: dict[str, Any],
    context: Mapping[str, Any] | None,
    *,
    internal: bool = False,
) -> None:
    """Merge whitelisted keys from ``body.context`` into both ``config['configurable']``
    and ``config['context']`` so they are visible to legacy configurable readers and
    to LangGraph ``ToolRuntime.context`` consumers (e.g. the ``setup_agent`` tool —
    see issue #2677).

    ``user_id`` is intentionally propagated into ``config['context']`` in addition to
    the whitelisted keys, so non-web callers (e.g. IM channels) that supply identity in
    ``body.context`` keep it on ``ToolRuntime.context``. It is merged with
    ``setdefault`` so a server-authenticated id stamped by
    :func:`inject_authenticated_user_context` always wins over the client-supplied one.

    :data:`_CONTEXT_INTERNAL_CALLER_KEYS` are also forwarded when ``internal``
    is True; for non-internal callers those keys are dropped from client requests
    by :func:`strip_internal_context_keys`.

    A second set of keys (``_CONTEXT_RUNTIME_ONLY_KEYS`` — e.g. ``github_token``,
    ``disable_clarification``) is likewise forwarded only when ``internal`` is True,
    and then into ``config['context']`` only, never ``configurable``. These are
    secrets / runtime flags read by tools and middlewares from ``runtime.context``;
    keeping them out of ``configurable`` avoids persisting a short-lived token in the
    checkpoint store.
    """
    if not context:
        return
    configurable = config.setdefault("configurable", {})
    runtime_context = config.setdefault("context", {})
    keys = _CONTEXT_CONFIGURABLE_KEYS | _CONTEXT_INTERNAL_CALLER_KEYS if internal else _CONTEXT_CONFIGURABLE_KEYS
    for key in keys:
        if key in context:
            if isinstance(configurable, dict):
                configurable.setdefault(key, context[key])
            if isinstance(runtime_context, dict):
                runtime_context.setdefault(key, context[key])
    # Context-only keys (secrets / runtime flags) land in ``config['context']``
    # only — never ``configurable`` (which is persisted in checkpoints) — and only
    # for internal callers, the sole legitimate producers.
    if internal:
        for key in _CONTEXT_RUNTIME_ONLY_KEYS:
            if key in context and isinstance(runtime_context, dict):
                runtime_context.setdefault(key, context[key])
    if "user_id" in context and isinstance(runtime_context, dict):
        runtime_context.setdefault("user_id", context["user_id"])
    if internal and "channel_user_id" in context and isinstance(runtime_context, dict):
        runtime_context.setdefault("channel_user_id", context["channel_user_id"])


def strip_internal_context_keys(config: dict[str, Any]) -> None:
    """Remove internal-only execution flags from client-supplied config.

    Gating :func:`merge_run_context_overrides` is not enough on its own:
    ``build_run_config`` copies a client-supplied ``body.config['context']`` /
    ``body.config['configurable']`` verbatim, so the same keys must be scrubbed
    from both sections after the config is assembled.
    """
    for section in ("context", "configurable"):
        value = config.get(section)
        if isinstance(value, dict):
            for key in _INTERNAL_ONLY_CONTEXT_KEYS:
                value.pop(key, None)


def inject_authenticated_user_context(
    config: dict[str, Any],
    request: Request,
    *,
    internal_owner_user: Any | None = None,
    request_context: Mapping[str, Any] | None = None,
) -> None:
    """Stamp the authenticated user into the run context for background tools.

    Tool execution may happen after the request handler has returned, so tools
    that persist user-scoped files should not rely only on ambient ContextVars.
    The value comes from server-side auth state, never from client context.
    """

    runtime_context = config.setdefault("context", {})
    if not isinstance(runtime_context, dict):
        raise TypeError("run context must be a mapping")
    for key in _SERVER_OWNED_RUNTIME_CONTEXT_KEYS:
        runtime_context.pop(key, None)
    configurable = config.get("configurable")
    if isinstance(configurable, dict):
        for key in _SERVER_OWNED_RUNTIME_CONTEXT_KEYS:
            configurable.pop(key, None)

    auth_source = getattr(getattr(request, "state", None), "auth_source", None)
    # ``user_id`` is server-owned for EXTERNAL callers: a client-forged value
    # must never survive into either section. It is restamped below from the
    # authenticated request user; internal callers (IM channels, scheduler)
    # supply their end user's identity legitimately and keep it (PR #3294).
    ext_user = getattr(getattr(request, "state", None), "user", None)
    if auth_source != AUTH_SOURCE_INTERNAL and getattr(ext_user, "system_role", None) != INTERNAL_SYSTEM_ROLE:
        runtime_context.pop("user_id", None)
        if isinstance(configurable, dict):
            configurable.pop("user_id", None)
    runtime_context["is_internal"] = auth_source == AUTH_SOURCE_INTERNAL
    if auth_source == AUTH_SOURCE_INTERNAL and request_context is not None:
        channel_user_id = request_context.get("channel_user_id")
        if channel_user_id is not None:
            runtime_context["channel_user_id"] = channel_user_id

    user = internal_owner_user or getattr(request.state, "user", None)
    user_id = getattr(user, "id", None)
    if user_id is None:
        runtime_context.pop("user_id", None)
        if isinstance(configurable, dict):
            configurable.pop("user_id", None)
        return

    if internal_owner_user is None and getattr(user, "system_role", None) == INTERNAL_SYSTEM_ROLE:
        runtime_context.pop("user_role", None)
        runtime_context.pop("oauth_provider", None)
        runtime_context.pop("oauth_id", None)
        return

    runtime_context["user_id"] = str(user_id)
    # The platform identity cache is the only role source. The middleware (or
    # _authenticate) resolves users_ext before handlers run, so the cache is
    # always present here for session/PAT callers; when it is absent (direct
    # embedded calls) the role is omitted rather than falling back to the
    # legacy auth-table value, which would silently re-escalate a downgraded
    # or unprovisioned account.
    cached_identity = getattr(getattr(request, "state", None), "_ideer_rbac_user", None)
    resolved_role = cached_identity.get("role") if isinstance(cached_identity, dict) else None
    # Direct embedded callers and focused contract tests do not pass the
    # middleware's RBAC cache. Preserve the authenticated user's role there;
    # requests that went through middleware always use the server-resolved
    # cache above.
    if resolved_role is None and cached_identity is None and auth_source is None:
        resolved_role = getattr(user, "system_role", None)
    if resolved_role is None and internal_owner_user is not None:
        resolved_role = getattr(internal_owner_user, "system_role", None)
    if resolved_role is not None:
        runtime_context["user_role"] = resolved_role
    runtime_context["oauth_provider"] = getattr(user, "oauth_provider", None)
    runtime_context["oauth_id"] = getattr(user, "oauth_id", None)
    department_id = cached_identity.get("department_id") if isinstance(cached_identity, dict) else None
    if department_id is not None:
        runtime_context["authz_attributes"] = {"department_id": str(department_id)}


async def resolve_trusted_internal_owner_for_attribution(request: Request, owner_user_id: str | None) -> Any | None:
    if not owner_user_id:
        return None
    user = getattr(request.state, "user", None)
    if getattr(user, "system_role", None) != INTERNAL_SYSTEM_ROLE:
        return None
    try:
        return await get_local_provider().get_user(owner_user_id)
    except Exception:
        logger.exception(
            "Failed to resolve trusted internal owner %s",
            sanitize_log_param(owner_user_id),
        )
        return None


def resolve_agent_factory(assistant_id: str | None):
    """Resolve the agent factory callable from config.

    Custom agents are implemented as ``lead_agent`` + an ``agent_name``
    injected into ``configurable`` or ``context`` — see
    :func:`build_run_config`.  All ``assistant_id`` values therefore map to the
    same factory; the routing happens inside ``make_lead_agent`` when it reads
    ``cfg["agent_name"]``.
    """
    from deerflow.agents.lead_agent.agent import assemble_lead_agent

    return assemble_lead_agent


def _canonical_assistant_id(assistant_id: str | None) -> str | None:
    if not assistant_id or assistant_id == _DEFAULT_ASSISTANT_ID:
        return None
    try:
        return str(uuid.UUID(assistant_id))
    except ValueError:
        return None


# Lead-agent recursion budget bounds. The Gateway must NOT trust a
# client-supplied ``recursion_limit`` verbatim: an arbitrarily large value lets
# a single run execute unbounded LangGraph super-steps (each at least one LLM
# call), enabling runaway API cost / DoS. ``_DEFAULT_RECURSION_LIMIT`` is the
# fallback when app config cannot be loaded; the normal server default and hard
# ceiling are configurable via ``AppConfig.recursion_limit`` and
# ``AppConfig.max_recursion_limit``.
_DEFAULT_RECURSION_LIMIT = 100
_DEFAULT_MAX_RECURSION_LIMIT = 1000


def _resolve_gateway_recursion_limits() -> tuple[int, int]:
    """Resolve the run default and ceiling from one hot-reloaded snapshot."""
    try:
        app_config = get_app_config()
        raw = app_config.recursion_limit
        max_limit = app_config.max_recursion_limit
        if raw > max_limit:
            logger.warning(
                "recursion_limit %d exceeds max_recursion_limit %d; clamped to %d for Gateway runs",
                raw,
                max_limit,
                max_limit,
            )
        return min(raw, max_limit), max_limit
    except Exception:
        logger.warning(
            "failed to load app config; falling back to recursion_limit=%d and max_recursion_limit=%d for Gateway runs",
            _DEFAULT_RECURSION_LIMIT,
            _DEFAULT_MAX_RECURSION_LIMIT,
        )
        return _DEFAULT_RECURSION_LIMIT, _DEFAULT_MAX_RECURSION_LIMIT


def _resolve_max_recursion_limit() -> int:
    """Resolve the clamp ceiling from ``AppConfig.max_recursion_limit``.

    Falls back to ``_DEFAULT_MAX_RECURSION_LIMIT`` when the app config cannot be
    loaded (e.g. no ``config.yaml`` in a bare unit-test environment) so that the
    clamp still applies rather than crashing the run-config assembly.
    """
    try:
        return get_app_config().max_recursion_limit
    except Exception:
        return _DEFAULT_MAX_RECURSION_LIMIT


async def _canonical_selection_metadata(
    run_id: str,
    agent_resource_id: str,
    body_context: Mapping[str, Any],
) -> dict[str, Any]:
    """Return immutable resource identities alongside user-facing entry labels."""
    from sqlalchemy import select

    from app.agentplatform.resource_models import (
        Resource,
        ResourceVersion,
        RunResourceSnapshot,
    )
    from deerflow.persistence.engine import get_session_factory

    session_factory = get_session_factory()
    if session_factory is None:
        return {}
    async with session_factory() as session:
        rows = list(
            (
                await session.execute(
                    select(Resource, ResourceVersion, RunResourceSnapshot)
                    .join(
                        RunResourceSnapshot,
                        RunResourceSnapshot.resource_id == Resource.id,
                    )
                    .outerjoin(
                        ResourceVersion,
                        (ResourceVersion.resource_id == Resource.id) & (ResourceVersion.version == RunResourceSnapshot.version),
                    )
                    .where(RunResourceSnapshot.run_id == run_id)
                )
            ).all()
        )
    by_id = {resource.id: (resource, version, snapshot) for resource, version, snapshot in rows}
    agent, agent_version, agent_snapshot = by_id.get(agent_resource_id, (None, None, None))
    if agent is None or (agent_version is None and agent_snapshot is None):
        return {}
    selected_skill = body_context.get("skill_resource_id") or body_context.get("skill_name")
    skill_entry = None
    if selected_skill:
        for resource, version, snapshot in by_id.values():
            if resource.type == "skill" and (resource.id == selected_skill or resource.slug == selected_skill):
                if version is None and snapshot is None:
                    continue
                skill_entry = {
                    "resource_id": resource.id,
                    "display_name": resource.display_name,
                    "slug": resource.slug,
                    "version": version.version if version is not None else snapshot.version,
                    "content_hash": (version.content_hash if version is not None else snapshot.content_hash),
                }
                break
    agent_version_number = agent_version.version if agent_version is not None else agent_snapshot.version
    agent_content_hash = agent_version.content_hash if agent_version is not None else agent_snapshot.content_hash
    selection: dict[str, Any] = {
        "agent": {
            "resource_id": agent.id,
            "display_name": agent.display_name,
            "slug": agent.slug,
            "version": agent_version_number,
            "content_hash": agent_content_hash,
        },
        "resolved_skill_ids": sorted(resource.id for resource, _version, _snapshot in by_id.values() if resource.type == "skill"),
        "resource_snapshots": [
            {
                "resource_id": snapshot.resource_id,
                "version": snapshot.version,
                "content_hash": snapshot.content_hash,
                "selection_role": snapshot.selection_role,
                **(
                    {
                        "knowledge_revision_id": snapshot.knowledge_revision_id,
                        "knowledge_revision_no": snapshot.knowledge_revision_no,
                        "knowledge_manifest_hash": snapshot.manifest_hash,
                    }
                    if snapshot.knowledge_revision_id
                    else {}
                ),
            }
            for _resource, _version, snapshot in rows
        ],
        "policy_revision": str(max(snapshot.authz_revision for _resource, _version, snapshot in rows)),
    }
    if skill_entry is not None:
        selection["preferred_skill"] = skill_entry
    for key in (
        "scenario_id",
        "agent_label",
        "task_id",
        "task_label",
        "prompt_template",
    ):
        if key in body_context:
            selection[key] = body_context[key]
    task_id = body_context.get("task_id")
    if isinstance(task_id, str):
        selection["prompt_template_id"] = task_id
    prompt_template = body_context.get("prompt_template")
    if isinstance(prompt_template, str):
        selection["prompt_template_hash"] = prompt_template_hash(prompt_template)
    return {"selection_snapshot": selection}


async def _discard_canonical_run_snapshot(run_id: str) -> None:
    """Compensate a prepared snapshot when Run creation is rejected.

    Deletes the run's snapshot rows (when a session factory is configured)
    and discards the prepared run-skill view plus any of its staging
    directories. File cleanup runs even without a session factory, and every
    step is isolated: a compensation failure is logged, never raised, so it
    cannot mask the original rejection error.
    """

    from sqlalchemy import delete

    from app.agentplatform.resource_models import RunResourceSnapshot
    from deerflow.persistence.engine import get_session_factory

    try:
        session_factory = get_session_factory()
    except Exception:
        logger.warning("Failed to resolve session factory while discarding snapshot for run %s (non-fatal)", run_id, exc_info=True)
        session_factory = None
    if session_factory is not None:
        try:
            async with session_factory() as session:
                await session.execute(delete(RunResourceSnapshot).where(RunResourceSnapshot.run_id == run_id))
                await session.commit()
        except Exception:
            logger.warning("Failed to discard canonical run snapshot rows for run %s (non-fatal)", run_id, exc_info=True)
    try:
        await _discard_prepared_run_skill_view(run_id)
    except Exception:
        logger.warning("Failed to discard prepared run skill view for run %s (non-fatal)", run_id, exc_info=True)


async def _discard_prepared_run_skill_view(run_id: str) -> None:
    """Best-effort removal of one run's prepared view and staging directories.

    Immediate compensation never consults the sandbox binding guard: the run
    is being rejected (or failed preparation), so no sandbox may be serving
    this view. Removal itself stays confined to the run-skill-views root via
    :meth:`RunSkillViewLifecycle.discard_prepared` and runs on a worker
    thread because it is synchronous filesystem work.
    """

    from app.agentplatform.resources.run_skill_views import RunSkillViewLifecycle
    from deerflow.config.paths import get_paths

    lifecycle = RunSkillViewLifecycle(base_dir=get_paths().base_dir)
    await asyncio.to_thread(lifecycle.discard_prepared, run_id)


def _clamp_recursion_limit(value: Any, max_limit: int, default_limit: int) -> int:
    """Clamp a client-supplied ``recursion_limit`` into a safe server range.

    Non-integer values (including ``bool``, an ``int`` subclass) and non-positive
    values fall back to the configured default; valid positive integers are
    capped at ``max_limit`` (from ``AppConfig.max_recursion_limit``).
    """
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return default_limit
    return min(value, max_limit)


def build_run_config(
    thread_id: str,
    request_config: dict[str, Any] | None,
    metadata: dict[str, Any] | None,
    *,
    assistant_id: str | None = None,
) -> dict[str, Any]:
    """Build a RunnableConfig dict for the agent.

    When *assistant_id* refers to a custom agent (anything other than
    ``"lead_agent"`` / ``None``), the name is forwarded as ``agent_name`` in
    whichever runtime options container is active: ``context`` for
    LangGraph >= 0.6.0 requests, otherwise ``configurable``.
    ``make_lead_agent`` reads this key to load the matching
    ``agents/<name>/SOUL.md`` and per-agent config — without it the agent
    silently runs as the default lead agent.

    This mirrors the channel manager's ``_resolve_run_params`` logic except for
    the recursion default: Gateway API runs use the configured top-level
    ``recursion_limit``, while IM channel runs retain their own default.
    """
    # Lead-agent recursion budget (LangGraph super-steps for the lead graph
    # only). Independent of subagent depth: a `task()` dispatch runs the whole
    # subagent inside ONE lead tools-node step, and subagents enforce their own
    # limit via `subagents.max_turns`. Do not conflate this budget with the
    # general-purpose subagent's max_turns.
    default_recursion_limit, max_recursion_limit = _resolve_gateway_recursion_limits()
    config: dict[str, Any] = {"recursion_limit": default_recursion_limit}
    if request_config:
        # LangGraph >= 0.6.0 introduced ``context`` as the preferred way to
        # pass thread-level data and rejects requests that include both
        # ``configurable`` and ``context``.  If the caller already sends
        # ``context``, honour it and skip our own ``configurable`` dict.
        if "context" in request_config:
            if "configurable" in request_config:
                logger.warning(
                    "build_run_config: client sent both 'context' and 'configurable'; preferring 'context' (LangGraph >= 0.6.0). thread_id=%s, caller_configurable keys=%s",
                    thread_id,
                    list((request_config.get("configurable") or {}).keys()),
                )
            context_value = request_config["context"]
            if context_value is None:
                context = {}
            elif isinstance(context_value, Mapping):
                context = dict(context_value)
            else:
                raise ValueError("request config 'context' must be a mapping or null.")
            context.setdefault("thread_id", thread_id)
            config["context"] = context
            # Keep the thread id in the checkpoint-facing container while
            # dropping any caller-supplied configurable overrides.
            config["configurable"] = {"thread_id": thread_id}
        else:
            configurable = {"thread_id": thread_id}
            request_configurable = request_config.get("configurable")
            if isinstance(request_configurable, Mapping):
                configurable.update(request_configurable)
            configurable["thread_id"] = thread_id
            config["configurable"] = configurable
        for k, v in request_config.items():
            if k not in ("configurable", "context"):
                config[k] = v
        # Never trust a client-supplied recursion_limit verbatim: clamp it to a
        # safe server range so a single run cannot execute unbounded LangGraph
        # super-steps (runaway LLM cost / DoS). Applied after the passthrough so
        # it overrides whatever the client sent.
        if "recursion_limit" in request_config:
            clamped = _clamp_recursion_limit(request_config["recursion_limit"], max_recursion_limit, default_recursion_limit)
            if clamped != request_config["recursion_limit"]:
                logger.warning(
                    "build_run_config: clamped client recursion_limit %r -> %d (max %d). thread_id=%s",
                    request_config["recursion_limit"],
                    clamped,
                    max_recursion_limit,
                    thread_id,
                )
            config["recursion_limit"] = clamped
    else:
        config["configurable"] = {"thread_id": thread_id}

    # The checkpoint channel mode is a server-owned control field.  The
    # checkpoint preparation seam applies it after request authentication;
    # never allow a client to smuggle a mode through either config container.
    from deerflow.runtime.checkpoint_mode import INTERNAL_CHECKPOINT_MODE_KEY

    for section in ("context", "configurable"):
        value = config.get(section)
        if isinstance(value, dict):
            value.pop(INTERNAL_CHECKPOINT_MODE_KEY, None)
            # Double-underscore entries are reserved for server-created
            # runtime state (secret bindings, journals, and policy decisions).
            # Never carry caller-supplied private keys across the gateway
            # boundary; trusted code adds them after authentication.
            for key in list(value):
                if isinstance(key, str) and key.startswith("__"):
                    value.pop(key, None)

    # Inject custom agent name when the caller specified a non-default assistant.
    # Honour an explicit agent_name in the active runtime options container.
    if assistant_id and assistant_id != _DEFAULT_ASSISTANT_ID:
        normalized = assistant_id.strip().lower().replace("_", "-")
        if not normalized or not re.fullmatch(r"[a-z0-9-]+", normalized):
            raise ValueError(f"Invalid assistant_id {assistant_id!r}: must contain only letters, digits, and hyphens after normalization.")
        context_target = config.setdefault("context", {})
        configurable_target = config.setdefault("configurable", {"thread_id": thread_id})
        if not isinstance(context_target, dict) or not isinstance(configurable_target, dict):
            raise TypeError("run config containers must be mappings")
        effective_agent_name = context_target.get("agent_name") or configurable_target.get("agent_name") or normalized
        context_target["agent_name"] = effective_agent_name
        configurable_target["agent_name"] = effective_agent_name
        config.setdefault("run_name", resolve_root_run_name(config, normalized))
    if metadata:
        merged_metadata = dict(config.get("metadata") or {})
        merged_metadata.update(metadata)
        config["metadata"] = merged_metadata
    # Defense in depth: the per-request clamp above covers client-supplied
    # values; this final clamp normalizes any other source (server defaults,
    # schedulers) into the same safe range.
    config["recursion_limit"] = _clamp_recursion_limit(
        config.get("recursion_limit"),
        max_recursion_limit,
        default_recursion_limit,
    )
    return config


def build_checkpoint_state_mutation_accessor(
    request: Request,
    *,
    thread_id: str,
    as_node: str,
    checkpoint_id: str | None = None,
    state_schema: Any | None = None,
) -> tuple[CheckpointStateAccessor, dict[str, Any]]:
    """Build a state-only graph whose writer node finishes immediately.

    ``state_schema`` should be the thread's effective schema (from
    :func:`graph_state_schema` on the assistant graph) whenever the write
    carries materialized state; with the base-schema fallback, channels
    contributed by custom middleware are silently discarded.
    """
    mode = getattr(request.app.state, "checkpoint_channel_mode", "full")
    config: dict[str, Any] = {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": "",
        }
    }
    if checkpoint_id is not None:
        config["configurable"]["checkpoint_id"] = checkpoint_id
    inject_checkpoint_mode(config, mode)

    graph = build_state_mutation_graph(as_node, mode, state_schema)
    accessor = CheckpointStateAccessor.bind(
        graph,
        get_checkpointer(request),
        store=getattr(request.app.state, "store", None),
        mode=mode,
    )
    return accessor, config


# Cache of factory-built accessor graphs. Accessor operations (aget_state /
# aupdate_state) never execute graph nodes or middleware, so per-request
# variations (user, model, skills) cannot affect materialization semantics;
# the compiled graph is stable per (assistant_id, mode, app_config). The
# factory and app_config identities are re-validated on every call so patched
# factories take effect immediately and a config.yaml hot-reload (which
# rebuilds the AppConfig object) never serves a stale compiled graph — the
# cached reference keeps the old config alive, so id-reuse cannot produce a
# false hit. Bounded: cleared when too many distinct assistants appear.
_STATE_ACCESSOR_GRAPH_CACHE_MAX = 64
_state_accessor_graph_cache: dict[tuple[str | None, str, int | None], tuple[Any, Any, Any]] = {}
_state_accessor_graph_cache_lock = threading.Lock()
_state_accessor_graph_build_locks = KeyedLockTable[tuple[str | None, str, int | None]]()


def _accessor_graph_cache_max(app_config: Any) -> int:
    return resolve_checkpoint_graph_cache_max(
        getattr(app_config, "database", None),
        "accessor_graph_max",
        _STATE_ACCESSOR_GRAPH_CACHE_MAX,
    )


def _cached_state_accessor_graph(key: tuple[str | None, str, int | None], agent_factory: Any, app_config: Any) -> Any | None:
    with _state_accessor_graph_cache_lock:
        cached = _state_accessor_graph_cache.get(key)
        if cached is not None and cached[0] is agent_factory and cached[1] is app_config:
            return cached[2]
    return None


def _cache_state_accessor_graph(key: tuple[str | None, str, int | None], agent_factory: Any, app_config: Any, graph: Any) -> None:
    with _state_accessor_graph_cache_lock:
        if len(_state_accessor_graph_cache) >= _accessor_graph_cache_max(app_config):
            _state_accessor_graph_cache.clear()
        _state_accessor_graph_cache[key] = (agent_factory, app_config, graph)


def _build_state_accessor_graph(agent_factory: Any, config: dict[str, Any]) -> Any:
    agent_result = agent_factory(config=config)
    try:
        from deerflow.agents.lead_agent.agent import unwrap_agent_graph

        return unwrap_agent_graph(agent_result)
    except Exception:
        # A custom factory must keep working even if importing the lead
        # assembly type fails.
        return agent_result


def _state_accessor_graph(agent_factory: Any, assistant_id: str | None, mode: str, snapshot_frequency: int | None, config: dict[str, Any]) -> Any:
    app_config = (config.get("context") or {}).get("app_config")
    key = (assistant_id, mode, snapshot_frequency)
    cached = _cached_state_accessor_graph(key, agent_factory, app_config)
    if cached is not None:
        return cached

    # Construction runs on assembly-pool threads, so same-key cold misses are
    # serialized with a thread lock. The re-check under the lock makes
    # overlapping first readers run the factory exactly once; a waiter whose
    # factory or app-config identity changed while it waited still rebuilds,
    # preserving identity-based cache invalidation.
    with _state_accessor_graph_build_locks.hold(key):
        cached = _cached_state_accessor_graph(key, agent_factory, app_config)
        if cached is not None:
            return cached
        graph = _build_state_accessor_graph(agent_factory, config)
        _cache_state_accessor_graph(key, agent_factory, app_config, graph)
        return graph


class _RawCheckpointSnapshot:
    """StateSnapshot-shaped view over a raw checkpoint tuple (full mode only).

    ``next``/``tasks`` are not derivable without the compiled graph and
    degrade to empty; everything the read endpoints serialize (values,
    metadata, config ancestry, created_at) comes straight from the tuple.
    """

    __slots__ = (
        "config",
        "values",
        "metadata",
        "parent_config",
        "created_at",
        "tasks",
        "tasks_known",
        "next",
    )

    def __init__(self, config: dict[str, Any], tup: Any | None) -> None:
        self.config = getattr(tup, "config", None) or config
        checkpoint = getattr(tup, "checkpoint", None) or {}
        self.values = dict(checkpoint.get("channel_values") or {})
        self.metadata = dict(getattr(tup, "metadata", None) or {})
        self.parent_config = getattr(tup, "parent_config", None)
        self.created_at = checkpoint.get("ts") or self.metadata.get("created_at", "")
        self.tasks: tuple = ()
        self.tasks_known = False
        self.next: tuple = ()


class _RawCheckpointReadAccessor:
    """Degraded full-mode read accessor for when the agent factory is down.

    Full-mode checkpoints persist complete ``channel_values``, so reads do not
    need the compiled graph. The fail-closed delta gate still applies: delta
    checkpoints are rejected with :class:`CheckpointModeMismatchError` instead
    of being served as partial state. Writes are unsupported — mutation paths
    keep using the graph-backed accessor.
    """

    def __init__(self, checkpointer: Any, mode: str) -> None:
        self.checkpointer = checkpointer
        self.mode = mode

    @staticmethod
    def _gate(tup: Any) -> None:
        if checkpoint_tuple_uses_delta(tup):
            raise CheckpointModeMismatchError("Thread requires delta mode; materialize and convert its checkpoints before using full mode.")

    async def aget(self, config: dict[str, Any]) -> _RawCheckpointSnapshot:
        tup = await self.checkpointer.aget_tuple(config)
        self._gate(tup)
        return _RawCheckpointSnapshot(config, tup)

    async def ahistory(self, config: dict[str, Any], *, limit: int | None = None) -> list[_RawCheckpointSnapshot]:
        if limit is not None and limit <= 0:
            return []
        result: list[_RawCheckpointSnapshot] = []
        before = None
        walk_config = config
        if config.get("configurable", {}).get("checkpoint_id"):
            # Pregel's get_state_history treats config.checkpoint_id as the
            # inclusive start of the walk, while alist(before=...) is
            # exclusive — fetch the anchor explicitly so the degraded path
            # matches the graph path.
            before = config
            walk_config = {
                **config,
                "configurable": {k: v for k, v in config.get("configurable", {}).items() if k != "checkpoint_id"},
            }
            anchor = await self.checkpointer.aget_tuple(before)
            self._gate(anchor)
            if anchor is not None:
                result.append(_RawCheckpointSnapshot(config, anchor))
        if limit is None or len(result) < limit:
            remaining = None if limit is None else limit - len(result)
            async for tup in self.checkpointer.alist(walk_config, before=before, limit=remaining):
                self._gate(tup)
                result.append(_RawCheckpointSnapshot(config, tup))
                if limit is not None and len(result) >= limit:
                    break
        return result


def build_checkpoint_state_accessor(
    request: Request,
    *,
    thread_id: str,
    assistant_id: str | None = None,
    checkpoint_id: str | None = None,
) -> tuple[CheckpointStateAccessor, dict[str, Any]]:
    """Build the mode-selected lead graph used for materialized checkpoint state."""
    ctx = get_run_context(request)
    config = build_run_config(thread_id, None, None, assistant_id=assistant_id)
    configurable = config.setdefault("configurable", {})
    configurable["checkpoint_ns"] = ""
    if checkpoint_id is not None:
        configurable["checkpoint_id"] = checkpoint_id

    if ctx.app_config is not None:
        config.setdefault("context", {})["app_config"] = ctx.app_config
    inject_checkpoint_mode(config, ctx.checkpoint_channel_mode)

    agent_factory = resolve_agent_factory(assistant_id)
    try:
        graph = _state_accessor_graph(
            agent_factory,
            assistant_id,
            ctx.checkpoint_channel_mode,
            getattr(ctx, "checkpoint_snapshot_frequency", None),
            config,
        )
    except Exception:
        if ctx.checkpoint_channel_mode != "full":
            # Delta materialization needs the graph's channel table; there is
            # no degraded path. Surface the factory failure as-is.
            raise
        # Full-mode checkpoints carry complete channel_values: degrade to raw
        # checkpointer reads so state endpoints survive a broken agent factory
        # (bad model config, MCP server down, misconfigured skill).
        logger.warning(
            "Agent factory unavailable for thread %s; falling back to raw checkpointer reads",
            thread_id,
            exc_info=True,
        )
        return _RawCheckpointReadAccessor(ctx.checkpointer, ctx.checkpoint_channel_mode), config
    accessor = CheckpointStateAccessor.bind(
        graph,
        ctx.checkpointer,
        store=ctx.store,
        mode=ctx.checkpoint_channel_mode,
    )
    return accessor, config


async def abuild_checkpoint_state_accessor(
    request: Request,
    *,
    thread_id: str,
    assistant_id: str | None = None,
    checkpoint_id: str | None = None,
) -> tuple[CheckpointStateAccessor, dict[str, Any]]:
    """Async variant of :func:`build_checkpoint_state_accessor`.

    Identical accessor construction, but the agent-factory assembly — which
    re-enters ``get_available_tools()`` and may block on MCP cache
    initialization — runs off-loop on the dedicated assembly pool so the
    Gateway event loop keeps making progress (issue #5172). Repeat calls hit
    ``_state_accessor_graph_cache`` and only pay the thread hop; overlapping
    cold readers with the same cache key are serialized per key so the
    factory runs exactly once, and a reader whose factory or app-config
    identity changed while it waited rebuilds instead of reusing the
    winner's graph.
    """
    return await run_assembly(
        build_checkpoint_state_accessor,
        request,
        thread_id=thread_id,
        assistant_id=assistant_id,
        checkpoint_id=checkpoint_id,
    )


async def resolve_thread_assistant_id(
    request: Request,
    thread_id: str,
    *,
    fail_closed: bool = False,
) -> str | None:
    """Return the assistant_id recorded in thread metadata, or ``None``.

    Missing records degrade to ``None`` (the default lead agent). Store
    failures do the same for read callers, while mutation callers set
    ``fail_closed`` so they cannot compile a write graph with the wrong schema.
    """
    from app.gateway.deps import get_thread_store

    try:
        thread_store = get_thread_store(request)
        record = await thread_store.get(thread_id)
    except Exception:
        logger.warning("Failed to resolve assistant_id for thread %s", thread_id, exc_info=True)
        if fail_closed:
            raise
        return None
    return record.get("assistant_id") if isinstance(record, dict) else None


async def build_thread_checkpoint_state_accessor(
    request: Request,
    *,
    thread_id: str,
    checkpoint_id: str | None = None,
    fail_closed: bool = False,
) -> tuple[CheckpointStateAccessor, dict[str, Any]]:
    """Single resolution boundary for state endpoints.

    Thread metadata -> assistant_id -> effective assistant graph. Materializing
    with the default lead schema would drop channels contributed by a custom
    ``AgentMiddleware.state_schema`` from the response.
    """
    assistant_id = await resolve_thread_assistant_id(request, thread_id, fail_closed=fail_closed)
    return await abuild_checkpoint_state_accessor(
        request,
        thread_id=thread_id,
        assistant_id=assistant_id,
        checkpoint_id=checkpoint_id,
    )


async def build_thread_checkpoint_state_mutation_accessor(
    request: Request,
    *,
    thread_id: str,
    as_node: str,
    checkpoint_id: str | None = None,
) -> tuple[CheckpointStateAccessor, dict[str, Any]]:
    """Mutation accessor compiled with the thread's effective state schema.

    Derives the schema through :func:`build_thread_checkpoint_state_accessor`
    so writes carrying materialized state do not silently discard
    extension-owned channels.
    """
    read_accessor, _read_config = await build_thread_checkpoint_state_accessor(
        request,
        thread_id=thread_id,
        checkpoint_id=checkpoint_id,
        fail_closed=True,
    )
    state_schema = graph_state_schema(getattr(read_accessor, "graph", None))
    return build_checkpoint_state_mutation_accessor(
        request,
        thread_id=thread_id,
        as_node=as_node,
        checkpoint_id=checkpoint_id,
        state_schema=state_schema,
    )


async def apply_checkpoint_to_run_config(
    config: dict[str, Any],
    *,
    body: Any,
    thread_id: str,
    request: Request,
) -> None:
    """Validate a requested checkpoint and attach its server-owned fields."""

    checkpoint = getattr(body, "checkpoint", None)
    checkpoint_id = getattr(body, "checkpoint_id", None)
    checkpoint_ns = ""
    checkpoint_map = None
    if checkpoint:
        if not isinstance(checkpoint, Mapping):
            raise HTTPException(status_code=400, detail="checkpoint must be an object")
        checkpoint_thread_id = checkpoint.get("thread_id")
        if checkpoint_thread_id is not None and str(checkpoint_thread_id) != thread_id:
            raise HTTPException(
                status_code=400,
                detail="checkpoint thread_id does not match request thread_id",
            )
        if checkpoint.get("checkpoint_id"):
            checkpoint_id = str(checkpoint["checkpoint_id"])
        if checkpoint.get("checkpoint_ns") is not None:
            checkpoint_ns = str(checkpoint["checkpoint_ns"])
        checkpoint_map = checkpoint.get("checkpoint_map")

    if not checkpoint_id:
        return

    read_config: dict[str, Any] = {
        "configurable": {
            "thread_id": thread_id,
            "checkpoint_ns": checkpoint_ns,
            "checkpoint_id": str(checkpoint_id),
        }
    }
    if checkpoint_map is not None:
        read_config["configurable"]["checkpoint_map"] = checkpoint_map
    try:
        checkpoint_tuple = await get_checkpointer(request).aget_tuple(read_config)
    except Exception as exc:
        logger.exception(
            "Failed to validate checkpoint %s for thread %s",
            checkpoint_id,
            sanitize_log_param(thread_id),
        )
        raise HTTPException(status_code=500, detail="Failed to validate checkpoint") from exc
    if checkpoint_tuple is None:
        raise HTTPException(status_code=404, detail=f"Checkpoint {checkpoint_id} not found")

    configurable = config.setdefault("configurable", {})
    if not isinstance(configurable, dict):
        raise HTTPException(status_code=400, detail="request config configurable must be an object")
    configurable.update(
        {
            "thread_id": thread_id,
            "checkpoint_ns": checkpoint_ns,
            "checkpoint_id": str(checkpoint_id),
        }
    )
    if checkpoint_map is not None:
        configurable["checkpoint_map"] = checkpoint_map


# ---------------------------------------------------------------------------
# Run lifecycle
# ---------------------------------------------------------------------------


async def _resolve_canonical_alias(assistant_id: str | None, request: Request) -> str | None:
    """Resolve a legacy-name assistant through the catalog alias resolver.

    Legacy owner-directory reads are sealed, so names must map to an active
    catalog resource — owner-first, then a unique visible shared resource.
    Unknown names (404) and ambiguous names (409) fail closed instead of
    leaking legacy behavior. The default assistant is preserved and returns
    ``None``.
    """

    if not assistant_id or assistant_id == _DEFAULT_ASSISTANT_ID:
        return None

    user_id = getattr(getattr(request.state, "user", None), "id", None)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    from sqlalchemy import select

    from app.agentplatform.rbac_models import UserModel
    from app.agentplatform.resource_service import (
        ResourceActor,
        ResourceConflict,
        ResourceNotFound,
        ResourcePermissionDenied,
        ResourceService,
    )
    from app.agentplatform.resources.actors import actor_from_user, role_permissions
    from deerflow.persistence.engine import get_session_factory

    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Resource persistence is unavailable")
    try:
        # T2: reuse the identity _authenticate already resolved instead of
        # issuing a duplicate UserModel SELECT on every first turn.
        cached = _cached_rbac_identity(request, str(user_id))
        async with session_factory() as session:
            if cached is not None:
                actor = ResourceActor(
                    user_id=cached["user_id"],
                    department_id=cached["department_id"],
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
                    raise ResourcePermissionDenied("Active RBAC user is required")
                actor = actor_from_user(user)
            resource = await ResourceService(session, actor).resolve_legacy_alias("agent", assistant_id)
        return resource.id
    except ResourceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourcePermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResourceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def ensure_checkpoint_history_seeded(
    request: Request,
    *,
    thread_id: str,
    assistant_id: str | None,
) -> None:
    """Backfill an empty run-event feed from an existing checkpoint head."""
    event_store = request.app.state.run_event_store
    existing_messages = event_store.list_messages(thread_id, limit=1, user_id=None)
    if inspect.isawaitable(existing_messages):
        existing_messages = await existing_messages
    if existing_messages:
        return
    checkpoint_config = {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    checkpoint = get_checkpointer(request).aget_tuple(checkpoint_config)
    if inspect.isawaitable(checkpoint):
        checkpoint = await checkpoint
    if checkpoint is None:
        return

    accessor, config = await abuild_checkpoint_state_accessor(
        request,
        thread_id=thread_id,
        assistant_id=assistant_id,
    )
    snapshot = await accessor.aget(config)
    values = getattr(snapshot, "values", None)
    messages = values.get("messages") if isinstance(values, dict) else None
    if not isinstance(messages, list) or not messages:
        return
    events = build_checkpoint_history_seed_events(
        messages,
        thread_id=thread_id,
        run_id_prefix=f"checkpoint-seed-{thread_id}",
    )
    if events:
        await event_store.put_batch(events)
        logger.info("Seeded %d checkpoint-history events for thread %s", len(events), thread_id)


def _consume_task_result(task: asyncio.Task) -> None:
    if not task.cancelled():
        task.exception()


def _log_thread_metadata_task_result(task: asyncio.Task, *, thread_id: str) -> None:
    if task.cancelled():
        return
    try:
        task.result()
    except asyncio.CancelledError:
        return
    except Exception:
        logger.warning(
            "Failed to ensure thread_meta for %s after worker detached (non-fatal)",
            sanitize_log_param(thread_id),
            exc_info=True,
        )


async def _ensure_thread_metadata(
    run_ctx: RunContext,
    record: RunRecord,
    *,
    owner_user_id: str | None,
    require_existing_thread: bool = False,
    metadata: dict[str, Any] | None = None,
) -> None:
    thread_store = run_ctx.thread_store
    existing = await thread_store.get(record.thread_id)
    if existing is None and owner_user_id:
        unscoped = await thread_store.get(record.thread_id, user_id=None)
        if unscoped is not None:
            if unscoped.get("user_id") != owner_user_id:
                await thread_store.update_owner(record.thread_id, owner_user_id, user_id=None)
            existing = await thread_store.get(record.thread_id)
    if existing is None:
        if require_existing_thread:
            raise LookupError(f"Thread {record.thread_id} was deleted during run admission")
        from deerflow.persistence.thread_meta import THREAD_PROJECT_METADATA_KEY

        run_metadata = record.metadata or {}
        thread_metadata = run_metadata if metadata is None else metadata
        metadata = {
            key: value
            for key, value in (thread_metadata or {}).items()
            # Strip the run-scoped trace id (existing) and the reserved
            # membership key: run admission never modifies project membership —
            # the column is written only by POST /api/threads and
            # /threads/{id}/move — so the key must not persist either.
            if key not in (DEERFLOW_TRACE_METADATA_KEY, THREAD_PROJECT_METADATA_KEY, "code_package_id")
        }
        code_package_id = run_metadata.get("code_package_id")
        if code_package_id:
            metadata[_ACTIVE_CODE_PACKAGE_METADATA_KEY] = str(code_package_id)
        await thread_store.create(
            record.thread_id,
            assistant_id=record.assistant_id,
            metadata=metadata,
        )
        return
    run_metadata = record.metadata or {}
    code_package_id = run_metadata.get("code_package_id")
    if code_package_id:
        await thread_store.update_metadata(
            record.thread_id,
            {_ACTIVE_CODE_PACKAGE_METADATA_KEY: str(code_package_id)},
            touch=False,
            user_id=owner_user_id,
        )


async def start_run(
    body: Any,
    thread_id: str,
    request: Request,
    *,
    idempotency_key: str | None = None,
    require_existing_thread: bool = False,
) -> RunRecord:
    """Create a RunRecord and launch the background agent task.

    Parameters
    ----------
    body : RunCreateRequest
        The validated request body (typed as Any to avoid circular import
        with the router module that defines the Pydantic model).
    thread_id : str
        Target thread.
    request : Request
        FastAPI request — used to retrieve singletons from ``app.state``.
    """
    try:
        validate_thread_id(thread_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        validate_run_metadata_secrets(getattr(body, "metadata", None))
        config_metadata = (getattr(body, "config", None) or {}).get("metadata")
        validate_run_metadata_secrets(config_metadata)
    except LegacyRunMetadataSecretError as exc:
        raise HTTPException(
            status_code=422,
            detail="legacy auth_token is unsupported; use config.context.secrets",
        ) from exc

    # ``interrupt`` and ``rollback`` can terminate an already-active run.
    # Keep this check at the shared service choke point so stateless routes and
    # internal callers cannot bypass the cancel capability requirement.
    from app.gateway.authz import require_cancel_permission_if

    require_cancel_permission_if(request, body.multitask_strategy != "reject")

    bridge = get_stream_bridge(request)
    run_mgr = get_run_manager(request)
    run_ctx = get_run_context(request)

    owner_user_id = get_trusted_internal_owner_user_id(request)
    if owner_user_id is None:
        owner_user_id = getattr(getattr(request, "state", None), "user", None)
        owner_user_id = getattr(owner_user_id, "id", None)
        if owner_user_id is not None:
            owner_user_id = str(owner_user_id)

    active_code_package_id = None
    if require_existing_thread:
        if not await run_ctx.thread_store.check_access(thread_id, owner_user_id, require_existing=True):
            raise HTTPException(status_code=404, detail=f"Thread {thread_id} not found")
        thread = await run_ctx.thread_store.get(thread_id, user_id=owner_user_id)
        metadata = thread.get("metadata") if isinstance(thread, dict) else getattr(thread, "metadata", None)
        if isinstance(metadata, dict):
            candidate = metadata.get(_ACTIVE_CODE_PACKAGE_METADATA_KEY)
            if isinstance(candidate, str) and candidate:
                active_code_package_id = candidate

    disconnect = DisconnectMode.cancel if body.on_disconnect == "cancel" else DisconnectMode.continue_

    # Deep module owns evidence/manifest/alias parallelism and snapshot freeze.
    from app.gateway.run_preparation import discard_canonical_snapshot, prepare_run

    preparation_started = asyncio.get_running_loop().time()
    trace_id = ensure_trace_id()
    prepared = await prepare_run(body, thread_id, request, trace_id=trace_id, active_code_package_id=active_code_package_id)
    logger.info(
        "first_token_timing trace_id=%s stage=run_preparation thread_id=%s run_preparation_ms=%.1f pre_llm_stage=completed",
        trace_id,
        thread_id,
        (asyncio.get_running_loop().time() - preparation_started) * 1000,
    )
    body_context = prepared.body_context
    canonical_run_id = prepared.canonical_run_id
    canonical_factory = prepared.canonical_factory
    model_name = prepared.model_name
    run_metadata = prepared.run_metadata
    if prepared.evidence_mode == "hybrid" and "evidence_mode" not in (getattr(body, "metadata", None) or {}):
        run_metadata = {key: value for key, value in run_metadata.items() if key != "evidence_mode"}
    run_metadata = {**run_metadata, DEERFLOW_TRACE_METADATA_KEY: trace_id}

    # Validate checkpoint admission before the durable run row is created.
    if getattr(body, "command", None) is not None:
        graph_input = Command(**body.command)
    else:
        graph_input = normalize_input(
            body.input,
            trusted_internal=getattr(getattr(request, "state", None), "auth_source", None) == AUTH_SOURCE_INTERNAL,
        )
    config = build_run_config(thread_id, body.config, run_metadata, assistant_id=body.assistant_id)
    await apply_checkpoint_to_run_config(config, body=body, thread_id=thread_id, request=request)

    from dataclasses import replace as _replace_ctx

    # Upstream v2.1.0: opt-in read-only conversation references. The reader is
    # resolved once here and pinned on the run context; reference ids ride as
    # a hidden human message with no prompt authority.
    conversation_references = list(getattr(body, "conversation_references", None) or [])
    if conversation_references:
        from app.gateway.conversation_access import prepare_conversation_reader

        prepared_refs = prepare_conversation_reader(
            conversation_references,
            request=request,
            user_id=owner_user_id,
            run_context=run_ctx,
            run_manager=run_mgr,
            app_config=get_app_config(),
        )
        reader, source_ids = prepared_refs
        run_ctx = _replace_ctx(run_ctx, conversation_reader=reader)
        if isinstance(graph_input, dict):
            reference_messages = graph_input.get("messages")
            if reference_messages is None:
                reference_messages = []
            if not isinstance(reference_messages, list):
                raise HTTPException(status_code=422, detail="input.messages must be a list")
            # Reference IDs are user-selected data. Keep them out of the
            # system prompt and grant no authority from this persisted hint.
            graph_input = {
                **graph_input,
                "messages": [
                    *reference_messages,
                    HumanMessage(
                        content="Read-only conversation references for this run: " + json.dumps(source_ids),
                        additional_kwargs={"hide_from_ui": True},
                    ),
                ],
            }

    try:
        await ensure_checkpoint_history_seeded(
            request,
            thread_id=thread_id,
            assistant_id=body.assistant_id,
        )
        if require_existing_thread and not await run_ctx.thread_store.check_access(thread_id, owner_user_id, require_existing=True):
            raise HTTPException(status_code=404, detail=f"Thread {thread_id} not found")
        create_kwargs = {
            "on_disconnect": disconnect,
            "metadata": run_metadata,
            "kwargs": {
                "input": body.input,
                "config": redact_config_secrets(body.config),
                **({"conversation_references": conversation_references} if conversation_references else {}),
            },
            "multitask_strategy": body.multitask_strategy,
            "model_name": model_name,
            "user_id": owner_user_id,
        }
        if canonical_run_id:
            create_kwargs["run_id"] = canonical_run_id
        if idempotency_key is not None:
            create_kwargs["idempotency_key"] = idempotency_key
        record = await run_mgr.create_or_reject(thread_id, body.assistant_id, **create_kwargs)
        if record.idempotency_reused:
            stored = record.kwargs or {}
            if stored.get("input") != body.input or record.assistant_id != body.assistant_id or stored.get("conversation_references", []) != conversation_references:
                await discard_canonical_snapshot(canonical_run_id)
                raise HTTPException(
                    status_code=409,
                    detail="Idempotency-Key already used with a different request",
                )
            await discard_canonical_snapshot(canonical_run_id)
            return record
    except ConflictError as exc:
        await discard_canonical_snapshot(canonical_run_id)
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except UnsupportedStrategyError as exc:
        await discard_canonical_snapshot(canonical_run_id)
        raise HTTPException(status_code=501, detail=str(exc)) from exc
    except BaseException:
        await discard_canonical_snapshot(canonical_run_id)
        raise

    agent_factory = canonical_factory or resolve_agent_factory(body.assistant_id)
    if canonical_run_id:
        for container_name in ("context", "configurable"):
            container = config.setdefault(container_name, {})
            if isinstance(container, dict):
                container["canonical_run_id"] = canonical_run_id

    # Merge iDeer-specific context overrides into both ``configurable`` and ``context``.
    # The ``context`` field is a custom extension for the langgraph-compat layer
    # that carries agent configuration (model_name, thinking_enabled, etc.).
    # Only agent-relevant keys are forwarded; unknown keys (e.g. thread_id) are ignored.
    is_internal_caller = getattr(getattr(request, "state", None), "auth_source", None) == AUTH_SOURCE_INTERNAL
    merge_run_context_overrides(config, body_context, internal=is_internal_caller)
    if not is_internal_caller:
        strip_internal_context_keys(config)
    request_context_values = getattr(body, "config", None) or {}
    needs_owner_attribution = isinstance(request_context_values.get("context"), dict) and any(key in request_context_values["context"] for key in ("user_role", "oauth_provider", "oauth_id", "authz_attributes"))
    internal_owner_user = await resolve_trusted_internal_owner_for_attribution(request, owner_user_id) if needs_owner_attribution else None
    inject_authenticated_user_context(
        config,
        request,
        internal_owner_user=internal_owner_user,
        request_context=body_context,
    )

    # Upstream v2.1.0: resolve and pin the thread's project context once per
    # run — middlewares and tools read only this server-owned snapshot;
    # resolution failure degrades to unassigned inside the resolver.
    project_context = await resolve_project_context(
        run_ctx.thread_store,
        getattr(request.app.state, "project_repo", None),
        thread_id,
        getattr(request.app.state, "project_document_repo", None),
    )
    if project_context is not None:
        config["context"][PROJECT_CONTEXT_KEY] = project_context

    stream_modes = normalize_stream_modes(body.stream_mode)

    # T5: retrieve the Memory warmer as late as possible for maximum overlap
    # with the work above. It is done by now in the common case (instant
    # await); a slow disk degrades to the status quo, never to a failed Run.
    if prepared.memory_preload_task is not None:
        try:
            await prepared.memory_preload_task
        except Exception:
            logger.debug(
                "Memory preload did not complete for %s (non-fatal)",
                sanitize_log_param(thread_id),
            )

    run_evidence_binding = getattr(prepared, "evidence_binding", None)
    if run_evidence_binding is not None and run_evidence_binding.run_id is None:
        from dataclasses import replace

        run_evidence_binding = replace(run_evidence_binding, run_id=record.run_id)

    async def _execute_run() -> None:
        metadata_task = asyncio.create_task(
            _ensure_thread_metadata(
                run_ctx,
                record,
                owner_user_id=owner_user_id,
                require_existing_thread=require_existing_thread,
                metadata=getattr(body, "metadata", None) or {},
            )
        )
        abort_task = asyncio.create_task(record.abort_event.wait())
        metadata_failure: Exception | None = None
        metadata_failure_logged = False
        try:
            done, _ = await asyncio.wait(
                (metadata_task, abort_task),
                timeout=_THREAD_METADATA_SETUP_TIMEOUT_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if metadata_task in done:
                try:
                    metadata_task.result()
                except asyncio.CancelledError:
                    pass
                except Exception as exc:
                    metadata_failure = exc
                    metadata_failure_logged = True
                    logger.warning(
                        "Failed to ensure thread_meta for %s%s",
                        sanitize_log_param(thread_id),
                        "" if require_existing_thread else " (non-fatal)",
                        exc_info=True,
                    )
            elif abort_task not in done:
                logger.warning(
                    "Timed out ensuring thread_meta for %s after %.1fs",
                    sanitize_log_param(thread_id),
                    _THREAD_METADATA_SETUP_TIMEOUT_SECONDS,
                )
                if require_existing_thread:
                    metadata_failure = TimeoutError("Timed out verifying existing thread metadata")
        finally:
            if metadata_task.done():
                if not metadata_failure_logged:
                    _log_thread_metadata_task_result(metadata_task, thread_id=thread_id)
            else:
                metadata_task.cancel()
                metadata_task.add_done_callback(lambda task: _log_thread_metadata_task_result(task, thread_id=thread_id))
            if not abort_task.done():
                abort_task.cancel()
                abort_task.add_done_callback(_consume_task_result)
        if metadata_failure is not None and require_existing_thread:
            await run_mgr.fail_start_if_pending(record.run_id, error=str(metadata_failure))
        await run_agent(
            bridge,
            run_mgr,
            record,
            ctx=run_ctx,
            agent_factory=agent_factory,
            graph_input=graph_input,
            config=config,
            stream_modes=stream_modes,
            stream_subgraphs=body.stream_subgraphs,
            interrupt_before=body.interrupt_before,
            interrupt_after=body.interrupt_after,
        )

    async def _archive_retrieval_receipt(receipt: dict) -> bool:
        """Make a retrieval item readable before exposing its citation."""
        from agentplatform_extension.evidence import current_run_evidence

        binding = current_run_evidence()
        if binding is None:
            return False
        archived_receipt = {**receipt, "archive_status": "archived"}
        receipts = tuple(archived_receipt if item.get("receipt_id") == receipt.get("receipt_id") else item for item in binding.retrieval_receipts)
        record.metadata = {
            **(record.metadata or {}),
            "run_evidence": {
                **binding.as_mapping(),
                "retrieval_receipts": list(receipts),
                "archive_status": "archived",
            },
        }
        persisted = await run_mgr.persist_current_record(record.run_id)
        if not persisted:
            failed = tuple({**item, "archive_status": "failed"} if item.get("receipt_id") == receipt.get("receipt_id") else item for item in binding.retrieval_receipts)
            record.metadata = {
                **(record.metadata or {}),
                "run_evidence": {
                    **binding.as_mapping(),
                    "retrieval_receipts": list(failed),
                    "archive_status": "failed",
                },
            }
        return persisted

    owner_context_token = set_current_user(SimpleNamespace(id=owner_user_id)) if owner_user_id else None
    try:
        canonical_has_knowledge_scope = canonical_factory is not None and isinstance(getattr(canonical_factory, "knowledge_scope", None), dict)
        with ExitStack() as stack:
            if run_evidence_binding is not None:
                from agentplatform_extension.evidence import (
                    bind_receipt_archiver,
                    bind_run_evidence,
                )

                stack.enter_context(bind_run_evidence(run_evidence_binding))
                stack.enter_context(bind_receipt_archiver(_archive_retrieval_receipt))
            if canonical_has_knowledge_scope:
                from app.agentplatform.tool_adapter import bind_canonical_run_subagent_scope

                stack.enter_context(bind_canonical_run_subagent_scope())
            task = asyncio.create_task(_execute_run())
    finally:
        if owner_context_token is not None:
            reset_current_user(owner_context_token)
    record.task = task

    # Title sync is handled by worker.py's finally block which reads the
    # title from the checkpoint and calls thread_store.update_display_name
    # after the run completes.

    return record


def _resolve_scheduler_recursion_limit() -> int:
    """Resolve and clamp the live scheduler recursion setting per dispatch."""

    try:
        scheduler = getattr(get_app_config(), "scheduler", None)
        configured = int(getattr(scheduler, "recursion_limit", _DEFAULT_RECURSION_LIMIT))
        ceiling = _resolve_max_recursion_limit()
        if configured > ceiling:
            logger.warning(
                "scheduler.recursion_limit %s exceeds max_recursion_limit %s; clamping",
                configured,
                ceiling,
            )
        return _clamp_recursion_limit(configured, ceiling, _DEFAULT_RECURSION_LIMIT)
    except Exception:
        logger.warning(
            "failed to load app config; falling back to recursion_limit=%s",
            _DEFAULT_RECURSION_LIMIT,
        )
        return _DEFAULT_RECURSION_LIMIT


async def launch_scheduled_thread_run(
    *,
    thread_id: str,
    assistant_id: str | None,
    prompt: str,
    request: Request | None = None,
    app: Any | None = None,
    owner_user_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Launch one scheduler occurrence through the normal Run admission seam."""

    if metadata and "auth_token" in metadata:
        raise HTTPException(
            status_code=422,
            detail="legacy auth_token is unsupported; use config.context.secrets",
        )
    if request is None:
        if app is None:
            raise ValueError("launch_scheduled_thread_run requires request or app")
        request = SimpleNamespace(
            app=app,
            headers=({INTERNAL_OWNER_USER_ID_HEADER_NAME: owner_user_id} if owner_user_id else {}),
            state=SimpleNamespace(user=get_internal_user(), auth_source=AUTH_SOURCE_INTERNAL),
            cookies={},
        )

    # Keep the HTTP router's validated model for compatibility with callers
    # that pass scheduled bodies through the same request boundary.
    from app.gateway.routers.thread_runs import RunCreateRequest

    body = RunCreateRequest(
        assistant_id=assistant_id,
        input={"messages": [{"role": "user", "content": prompt}]},
        metadata=metadata or {},
        config={"recursion_limit": _resolve_scheduler_recursion_limit()},
        context={
            "non_interactive": True,
            **({"user_id": owner_user_id} if owner_user_id else {}),
        },
    )
    # Scheduler runs never request temporary-thread cleanup; keep the
    # internal launch contract explicit even while the legacy HTTP model
    # defaults this field to ``keep``.
    body.on_completion = None
    scheduled_task_run_id = (metadata or {}).get("scheduled_task_run_id")
    idempotency_key = f"scheduled-task:{scheduled_task_run_id}" if isinstance(scheduled_task_run_id, str) else None
    with ensure_trace_context():
        record = await start_run(body, thread_id, request, idempotency_key=idempotency_key)
    return {"run_id": record.run_id, "thread_id": record.thread_id}


def _mcp_task_notification_prompt(event: dict[str, Any]) -> str:
    payload = frame_untrusted_text(
        json.dumps(
            event,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
    )
    instruction = (
        "A durable background MCP task has an update that requires the user's attention. "
        "Explain the update clearly and concisely. Do not expose or ask for a remote task ID. "
        "When status is input_required, show the question but explain that this MCP integration "
        "cannot resume the remote task with user input yet. When tracking_degraded is true, explain "
        "that DeerFlow will continue retrying at a lower frequency."
    )
    return f"{instruction}\n\n{payload}"


async def launch_mcp_task_notification_run(
    *,
    app: Any,
    thread_id: str,
    assistant_id: str | None,
    owner_user_id: str,
    task_id: str,
    dispatch_version: int,
    dispatch_attempt: int,
    event: dict[str, Any],
) -> dict[str, Any]:
    from app.gateway.routers.thread_runs import RunCreateRequest

    request = SimpleNamespace(
        app=app,
        headers={INTERNAL_OWNER_USER_ID_HEADER_NAME: owner_user_id},
        state=SimpleNamespace(user=get_internal_user(), auth_source=AUTH_SOURCE_INTERNAL),
        cookies={},
    )
    body = RunCreateRequest(
        assistant_id=assistant_id,
        input={
            "messages": [
                {
                    "role": "user",
                    "content": _mcp_task_notification_prompt(event),
                    "additional_kwargs": {"hide_from_ui": True},
                }
            ]
        },
        metadata={
            "mcp_task_notification": {
                "task_id": task_id,
                "dispatch_version": dispatch_version,
                "dispatch_attempt": dispatch_attempt,
            }
        },
        context={"non_interactive": True, "user_id": owner_user_id},
    )
    try:
        with ensure_trace_context():
            record = await start_run(
                body,
                thread_id,
                request,
                idempotency_key=f"mcp-task:{task_id}:{dispatch_version}:{dispatch_attempt}",
                require_existing_thread=True,
            )
    except HTTPException as exc:
        if exc.status_code == 409:
            raise ConflictError(str(exc.detail)) from exc
        if exc.status_code == 404:
            raise PermanentNotificationError(str(exc.detail)) from exc
        raise
    return {"run_id": record.run_id, "thread_id": record.thread_id}


async def sse_consumer(
    bridge: StreamBridge,
    record: RunRecord,
    request: Request,
    run_mgr: RunManager,
    *,
    apply_on_disconnect: bool = True,
    emit_gap_on_missing_stream: bool = False,
):
    """Async generator that yields SSE frames from the bridge.

    Join/observer streams pass ``apply_on_disconnect=False``: the creator's
    cancel-on-disconnect policy expresses the creator's intent for their own
    connection, and a read-only observer closing a join must not cancel the
    run (a runs:read-only credential would otherwise cancel without
    runs:cancel just by disconnecting).

    ``emit_gap_on_missing_stream`` is a separate creating-retry signal, default
    ``False``. ``create_or_reject`` sets ``record.idempotency_reused`` on the
    shared cached record and never clears it, so this function must not read
    that flag. Thread-scoped ``/runs/stream`` passes True only for this
    request's reuse; default callers (joins, stateless ``/api/runs/stream``,
    tests) keep ``end`` when a terminal record's stream is gone.
    """
    last_event_id = request.headers.get("Last-Event-ID")
    if await _terminal_record_stream_missing(bridge, record):
        if emit_gap_on_missing_stream:
            # Creating-endpoint retry: a bare `end` looks like the run
            # produced nothing. Point the client at durable state instead.
            yield format_sse(
                "gap",
                {
                    "code": "stream_replay_gap",
                    "run_id": record.run_id,
                    "requested_event_id": last_event_id,
                    "earliest_available_event_id": None,
                    "latest_available_event_id": None,
                    "recovery": "reload_durable_state",
                },
            )
            return
        yield format_sse("end", None)
        return

    gap_emitted = False
    try:
        async for entry in bridge.subscribe(record.run_id, last_event_id=last_event_id):
            if await request.is_disconnected():
                break

            if isinstance(entry, StreamGap):
                gap_emitted = True
                yield format_sse(
                    "gap",
                    {
                        "code": "stream_replay_gap",
                        "run_id": record.run_id,
                        "requested_event_id": entry.requested_event_id,
                        "earliest_available_event_id": entry.earliest_available_event_id,
                        "latest_available_event_id": entry.latest_available_event_id,
                        "recovery": "reload_durable_state",
                    },
                )
                return

            if entry is HEARTBEAT_SENTINEL:
                if await _orphan_recovery_observed_after_heartbeat(record, run_mgr):
                    yield format_sse("end", None)
                    return
                yield ": heartbeat\n\n"
                continue

            if entry is END_SENTINEL:
                yield format_sse("end", None, event_id=entry.id or None)
                return

            yield format_sse(entry.event, entry.data, event_id=entry.id or None)

    finally:
        # store_only records are cross-worker observation handles. An explicit
        # cancel-then-stream action has already persisted its request before
        # subscribing; a plain join disconnect must not invent a new
        # cancellation request. Only apply on_disconnect to locally-owned runs,
        # and only on the creator's own stream — never on an observer join.
        if apply_on_disconnect and not gap_emitted and not record.store_only and record.status in (RunStatus.pending, RunStatus.running):
            if record.on_disconnect == DisconnectMode.cancel:
                await run_mgr.cancel(record.run_id)


async def _terminal_record_stream_missing(bridge: StreamBridge, record: RunRecord) -> bool:
    """True when a terminal run has no retained stream on bridges that can tell."""
    if not _run_is_terminal(record):
        return False
    stream_exists = getattr(bridge, "stream_exists", None)
    if stream_exists is None:
        return False
    try:
        return not bool(await stream_exists(record.run_id))
    except Exception:
        logger.debug(
            "Failed to probe stream existence for terminal run %s",
            sanitize_log_param(record.run_id),
            exc_info=True,
        )
        return False


async def _orphan_recovery_observed_after_heartbeat(
    record: RunRecord,
    run_mgr: RunManager,
) -> bool:
    """Return whether durable orphan recovery is the consumer's liveness edge.

    A normal terminal status is not sufficient: the producer persists status
    before publishing its final error/data frames and END. Orphan recovery is
    different because the producer is known to be gone and the durable
    ``stop_reason`` is written atomically with the terminal status. Only that
    explicit signal may synthesize END after a heartbeat.
    """
    if getattr(record, "store_only", False) is not True:
        return False
    getter = getattr(run_mgr, "get", None)
    if getter is None:
        return False
    refreshed_result = getter(record.run_id, user_id=record.user_id)
    if not inspect.isawaitable(refreshed_result):
        return False
    refreshed = await refreshed_result
    return refreshed is not None and _run_is_terminal(refreshed) and refreshed.stop_reason == ORPHAN_RECOVERY_STOP_REASON


async def wait_for_run_completion(
    bridge: StreamBridge,
    record: RunRecord,
    request: Request,
    run_mgr: RunManager,
) -> bool:
    """Block until the run publishes ``END_SENTINEL``, honouring on_disconnect.

    The non-streaming ``/wait`` endpoints used to ``await record.task``
    directly with no disconnect handling.  When the client (or an
    intermediate HTTP proxy) timed out during a long tool call such as
    ``pip install``, the handler would swallow ``CancelledError`` and
    serialize whatever checkpoint happened to exist — masking a half-finished
    run as a normal completion (issue #3265).

    This helper consumes the same bridge that ``sse_consumer`` does so the
    wait path shares its disconnect semantics: each wake-up polls
    ``request.is_disconnected()``; on a real disconnect it cancels the
    background run when ``record.on_disconnect`` is ``cancel``.  The bridge's
    heartbeat sentinels guarantee at least one wake-up per
    ``heartbeat_interval`` even when the agent emits no events for a while.

    Returns:
        ``True`` when ``END_SENTINEL`` was observed (run reached a terminal
        state), ``False`` when the loop exited because the client
        disconnected.  Callers must skip checkpoint serialization on
        ``False`` so a partial checkpoint is not returned as a normal
        response.
    """
    completed = False
    if await _terminal_record_stream_missing(bridge, record):
        return True

    resume_from_event_id: str | None = None
    try:
        while True:
            gap_seen = False
            async for entry in bridge.subscribe(record.run_id, last_event_id=resume_from_event_id):
                # END_SENTINEL means the run reached a terminal state; honour it
                # even if the client just disconnected so the caller still serializes
                # the real final checkpoint.
                if entry is END_SENTINEL:
                    completed = True
                    return True
                if isinstance(entry, StreamGap):
                    # The wait API only needs terminal completion, not a complete
                    # event replay. Resume at the retained tail rather than
                    # treating a bridge gap as a client disconnect.
                    resume_from_event_id = entry.latest_available_event_id
                    gap_seen = True
                    break
                if entry is HEARTBEAT_SENTINEL and await _orphan_recovery_observed_after_heartbeat(record, run_mgr):
                    completed = True
                    return True
                if await request.is_disconnected():
                    return False
                # Heartbeats and regular events: keep waiting for END_SENTINEL.
            if not gap_seen:
                return completed
    finally:
        if not completed and record.status in (RunStatus.pending, RunStatus.running):
            if record.on_disconnect == DisconnectMode.cancel:
                await run_mgr.cancel(record.run_id)
