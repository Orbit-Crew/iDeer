"""Middleware for automatic thread title generation."""

import asyncio
import inspect
import logging
import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, NotRequired, override
from unicodedata import category

from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware
from langgraph.config import get_config
from langgraph.constants import TAG_NOSTREAM
from langgraph.runtime import Runtime

from deerflow.agents.middlewares.dynamic_context_middleware import is_dynamic_context_reminder
from deerflow.agents.middlewares.pii_redaction_middleware import redact_texts
from deerflow.config.title_config import get_title_config
from deerflow.models import create_chat_model
from deerflow.utils.messages import ORIGINAL_USER_CONTENT_KEY, get_original_user_content_text

if TYPE_CHECKING:
    from deerflow.config.app_config import AppConfig
    from deerflow.config.title_config import TitleConfig
    from deerflow.runtime.task_supervisor import BackgroundTaskSupervisor

logger = logging.getLogger(__name__)

_ASYNC_TITLE_TIMEOUT_SECONDS: float = 10.0
_default_title_task_supervisor: "BackgroundTaskSupervisor | None" = None


def get_title_task_supervisor() -> "BackgroundTaskSupervisor":
    """Return the shared BackgroundTaskSupervisor for background title tasks."""
    global _default_title_task_supervisor
    if _default_title_task_supervisor is None:
        # Lazy import avoids pulling deerflow.runtime.__init__ at middleware import time.
        from deerflow.runtime.task_supervisor import BackgroundTaskSupervisor

        _default_title_task_supervisor = BackgroundTaskSupervisor()
    return _default_title_task_supervisor


class TitleMiddlewareState(AgentState):
    """Compatible with the `ThreadState` schema."""

    title: NotRequired[str | None]
    uploaded_files: NotRequired[list[dict] | None]


