"""Bind personal MCP authority to fresh Gateway account records."""

import asyncio
from contextlib import asynccontextmanager

from app.agentplatform.rbac_models import UserRole
from app.gateway.auth_disabled import AUTH_DISABLED_USER_ID, is_auth_disabled
from app.gateway.authz import fetch_platform_user
from deerflow.mcp.personal_access import set_personal_mcp_admin_checker

_PERSONAL_MCP_ADMIN_ROLES = frozenset({"admin", UserRole.SUPER_ADMIN.value})


async def _is_current_admin(owner: str) -> bool:
    if is_auth_disabled() and owner == AUTH_DISABLED_USER_ID:
        return True
    try:
        ext_user = await fetch_platform_user(owner)
    except Exception:
        return False
    if ext_user is None or getattr(ext_user, "disabled", True) is not False:
        return False
    role = ext_user.role.value if hasattr(ext_user.role, "value") else ext_user.role
    return role in _PERSONAL_MCP_ADMIN_ROLES


@asynccontextmanager
async def personal_mcp_authority():
    loop = asyncio.get_running_loop()

    async def check(owner: str) -> bool:
        if asyncio.get_running_loop() is loop:
            return await _is_current_admin(owner)
        # Synchronous tool discovery runs on assembly workers with their own
        # loops. Keep the shared database pool on the Gateway's owning loop.
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(_is_current_admin(owner), loop))

    previous = set_personal_mcp_admin_checker(check)
    try:
        yield
    finally:
        set_personal_mcp_admin_checker(previous)
