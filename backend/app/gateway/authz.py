"""Authorization decorators and context for iDeer.

Inspired by LangGraph Auth system: https://github.com/langchain-ai/langgraph/blob/main/libs/sdk-py/langgraph_sdk/auth/__init__.py

**Usage:**

1. Use ``@require_auth`` on routes that need authentication
2. Use ``@require_permission("resource", "action", filter_key=...)`` for permission checks
3. The decorator chain processes from bottom to top

**Example:**

    @router.get("/{thread_id}")
    @require_auth
    @require_permission("threads", "read", owner_check=True)
    async def get_thread(thread_id: str, request: Request):
        # User is authenticated and has threads:read permission
        ...

**Permission Model:**

- threads:read   - View thread
- threads:write  - Create/update thread
- threads:delete - Delete thread
- runs:create   - Run agent
- runs:read     - View run
- runs:cancel   - Cancel run

**RBAC Permission Model (software factory):**

- ``require_role(*roles)``: decorator requiring one of the given roles
- ``check_resource_access(user, ...)``: visibility-based read access
- ``check_resource_modify(user, ...)``: ownership-based write access (owner only)
- ``filter_visible_resources(items, user)``: bulk-filter a list of resources

Additional route permissions:

- memory:read   - View memory data/config
- memory:write  - Modify memory data (create/update/delete facts, import, clear)
- agents:read   - View custom agents and the user profile
- agents:write  - Create/update/delete custom agents and the user profile
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ParamSpec, TypeVar

from fastapi import HTTPException, Request, status

from deerflow.authz.principal import build_principal_from_context
from deerflow.authz.provider import AuthorizationProvider, AuthzDecision, AuthzRequest, Principal
from deerflow.authz.runtime import construct_authorization_provider, resolve_authorization_provider, resolve_authorization_provider_spec
from deerflow.config.authorization_config import AuthorizationConfig

if TYPE_CHECKING:
    from app.agentplatform.rbac_models import UserModel
    from app.gateway.auth.models import User
    from deerflow.config.app_config import AppConfig

logger = logging.getLogger(__name__)

P = ParamSpec("P")
T = TypeVar("T")


# Permission constants
class Permissions:
    """Permission constants for resource:action format."""

    # Threads
    THREADS_READ = "threads:read"
    THREADS_WRITE = "threads:write"
    THREADS_DELETE = "threads:delete"

    # Runs
    RUNS_CREATE = "runs:create"
    RUNS_READ = "runs:read"
    RUNS_CANCEL = "runs:cancel"
    # Projects
    PROJECTS_READ = "projects:read"
    PROJECTS_WRITE = "projects:write"
    PROJECTS_DELETE = "projects:delete"

    # Assistants
    ASSISTANTS_READ = "assistants:read"

    # Models
    MODELS_READ = "models:read"

    # Memory (per-user memory data surfaced by /api/memory*)
    MEMORY_READ = "memory:read"
    MEMORY_WRITE = "memory:write"

    # Custom agents and the per-user USER.md profile (/api/agents*, /api/user-profile)
    AGENTS_READ = "agents:read"
    AGENTS_WRITE = "agents:write"


class AuthContext:
    """Authentication context for the current request.

    Stored in request.state.auth after require_auth decoration.

    Attributes:
        user: The authenticated user, or None if anonymous
        permissions: List of permission strings (e.g., "threads:read")
    """

    __slots__ = ("user", "permissions")

    def __init__(self, user: User | None = None, permissions: list[str] | None = None):
        self.user = user
        self.permissions = permissions or []

    @property
    def is_authenticated(self) -> bool:
        """Check if user is authenticated."""
        return self.user is not None

    def has_permission(self, resource: str, action: str) -> bool:
        """Check if context has permission for resource:action.

        Args:
            resource: Resource name (e.g., "threads")
            action: Action name (e.g., "read")

        Returns:
            True if user has permission
        """
        permission = f"{resource}:{action}"
        return permission in self.permissions

    def require_user(self) -> User:
        """Get user or raise 401.

        Raises:
            HTTPException 401 if not authenticated
        """
        if not self.user:
            raise HTTPException(status_code=401, detail="Authentication required")
        return self.user


def get_auth_context(request: Request) -> AuthContext | None:
    """Get AuthContext from request state."""
    return getattr(request.state, "auth", None)


def require_cancel_permission_if(request: Request, can_cancel: bool) -> None:
    """Require ``runs:cancel`` when a request carries cancellation capability."""
    if not can_cancel:
        return
    auth = getattr(request.state, "auth", None)
    if auth is not None and not auth.has_permission("runs", "cancel"):
        raise HTTPException(status_code=403, detail="Permission denied: runs:cancel")


_ALL_PERMISSIONS: list[str] = [
    Permissions.THREADS_READ,
    Permissions.THREADS_WRITE,
    Permissions.THREADS_DELETE,
    Permissions.RUNS_CREATE,
    Permissions.RUNS_READ,
    Permissions.RUNS_CANCEL,
    Permissions.ASSISTANTS_READ,
    Permissions.MODELS_READ,
    Permissions.MEMORY_READ,
    Permissions.MEMORY_WRITE,
    Permissions.AGENTS_READ,
    Permissions.AGENTS_WRITE,
    Permissions.PROJECTS_READ,
    Permissions.PROJECTS_WRITE,
    Permissions.PROJECTS_DELETE,
]

# BUG-06: viewers are read-only; every other platform role gets the full set.
_VIEWER_PERMISSIONS: list[str] = [
    Permissions.THREADS_READ,
    Permissions.RUNS_READ,
    Permissions.PROJECTS_READ,
]


def _make_test_request_stub() -> Any:
    """Create a minimal request-like object for direct unit calls.

    Used when decorated route handlers are invoked without FastAPI's
    request injection. Includes fields accessed by auth helpers.
    """
    return SimpleNamespace(state=SimpleNamespace(), cookies={}, _ideer_test_bypass_auth=True)


def _get_route_authorization_config() -> AuthorizationConfig:
    """Return hot-reloaded route authorization settings.

    Falls back to a disabled config when AppConfig is not available (e.g. test
    environments without a config.yaml), preserving legacy all-permissions behavior.
    ``get_app_config()`` stats and hashes ``config.yaml`` and
    ``extensions_config.json`` on every call, so async request paths use
    :func:`_route_authorization_config_async`.
    """
    from deerflow.config.app_config import get_app_config

    try:
        return get_app_config().authorization
    except (FileNotFoundError, RuntimeError):
        return AuthorizationConfig()


async def _route_authorization_config_async() -> AuthorizationConfig:
    """Off-loop :func:`_get_route_authorization_config` for async request paths."""
    return await asyncio.to_thread(_get_route_authorization_config)


# --- Provider cache (W1/F1) ---
# Local 01-L3 hardening kept: the cache keys on the config's repr signature
# alone (never an ``id(config)`` fast path that could mis-hit on address reuse).
_route_provider_cache: dict[str, AuthorizationProvider] = {}
_route_provider_config_sig: str | None = None


def assignable_role_names() -> set[str]:
    """Role names an operator may assign via the admin role-assignment API.

    Always includes the built-ins ("admin", "user"); when the built-in RBAC
    provider is configured, its declared ``roles`` keys join the set — that is
    what makes custom roles like ``guest`` reachable for real users (RFC
    #4063 / issue #3462 gap 2). Custom providers have no enumerable role
    surface, so only the built-ins are assignable under them; the Gateway
    route guards remain the enforcement point either way.
    """
    from app.gateway.internal_auth import INTERNAL_SYSTEM_ROLE

    names = {"admin", "user"}
    try:
        config = _get_route_authorization_config()
        if config.enabled is True:
            provider = _get_cached_route_provider(config)
            known = getattr(provider, "known_roles", None)
            if isinstance(known, frozenset):
                names.update(r for r in known if isinstance(r, str) and r and r != INTERNAL_SYSTEM_ROLE)
    except Exception:
        logger.warning("Failed to resolve configured role names for assignment", exc_info=True)
    return names


def _get_cached_route_provider(config: AuthorizationConfig) -> AuthorizationProvider | None:
    """Resolve and cache the configured route authorization provider.

    01-L3: the cache keys on the config's repr signature alone. The previous
    ``id(config)`` fast path could mis-hit when a new config object reused a
    freed object's memory address (the signature comparison only ran as a
    fallback); the worst case now is one redundant provider build, which is
    directionally safe.
    """
    global _route_provider_config_sig
    sig = repr(sorted(config.model_dump().items()))
    if sig == _route_provider_config_sig and _route_provider_cache:
        return _route_provider_cache.get("provider")
    _route_provider_cache.clear()
    provider = resolve_authorization_provider(config)
    if provider is not None:
        _route_provider_cache["provider"] = provider
    _route_provider_config_sig = sig
    return provider


async def resolve_route_permissions(user: User, *, is_internal: bool, platform_role: str | None = None) -> list[str]:
    """Return route permissions for *user*, evaluating each action independently.

    ``platform_role`` is the server-resolved platform role (users_ext). The
    legacy auth-table ``system_role`` is never consulted here: trusted
    internal callers pass ``platform_role=None`` (they fall to the provider's
    ``default_role``), and every regular caller must present the resolved
    platform identity.

    Disabled authorization preserves the legacy all-permissions behavior.
    When enabled, every registered ``resource:action`` permission is evaluated
    independently so a provider failure affects only the route being checked.
    Provider instances are cached per config signature (hot-reload safe).
    The config is read in a worker: ``AuthMiddleware`` calls this for every
    authenticated request.
    """
    config = await _route_authorization_config_async()
    if config.enabled is not True:
        return list(_ALL_PERMISSIONS)
    try:
        provider = _get_cached_route_provider(config)
        if provider is None:
            raise ValueError("authorization is enabled but provider resolution returned None")
    except Exception:
        logger.warning("Failed to resolve authorization provider for Gateway routes", exc_info=True)
        return [] if config.fail_closed else list(_ALL_PERMISSIONS)

    user_role = platform_role
    principal = build_principal_from_context(
        {
            "user_id": str(user.id),
            "user_role": user_role,
            "oauth_provider": getattr(user, "oauth_provider", None),
            "oauth_id": getattr(user, "oauth_id", None),
            "is_internal": is_internal,
        },
        default_role=config.default_role,
    )

    async def _evaluate(permission: str) -> str | None:
        _, action = permission.split(":", maxsplit=1)
        request = AuthzRequest(principal=principal, resource="route", action=action, target=permission)
        try:
            decision = await provider.aauthorize(request)
            if not isinstance(decision, AuthzDecision):
                raise TypeError("AuthorizationProvider.aauthorize must return AuthzDecision")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Authorization provider failed while evaluating route permission %s", permission, exc_info=True)
            return permission if not config.fail_closed else None
        return permission if decision.allow else None

    results = await asyncio.gather(*[_evaluate(permission) for permission in _ALL_PERMISSIONS])
    return [permission for permission in results if permission is not None]


async def resolve_route_permissions_for_request(request: Request, user: Any) -> list[str]:
    """Resolve the effective route permissions for a request's authenticated user.

    Public wrapper pairing ``resolve_route_permissions`` with the internal-caller
    heuristics of ``_is_internal_caller`` (auth source, synthetic internal role,
    internal auth header) and the local users_ext platform identity, so
    middleware-less consumers resolve the same provider-driven permission set
    ``AuthMiddleware`` resolves for session callers (the decorator-path
    ``_authenticate`` keeps its own static RBAC role mapping for
    middleware-less apps).
    """
    from app.gateway.auth_disabled import AUTH_SOURCE_SESSION, is_auth_disabled

    auth_source = getattr(getattr(request, "state", None), "auth_source", None)
    if auth_source == AUTH_SOURCE_SESSION and is_auth_disabled():
        identity = None
    else:
        identity = await resolve_platform_identity(request, user)
    platform_role = identity.get("role") if identity is not None else None
    return await resolve_route_permissions(
        user,
        is_internal=_is_internal_caller(request, user),
        platform_role=platform_role,
    )


class _AuthorizationUnavailable(Exception):
    """Raised internally when the provider cannot be resolved for a route check.

    Carries the ``fail_closed`` flag so the caller can decide between deny-all
    and legacy allow-all without re-reading config.
    """

    def __init__(self, *, fail_closed: bool) -> None:
        self.fail_closed = fail_closed


def _resolve_route_scoped_authorization(user: User, *, is_internal: bool, platform_role: str | None = None) -> tuple[AuthorizationProvider | None, Principal | None]:
    """Return ``(provider, principal)`` for route-level resource authorization.

    When authorization is disabled, returns ``(None, None)`` so callers can
    short-circuit to legacy behavior (resource visible). When enabled,
    resolves the cached provider and builds a Principal identical to
    ``resolve_route_permissions`` (including the ``INTERNAL_SYSTEM_ROLE``
    → ``None`` pop so internal callers fall under ``default_role``).

    Raises ``_AuthorizationUnavailable`` (carrying the ``fail_closed`` flag)
    when the provider cannot be resolved; callers translate that into the
    appropriate deny response (empty list / 403).
    """
    config = _get_route_authorization_config()
    if config.enabled is not True:
        return None, None

    try:
        provider = _get_cached_route_provider(config)
        if provider is None:
            raise ValueError("authorization is enabled but provider resolution returned None")
    except Exception:
        logger.warning("Failed to resolve authorization provider for route-level resources", exc_info=True)
        raise _AuthorizationUnavailable(fail_closed=config.fail_closed)

    principal = build_principal_from_context(
        _route_authz_context(user, is_internal=is_internal, platform_role=platform_role),
        default_role=config.default_role,
    )
    return provider, principal


def _route_authz_context(user: User, *, is_internal: bool, platform_role: str | None = None) -> dict:
    """Build the shared Principal context dict for a request-scoped user.

    ``platform_role`` is the server-resolved platform role (users_ext). The
    legacy auth-table ``system_role`` is never consulted: trusted internal
    callers pass ``platform_role=None`` (mirrors
    ``inject_authenticated_user_context``) and fall under ``default_role``.
    Used by ``resolve_model_authorization`` / ``resolve_skill_authorization``
    and ``authorize_sandbox_for_request`` so every route-level authorization
    path builds the identity the same way the middleware does.
    """
    return {
        "user_id": str(user.id),
        "user_role": platform_role,
        "oauth_provider": getattr(user, "oauth_provider", None),
        "oauth_id": getattr(user, "oauth_id", None),
        "is_internal": is_internal,
    }


def platform_role_for_request(request: Request | None, user: Any) -> str | None:
    """Resolve the platform role to authorize a route-level resource for *user*.

    The middleware-resolved ``users_ext`` identity cached on the request wins.
    Direct embedded callers (and focused contract tests) without a cache keep
    the legacy ``User.system_role``; the synthetic internal user projects to
    ``None`` so it falls under the provider's ``default_role``.
    """
    from app.gateway.internal_auth import INTERNAL_SYSTEM_ROLE

    if request is not None:
        cached = _cached_rbac_identity(request, str(getattr(user, "id", "")))
        if cached is not None:
            return str(cached["role"])
        return None
    role = getattr(user, "system_role", None)
    if role == INTERNAL_SYSTEM_ROLE:
        return None
    return role


def resolve_model_authorization(user: User, *, is_internal: bool, platform_role: str | None = None) -> tuple[AuthorizationProvider | None, Principal | None]:
    """Return ``(provider, principal)`` for model-route authorization.

    Delegates to ``_resolve_route_scoped_authorization``: disabled →
    ``(None, None)``; provider-resolution failure raises
    ``_AuthorizationUnavailable`` (carrying ``fail_closed``).
    """
    return _resolve_route_scoped_authorization(user, is_internal=is_internal, platform_role=platform_role)


def authorize_model_use(user: User, model_name: str | None, *, is_internal: bool, app_config: AppConfig, platform_role: str | None = None) -> None:
    """Enforce model:use for an explicit model or the factory's default model.

    Shared by model details and caller-selected one-shot requests. Explicit
    denies always reject; provider failures honor the configured failure policy.
    """
    if model_name is None:
        if not app_config.models:
            return  # The caller's existing no-model handling remains authoritative.
        model_name = app_config.models[0].name
    detail = f"Model '{model_name}' is not available for your role"
    try:
        provider, principal = resolve_model_authorization(user, is_internal=is_internal, platform_role=platform_role)
    except _AuthorizationUnavailable:
        if app_config.authorization.fail_closed:
            raise HTTPException(status_code=403, detail=detail) from None
        return
    if provider is None or principal is None:
        return
    try:
        decision = provider.authorize(AuthzRequest(principal=principal, resource="model", action="use", target=model_name))
        if not isinstance(decision, AuthzDecision):
            raise TypeError("AuthorizationProvider.authorize must return AuthzDecision")
        allowed = decision.allow
    except Exception:
        logger.warning("Authorization provider failed while checking model:use for %s", model_name, exc_info=True)
        allowed = not app_config.authorization.fail_closed
    if not allowed:
        raise HTTPException(status_code=403, detail=detail)


def resolve_skill_authorization(user: User, *, is_internal: bool, platform_role: str | None = None) -> tuple[AuthorizationProvider | None, Principal | None]:
    """Return ``(provider, principal)`` for skill-route authorization.

    Same resolution and Principal construction as ``resolve_model_authorization``
    (disabled → ``(None, None)``; provider-resolution failure raises
    ``_AuthorizationUnavailable`` carrying ``fail_closed``). Consumers translate
    that into the appropriate deny response (empty skill listing).
    """
    return _resolve_route_scoped_authorization(user, is_internal=is_internal, platform_role=platform_role)


def authorize_sandbox_for_request(
    user: User,
    *,
    is_internal: bool,
    platform_role: str | None = None,
    app_config: AppConfig | None,
) -> None:
    """Check ``sandbox:execute`` for a Gateway request before sandbox acquisition.

    Thin wrapper over the harness-level ``authorize_sandbox_execution`` that
    builds the Principal from the request-scoped ``user`` — the same identity
    construction as ``resolve_model_authorization`` (including the
    ``INTERNAL_SYSTEM_ROLE → None`` pop). Raises
    :class:`~deerflow.sandbox.exceptions.SandboxAuthorizationError` on deny or
    on provider-resolution failure under ``fail_closed``; callers translate
    that into skipping the sandbox sync (not an HTTP error, since the primary
    operation — e.g. file upload — can proceed without it).

    No-op when ``authorization.enabled`` is false.
    """
    from deerflow.authz.sandbox_authz import authorize_sandbox_execution
    from deerflow.sandbox.exceptions import SandboxAuthorizationError

    config = _get_route_authorization_config()
    if config.enabled is not True:
        return

    context = _route_authz_context(user, is_internal=is_internal, platform_role=platform_role)

    try:
        authorize_sandbox_execution(
            context=context,
            app_config=app_config,
        )
    except SandboxAuthorizationError:
        raise
    except Exception:
        # Defense-in-depth: provider resolution and authorize() errors are
        # already converted to SandboxAuthorizationError (or allowed under
        # fail-open) one layer down inside authorize_sandbox_execution, so this
        # normally only catches config-read failures here (e.g. get_config()
        # raising in a config-less environment). Those must not 500 the
        # upload/artifact route — degrade per fail_closed instead.
        logger.warning("Failed to resolve authorization provider for sandbox:execute", exc_info=True)
        if config.fail_closed:
            raise SandboxAuthorizationError(role=context.get("user_role")) from None


# --- Plugin resource authorization -------------------------------------------
#
# The plugin request paths deliberately do NOT reuse the route provider cache
# above: that cache is synchronous, constructs inline on the calling thread and
# keys on config identity alone, so a hit cannot prove the instance belongs to
# the caller's event loop. A plugin provider may be loop-affine (its
# ``__init__`` may create an asyncio client), so this cache keys on
# ``(config signature, loop key)`` and never hands a loop-built instance to a
# sync caller or to a different loop.

_PLUGIN_PROVIDER_SYNC_SLOT = object()
#: loop_key → (config signature, provider, owning loop or None for the sync slot).
_plugin_provider_cache: dict[object, tuple[str, AuthorizationProvider, asyncio.AbstractEventLoop | None]] = {}


class _PluginAuthorizationUnavailable(Exception):
    """Raised when the plugin provider cannot be resolved for a request.

    Carries ``fail_closed`` so callers choose between deny and legacy allow
    without re-reading config (mirrors ``_AuthorizationUnavailable``).
    """

    def __init__(self, *, fail_closed: bool) -> None:
        self.fail_closed = fail_closed


def _plugin_loaded_config() -> AppConfig | None:
    """The configuration this host is running on, or ``None`` if it has none.

    ``get_app_config()`` re-reads the file on every request (hot reload), so a
    failed read needs the last successfully loaded value to tell a host that has
    no configuration at all from one whose running policy just became
    unreadable.
    """
    from deerflow.config.app_config import peek_loaded_app_config

    return peek_loaded_app_config()


def _plugin_config_failure_fail_closed() -> bool:
    """Failure flag for a plugin decision whose configuration cannot be read.

    * No loaded config: the host never ran on a configuration, and the
      ``config.yaml``-less case returned no gate before reaching this call, so
      this is a file that exists but cannot be read or validated right now. The
      flag that would permit an allow is unreadable, so it fails closed
      (review P1, round 1).
    * A loaded config with authorization disabled: there is no gate to apply.
    * A loaded config with authorization enabled: follow that policy's own
      ``fail_closed`` (``True`` by default), so a host that lost the config it
      is running on answers like any other authorization failure instead of
      reading the loss as "disabled" (review P1, round 2).
    """
    loaded = _plugin_loaded_config()
    if loaded is None:
        return True
    authz_config = getattr(loaded, "authorization", None)
    if getattr(authz_config, "enabled", None) is not True:
        return False
    return getattr(authz_config, "fail_closed", False) is True


def _plugin_app_config() -> AppConfig | None:
    """Read the config snapshot for a plugin decision.

    ``None`` means this host has no configuration file *and* has never loaded
    one, so there is no policy to apply — the same rule the route-scoped gates
    use for environments without a ``config.yaml`` (CI runners, direct-call
    tests, a host that mounts only the plugins router): authorization can only
    be enabled through config.

    A host running on a configuration never reads a failed load as "disabled".
    Both the lost file (a hot reload, an atomic replace, a ConfigMap remount)
    and a file that exists but cannot be read or validated right now propagate,
    so the caller applies the failure policy of the policy it is running on
    (:func:`_plugin_config_failure_fail_closed`).
    """
    from deerflow.config.app_config import get_app_config

    try:
        return get_app_config()
    except FileNotFoundError:
        if _plugin_loaded_config() is None:
            logger.debug("No `config.yaml` and no loaded config; the plugin authorization gate is a no-op", exc_info=True)
            return None
        raise


async def _plugin_app_config_async() -> AppConfig | None:
    """Off-loop :func:`_plugin_app_config` for async request paths."""
    return await asyncio.to_thread(_plugin_app_config)


def _plugin_config_signature(config: AuthorizationConfig) -> str:
    return repr(sorted(config.model_dump().items()))


def _store_plugin_provider(loop_key: object, loop: asyncio.AbstractEventLoop | None, signature: str, provider: AuthorizationProvider) -> None:
    """Publish one entry, dropping entries whose loop has closed (bounded growth)."""
    for key, entry in list(_plugin_provider_cache.items()):
        owner = entry[2]
        if owner is not None and owner.is_closed():
            _plugin_provider_cache.pop(key, None)
    _plugin_provider_cache[loop_key] = (signature, provider, loop)


def _get_cached_plugin_provider_sync(config: AuthorizationConfig) -> AuthorizationProvider:
    """Resolve the provider for sync callers (and FastAPI ``def`` thread-pool workers)."""
    signature = _plugin_config_signature(config)
    cached = _plugin_provider_cache.get(_PLUGIN_PROVIDER_SYNC_SLOT)
    if cached is not None and cached[0] == signature:
        return cached[1]
    provider = resolve_authorization_provider(config)
    if provider is None:
        raise ValueError("authorization is enabled but provider resolution returned None")
    _store_plugin_provider(_PLUGIN_PROVIDER_SYNC_SLOT, None, signature, provider)
    return provider


async def _aget_cached_plugin_provider(config: AuthorizationConfig) -> AuthorizationProvider:
    """Resolve the provider belonging to *this* loop; a miss discovers off-loop."""
    loop = asyncio.get_running_loop()
    loop_key = id(loop)
    signature = _plugin_config_signature(config)
    cached = _plugin_provider_cache.get(loop_key)
    if cached is not None and cached[0] == signature:
        return cached[1]

    if getattr(config, "provider", None) is None:
        # Nothing to import; preserve the resolver's own "enabled but unconfigured" error.
        provider = resolve_authorization_provider(config)
    else:
        spec = await asyncio.to_thread(resolve_authorization_provider_spec, config)
        # Construction stays on the calling loop: async providers may create
        # loop-affine clients in ``__init__``.
        provider = construct_authorization_provider(spec, config)
    if provider is None:
        raise ValueError("authorization is enabled but provider resolution returned None")
    _store_plugin_provider(loop_key, loop, signature, provider)
    return provider


def _plugin_request_principal(request: Request, authz_config: AuthorizationConfig, *, platform_role: str | None = None) -> Principal | None:
    """Build the request-scoped Principal, or ``None`` when the caller is anonymous."""
    user = getattr(getattr(request, "state", None), "user", None)
    if user is None:
        return None
    return build_principal_from_context(
        _route_authz_context(user, is_internal=_is_internal_caller(request, user), platform_role=platform_role),
        default_role=authz_config.default_role,
    )


def _cached_platform_role(request: Request, user: Any) -> str | None:
    """Return the cached ``users_ext`` platform role for *user*, never falling back to legacy ``system_role``."""
    user_id = getattr(user, "id", None)
    if user_id is None:
        return None
    cached = _cached_rbac_identity(request, str(user_id))
    return str(cached["role"]) if cached is not None else None


def resolve_plugin_authorization(request: Request) -> tuple[AuthorizationProvider | None, Principal | None, AppConfig | None]:
    """Return ``(provider, principal, app_config)`` for plugin resources, for sync callers.

    ``provider is None`` means authorization is disabled for this host — the
    caller keeps today's behavior; ``app_config is None`` means there is no
    configuration at all. The same ``app_config`` snapshot that produced the
    provider is returned so the enforcement layer never re-reads the
    configuration. Raises ``_PluginAuthorizationUnavailable`` (carrying
    ``fail_closed``) when the configuration this host is running on became
    unreadable, or when the provider cannot be resolved.
    """
    try:
        app_config = _plugin_app_config()
    except Exception:
        logger.warning("App config unavailable for plugin authorization", exc_info=True)
        raise _PluginAuthorizationUnavailable(fail_closed=_plugin_config_failure_fail_closed()) from None
    if app_config is None:
        return None, None, None
    authz_config = getattr(app_config, "authorization", None)
    if getattr(authz_config, "enabled", None) is not True:
        return None, None, app_config
    try:
        provider = _get_cached_plugin_provider_sync(authz_config)
    except Exception:
        logger.warning("Failed to resolve authorization provider for plugin resources", exc_info=True)
        raise _PluginAuthorizationUnavailable(fail_closed=getattr(authz_config, "fail_closed", False) is True) from None
    user = getattr(getattr(request, "state", None), "user", None)
    platform_role = None if (user is None or _is_internal_caller(request, user)) else _cached_platform_role(request, user)
    return provider, _plugin_request_principal(request, authz_config, platform_role=platform_role), app_config


async def aresolve_plugin_authorization(request: Request) -> tuple[AuthorizationProvider | None, Principal | None, AppConfig | None]:
    """Async ``(provider, principal, app_config)`` for plugin resources.

    Never returns the sync slot, and never performs synchronous config loading,
    provider discovery or provider calls on the event loop. The returned
    ``app_config`` is the snapshot the provider was resolved from, so the
    enforcement layer never re-reads the configuration.
    """
    try:
        app_config = await _plugin_app_config_async()
    except Exception:
        logger.warning("App config unavailable for plugin authorization", exc_info=True)
        raise _PluginAuthorizationUnavailable(fail_closed=_plugin_config_failure_fail_closed()) from None
    if app_config is None:
        return None, None, None
    authz_config = getattr(app_config, "authorization", None)
    if getattr(authz_config, "enabled", None) is not True:
        return None, None, app_config
    try:
        provider = await _aget_cached_plugin_provider(authz_config)
    except Exception:
        logger.warning("Failed to resolve authorization provider for plugin resources", exc_info=True)
        raise _PluginAuthorizationUnavailable(fail_closed=getattr(authz_config, "fail_closed", False) is True) from None
    user = getattr(getattr(request, "state", None), "user", None)
    if user is None or _is_internal_caller(request, user):
        platform_role = None
    else:
        identity = await resolve_platform_identity(request, user)
        platform_role = str(identity["role"]) if identity is not None else None
    return provider, _plugin_request_principal(request, authz_config, platform_role=platform_role), app_config


async def authorize_plugin_action_for_request(request: Request, *, namespace: str, action_name: str) -> None:
    """Authorize a registered plugin action before its handler runs (O2).

    Returns normally when the action is permitted (or authorization is
    disabled); raises ``HTTPException(403)`` on deny, and on a provider
    resolution failure under ``fail_closed``.
    """
    from deerflow.authz.plugin_authz import PluginAuthorizationError, aenforce_plugin_action

    try:
        provider, principal, app_config = await aresolve_plugin_authorization(request)
    except _PluginAuthorizationUnavailable as unavailable:
        if unavailable.fail_closed:
            raise _plugin_action_denied() from None
        return
    if provider is None:
        # Authorization is disabled: today's behavior.
        return
    try:
        await aenforce_plugin_action(
            principal=principal,
            app_config=app_config,
            namespace=namespace,
            action_name=action_name,
            provider=provider,
        )
    except PluginAuthorizationError as error:
        raise _plugin_action_denied() from error


def _plugin_action_denied() -> HTTPException:
    return HTTPException(status_code=403, detail="Plugin action not permitted for your role.")


@dataclass(slots=True)
class SandboxRequestLease:
    """One Gateway request's process-local use of a sandbox client."""

    sandbox: object | None
    sandbox_id: str | None
    denied: bool
    owner_id: str | None
    provider: object | None

    async def release(self) -> None:
        """Drop the request holder without bypassing concurrent executions."""
        if self.owner_id is None or self.provider is None:
            return
        from deerflow.sandbox.lease import get_sandbox_lease_manager

        owner_id = self.owner_id
        self.owner_id = None
        await get_sandbox_lease_manager(self.provider).release_async(owner_id)


