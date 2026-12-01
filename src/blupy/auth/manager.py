"""Login, OTP, token tracking and single-flight renewal.

Renewal is a silent re-login (fresh key exchange plus login). It needs the
password, which BluPy never writes to disk: it is kept in process memory for
the client's lifetime (``keep_password_in_memory``) or supplied on demand by a
``password_provider`` callable. A renewal that is answered with an OTP
challenge means the bank no longer trusts the device; BluPy raises
:class:`~blupy.exceptions.DeviceNotTrustedError` and keeps the challenge so
``verify_otp`` can finish it.
"""

from __future__ import annotations

import asyncio
import enum
import inspect
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from ..core import blocks, routes
from ..core.blocks import ProfileScope
from ..core.config import BluConfig
from ..core.crypto import EphemeralKey, seal
from ..core.engine import Engine
from ..core.protobuf import Message, Writer
from ..core.protocol import SigningKeys
from ..core.session import SessionState
from ..core.store import SessionStore
from ..exceptions import (
    AuthError,
    DeviceNotTrustedError,
    NoPendingOTPError,
    NotLoggedInError,
    OTPRequiredError,
    ProtocolError,
    ReauthenticationRequired,
)
from .challenge import parse_login_token, parse_otp_challenge
from .tokens import find_jwt, jwt_expiry

PasswordProvider = Callable[[str], "Awaitable[str | None] | str | None"]

OTP_REQUEST_CONSTANT = 119


class LoginStatus(enum.Enum):
    """Outcome of a login step."""

    AUTHENTICATED = "authenticated"
    OTP_REQUIRED = "otp_required"


@dataclass(frozen=True)
class LoginResult:
    """Result of :meth:`AuthManager.login` or :meth:`AuthManager.verify_otp`."""

    status: LoginStatus
    account: str
    otp_request_id: str | None = None
    expires_at: float | None = None

    @property
    def otp_required(self) -> bool:
        """True when ``verify_otp`` must be called next."""
        return self.status is LoginStatus.OTP_REQUIRED


@dataclass(frozen=True)
class AuthStatus:
    """A snapshot of the stored session."""

    logged_in: bool
    account: str | None
    username: str | None
    device_id: str | None
    token_fresh: bool
    expires_in: float
    otp_pending: bool
    scope: ProfileScope | None


