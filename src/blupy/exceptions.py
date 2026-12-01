"""Exception hierarchy for BluPy.

Every error BluPy raises derives from :class:`BluError`, so a single
``except BluError`` catches all of them. The tree is::

    BluError
    ├── ConfigurationError
    ├── TransportError
    │   ├── RequestNotSentError
    │   └── AmbiguousRequestError
    ├── ProtocolError
    ├── CryptoError
    ├── GatewayError
    │   ├── UnauthorizedError
    │   ├── ClientRequestError
    │   └── ServerSideError
    ├── AuthError
    │   ├── NotLoggedInError
    │   ├── OTPRequiredError
    │   ├── NoPendingOTPError
    │   ├── ReauthenticationRequired
    │   └── DeviceNotTrustedError
    ├── SessionStoreError
    │   └── PassphraseRequiredError
    ├── WriteSafetyError
    │   ├── PreviewExpiredError
    │   └── PreviewMismatchError
    ├── TransferNotAvailableError
    ├── NotFoundError
    └── PluginError
"""

from __future__ import annotations

import json
from typing import Any


class BluError(Exception):
    """Base class for every error raised by BluPy."""


class ConfigurationError(BluError):
    """A configuration value is missing, malformed or contradictory."""


class TransportError(BluError):
    """The HTTP exchange with the gateway failed below the HTTP status level."""

    def __init__(self, message: str, *, path: str = "", request_id: str = "") -> None:
        super().__init__(message)
        self.path = path
        self.request_id = request_id


class RequestNotSentError(TransportError):
    """The request never reached the gateway (connect failure, proxy refusal).

    Safe to treat as "nothing happened" even for write operations.
    """


class AmbiguousRequestError(TransportError):
    """The request may have reached the gateway but no complete answer arrived.

    For write operations the outcome is unknown and must be looked up.
    """


class ProtocolError(BluError):
    """A gateway reply could not be decoded the way the route expects."""


class CryptoError(BluError):
    """A cryptographic operation failed (bad key, failed authentication tag)."""


class GatewayError(BluError):
    """The gateway answered with a non-2xx HTTP status.

    Attributes:
        status: the HTTP status code.
        path: the gateway route.
        body: the raw response body.
        message: the gateway's own message when the body is JSON with a
            ``message`` key, usually Persian.
        request_id: the ``x-request-id`` that was sent.
    """

    def __init__(self, status: int, path: str, body: bytes, *, request_id: str = "") -> None:
        self.status = status
        self.path = path
        self.body = body
        self.request_id = request_id
        self.message = _gateway_message(body)
        detail = f": {self.message}" if self.message else ""
        super().__init__(f"gateway answered {status} for {path}{detail}")


class UnauthorizedError(GatewayError):
    """HTTP 401: the token or signature was rejected."""


class ClientRequestError(GatewayError):
    """HTTP 4xx other than 401."""


class ServerSideError(GatewayError):
    """HTTP 5xx."""


class AuthError(BluError):
    """Authentication state does not allow the requested operation."""


class NotLoggedInError(AuthError):
    """No session exists for the selected account."""


class OTPRequiredError(AuthError):
    """The gateway asked for an OTP; finish with ``auth.verify_otp(code)``."""


class NoPendingOTPError(AuthError):
    """``verify_otp`` was called without a pending OTP challenge."""


class ReauthenticationRequired(AuthError):
    """The token expired and no password is available to renew it silently."""


class DeviceNotTrustedError(AuthError):
    """A silent renewal was answered with an OTP challenge instead of a token.

    The bank no longer trusts this device; log in interactively again.
    """


class SessionStoreError(BluError):
    """The session store could not read, write or decrypt a session."""


class PassphraseRequiredError(SessionStoreError):
    """No OS keyring is usable and no session passphrase was configured."""


class WriteSafetyError(BluError):
    """A write operation was refused by BluPy's safety rules."""


class PreviewExpiredError(WriteSafetyError):
    """The preview is older than the configured preview lifetime."""


class PreviewMismatchError(WriteSafetyError):
    """The preview was not issued by this client, was altered, or was already used."""


class TransferNotAvailableError(BluError):
    """No transfer method is enabled for the destination, or the requested one is not.

    Attributes:
        reason: the gateway's own reason text, when it gave one.
        methods: the methods the gateway reported.
    """

    def __init__(self, message: str, *, reason: str | None, methods: tuple[Any, ...]) -> None:
        super().__init__(message if not reason else f"{message}: {reason}")
        self.reason = reason
        self.methods = methods


class NotFoundError(BluError):
    """A looked-up object (profile, transaction, card) does not exist."""


class PluginError(BluError):
    """A plugin could not be registered, set up or torn down."""


def _gateway_message(body: bytes) -> str | None:
    """Extract ``message`` from a JSON error body, or ``None``."""
    if not body or body[:1] not in (b"{", b"["):
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if isinstance(payload, dict):
        message = payload.get("message")
        if isinstance(message, str):
            return message
    return None


def gateway_error_for(status: int, path: str, body: bytes, *, request_id: str = "") -> GatewayError:
    """Build the most specific :class:`GatewayError` subclass for ``status``."""
    if status == 401:
        return UnauthorizedError(status, path, body, request_id=request_id)
    if 400 <= status < 500:
        return ClientRequestError(status, path, body, request_id=request_id)
    if status >= 500:
        return ServerSideError(status, path, body, request_id=request_id)
    return GatewayError(status, path, body, request_id=request_id)