async def try_acquire_sandbox_for_request(
    request: Request,
    sandbox_provider,
    thread_id: str,
    *,
    user_id: str,
    app_config: AppConfig | None,
    owner_prefix: str = "gateway",
    release_on_last: bool = True,
) -> SandboxRequestLease:
    """Gate + acquire the thread sandbox for a Gateway sync path.

    Single entry point for the uploads/artifacts sandbox-sync paths so the
    deny/skip semantics live in one place: runs the ``sandbox:execute`` gate
    for the request's user, then acquires the sandbox under a unique request
    holder. Callers must await :meth:`SandboxRequestLease.release` after their
    last client operation.

    - denied role → no sandbox/owner and ``denied=True``: acquisition was skipped by policy;
      the primary operation (upload / artifact edit) proceeds without the
      sandbox copy.
    - allowed → ``sandbox`` is the acquired instance, or ``sandbox is None`` when
      the provider lost it right after acquiring (infrastructure error —
      callers surface it as 500 / RuntimeError respectively, since that is
      not a policy decision).
    - ``request is None`` (direct-call tests) and unresolvable users skip the
      gate — same fail-open semantics as the models routes' anonymous bypass.
    """
    from deerflow.sandbox.exceptions import SandboxAuthorizationError

    try:
        from app.gateway.deps import get_optional_user_from_request

        user = await get_optional_user_from_request(request) if request is not None else None
        if user is not None:
            # Real Starlette requests always expose ``state``.  Direct
            # embedded callers may provide only a lightweight request stub;
            # keep those calls on the configured default role instead of
            # attempting a database lookup that cannot succeed.
            request_state = getattr(request, "state", None)
            identity = await resolve_platform_identity(request, user) if request_state is not None else None
            await asyncio.to_thread(
                authorize_sandbox_for_request,
                user,
                is_internal=_is_internal_caller(request, user),
                platform_role=identity.get("role") if identity is not None else None,
                app_config=app_config,
            )
    except SandboxAuthorizationError:
        logger.info("Sandbox sync skipped: sandbox execution not permitted for this caller (thread_id=%s)", thread_id)
        return SandboxRequestLease(
            sandbox=None,
            sandbox_id=None,
            denied=True,
            owner_id=None,
            provider=None,
        )

    from deerflow.sandbox.lease import SandboxClientUnavailableError, get_sandbox_lease_manager

    owner_id = f"{owner_prefix}:{uuid.uuid4()}"
    try:
        sandbox_id = await get_sandbox_lease_manager(sandbox_provider).acquire_async(
            owner_id,
            thread_id,
            user_id=user_id,
            release_on_last=release_on_last,
        )
    except SandboxClientUnavailableError as error:
        # The manager already reconciled this acquire without binding our
        # holder. Preserve the callers' missing-client error path and avoid
        # requesting a second release.
        return SandboxRequestLease(
            sandbox=None,
            sandbox_id=error.sandbox_id,
            denied=False,
            owner_id=None,
            provider=sandbox_provider,
        )
    return SandboxRequestLease(
        sandbox=sandbox_provider.get(sandbox_id),
        sandbox_id=sandbox_id,
        denied=False,
        owner_id=owner_id,
        provider=sandbox_provider,
    )


