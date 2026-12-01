"""BluPy: an unofficial, native Python SDK for the Blu Bank gateway.

Not affiliated with, endorsed by or supported by Blu Bank or Saman Bank.

    from blupy import Blu

    with Blu() as blu:
        result = blu.auth.login("username", "password")
        if result.otp_required:
            blu.auth.verify_otp(input("SMS code: "))
        print(blu.account.balance().total)
"""

from .client import AsyncBlu
from .core.blocks import ProfileScope
from .core.config import BluConfig
from .core.store import SessionStore
from .exceptions import (
    AmbiguousRequestError,
    AuthError,
    BluError,
    ClientRequestError,
    ConfigurationError,
    CryptoError,
    DeviceNotTrustedError,
    GatewayError,
    NoPendingOTPError,
    NotFoundError,
    NotLoggedInError,
    OTPRequiredError,
    PassphraseRequiredError,
    PluginError,
    PreviewExpiredError,
    PreviewMismatchError,
    ProtocolError,
    ReauthenticationRequired,
    RequestNotSentError,
    ServerSideError,
    SessionStoreError,
    TransferNotAvailableError,
    TransportError,
    UnauthorizedError,
    WriteSafetyError,
)
from .models.transfer import Outcome, TransferMethod
from .plugins import BluPlugin
from .sync import Blu

__version__ = "0.1.0"

__all__ = [
    "AmbiguousRequestError",
    "AsyncBlu",
    "AuthError",
    "Blu",
    "BluConfig",
    "BluError",
    "BluPlugin",
    "ClientRequestError",
    "ConfigurationError",
    "CryptoError",
    "DeviceNotTrustedError",
    "GatewayError",
    "NoPendingOTPError",
    "NotFoundError",
    "NotLoggedInError",
    "OTPRequiredError",
    "Outcome",
    "PassphraseRequiredError",
    "PluginError",
    "PreviewExpiredError",
    "PreviewMismatchError",
    "ProfileScope",
    "ProtocolError",
    "ReauthenticationRequired",
    "RequestNotSentError",
    "ServerSideError",
    "SessionStore",
    "SessionStoreError",
    "TransferMethod",
    "TransferNotAvailableError",
    "TransportError",
    "UnauthorizedError",
    "WriteSafetyError",
    "__version__",
]
