"""Canonical Run sandbox identity and exact Skill mount paths."""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from pathlib import Path

from deerflow.config.paths import get_paths, join_host_path

# Canonical Runs replace the generic projection at the same managed DeerFlow
# mount. Keeping one container path prevents a second skill namespace from
# bypassing the enabled-only `/mnt/skills` projection contract.
CANONICAL_SKILLS_CONTAINER_PATH = "/mnt/skills"
_SCOPE_PREFIX = "canonical_run_"
_CHAT_SCOPE_PREFIX = "chat_run_"
_THREAD_KEY_LENGTH = 16
_THREAD_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RUN_NAMESPACE = uuid.UUID("3ea44ca0-e819-5064-91b7-224484411da3")


def canonical_run_key(run_id: str) -> str:
    try:
        return str(uuid.UUID(run_id))
    except ValueError:
        return str(uuid.uuid5(_RUN_NAMESPACE, run_id))


def canonical_sandbox_scope(thread_id: str, run_id: str) -> str:
    """Return a filesystem-safe sandbox key unique to one frozen Run.

    The scope has to pass DeerFlow's 64-character thread-id budget
    (``utils.thread_id.validate_thread_id``), so the per-thread component is a
    short digest of ``(run, thread)`` instead of an encoded id. Uniqueness per
    frozen Run and thread is preserved; the digest is deterministic, so host
    directories stay stable across retries of the same run.
    """

    canonical_run_id = canonical_run_key(run_id)
    digest = hashlib.sha256(f"{canonical_run_id}:{thread_id}".encode()).hexdigest()[:16]
    return f"{_SCOPE_PREFIX}{canonical_run_id.replace('-', '')}_{digest}"


def parse_canonical_sandbox_scope(scope: str | None) -> tuple[str, str] | None:
    if not scope or not scope.startswith(_SCOPE_PREFIX):
        return None
    payload = scope[len(_SCOPE_PREFIX) :]
    run_hex, separator, thread_key = payload.partition("_")
    if not separator or len(run_hex) != 32 or len(thread_key) != _THREAD_KEY_LENGTH:
        return None
    try:
        bytes.fromhex(run_hex)
        int(thread_key, 16)
        run_id = str(uuid.UUID(hex=run_hex))
    except ValueError:
        return None
    return thread_key, run_id


def canonical_run_skill_view_path(run_id: str) -> Path:
    canonical_run_id = canonical_run_key(run_id)
    return get_paths().base_dir / "resources" / "run-skill-views" / canonical_run_id


def chat_canonical_sandbox_scope(thread_id: str, run_id: str) -> str:
    """Return the sandbox identity for one canonical Chat run.

    The identity carries the canonical run key (frozen skill view) and the
    real thread id.  Providers keep the run's frozen view and per-run sandbox
    isolation keyed on this string while resolving ``/mnt/user-data`` back to
    the real thread directory, preserving cross-turn continuity.  The colon is
    intentionally outside the canonical thread-id alphabet so a caller-created
    thread id can never impersonate a scope and select another run's view.
    Run-skill-view cleanup guards must treat this scope as a bound sandbox
    identity for the run (in addition to the real thread id).
    """

    if not isinstance(thread_id, str) or _THREAD_ID_PATTERN.fullmatch(thread_id) is None:
        raise ValueError(f"Invalid thread_id for Chat canonical sandbox scope: {thread_id!r}")
    run_hex = canonical_run_key(run_id).replace("-", "")
    return f"{_CHAT_SCOPE_PREFIX}{run_hex}:{thread_id}"


def parse_chat_canonical_sandbox_scope(scope: str | None) -> tuple[str, str] | None:
    """Parse a Chat canonical sandbox scope into ``(thread_id, run_id)``."""

    if not isinstance(scope, str) or not scope.startswith(_CHAT_SCOPE_PREFIX):
        return None
    payload = scope[len(_CHAT_SCOPE_PREFIX) :]
    run_hex, separator, thread_id = payload.partition(":")
    if not separator or len(run_hex) != 32 or _THREAD_ID_PATTERN.fullmatch(thread_id) is None:
        return None
    try:
        int(run_hex, 16)
        run_id = str(uuid.UUID(hex=run_hex))
    except ValueError:
        return None
    return thread_id, run_id