def _is_internal_caller(request: Request, user: Any) -> bool:
    """Determine if the request originates from a trusted internal caller.

    Checks three signals (any one suffices):
    1. ``request.state.auth_source == AUTH_SOURCE_INTERNAL`` (set by AuthMiddleware).
    2. ``user.system_role == INTERNAL_SYSTEM_ROLE`` (synthetic internal user).
    3. The request carries a valid internal auth token header (decorator-only path
       where AuthMiddleware may not have stamped ``auth_source`` yet).
    """
    from app.gateway.auth_disabled import AUTH_SOURCE_INTERNAL
    from app.gateway.internal_auth import INTERNAL_AUTH_HEADER_NAME, INTERNAL_SYSTEM_ROLE, is_valid_internal_auth_token

    if getattr(getattr(request, "state", None), "auth_source", None) == AUTH_SOURCE_INTERNAL:
        return True
    if getattr(user, "system_role", None) == INTERNAL_SYSTEM_ROLE:
        return True
    # Decorator-only path: check the internal token header directly.
    internal_token = request.headers.get(INTERNAL_AUTH_HEADER_NAME) if hasattr(request, "headers") else None
    if internal_token and is_valid_internal_auth_token(internal_token):
        return True
    return False


_RBAC_IDENTITY_ATTR = "_ideer_rbac_user"


