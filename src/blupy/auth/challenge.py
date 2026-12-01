"""Parsing of the OTP challenge a fresh-device login returns."""

from __future__ import annotations

import base64
import re
from urllib.parse import unquote

from ..core.protobuf import Message
from ..core.session import OtpChallenge
from ..exceptions import ProtocolError

_OTP_PARAM = re.compile(r"otp_request=([^&]+)")


def parse_login_token(reply: Message) -> str | None:
    """The token at ``f2.f3`` when the device is trusted, else ``None``."""
    candidate = reply.text(2, 3)
    if candidate and candidate.count(".") == 2:
        return candidate
    return None


def parse_otp_challenge(reply: Message) -> OtpChallenge:
    """Read the challenge from a login reply that carries no token.

    The request id is inside the navigation URI at ``f5.f1`` as
    ``otp_request=<url-encoded base64 protobuf>`` whose ``f1`` is the id; the
    session id is ``f2.f3`` and the two timestamps are ``f2.f1.f1`` and
    ``f2.f2.f1``.
    """
    uri = reply.text(5, 1)
    if not uri:
        raise ProtocolError("login reply has neither a token nor an OTP navigation URI")
    match = _OTP_PARAM.search(uri)
    if not match:
        raise ProtocolError("login reply URI has no otp_request parameter")
    try:
        encoded = base64.b64decode(unquote(match.group(1)), validate=False)
    except ValueError as exc:
        raise ProtocolError("otp_request is not base64") from exc
    request_id = Message(encoded).text(1)
    if not request_id:
        raise ProtocolError("otp_request carries no request id")
    return OtpChallenge(
        request_id=request_id,
        session_id=reply.text(2, 3) or "",
        ts1=reply.integer(2, 1, 1) or 0,
        ts2=reply.integer(2, 2, 1) or 0,
    )