class TitleMiddleware(AgentMiddleware[TitleMiddlewareState]):
    """Automatically generate a title for the thread after the first user message."""

    state_schema = TitleMiddlewareState

    def __init__(
        self,
        *,
        app_config: "AppConfig | None" = None,
        title_config: "TitleConfig | None" = None,
        extensions=None,
        task_supervisor: "BackgroundTaskSupervisor | None" = None,
        thread_store: Any = None,
        on_title_generated: Callable[[str | None, str], Any] | None = None,
        title_timeout_seconds: float = _ASYNC_TITLE_TIMEOUT_SECONDS,
    ):
        super().__init__()
        self._app_config = app_config
        self._title_config = title_config
        if extensions is None:
            from deerflow.extensions import get_agent_build_extensions

            extensions = get_agent_build_extensions()
        self._extensions = extensions
        self._task_supervisor = task_supervisor
        self._thread_store = thread_store
        self._on_title_generated = on_title_generated
        self._title_timeout_seconds = title_timeout_seconds
        self._pending_tasks: set[asyncio.Task[Any]] = set()

    def _get_title_config(self):
        if self._title_config is not None:
            return self._title_config
        if self._app_config is not None:
            return self._app_config.title
        return get_title_config()

    def _normalize_content(self, content: object) -> str:
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            parts = [self._normalize_content(item) for item in content]
            return "\n".join(part for part in parts if part)

        if isinstance(content, dict):
            text_value = content.get("text")
            if isinstance(text_value, str):
                return text_value

            nested_content = content.get("content")
            if nested_content is not None:
                return self._normalize_content(nested_content)

        return ""

    @staticmethod
    def _message_type(message: object) -> str | None:
        message_type = getattr(message, "type", None)
        if message_type is None and isinstance(message, dict):
            message_type = message.get("type") or message.get("role")
        if message_type == "user":
            return "human"
        if message_type == "assistant":
            return "ai"
        return message_type if isinstance(message_type, str) else None

    @staticmethod
    def _message_content(message: object) -> object:
        if isinstance(message, dict):
            return message.get("content", "")
        return getattr(message, "content", "")

    @staticmethod
    def _is_dynamic_context_reminder_message(message: object) -> bool:
        if is_dynamic_context_reminder(message):
            return True
        if isinstance(message, dict):
            additional_kwargs = message.get("additional_kwargs")
            return isinstance(additional_kwargs, dict) and bool(additional_kwargs.get("dynamic_context_reminder"))
        return False

    @staticmethod
    def _is_user_message_for_title(message: object) -> bool:
        return TitleMiddleware._message_type(message) == "human" and not TitleMiddleware._is_dynamic_context_reminder_message(message)

    def _get_title_user_message(self, state: TitleMiddlewareState) -> str:
        messages = state.get("messages") or []
        user_message = next((m for m in messages if self._is_user_message_for_title(m)), None)
        if user_message is None:
            return ""
        if isinstance(user_message, dict):
            additional_kwargs = user_message.get("additional_kwargs")
        else:
            additional_kwargs = getattr(user_message, "additional_kwargs", None)
        if isinstance(additional_kwargs, Mapping) and isinstance(additional_kwargs.get(ORIGINAL_USER_CONTENT_KEY), str):
            user_msg_content = get_original_user_content_text(self._message_content(user_message), additional_kwargs)
        else:
            # Keep TitleMiddleware's richer normalization for ordinary structured content.
            user_msg_content = self._message_content(user_message)
        return self._normalize_content(user_msg_content)

    @staticmethod
    def _clean_attachment_filename(filename: object) -> str | None:
        """Return a safe, readable upload filename for use as a thread title."""
        if not isinstance(filename, str) or not filename or Path(filename).name != filename:
            return None

        # File names enter the title as display text, never as a URL. Preserve
        # readable Unicode and punctuation while preventing control characters
        # from changing the thread-list layout.
        cleaned = "".join(" " if category(char).startswith("C") else char for char in filename)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned or None

    def _attachment_only_title(self, state: TitleMiddlewareState) -> str | None:
        """Return a local title for a first turn containing attachments only."""
        if self._get_title_user_message(state).strip():
            return None

        files = state.get("uploaded_files")
        if not isinstance(files, list):
            return None

        filenames = []
        seen_attachment_ids: set[str] = set()
        for file in files:
            if not isinstance(file, Mapping):
                continue
            filename = file.get("filename")
            if not isinstance(filename, str):
                continue
            cleaned = self._clean_attachment_filename(filename)
            if cleaned is None:
                continue
            # UploadsMiddleware builds the path from a verified basename.
            # Deduplicate that stable attachment identity before display-name
            # cleanup: distinct names can intentionally normalize alike.
            attachment_id = file.get("path")
            if not isinstance(attachment_id, str) or not attachment_id:
                attachment_id = filename
            if attachment_id in seen_attachment_ids:
                continue
            seen_attachment_ids.add(attachment_id)
            filenames.append(cleaned)
        if len(filenames) == 1:
            return self._truncate_attachment_filename(filenames[0])
        if len(filenames) > 1:
            return self._attachment_count_title(len(filenames))
        return None

    def _should_generate_title(self, state: TitleMiddlewareState, *, allow_partial_exchange: bool = False) -> bool:
        """Check if we should generate a title for this thread."""
        config = self._get_title_config()
        if not config.enabled:
            return False

        # Check if thread already has a title in state
        if state.get("title"):
            return False

        # Check if this is the first turn (has at least one user message and one assistant response).
        # Defensively coerce a None ``messages`` channel (possible when reading a
        # partially-initialized checkpoint) into an empty list so ``len()`` is safe.
        messages = state.get("messages") or []
        min_messages = 1 if allow_partial_exchange else 2
        if len(messages) < min_messages:
            return False

        # Count user and assistant messages
        user_messages = [m for m in messages if self._is_user_message_for_title(m)]
        assistant_messages = [m for m in messages if self._message_type(m) == "ai"]

        # Normal path: title only after first complete exchange. Interrupted path
        # (``allow_partial_exchange=True``) accepts a lone first-turn user message
        # so a fallback title can still be persisted when the run is cancelled
        # before any AI chunk reaches the checkpoint.
        return len(user_messages) == 1 and (len(assistant_messages) >= 1 or allow_partial_exchange)

    def _build_title_prompt(self, state: TitleMiddlewareState) -> tuple[str, str]:
        """Extract user/assistant messages and build the title prompt.

        Returns (prompt_string, user_msg) so callers can use user_msg as fallback.
        """
        config = self._get_title_config()
        messages = state.get("messages") or []

        assistant_msg_content = next((self._message_content(m) for m in messages if self._message_type(m) == "ai"), "")

        user_msg = self._get_title_user_message(state)
        assistant_msg = self._strip_think_tags(self._normalize_content(assistant_msg_content))

        # This model is invoked directly, outside the main model wrappers.
        # Redact complete fields before truncation can split an identifier.
        redacted_user, redacted_assistant = redact_texts([user_msg, assistant_msg], getattr(self._app_config, "pii_redaction", None))
        prompt = config.prompt_template.format(
            max_words=config.max_words,
            user_msg=redacted_user[:500],
            assistant_msg=redacted_assistant[:500],
        )
        return prompt, user_msg

    def _strip_think_tags(self, text: str) -> str:
        """Remove <think>...</think> blocks emitted by reasoning models (e.g. minimax, DeepSeek-R1)."""
        return re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE).strip()

    def _parse_title(self, content: object) -> str:
        """Normalize model output into a clean title string."""
        config = self._get_title_config()
        title_content = self._normalize_content(content)
        title_content = self._strip_think_tags(title_content)
        title = title_content.strip().strip('"').strip("'")
        return title[: config.max_chars] if len(title) > config.max_chars else title

    def _fallback_title(self, user_msg: str) -> str:
        if not user_msg.strip():
            return "New Conversation"

        config = self._get_title_config()
        fallback_chars = min(config.max_chars, 50)
        if len(user_msg) > fallback_chars:
            # Reserve room for the ellipsis so this path honours ``max_chars``
            # exactly as ``_parse_title`` does on the model path.
            ellipsis = "..."
            body = min(fallback_chars, config.max_chars - len(ellipsis))
            return user_msg[:body].rstrip() + ellipsis
        return user_msg

    def _truncate_attachment_filename(self, filename: str) -> str:
        """Truncate a file-name title while retaining its extension when possible."""
        config = self._get_title_config()
        max_chars = config.max_chars
        if len(filename) <= max_chars:
            return filename

        ellipsis = "..."
        extension = Path(filename).suffix.lstrip(".")
        remaining = max_chars - len(ellipsis) - len(extension)
        if extension and remaining > 0:
            return filename[:remaining].rstrip() + ellipsis + extension
        return self._truncate_title(filename)

    def _attachment_count_title(self, count: int) -> str:
        """Return a bounded, readable title for multiple validated uploads."""
        config = self._get_title_config()
        for title in (f"{count} files uploaded", f"{count} files"):
            if len(title) <= config.max_chars:
                return title
        return self._truncate_title(str(count))

    def _truncate_title(self, title: str) -> str:
        """Bound a local attachment title without overriding title.max_chars."""
        max_chars = self._get_title_config().max_chars
        if len(title) <= max_chars:
            return title
        ellipsis = "..."
        return title[: max_chars - len(ellipsis)].rstrip() + ellipsis

    def _get_runnable_config(self) -> dict[str, Any]:
        """Inherit the parent RunnableConfig and add middleware tag.

        This ensures RunJournal identifies LLM calls from this middleware
        as ``middleware:title`` instead of ``lead_agent``.
        """
        try:
            parent = get_config()
        except Exception:
            parent = {}
        config = {**parent}
        config["run_name"] = "title_agent"
        config["tags"] = [
            *(config.get("tags") or []),
            "middleware:title",
            TAG_NOSTREAM,
        ]
        return config

    def _generate_title_result(self, state: TitleMiddlewareState, *, allow_partial_exchange: bool = False) -> dict | None:
        """Generate a local fallback title without blocking on an LLM call."""
        if not self._should_generate_title(state, allow_partial_exchange=allow_partial_exchange):
            return None

        attachment_title = self._attachment_only_title(state)
        if attachment_title is not None:
            return {"title": attachment_title}

        user_msg = self._get_title_user_message(state)
        return {"title": self._fallback_title(user_msg)}

    def _resolve_task_supervisor(self, runtime: Runtime | None) -> "BackgroundTaskSupervisor":
        if self._task_supervisor is not None:
            return self._task_supervisor
        context = getattr(runtime, "context", None)
        if isinstance(context, Mapping):
            runtime_supervisor = context.get("task_supervisor") or context.get("__task_supervisor")
            if runtime_supervisor is not None:
                return runtime_supervisor
        return get_title_task_supervisor()

    @staticmethod
    def _resolve_thread_id(runtime: Runtime | None, invoke_config: Mapping[str, Any] | None = None) -> str | None:
        context = getattr(runtime, "context", None)
        if isinstance(context, Mapping):
            tid = context.get("thread_id")
            if isinstance(tid, str) and tid:
                return tid
        if isinstance(invoke_config, Mapping):
            configurable = invoke_config.get("configurable")
            if isinstance(configurable, Mapping):
                tid = configurable.get("thread_id")
                if isinstance(tid, str) and tid:
                    return tid
        return None

    @staticmethod
    def _resolve_user_id(runtime: Runtime | None) -> str | None:
        context = getattr(runtime, "context", None)
        if isinstance(context, Mapping):
            uid = context.get("user_id")
            if isinstance(uid, str) and uid:
                return uid
        from deerflow.runtime.user_context import get_current_user

        current_user = get_current_user()
        if current_user is not None and isinstance(getattr(current_user, "id", None), str) and current_user.id:
            return current_user.id
        return None

    def _resolve_thread_store(self, runtime: Runtime | None) -> Any:
        if self._thread_store is not None:
            return self._thread_store
        context = getattr(runtime, "context", None)
        if isinstance(context, Mapping):
            ctx_store = context.get("thread_store")
            if ctx_store is not None:
                return ctx_store
        try:
            from langgraph.store.base import BaseStore

            from deerflow.persistence.engine import get_session_factory
            from deerflow.persistence.thread_meta import make_thread_store

            session_factory = get_session_factory()
            raw_store = getattr(runtime, "store", None)
            runtime_store = raw_store if isinstance(raw_store, BaseStore) else None
            if session_factory is None and runtime_store is None:
                return None
            return make_thread_store(session_factory, store=runtime_store)
        except Exception:
            logger.debug("Unable to resolve thread_store for async title writeback", exc_info=True)
            return None

    async def wait_for_pending_titles(self) -> None:
        """Await all background title tasks spawned by this middleware instance."""
        while self._pending_tasks:
            pending = list(self._pending_tasks)
            await asyncio.gather(*pending, return_exceptions=True)

    async def _agenerate_llm_title(
        self,
        state: TitleMiddlewareState,
        *,
        task_store=None,
        invoke_config: dict[str, Any] | None = None,
    ) -> str | None:
        """Invoke the configured title model with a bounded timeout."""
        config = self._get_title_config()
        if not config.model_name:
            return None

        try:
            prompt, _user_msg = self._build_title_prompt(state)
            # attach_tracing=False because ``_get_runnable_config()`` inherits
            # the graph-level RunnableConfig (set in ``_make_lead_agent``) whose
            # callbacks already carry tracing handlers; binding them again at
            # the model level would emit duplicate spans.
            model_kwargs = {"thinking_enabled": False, "attach_tracing": False}
            if self._app_config is not None:
                model_kwargs["app_config"] = self._app_config
            model = create_chat_model(name=config.model_name, **model_kwargs)
            effective_config = invoke_config if invoke_config is not None else self._get_runnable_config()

            from deerflow_extension_api import SystemOperationKind

            from deerflow.extensions.notify import observe_system_model_call

            async with asyncio.timeout(self._title_timeout_seconds):
                response = await observe_system_model_call(
                    self._extensions,
                    SystemOperationKind.TITLE,
                    messages=prompt,
                    model_name=config.model_name,
                    invoke_config=effective_config,
                    invoke=lambda: model.ainvoke(prompt, config=effective_config),
                    task_store=task_store,
                )
            title = self._parse_title(response.content)
            return title or None
        except TimeoutError:
            logger.debug(
                "Timed out generating async title after %.1fs; keeping local title",
                self._title_timeout_seconds,
            )
        except Exception:
            logger.debug("Failed to generate async title; keeping local title", exc_info=True)
        return None

    async def _persist_generated_title(
        self,
        title: str,
        *,
        thread_id: str | None,
        user_id: str | None,
        thread_store: Any,
    ) -> None:
        """Persist a background-generated LLM title without disrupting the main run."""
        if self._on_title_generated is not None:
            try:
                maybe_awaitable = self._on_title_generated(thread_id, title)
                if inspect.isawaitable(maybe_awaitable):
                    await maybe_awaitable
            except Exception:
                logger.debug("Failed to invoke on_title_generated callback for thread %s", thread_id, exc_info=True)

        if not thread_id or thread_store is None:
            return

        try:
            kwargs = {"user_id": user_id} if user_id is not None else {}
            if hasattr(thread_store, "update_display_name"):
                await thread_store.update_display_name(thread_id, title, **kwargs)
            elif hasattr(thread_store, "update_metadata"):
                await thread_store.update_metadata(thread_id, {"title": title}, **kwargs)
        except Exception:
            logger.debug("Failed to persist async title for thread %s; keeping local title", thread_id, exc_info=True)

    async def _run_background_title_update(
        self,
        state: TitleMiddlewareState,
        *,
        thread_id: str | None,
        user_id: str | None,
        task_store: Any,
        invoke_config: dict[str, Any],
        thread_store: Any,
    ) -> str | None:
        title = await self._agenerate_llm_title(
            state,
            task_store=task_store,
            invoke_config=invoke_config,
        )
        if not title:
            return None
        await self._persist_generated_title(
            title,
            thread_id=thread_id,
            user_id=user_id,
            thread_store=thread_store,
        )
        return title

    async def _agenerate_title_result(
        self,
        state: TitleMiddlewareState,
        *,
        task_store=None,
    ) -> dict | None:
        """Generate a configured LLM title asynchronously and fall back locally."""
        if not self._should_generate_title(state):
            return None

        attachment_title = self._attachment_only_title(state)
        if attachment_title is not None:
            return {"title": attachment_title}

        user_msg = self._get_title_user_message(state)
        # An attachment-only first turn has no user-authored text. Do not let a
        # configured title model infer a title from the assistant response.
        if not user_msg.strip():
            return {"title": self._fallback_title(user_msg)}

        config = self._get_title_config()
        if not config.model_name:
            return {"title": self._fallback_title(user_msg)}

        title = await self._agenerate_llm_title(state, task_store=task_store)
        if title:
            return {"title": title}
        return {"title": self._fallback_title(user_msg)}

    @override
    def after_model(self, state: TitleMiddlewareState, runtime: Runtime) -> dict | None:
        return self._generate_title_result(state)

    @override
    async def aafter_model(self, state: TitleMiddlewareState, runtime: Runtime) -> dict | None:
        if not self._should_generate_title(state):
            return None

        attachment_title = self._attachment_only_title(state)
        if attachment_title is not None:
            return {"title": attachment_title}

        user_msg = self._get_title_user_message(state)
        local_title = self._fallback_title(user_msg)
        # An attachment-only first turn has no user-authored text. Do not let a
        # configured title model infer a title from the assistant response.
        if not user_msg.strip():
            return {"title": local_title}

        config = self._get_title_config()
        if not config.model_name:
            return {"title": local_title}

        from deerflow_extension_api import task_store_from_runtime

        task_store = task_store_from_runtime(runtime)
        invoke_config = self._get_runnable_config()
        thread_id = self._resolve_thread_id(runtime, invoke_config)
        user_id = self._resolve_user_id(runtime)
        thread_store = self._resolve_thread_store(runtime)
        supervisor = self._resolve_task_supervisor(runtime)

        state_snapshot: TitleMiddlewareState = {
            "messages": list(state.get("messages") or []),
        }
        task_name = f"title_generation:{thread_id}" if thread_id else "title_generation"
        task = supervisor.spawn(
            self._run_background_title_update(
                state_snapshot,
                thread_id=thread_id,
                user_id=user_id,
                task_store=task_store,
                invoke_config=invoke_config,
                thread_store=thread_store,
            ),
            name=task_name,
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)
        return {"title": local_title}
