"""Local email/password authentication provider."""

import logging

from app.gateway.auth.models import User
from app.gateway.auth.password import hash_password_async, needs_rehash, verify_password_async
from app.gateway.auth.providers import AuthProvider
from app.gateway.auth.repositories.base import UserRepository

logger = logging.getLogger(__name__)


class LocalAuthProvider(AuthProvider):
    """Email/password authentication provider using local database."""

    def __init__(self, repository: UserRepository):
        """Initialize with a UserRepository.

        Args:
            repository: UserRepository implementation (SQLite)
        """
        self._repo = repository

    async def authenticate(self, credentials: dict) -> User | None:
        """Authenticate with email and password.

        Args:
            credentials: dict with 'email' and 'password' keys

        Returns:
            User if authentication succeeds, None otherwise
        """
        email = credentials.get("email")
        password = credentials.get("password")

        if not email or not password:
            return None

        user = await self._repo.get_user_by_email(email)
        if user is None:
            return None

        # Operator-disabled account (#3462 gap 3 / users_ext authority):
        # no password is even compared — the failure is indistinguishable from
        # unknown-credentials to the caller, so nothing about the account state
        # leaks through the login path (the distinct ACCOUNT_DISABLED code is
        # surfaced only by the session dependency once a token exists).
        # users_ext.disabled is authoritative when a profile exists; a store
        # error propagates as HTTP 503 (fail-closed).
        from app.gateway.authz import is_platform_user_disabled

        ext_disabled = await is_platform_user_disabled(str(user.id))
        if ext_disabled is True or (ext_disabled is None and getattr(user, "disabled", False)):
            return None

        if user.password_hash is None:
            # OAuth user without local password
            return None

        if not await verify_password_async(password, user.password_hash):
            return None

        if needs_rehash(user.password_hash):
            try:
                user.password_hash = await hash_password_async(password)
                await self._repo.update_user(user)
            except Exception:
                # Rehash is an opportunistic upgrade; a transient DB error must not
                # prevent an otherwise-valid login from succeeding.
                logger.warning("Failed to rehash password for user %s; login will still succeed", user.email, exc_info=True)

        return user

    async def get_user(self, user_id: str) -> User | None:
        """Get user by ID."""
        return await self._repo.get_user_by_id(user_id)

    async def create_user(self, email: str, password: str | None = None, system_role: str = "user", needs_setup: bool = False) -> User:
        """Create a new local user.

        Args:
            email: User email address
            password: Plain text password (will be hashed)
            system_role: Role to assign ("admin" or "user")
            needs_setup: If True, user must complete setup on first login

        Returns:
            Created User instance
        """
        password_hash = await hash_password_async(password) if password else None
        user = User(
            email=email,
            password_hash=password_hash,
            system_role=system_role,
            needs_setup=needs_setup,
        )
        return await self._repo.create_user(user)

    async def create_oauth_user(
        self,
        *,
        email: str,
        oauth_provider: str,
        oauth_id: str,
        system_role: str = "user",
    ) -> User:
        """Create a passwordless user linked to an OAuth identity."""
        user = User(
            email=email,
            password_hash=None,
            system_role=system_role,
            oauth_provider=oauth_provider,
            oauth_id=oauth_id,
        )
        return await self._repo.create_user(user)

    async def create_first_admin(self, email: str, password: str) -> User | None:
        """Create the first admin account, or return None if one already exists.

        The check and the insert are one atomic claim in the repository, so
        concurrent first-boot requests cannot both succeed.

        Args:
            email: Admin email address
            password: Plain text password (will be hashed)

        Returns:
            Created admin User, or None if the system already has an admin
        """
        password_hash = await hash_password_async(password)
        user = User(email=email, password_hash=password_hash, system_role="admin", needs_setup=False)
        return await self._repo.create_first_admin(user)

    async def get_user_by_oauth(self, provider: str, oauth_id: str) -> User | None:
        """Get user by OAuth provider and ID."""
        return await self._repo.get_user_by_oauth(provider, oauth_id)

    async def count_users(self) -> int:
        """Return total number of registered users."""
        return await self._repo.count_users()

    async def count_admin_users(self) -> int:
        """LEGACY-ONLY: Count rows with legacy ``users.system_role == 'admin'``.

        Ignores ``users_ext.role`` and ``disabled`` and is NOT an RBAC authority.
        Do not use for administrator checks; query ``users_ext`` instead.
        """
        return await self._repo.count_admin_users()

    async def update_user(self, user: User) -> User:
        """Update an existing user."""
        return await self._repo.update_user(user)

    async def get_user_by_email(self, email: str) -> User | None:
        """Get user by email."""
        return await self._repo.get_user_by_email(email)
