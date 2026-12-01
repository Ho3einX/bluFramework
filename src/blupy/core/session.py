"""In-memory session state and its JSON form.

A session never holds the password or an OTP code. It holds the device id,
the ECDH-derived secret and ``kid``, the token and its expiry, the default
profile scope and, while a login waits for an OTP, the OTP *challenge* (the
server's request id and timestamps, not the code).
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field
from typing import Any

from ..exceptions import SessionStoreError
from .blocks import ProfileScope

SCHEMA_VERSION = 1


@dataclass(frozen=True)
class OtpChallenge:
    """A pending OTP challenge returned by a fresh-device login."""

    request_id: str
    session_id: str
    ts1: int
    ts2: int


@dataclass
class SessionState:
    """Everything needed to sign calls for one account."""

    username: str
    device_id: str
    secret: bytes | None = field(default=None, repr=False)
    kid: str | None = None
    token: str | None = field(default=None, repr=False)
    expires_at: float | None = None
    scope: ProfileScope = field(default_factory=ProfileScope)
    pending_otp: OtpChallenge | None = None
    created_at: float = field(default_factory=time.time)

    def is_fresh(self, margin: float, now: float | None = None) -> bool:
        """Whether a token exists and has more than ``margin`` seconds left."""
        if not self.token or self.expires_at is None:
            return False
        return (now if now is not None else time.time()) < self.expires_at - margin

    def expires_in(self, now: float | None = None) -> float:
        """Seconds of token life left, never negative."""
        if self.expires_at is None:
            return 0.0
        return max(0.0, self.expires_at - (now if now is not None else time.time()))

    def to_json(self) -> dict[str, Any]:
        """Serialisable form for the session store."""
        return {
            "v": SCHEMA_VERSION,
            "username": self.username,
            "device_id": self.device_id,
            "secret": base64.b64encode(self.secret).decode("ascii") if self.secret else None,
            "kid": self.kid,
            "token": self.token,
            "expires_at": self.expires_at,
            "scope": {
                "profile_id": self.scope.profile_id,
                "profile_type": self.scope.profile_type,
                "account_number": self.scope.account_number,
            },
            "pending_otp": None
            if self.pending_otp is None
            else {
                "request_id": self.pending_otp.request_id,
                "session_id": self.pending_otp.session_id,
                "ts1": self.pending_otp.ts1,
                "ts2": self.pending_otp.ts2,
            },
            "created_at": self.created_at,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> SessionState:
        """Rebuild a session; raise :class:`SessionStoreError` on bad data."""
        if data.get("v") != SCHEMA_VERSION:
            raise SessionStoreError(f"unsupported session schema version {data.get('v')!r}")
        try:
            scope = data.get("scope") or {}
            otp = data.get("pending_otp")
            secret = data.get("secret")
            return cls(
                username=str(data["username"]),
                device_id=str(data["device_id"]),
                secret=base64.b64decode(secret) if secret else None,
                kid=data.get("kid"),
                token=data.get("token"),
                expires_at=data.get("expires_at"),
                scope=ProfileScope(
                    profile_id=str(scope.get("profile_id", "main")),
                    profile_type=int(scope.get("profile_type", 1)),
                    account_number=scope.get("account_number"),
                ),
                pending_otp=None
                if not otp
                else OtpChallenge(
                    request_id=str(otp["request_id"]),
                    session_id=str(otp["session_id"]),
                    ts1=int(otp["ts1"]),
                    ts2=int(otp["ts2"]),
                ),
                created_at=float(data.get("created_at", time.time())),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise SessionStoreError("stored session is malformed") from exc