def _stash_rbac_identity(request: Request, *, user_id: str, department_id: str | None, role: str) -> None:
    """Cache the resolved RBAC identity on the request for this request only."""
    request.state._ideer_rbac_user = {
        "user_id": user_id,
        "department_id": department_id,
        "role": role,
    }


def _cached_rbac_identity(request: Request, user_id: str) -> dict[str, Any] | None:
    """Return the cached RBAC identity when it belongs to ``user_id``."""
    cached = getattr(getattr(request, "state", None), _RBAC_IDENTITY_ATTR, None)
    if not isinstance(cached, dict) or cached.get("user_id") != user_id:
        return None
    return cached


def cached_platform_role(request: Request, user_id: str) -> str | None:
    """Return the users_ext role already resolved on this request, if any.

    Synchronous read for callers that cannot ``await`` :func:`resolve_platform_identity`
    (e.g. the extension principal projection). Returns ``None`` when nothing
    was resolved for *user_id* on this request — trusted sources
    (internal/auth-disabled) and requests that never passed the auth
    middleware have no platform role to project, and callers must fail closed
    on that ``None`` instead of falling back to the legacy auth role.
    """
    identity = _cached_rbac_identity(request, user_id)
    return str(identity["role"]) if identity is not None else None


def _account_disabled_exception(
    *,
    status_code: int = status.HTTP_403_FORBIDDEN,
    message: str = "User account is disabled",
) -> HTTPException:
    """Build a structured account-disabled HTTPException aligned with frontend parseAuthError."""
    from app.gateway.auth.errors import AuthErrorCode, AuthErrorResponse

    return HTTPException(
        status_code=status_code,
        detail=AuthErrorResponse(code=AuthErrorCode.ACCOUNT_DISABLED, message=message).model_dump(),
    )


