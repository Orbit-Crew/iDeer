"""Shared sandbox scope-token derivation (RFC #4741).

COMPATIBILITY CONTRACT: this derivation is a durable identity boundary. AIO,
E2B, BoxLite, Tenki, and OpenSandbox locate existing containers and VMs
through this token. Changing any property — separator, encoding, digest,
casing, or truncation length — is a breaking migration: existing remote
resources would no longer be found and would be cold-started.

Providers resolve ``user_id`` before calling this function, and their
resolutions differ (effective-user lookup, ``""`` substitution, or raw
pass-through). That resolution stays provider-private; this module only pins
what happens to the resolved strings.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable

SANDBOX_ID_VERSION = 1

_TOKEN_HEX_LEN = 16
_TOKEN_RE = re.compile(r"[0-9a-f]{16}")

# Optional embedder hook for run-scoped sandbox identities (AgentPlatform
# canonical Chat runs).  Given a runtime ``thread_id`` and the worker-owned
# ``run_id`` it returns a sandbox identity string whose frozen skill view must
# be mounted for this run, or ``None`` to keep the ordinary thread identity.
# The harness has no run-snapshot concept of its own, so the hook keeps the
# dependency direction neutral; ``None`` when no embedder is installed.
RUN_SANDBOX_IDENTITY_RESOLVER: Callable[[str, str | None], str | None] | None = None


def resolve_run_sandbox_identity(
    thread_id: str,
    run_id: str | None,
    *,
    provider: object | None = None,
) -> str:
    """Resolve the sandbox identity for one agent execution.

    Defaults to ``thread_id`` for ordinary runs, legacy/embedded callers and
    providers that cannot mount a run-frozen skill view.  When the embedder
    installed a resolver (and the active provider advertises support), the
    returned identity is passed to sandbox acquire/reuse exactly like a
    workflow canonical scope; the embedder's provider resolver maps it back to
    the real thread for user-data mounts and to the run's frozen view for the
    skills root.
    """

    if not thread_id or not run_id or RUN_SANDBOX_IDENTITY_RESOLVER is None:
        return thread_id
    resolved = RUN_SANDBOX_IDENTITY_RESOLVER(thread_id, run_id)
    if not isinstance(resolved, str) or not resolved:
        return thread_id
    if provider is not None and getattr(provider, "supports_canonical_run_skill_view", False) is not True:
        return thread_id
    return resolved


def derive_sandbox_scope_token(*, user_id: str, thread_id: str) -> str:
    """Return the durable 16-lowercase-hex sandbox scope token.

    Keyword-only: every provider helper this replaces takes
    ``(thread_id, user_id)`` positionally — the reverse order — and both are
    plain ``str``; keyword-only call sites eliminate silent argument-order
    mistakes during and after the migration.

    WARNING: changing the separator, encoding, digest, casing, or truncation
    length is a breaking migration — existing containers and VMs would no
    longer be found. See module docstring.
    """
    return hashlib.sha256(f"{user_id}:{thread_id}".encode()).hexdigest()[:_TOKEN_HEX_LEN]


def is_sandbox_scope_token(value: object) -> bool:
    """Validate token shape only; a truncated hash is not reversible."""
    return isinstance(value, str) and _TOKEN_RE.fullmatch(value) is not None


def identity_references_run(identity: object, run_key: object) -> bool:
    """Return whether a sandbox *identity* embeds the canonical run key.

    Read-only helper for run-dimension orphan view guards: matches the bare
    run id as well as the app-registered Workflow canonical scope
    (``canonical_run_<runhex>_<digest>``) and Chat canonical scope
    (``chat_run_<runhex>:<thread>``) shapes. Comparison is case-insensitive
    against *run_key* with hyphens removed for the canonical scope prefixes;
    malformed inputs return ``False``.
    """
    if not isinstance(identity, str) or not isinstance(run_key, str):
        return False
    lowered_identity = identity.strip().lower()
    lowered_key = run_key.strip().lower()
    if not lowered_identity or not lowered_key:
        return False
    if lowered_identity == lowered_key:
        return True
    hex_key = lowered_key.replace("-", "")
    if not hex_key:
        return False
    return lowered_identity.startswith(f"canonical_run_{hex_key}_") or lowered_identity.startswith(f"chat_run_{hex_key}:")