class AuthManager:
    """Owns the session of one named account."""

    def __init__(
        self,
        config: BluConfig,
        engine: Engine,
        store: SessionStore,
        *,
        account: str | None = None,
        password_provider: PasswordProvider | None = None,
        rand: Callable[[int], bytes] = os.urandom,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._config = config
        self._engine = engine
        self._store = store
        self._account = account
        self._explicit_account = account is not None
        self._password_provider = password_provider
        self._rand = rand
        self._clock = clock
        self._state: SessionState | None = None
        self._loaded = False
        self._password: bytearray | None = None
        self._lock: asyncio.Lock | None = None
        engine.bind_keys(self)

    @property
    def account(self) -> str | None:
        """The account name sessions are stored under."""
        return self._account

    @property
    def state(self) -> SessionState | None:
        """The loaded session, if any."""
        return self._state

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    async def load(self) -> SessionState | None:
        """Load the stored session once."""
        if not self._loaded:
            self._state = await asyncio.to_thread(self._store.load, self._account)
            if self._state is not None and self._account is None:
                self._account = await asyncio.to_thread(self._store.current)
            self._loaded = True
        return self._state

    async def _persist(self) -> None:
        if self._state is not None:
            await asyncio.to_thread(self._store.save, self._state, self._account)

    def _remember(self, password: str) -> None:
        self._forget_password()
        if self._config.keep_password_in_memory:
            self._password = bytearray(password.encode("utf-8"))

    def _forget_password(self) -> None:
        if self._password is not None:
            for i in range(len(self._password)):
                self._password[i] = 0
            self._password = None

    async def _renewal_password(self, username: str) -> str | None:
        if self._password is not None:
            return bytes(self._password).decode("utf-8")
        if self._password_provider is None:
            return None
        value = self._password_provider(username)
        if inspect.isawaitable(value):
            value = await value
        return value if isinstance(value, str) and value else None

    async def _device_id_for(self, username: str) -> str:
        if self._state is not None and self._state.username == username:
            return self._state.device_id
        stored = await asyncio.to_thread(self._store.load, self._account or username)
        if stored is not None and stored.username == username:
            return stored.device_id
        return str(uuid.uuid4())

    async def _key_exchange(self, device_id: str) -> tuple[bytes, str]:
        key = EphemeralKey()
        body = (
            Writer()
            .raw(blocks.app_block(self._config, device_id, rand=self._rand))
            .bytes(2, blocks.device_id_bytes(device_id))
            .bytes(3, key.public_spki())
            .varint(4, self._config.platform)
            .build()
        )
        reply = Message((await self._engine.call(routes.KEY_EXCHANGE, body)).body)
        server_spki = reply.bytes_at(3)
        if not server_spki:
            raise ProtocolError("key exchange returned no server key")
        kid = reply.text(2) or device_id.replace("-", "")
        return key.shared_secret(server_spki), kid

    def _login_body(self, device_id: str, username: str, password: str, secret: bytes) -> bytes:
        credentials = (
            Writer()
            .text(1, username)
            .message(2, Writer().bytes(1, seal(secret, password.encode("utf-8"), self._rand(12))))
        )
        return (
            Writer()
            .raw(blocks.app_block(self._config, device_id, rand=self._rand))
            .message(3, Writer().message(3, credentials))
            .message(4, blocks.device_block(self._config, device_id))
            .text(5, self._config.default_profile_id)
            .build()
        )

    async def login(self, username: str, password: str) -> LoginResult:
        """Start a session.

        On a trusted device this returns ``AUTHENTICATED``; on a fresh device
        it returns ``OTP_REQUIRED`` and :meth:`verify_otp` finishes the login.
        """
        if not username or not password:
            raise AuthError("username and password are required")
        await self.load()
        if not self._explicit_account and self._account != username:
            self._account = username
            self._state = None
        return await self._login(username, password)

    async def _login(self, username: str, password: str) -> LoginResult:
        device_id = await self._device_id_for(username)
        secret, kid = await self._key_exchange(device_id)
        body = self._login_body(device_id, username, password, secret)
        reply = Message((await self._engine.call(routes.LOGIN, body)).body)
        previous = self._state
        scope = (
            previous.scope
            if previous is not None and previous.username == username
            else ProfileScope(self._config.default_profile_id, self._config.default_profile_type)
        )
        state = SessionState(
            username=username,
            device_id=device_id,
            secret=secret,
            kid=kid,
            scope=scope,
            created_at=self._clock(),
        )
        token = parse_login_token(reply)
        self._remember(password)
        if token:
            state.token = token
            state.expires_at = jwt_expiry(token, self._config.default_token_ttl, self._clock())
            self._state = state
            await self._persist()
            return LoginResult(
                LoginStatus.AUTHENTICATED, self._account or username, expires_at=state.expires_at
            )
        state.pending_otp = parse_otp_challenge(reply)
        self._state = state
        await self._persist()
        return LoginResult(
            LoginStatus.OTP_REQUIRED,
            self._account or username,
            otp_request_id=state.pending_otp.request_id,
        )

    def _otp_body(self, state: SessionState, code: str) -> bytes:
        otp = state.pending_otp
        if otp is None or state.secret is None:
            raise NoPendingOTPError("no OTP challenge is pending; call login() first")
        timing = (
            Writer()
            .message(1, Writer().varint(1, otp.ts1))
            .message(2, Writer().varint(1, otp.ts2))
            .text(3, otp.session_id or str(uuid.uuid4()))
        )
        header = (
            Writer()
            .bytes(1, self._rand(16))
            .message(4, timing)
            .message(8, blocks.device_sub_block(self._config, state.device_id))
            .message(9, blocks.locale_block(self._config))
            .message(11, blocks.client_info(self._config))
        )
        request = (
            Writer()
            .text(1, otp.request_id)
            .message(2, Writer().varint(1, otp.ts1))
            .message(3, Writer().varint(1, OTP_REQUEST_CONSTANT))
        )
        sealed = Writer().bytes(1, seal(state.secret, code.encode("utf-8"), self._rand(12)))
        return Writer().message(1, header).message(2, request).message(3, sealed).build()

    async def verify_otp(self, code: str) -> LoginResult:
        """Finish a fresh-device login with the code sent to the phone.

        The code is sent sealed and is never stored.
        """
        code = code.strip()
        if not code.isdigit():
            raise AuthError("the OTP code must be digits")
        state = await self.load()
        if state is None:
            raise NoPendingOTPError("no session; call login() first")
        body = self._otp_body(state, code)
        if state.secret is None or state.kid is None:
            raise NoPendingOTPError("the pending login has no key material; call login() again")
        keys = SigningKeys(secret=state.secret, kid=state.kid)
        reply = await self._engine.call(routes.OTP_VERIFY, body, keys=keys)
        token = find_jwt(reply.body)
        if not token:
            raise ProtocolError("OTP verification succeeded but no token was found in the reply")
        state.token = token
        state.expires_at = jwt_expiry(token, self._config.default_token_ttl, self._clock())
        state.pending_otp = None
        await self._persist()
        return LoginResult(
            LoginStatus.AUTHENTICATED, self._account or state.username, expires_at=state.expires_at
        )

    async def ensure(self) -> SessionState:
        """A session with a fresh token, renewing silently when needed."""
        state = await self.load()
        if state is None:
            raise NotLoggedInError("no stored session; call auth.login() first")
        if state.token is None and state.pending_otp is not None:
            raise OTPRequiredError("login is waiting for an OTP; call auth.verify_otp(code)")
        if state.is_fresh(self._config.token_margin, self._clock()):
            return state
        return await self._renew(state.token, force=False)

    async def _renew(self, stale_token: str | None, *, force: bool) -> SessionState:
        async with self._get_lock():
            state = self._state
            if state is None:
                raise NotLoggedInError("no stored session; call auth.login() first")
            if state.token != stale_token and state.is_fresh(
                self._config.token_margin, self._clock()
            ):
                return state
            if not force and state.is_fresh(self._config.token_margin, self._clock()):
                return state
            password = await self._renewal_password(state.username)
            if password is None:
                raise ReauthenticationRequired(
                    "the token expired and no password is available; call auth.login() again "
                    "or pass a password_provider"
                )
            result = await self._login(state.username, password)
            if result.otp_required:
                raise DeviceNotTrustedError(
                    "renewal was answered with an OTP challenge: the device is no longer "
                    "trusted. Call auth.verify_otp(code) with the code sent to the phone."
                )
            if self._state is None:
                raise NotLoggedInError("renewal did not produce a session")
            return self._state

    async def signing_keys(self) -> SigningKeys:
        """Keys for a signed call; see :class:`~blupy.core.engine.KeySource`."""
        state = await self.ensure()
        if state.secret is None or state.kid is None:
            raise NotLoggedInError("session has no key material; log in again")
        return SigningKeys(secret=state.secret, kid=state.kid, token=state.token)

    async def renew_after_unauthorized(self, rejected_token: str | None) -> None:
        """Renew once after a 401, sharing the work with concurrent callers."""
        await self._renew(rejected_token, force=True)

    async def set_scope(self, scope: ProfileScope) -> None:
        """Make ``scope`` the default for data calls and persist it."""
        state = await self.ensure()
        state.scope = scope
        await self._persist()

    async def status(self) -> AuthStatus:
        """Snapshot of the stored session without contacting the gateway."""
        state = await self.load()
        if state is None:
            return AuthStatus(False, self._account, None, None, False, 0.0, False, None)
        return AuthStatus(
            logged_in=state.token is not None,
            account=self._account or state.username,
            username=state.username,
            device_id=state.device_id,
            token_fresh=state.is_fresh(self._config.token_margin, self._clock()),
            expires_in=state.expires_in(self._clock()),
            otp_pending=state.pending_otp is not None,
            scope=state.scope,
        )

    async def logout(self, *, forget_device: bool = True) -> None:
        """Drop the session and the in-memory password.

        With ``forget_device`` (the default) the device id is erased too, so
        the next login needs an OTP. With ``forget_device=False`` only the
        token and key material are erased and the device id is kept.
        """
        await self.load()
        self._forget_password()
        name = self._account or (self._state.username if self._state else None)
        if name is None:
            return
        if forget_device or self._state is None:
            await asyncio.to_thread(self._store.delete, name)
        else:
            kept = SessionState(
                username=self._state.username,
                device_id=self._state.device_id,
                scope=self._state.scope,
                created_at=self._state.created_at,
            )
            await asyncio.to_thread(self._store.delete, name)
            await asyncio.to_thread(self._store.save, kept, name)
        self._state = None
        self._loaded = False

    def close(self) -> None:
        """Wipe the in-memory password."""
        self._forget_password()