async def fetch_platform_user(user_id: str) -> Any | None:
    """Fetch a ``users_ext`` row by id, failing closed with HTTP 503 on store errors."""
    try:
        from sqlalchemy import select

        from app.agentplatform.rbac_models import UserModel
        from deerflow.persistence.engine import get_session_factory

        sf = get_session_factory()
        if sf is None:
            raise RuntimeError("Database not initialized")
        async with sf() as session:
            result = await session.execute(select(UserModel).where(UserModel.id == str(user_id)))
            return result.scalar_one_or_none()
    except Exception as exc:
        # Fail-closed: an RBAC lookup failure (DB down, engine missing) must
        # deny access rather than fall back to the legacy auth role.
        logger.error("RBAC lookup failed for user %s, denying access: %s", user_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authorization service temporarily unavailable",
        ) from exc


async def is_platform_user_disabled(user_id: str) -> bool | None:
    """Return ``users_ext.disabled`` for *user_id*, or ``None`` if no profile exists.

    Propagates HTTP 503 from :func:`fetch_platform_user` on database failures so
    authentication entry points fail closed.
    """
    ext_user = await fetch_platform_user(user_id)
    if ext_user is None:
        return None
    return bool(getattr(ext_user, "disabled", False))


async def resolve_internal_owner_platform_identity(request: Request, owner_user_id: str) -> dict[str, Any] | None:
    """Resolve and cache ``users_ext`` identity for a trusted internal owner.

    Returns the cached identity when already resolved on this request (avoiding
    duplicate SELECTs). Returns ``None`` when no ``users_ext`` profile exists.
    Raises HTTP 401 (``account_disabled``) when disabled, and HTTP 503 when the
    RBAC store cannot be read.
    """
    if not owner_user_id or not str(owner_user_id).strip():
        return None
    cached = _cached_rbac_identity(request, str(owner_user_id))
    if cached is not None:
        return cached
    ext_owner = await fetch_platform_user(owner_user_id)
    if ext_owner is None:
        return None
    if getattr(ext_owner, "disabled", False):
        raise _account_disabled_exception(
            status_code=status.HTTP_401_UNAUTHORIZED,
            message="Account disabled",
        )
    ext_role = getattr(ext_owner, "role", None)
    try:
        from app.agentplatform.rbac_models import UserRole

        role_value = UserRole(ext_role).value
    except (TypeError, ValueError):
        logger.warning("Internal owner %s has invalid RBAC role %r", owner_user_id, ext_role)
        return None
    ext_dept = getattr(ext_owner, "department_id", None)
    _stash_rbac_identity(
        request,
        user_id=str(owner_user_id),
        department_id=str(ext_dept) if ext_dept is not None else None,
        role=role_value,
    )
    return _cached_rbac_identity(request, str(owner_user_id))


