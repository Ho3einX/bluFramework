"""Sans-IO request preparation: headers, request ids and JWS binding."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field

from .config import BluConfig
from .crypto import jws_header, sign_detached
from .routes import Route

REDACTED_HEADERS = frozenset({"authorization", "x-jws-signature", "cookie", "set-cookie"})


@dataclass(frozen=True)
class SigningKeys:
    """What a signed request needs: the session secret, ``kid`` and token."""

    secret: bytes = field(repr=False)
    kid: str
    token: str | None = field(default=None, repr=False)


@dataclass
class OutgoingRequest:
    """A fully prepared request, as plugins and middleware see it."""

    route: Route
    method: str
    url: str
    headers: dict[str, str]
    body: bytes
    request_id: str
    attempt: int = 1

    def redacted_headers(self) -> dict[str, str]:
        """Headers with credentials replaced, safe to log."""
        return redact_headers(self.headers)


@dataclass
class IncomingResponse:
    """A raw gateway reply."""

    status: int
    headers: dict[str, str]
    body: bytes
    http_version: str
    elapsed: float
    request_id: str

    @property
    def ok(self) -> bool:
        """True for a 2xx status."""
        return 200 <= self.status < 300


def redact_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Copy ``headers`` with secret-bearing values replaced by ``<redacted>``."""
    return {k: ("<redacted>" if k.lower() in REDACTED_HEADERS else v) for k, v in headers.items()}


def new_request_id() -> str:
    """A fresh ``x-request-id``."""
    return str(uuid.uuid4())


def build_request(
    config: BluConfig,
    route: Route,
    body: bytes,
    keys: SigningKeys | None,
    request_id: str | None = None,
    attempt: int = 1,
) -> OutgoingRequest:
    """Assemble URL and headers, signing the body when ``route.signed``.

    The JWS ``requestId`` claim is bound to the ``x-request-id`` header, so a
    retry must call this again to get a new id and a new signature.
    """
    rid = request_id or new_request_id()
    headers = {
        "user-agent": config.user_agent,
        "accept-language": config.locale_header,
        "origin": config.origin,
        "referer": config.origin + "/",
        "x-request-id": rid,
        "content-type": route.content_type,
    }
    if route.signed:
        if keys is None:
            raise ValueError(f"route {route.path} must be signed but no session keys are available")
        headers["x-jws-signature"] = sign_detached(keys.secret, jws_header(keys.kid, rid), body)
        if keys.token:
            headers["authorization"] = "Bearer " + keys.token
    return OutgoingRequest(
        route=route,
        method="POST",
        url=config.route_url(route.version, route.path),
        headers=headers,
        body=body,
        request_id=rid,
        attempt=attempt,
    )