def _resolve_chat_canonical_sandbox_scope(thread_id: str, run_id: str | None) -> str | None:
    """Return a Chat canonical sandbox scope when this run has a frozen view.

    Workflow canonical identities and callers whose ``thread_id`` already
    carries a scope pass through untouched.  Workflow ``kind: tool`` nodes run
    with ``thread_id == run_id`` and intentionally stay on the legacy path.
    """

    if not isinstance(thread_id, str) or not thread_id or not isinstance(run_id, str) or not run_id:
        return None
    if thread_id == run_id:
        return None
    if parse_canonical_sandbox_scope(thread_id) is not None or parse_chat_canonical_sandbox_scope(thread_id) is not None:
        return None
    view_path = canonical_run_skill_view_path(run_id)
    try:
        if view_path.is_symlink():
            # A tampered/symlinked view still selects the fail-closed provider
            # path instead of silently falling back to a mutable projection.
            return chat_canonical_sandbox_scope(thread_id, run_id)
        if not view_path.is_dir():
            return None
    except OSError:
        return None
    try:
        return chat_canonical_sandbox_scope(thread_id, run_id)
    except ValueError:
        return None


def canonical_run_skill_view_host_path(run_id: str) -> str:
    canonical_run_id = canonical_run_key(run_id)
    # IDEER_HOST_BASE_DIR keeps pre-existing deployments working; DEER_FLOW_HOST_BASE_DIR
    # is the upstream name deerflow.config.paths resolves, honored as fallback.
    host_base = os.environ.get("IDEER_HOST_BASE_DIR") or os.environ.get("DEER_FLOW_HOST_BASE_DIR") or str(get_paths().base_dir)
    return join_host_path(host_base, "resources", "run-skill-views", canonical_run_id)


def _resolve_run_skill_view(sandbox_identity: str) -> tuple[str, Path] | None:
    """Resolver hook for DeerFlow's sandbox providers.

    Returns ``(data_thread_id, run_skill_view)`` for canonical identities:

    - Workflow ``canonical_run_*`` scopes map to ``(scope, view)`` so the
      scoped workspace is shared with the workflow file-roots resolver.
    - Chat ``chat_run_*`` scopes map to ``(thread_id, view)`` so user-data
      keeps the real thread directory while ``/mnt/skills`` serves the frozen
      run view.

    ``None`` for ordinary identities (the managed skills projection applies).
    """
    scope = parse_canonical_sandbox_scope(sandbox_identity)
    if scope is not None:
        _thread_key, run_id = scope
        return sandbox_identity, canonical_run_skill_view_path(run_id)
    chat_scope = parse_chat_canonical_sandbox_scope(sandbox_identity)
    if chat_scope is not None:
        thread_id, run_id = chat_scope
        return thread_id, canonical_run_skill_view_path(run_id)
    return None


def install_run_skill_view_resolver() -> None:
    """Teach DeerFlow sandbox providers about run-frozen skill views.

    Idempotent. DeerFlow keeps a neutral hook (``RUN_SKILL_VIEW_RESOLVER``);
    installing here preserves the dependency direction — the runtime never
    imports AgentPlatform, the embedding application injects the behavior.
    """
    from deerflow.community.aio_sandbox import aio_sandbox_provider
    from deerflow.sandbox import identity as sandbox_identity
    from deerflow.sandbox.local import local_sandbox_provider

    if local_sandbox_provider.RUN_SKILL_VIEW_RESOLVER is None:
        local_sandbox_provider.RUN_SKILL_VIEW_RESOLVER = _resolve_run_skill_view
    if aio_sandbox_provider.RUN_SKILL_VIEW_RESOLVER is None:
        aio_sandbox_provider.RUN_SKILL_VIEW_RESOLVER = _resolve_run_skill_view
    if sandbox_identity.RUN_SANDBOX_IDENTITY_RESOLVER is None:
        sandbox_identity.RUN_SANDBOX_IDENTITY_RESOLVER = _resolve_chat_canonical_sandbox_scope