async def resolve_platform_identity(request: Request, user: Any) -> dict[str, Any] | None:
    """Resolve the platform identity for *user* from ``users_ext``.

    The single authoritative read for per-request identity: trusted sources
    (internal token, auth-disabled mode) return ``None`` — they never
    impersonate a platform role. Session and PAT callers are fail-closed: a
    missing profile, a disabled flag, or an invalid role denies access (403)
    and a database failure degrades to 503. The result is cached on the
    request, so a role change or disable takes effect on the next request.
    """
    from app.gateway.auth_disabled import AUTH_SOURCE_AUTH_DISABLED, AUTH_SOURCE_INTERNAL

    auth_source = getattr(getattr(request, "state", None), "auth_source", None)
    if auth_source in (AUTH_SOURCE_INTERNAL, AUTH_SOURCE_AUTH_DISABLED):
        return None

    # Direct embedded callers used by library integrations may provide only a
    # role-bearing lightweight user object.  They do not pass through the
    # request middleware and therefore cannot perform an RBAC lookup; preserve
    # that explicit role while keeping real session/PAT requests fail-closed.
    user_id = getattr(user, "id", None)
    if user_id is None and auth_source is None:
        role = getattr(user, "system_role", None)
        if role is not None:
            return {"user_id": None, "department_id": None, "role": str(role)}
        return None

    cached = _cached_rbac_identity(request, str(user_id))
    if cached is not None:
        return cached

    from app.agentplatform.rbac_models import UserRole

    rbac_user = await fetch_platform_user(str(user.id))

    if rbac_user is None:
        logger.error("Authenticated user %s has no RBAC profile", user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Authenticated user has no RBAC profile")
    if rbac_user.disabled:
        raise _account_disabled_exception()
    try:
        UserRole(rbac_user.role)
    except (TypeError, ValueError):
        logger.error("Invalid role '%s' for user %s", rbac_user.role, user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Authenticated user has an invalid RBAC role") from None

    _stash_rbac_identity(
        request,
        user_id=str(user.id),
        department_id=str(rbac_user.department_id) if rbac_user.department_id is not None else None,
        role=str(rbac_user.role),
    )
    return _cached_rbac_identity(request, str(user.id))


async def _authenticate(request: Request) -> AuthContext:
    """Authenticate request and return AuthContext.

    Delegates to deps.get_optional_user_from_request() for the JWT→User pipeline.
    Returns AuthContext with user=None for anonymous requests.

    Permission mapping by platform role (users_ext):
    - super_admin / department_admin / user: all permissions
    - viewer: read-only (threads:read, runs:read)

    01-M5: this static mapping is intentionally coarser than the middleware
    path's ``resolve_route_permissions()`` provider evaluation (per-route
    permissions, PAT scope intersection). The two agree only while
    AuthMiddleware is mounted and ``request.state.auth`` is already resolved
    — any middleware-less composition (tests, embedding, future splits)
    silently degrades to "non-viewer means all permissions", with
    department_admin and user indistinguishable. Keep AuthMiddleware mounted
    or re-derive permissions through the provider path here if that ever
    changes.
    """
    from app.agentplatform.rbac_models import UserRole
    from app.gateway.deps import get_optional_user_from_request

    user = await get_optional_user_from_request(request)
    if user is None:
        return AuthContext(user=None, permissions=[])

    # Internal and auth-disabled requests have an explicit trusted source;
    # they do not impersonate a platform role from either user table.
    if _is_internal_caller(request, user):
        return AuthContext(user=user, permissions=list(_ALL_PERMISSIONS))

    identity = await resolve_platform_identity(request, user)

    # Authenticated non-viewer RBAC roles get the normal write-capable set.
    if identity is not None and identity.get("role") == UserRole.VIEWER.value:
        return AuthContext(user=user, permissions=_VIEWER_PERMISSIONS)
    return AuthContext(user=user, permissions=_ALL_PERMISSIONS)


def require_auth[**P, T](func: Callable[P, T]) -> Callable[P, T]:
    """Decorator that authenticates the request and enforces authentication.

    Independently raises HTTP 401 for unauthenticated requests, regardless of
    whether ``AuthMiddleware`` is present in the ASGI stack. Sets the resolved
    ``AuthContext`` on ``request.state.auth`` for downstream handlers.

    Must be placed ABOVE other decorators (executes after them).

    Usage:
        @router.get("/{thread_id}")
        @require_auth  # Bottom decorator (executes first after permission check)
        @require_permission("threads", "read")
        async def get_thread(thread_id: str, request: Request):
            auth: AuthContext = request.state.auth
            ...

    Raises:
        HTTPException: 401 if the request is unauthenticated.
        ValueError: If 'request' parameter is missing.
    """

    @functools.wraps(func)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        request = kwargs.get("request")
        if request is None and args:
            # FastAPI may pass request as a positional argument in some
            # decorator stacking scenarios.  Fall back to positional lookup.
            sig = inspect.signature(func)
            params = list(sig.parameters.keys())
            if params and params[0] == "request":
                request = args[0]
                kwargs["request"] = request
                args = args[1:]
        if request is None:
            # Unit tests may call decorated handlers directly without a
            # FastAPI Request object. Inject a minimal request stub when
            # the wrapped function declares `request`.
            if "request" in inspect.signature(func).parameters:
                kwargs["request"] = _make_test_request_stub()
            else:
                raise ValueError("require_auth decorator requires 'request' parameter")
            request = kwargs["request"]

        if isinstance(request, Request) and getattr(request, "_ideer_test_bypass_auth", False):
            logger.error("SECURITY: _ideer_test_bypass_auth set on real Request object -- ignoring")
            # Don't bypass -- fall through to normal auth

        if (getattr(request, "_ideer_test_bypass_auth", False) or getattr(request, "_deerflow_test_bypass_auth", False)) and not isinstance(request, Request):
            return await func(*args, **kwargs)

        # Authenticate and set context
        auth_context = await _authenticate(request)
        request.state.auth = auth_context

        if not auth_context.is_authenticated:
            raise HTTPException(status_code=401, detail="Authentication required")

        return await func(*args, **kwargs)

    return wrapper


def require_permission(
    resource: str,
    action: str,
    owner_check: bool = False,
    require_existing: bool = False,
) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """Decorator that checks permission for resource:action.

    Must be used AFTER @require_auth.

    Args:
        resource: Resource name (e.g., "threads", "runs")
        action: Action name (e.g., "read", "write", "delete")
        owner_check: If True, validates that the current user owns the resource.
                     Requires 'thread_id' path parameter and performs ownership check.
        require_existing: Only meaningful with ``owner_check=True``. If True, a
                          missing ``threads_meta`` row counts as a denial (404)
                          instead of "untracked legacy thread, allow". Use on
                          **destructive / mutating** routes (DELETE, PATCH,
                          state-update) so a deleted thread can't be re-targeted
                          by another user via the missing-row code path.

    Usage:
        # Read-style: legacy untracked threads are allowed
        @require_permission("threads", "read", owner_check=True)
        async def get_thread(thread_id: str, request: Request):
            ...

        # Destructive: thread row MUST exist and be owned by caller
        @require_permission("threads", "delete", owner_check=True, require_existing=True)
        async def delete_thread(thread_id: str, request: Request):
            ...

    Raises:
        HTTPException 401: If authentication required but user is anonymous
        HTTPException 403: If user lacks permission
        HTTPException 404: If owner_check=True but user doesn't own the thread
        ValueError: If owner_check=True but 'thread_id' parameter is missing
    """

    def decorator(func: Callable[P, T]) -> Callable[P, T]:
        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            # Bind the wrapped signature so a request passed positionally
            # (direct calls in unit tests, non-FastAPI callers) is honored
            # instead of colliding with an injected keyword stub.
            signature = inspect.signature(func)
            try:
                bound = signature.bind(*args, **kwargs)
            except TypeError:
                bound = None
            request = kwargs.get("request")
            if request is None and bound is not None:
                request = bound.arguments.get("request")
            if request is None:
                # Unit tests may call decorated route handlers directly — with
                # or without constructing a FastAPI Request object — and may
                # pass ``request`` positionally. The full-signature bind at
                # the top of this wrapper already recovered a positional
                # request, so only the stub injection for handlers that
                # declare ``request`` but received none remains here.
                if "request" in signature.parameters:
                    kwargs["request"] = _make_test_request_stub()
                else:
                    raise ValueError(f"require_permission decorator requires 'request' parameter on {func.__qualname__}")
                request = kwargs["request"]

            if isinstance(request, Request) and getattr(request, "_ideer_test_bypass_auth", False):
                logger.error("SECURITY: _ideer_test_bypass_auth set on real Request object -- ignoring")
                # Don't bypass -- fall through to normal auth

            if (getattr(request, "_ideer_test_bypass_auth", False) or getattr(request, "_deerflow_test_bypass_auth", False)) and not isinstance(request, Request):
                return await func(*args, **kwargs)

            auth: AuthContext = getattr(request.state, "auth", None)
            if auth is None:
                auth = await _authenticate(request)
                request.state.auth = auth

            if not auth.is_authenticated:
                raise HTTPException(status_code=401, detail="Authentication required")

            # Check permission
            if not auth.has_permission(resource, action):
                raise HTTPException(
                    status_code=403,
                    detail=f"Permission denied: {resource}:{action}",
                )

            # Owner check for thread-specific resources.
            #
            # 2.0-rc moved thread metadata into the SQL persistence layer
            # (``threads_meta`` table). We verify ownership via
            # ``ThreadMetaStore.check_access``: it returns True for
            # missing rows (untracked legacy thread) and for rows whose
            # ``user_id`` is NULL (shared / pre-auth data), so this is
            # strict-deny rather than strict-allow — only an *existing*
            # row with a *different* user_id triggers 404.
            if owner_check:
                thread_id = kwargs.get("thread_id")
                if thread_id is None and bound is not None:
                    thread_id = bound.arguments.get("thread_id")
                if thread_id is None:
                    raise ValueError("require_permission with owner_check=True requires 'thread_id' parameter")

                # Let the route handler produce its documented 422 for malformed
                # route-safe IDs before resolving the thread store. This keeps
                # validation independent from optional/degraded runtime services.
                from deerflow.utils.thread_id import validate_thread_id

                try:
                    validate_thread_id(thread_id)
                except ValueError:
                    return await func(*args, **kwargs)

                from app.gateway.deps import get_thread_store

                owner_user_id = str(auth.user.id)
                if getattr(auth.user, "system_role", None) == "internal":
                    from app.gateway.internal_auth import INTERNAL_OWNER_USER_ID_HEADER_NAME

                    requested_owner = getattr(request, "headers", {}).get(INTERNAL_OWNER_USER_ID_HEADER_NAME)
                    if requested_owner and requested_owner.strip():
                        owner_user_id = requested_owner.strip()

                thread_store = get_thread_store(request)
                allowed = await thread_store.check_access(
                    thread_id,
                    owner_user_id,
                    require_existing=require_existing,
                )
                if not allowed:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Thread {thread_id} not found",
                    )

            return await func(*args, **kwargs)

        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# RBAC permission checking for iDeer software factory
# ---------------------------------------------------------------------------


def _find_user_param(func: Callable) -> str:
    """Find the name of the parameter annotated as UserModel.

    Inspects the function signature to locate the user parameter dynamically,
    so require_role does not hardcode ``current_user`` as the parameter name.
    Falls back to ``"current_user"`` if no annotated parameter is found.
    """
    try:
        for name, param in inspect.signature(func).parameters.items():
            ann = param.annotation
            # Handle string annotations (from __future__ annotations)
            if isinstance(ann, str) and "UserModel" in ann:
                return name
            # Handle resolved type annotations
            if hasattr(ann, "__name__") and ann.__name__ == "UserModel":
                return name
    except (ValueError, TypeError):
        logger.debug("Failed to inspect function signature for UserModel parameter", exc_info=True)
    return "current_user"


def require_role(*roles: str):
    """Decorator: require the current user to have one of the specified roles.

    Finds the user parameter by inspecting the function's type annotations
    (looks for a parameter annotated as ``UserModel``). Falls back to
    ``current_user`` if no annotated parameter is found.

    Usage::

        @require_role("super_admin", "department_admin")
        async def admin_endpoint(current_user: UserModel = Depends(...)):
            ...
    """

    def decorator(func: Callable) -> Callable:
        user_param = _find_user_param(func)

        @functools.wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            current_user = kwargs.get(user_param)
            if current_user is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Authentication required",
                )
            if current_user.role not in roles:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Requires role: {', '.join(roles)}",
                )
            return await func(*args, **kwargs)

        return wrapper

    return decorator


