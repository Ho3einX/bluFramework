"""``client.auth``: login, OTP, status and logout."""

from __future__ import annotations

from ..auth.manager import AuthManager, AuthStatus, LoginResult
from ..core.session import SessionState


class AuthService:
    """Authentication namespace.

    A fresh device needs ``login`` then ``verify_otp``. A trusted device gets
    a token from ``login`` alone, and later calls renew it silently while a
    password is available in memory or from the password provider.
    """

    def __init__(self, manager: AuthManager) -> None:
        self._manager = manager

    async def login(self, username: str, password: str) -> LoginResult:
        """Log in. Check ``result.otp_required`` and call :meth:`verify_otp` if set."""
        return await self._manager.login(username, password)

    async def verify_otp(self, code: str) -> LoginResult:
        """Finish a fresh-device login with the SMS code."""
        return await self._manager.verify_otp(code)

    async def status(self) -> AuthStatus:
        """Stored session state; does not contact the gateway."""
        return await self._manager.status()

    async def ensure(self) -> SessionState:
        """Return a session with a fresh token, renewing if needed."""
        return await self._manager.ensure()

    async def logout(self, *, forget_device: bool = True) -> None:
        """Delete the stored session; see :meth:`AuthManager.logout`."""
        await self._manager.logout(forget_device=forget_device)