def check_resource_access(
    user: UserModel,
    resource_owner_id: str | None,
    resource_department_id: str | None,
    resource_visibility: str,
) -> bool:
    """Check if *user* can read a resource based on RBAC visibility rules.

    Rules (in evaluation order):
    1. ``super_admin`` -- always allowed.
    2. Owner -- always allowed for own resources.
    3. ``public`` visibility -- allowed for everyone.
    4. ``department`` visibility -- allowed if user belongs to the same department.
    5. ``private`` visibility -- only owner and super_admin.

    Returns ``True`` when access is granted, ``False`` otherwise.
    """
    from app.agentplatform.rbac_models import ResourceVisibility, UserRole

    # super_admin: access everything
    if user.role == UserRole.SUPER_ADMIN:
        return True

    # Owner: always access own resources
    if resource_owner_id and user.id == resource_owner_id:
        return True

    # Public resources: everyone can access
    if resource_visibility == ResourceVisibility.PUBLIC:
        return True

    # Department resources: same department
    if resource_visibility == ResourceVisibility.DEPARTMENT:
        if user.department_id and resource_department_id and user.department_id == resource_department_id:
            return True

    return False


def check_resource_modify(
    user: UserModel,
    resource_owner_id: str | None,
    resource_department_id: str | None,
) -> bool:
    """Check if *user* can modify (edit/delete) a resource.

    Rules:
    1. Owner -- can modify own resources.

    Returns ``True`` when modification is allowed, ``False`` otherwise.
    """
    # Owner: modify own resources
    if resource_owner_id and user.id == resource_owner_id:
        return True

    return False


def filter_visible_resources(items: list, user: UserModel) -> list:
    """Filter a list of resources by visibility rules.

    Each item in *items* is expected to have ``owner_id``, ``department_id``,
    and ``visibility`` attributes (as plain attributes or via ``getattr``
    defaults).
    """
    return [
        item
        for item in items
        if check_resource_access(
            user,
            getattr(item, "owner_id", None),
            getattr(item, "department_id", None),
            getattr(item, "visibility", "private"),
        )
    ]


# ---------------------------------------------------------------------------
# FastAPI dependencies for RBAC user resolution
# ---------------------------------------------------------------------------


async def get_current_rbac_user(request: Request) -> UserModel:
    """FastAPI dependency: resolve the authenticated user to a ``UserModel``.

    Reads the ``User`` object already stamped on ``request.state.user`` by
    AuthMiddleware (JWT decoded once, no redundant work) and looks up the
    corresponding RBAC ``UserModel``. A valid request subject must already
    exist in both the authentication and RBAC user tables.

    Raises:
        HTTPException 401 if the request is not authenticated.
    """
    from app.agentplatform.rbac_models import UserRole

    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    user_id = str(user.id)

    if _is_internal_caller(request, user):
        return SimpleNamespace(
            id=user_id,
            username=getattr(user, "email", user_id),
            role="super_admin",
            department_id=None,
            disabled=False,
        )

    cached = _cached_rbac_identity(request, user_id)
    if cached is not None:
        return SimpleNamespace(
            id=user_id,
            username=getattr(user, "email", user_id),
            role=str(cached["role"]),
            department_id=cached.get("department_id"),
            disabled=False,
        )

    rbac_user = await fetch_platform_user(user_id)

    if rbac_user is not None and rbac_user.disabled:
        raise _account_disabled_exception()

    if rbac_user is None:
        logger.error("Authenticated user %s has no RBAC profile", user_id)
        raise HTTPException(status_code=403, detail="Authenticated user has no RBAC profile")

    # P2-AUTH-05: Validate role is a valid enum value
    try:
        role_value = UserRole(rbac_user.role).value
    except (TypeError, ValueError):
        logger.error("Invalid role '%s' for user %s", rbac_user.role, rbac_user.id)
        raise HTTPException(status_code=403, detail="Authenticated user has an invalid RBAC role")

    _stash_rbac_identity(
        request,
        user_id=user_id,
        department_id=str(rbac_user.department_id) if rbac_user.department_id is not None else None,
        role=role_value,
    )
    return rbac_user


async def get_optional_rbac_user(request: Request) -> UserModel | None:
    """Like ``get_current_rbac_user`` but returns ``None`` for unauthenticated requests."""
    user = getattr(request.state, "user", None)
    if user is None:
        return None
    try:
        return await get_current_rbac_user(request)
    except HTTPException as e:
        # Only swallow 401 (unauthenticated) — let callers see "no user".
        # Re-raise 403 (disabled) and everything else (500 DB errors, etc.)
        # so disabled users cannot silently access optional-auth endpoints.
        if e.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        return None
