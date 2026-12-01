"""An offline stand-in for the Blu gateway, driven by sanitized fixtures.

It performs the real handshake (ECDH P-256 with its own key), decrypts the
sealed password and OTP, verifies every detached JWS signature and its
request-id binding, and checks the Bearer token, so the client's protocol
core is exercised end to end without a network.
"""

from __future__ import annotations

import base64
import json
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from blupy.core.crypto import EphemeralKey, open_sealed, verify_detached
from blupy.core.protobuf import Message, Writer
from blupy.exceptions import CryptoError

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    """The parsed fixture file ``tests/fixtures/<name>.json``."""
    return json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))


def encode_tree(node: Any) -> bytes:
    """Encode a recorded JSON tree back into protobuf bytes.

    Dicts are messages keyed by field number, lists are repeated fields,
    ``{"b64": ...}`` is raw bytes, ``None`` is an empty value, decimal strings
    without a leading zero that fit in 64 bits become varints and every other
    string is UTF-8 text. The reference recorded responses through a lossy
    view, so this is an approximation of the original bytes, exact for every
    field BluPy reads.
    """
    if node is None:
        return b""
    if isinstance(node, dict):
        if set(node) == {"b64"}:
            return base64.b64decode(node["b64"])
        out = Writer()
        tail = b""
        for key in sorted((k for k in node if k != "_b64"), key=int):
            values = node[key] if isinstance(node[key], list) else [node[key]]
            for value in values:
                _encode_field(out, int(key), value)
        if "_b64" in node:
            tail = base64.b64decode(node["_b64"])
        return out.build() + tail
    if isinstance(node, str):
        return node.encode("utf-8")
    raise TypeError(f"cannot encode {node!r}")


def _encode_field(out: Writer, number: int, value: Any) -> None:
    if isinstance(value, str) and _is_varint_text(value):
        out.varint(number, int(value))
    else:
        out.bytes(number, encode_tree(value))


def _is_varint_text(text: str) -> bool:
    if not text.isascii() or not text.isdigit():
        return False
    if len(text) > 1 and text.startswith("0"):
        return False
    return int(text) < 2**64


def fixture_bytes(name: str) -> bytes:
    """Protobuf bytes of a tree fixture."""
    return encode_tree(load_fixture(name)["tree"])


def make_jwt(ttl: float = 900, now: float | None = None) -> str:
    """An unsigned-looking JWT with an ``exp`` claim, like the gateway's RS256 token."""
    issued = time.time() if now is None else now

    def part(obj: dict[str, Any]) -> str:
        raw = json.dumps(obj, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    claims = {"sub": "fixture", "exp": int(issued + ttl), "jti": uuid.uuid4().hex}
    return f"{part({'alg': 'RS256', 'typ': 'JWT'})}.{part(claims)}.c2lnbmF0dXJl"


ROUTE_FIXTURES: dict[str, str] = {
    "user/profile/get": "profile",
    "account-profile/profile/list": "profiles",
    "deposit-fund/recent-card/list": "recent_cards",
    "account/card/list/all": "card_list",
    "account/owner/get": "owner",
    "account/transaction/merchant-categories/list": "merchant_categories",
    "transfer/user-accounts/list/recent": "transfer_recent",
    "contact/recent/list": "contacts",
    "general/banks/list": "banks",
    "general/banner/list": "banners",
    "cashback/category/list": "cashback_categories",
    "cashback/vendor/list": "cashback_vendors",
    "mobile-charge/payment/recent/phone/list": "charge_recent",
    "internet-package/payment/recent/phone/list": "internet_recent",
    "cheque/registry/list": "cheques",
    "transfer/scheduled/contract/list/all": "transfer_scheduled",
    "transfer/methods/list/available": "transfer_methods",
    "transfer/create": "transfer_create",
    "payment-link/list": "payment_link_list",
    "payment-link/create": "payment_link_create",
    "payment-link/validate": "payment_link_validate",
}

EMPTY_ROUTES = {
    "account/card/list/processed",
    "account/transaction/hashtag/list",
    "bill/favorite/list",
    "general/onboarding-slides/list",
    "junior/children/list",
    "payment-link/receipt",
    "account-profile/profile/switch",
    "transfer/cancel",
}

Handler = Callable[["Recorded"], "httpx.Response | None"]


@dataclass
class Recorded:
    """One request the fake gateway received."""

    path: str
    version: str
    headers: dict[str, str]
    body: bytes
    jws_header: dict[str, Any] | None = None

    @property
    def message(self) -> Message:
        """The request body as a protobuf view."""
        return Message(self.body)


@dataclass
class FakeGateway:
    """Configurable fake gateway. Use :meth:`transport` with ``AsyncBlu``."""

    username: str = "sample"
    password: str = "correct horse"
    otp_code: str = "123456"
    trusted: bool = False
    token_ttl: float = 900
    kid: str = "fixture-kid"
    requests: list[Recorded] = field(default_factory=list)
    overrides: dict[str, list[Handler]] = field(default_factory=dict)
    routes: dict[str, bytes] = field(default_factory=dict)
    secret: bytes | None = None
    token: str | None = None
    login_delay: float = 0.0
    trusted_devices: set[str] = field(default_factory=set)
    current_device: str | None = None
    card_otp_code: str = "337921"

    def transport(self) -> httpx.MockTransport:
        """An ``httpx.MockTransport`` that serves this gateway."""
        return httpx.MockTransport(self._handle)

    def count(self, path: str) -> int:
        """How many requests hit ``path``."""
        return Counter(r.path for r in self.requests)[path]

    def last(self, path: str) -> Recorded:
        """The most recent request to ``path``."""
        return [r for r in self.requests if r.path == path][-1]

    def on(self, path: str, *handlers: Handler) -> None:
        """Queue one-shot handlers for ``path``; a handler returning None falls through."""
        self.overrides.setdefault(path, []).extend(handlers)

    def revoke_token(self) -> None:
        """Invalidate the current token server-side."""
        self.token = "revoked"

    async def _handle(self, request: httpx.Request) -> httpx.Response:
        url = request.url.path
        prefix = "/openapi/"
        assert url.startswith(prefix), url
        version, path = url[len(prefix) :].split("/", 1)
        body = await request.aread()
        record = Recorded(path=path, version=version, headers=dict(request.headers), body=body)
        self.requests.append(record)
        queue = self.overrides.get(path)
        if queue:
            handler = queue.pop(0)
            result = handler(record)
            if result is not None:
                return result
        if path == "session/key-exchange":
            return self._key_exchange(record)
        if path == "session/login":
            return await self._login(record)
        auth = self._check_signature(record)
        if auth is not None:
            return auth
        if path == "user/otp/verify":
            return self._otp_verify(record)
        if self._needs_token(record):
            return httpx.Response(401, json={"code": 401, "message": "unauthorized"})
        return self._route(record)

    def _key_exchange(self, record: Recorded) -> httpx.Response:
        msg = record.message
        client_spki = msg.bytes_at(3)
        assert client_spki, "key exchange without a client key"
        assert msg.integer(4) == 3, "platform must be 3"
        device = uuid.UUID(bytes=msg.bytes_at(2) or b"").hex
        app_device = msg.bytes_at(1, 8, 998)
        assert app_device == bytes.fromhex(device), "app block device id mismatch"
        server = EphemeralKey()
        self.secret = server.shared_secret(client_spki)
        self.current_device = device
        reply = Writer().text(2, self.kid).bytes(3, server.public_spki()).build()
        return httpx.Response(200, content=reply)

    async def _login(self, record: Recorded) -> httpx.Response:
        import asyncio

        if self.login_delay:
            await asyncio.sleep(self.login_delay)
        msg = record.message
        assert self.secret is not None
        username = msg.text(3, 3, 1)
        sealed = msg.bytes_at(3, 3, 2, 1) or b""
        password = open_sealed(self.secret, sealed).decode()
        assert msg.text(5) == "main"
        assert msg.bytes_at(4, 1) == bytes.fromhex(self.current_device or "")
        if username != self.username or password != self.password:
            return httpx.Response(400, json={"code": 400, "message": "bad credentials"})
        if self.trusted or self.current_device in self.trusted_devices:
            self.token = make_jwt(self.token_ttl)
            return httpx.Response(
                200, content=Writer().message(2, Writer().text(3, self.token)).build()
            )
        otp_request = base64.b64encode(Writer().text(1, "otp-request-1").build()).decode()
        uri = f"blubank://otp?otp_request={quote(otp_request)}&x=1"
        reply = (
            Writer()
            .message(
                2,
                Writer()
                .message(1, Writer().varint(1, 1700000000))
                .message(2, Writer().varint(1, 1700000120))
                .text(3, "otp-session"),
            )
            .message(5, Writer().text(1, uri))
            .build()
        )
        return httpx.Response(200, content=reply)

    def _check_signature(self, record: Recorded) -> httpx.Response | None:
        signature = record.headers.get("x-jws-signature")
        if not signature or self.secret is None:
            return httpx.Response(401, json={"code": 401, "message": "missing signature"})
        try:
            header = verify_detached(self.secret, signature, record.body)
        except (CryptoError, ValueError):
            return httpx.Response(401, json={"code": 401, "message": "bad signature"})
        if header.get("requestId") != record.headers.get("x-request-id"):
            return httpx.Response(401, json={"code": 401, "message": "request id mismatch"})
        if header.get("kid") != self.kid or header.get("b64") is not False:
            return httpx.Response(401, json={"code": 401, "message": "bad header"})
        record.jws_header = header
        return None

    def _needs_token(self, record: Recorded) -> bool:
        bearer = record.headers.get("authorization", "")
        return not self.token or bearer != f"Bearer {self.token}"

    def _otp_verify(self, record: Recorded) -> httpx.Response:
        msg = record.message
        assert self.secret is not None
        assert msg.text(2, 1) == "otp-request-1"
        assert msg.integer(2, 3, 1) == 119
        assert msg.integer(1, 4, 1, 1) == 1700000000
        assert msg.text(1, 4, 3) == "otp-session"
        code = open_sealed(self.secret, msg.bytes_at(3, 1) or b"").decode()
        if code != self.otp_code:
            return httpx.Response(400, json={"code": 400, "message": "wrong code"})
        if self.current_device:
            self.trusted_devices.add(self.current_device)
        self.token = make_jwt(self.token_ttl)
        reply = Writer().message(2, Writer().message(4, Writer().text(7, self.token))).build()
        return httpx.Response(200, content=reply)

    def _route(self, record: Recorded) -> httpx.Response:
        path = record.path
        if path in self.routes:
            return httpx.Response(200, content=self.routes[path])
        if path == "account/deposit/list/all":
            party = record.message.text(3, 5)
            name = "deposit_list_party" if party else "deposit_list"
            return httpx.Response(200, content=fixture_bytes(name))
        if path == "account/transaction/list/all":
            if record.message.message(3) is not None and record.message.text(3, 1):
                return httpx.Response(200, content=fixture_bytes("transaction_detail"))
            return httpx.Response(200, content=fixture_bytes("transaction_list"))
        if path == "account/card/otp/generate":
            return httpx.Response(200, content=self._card_otp())
        if path == "identities/":
            return httpx.Response(200, json=load_fixture("identities")["json"])
        if path == "transfer/get":
            return httpx.Response(500, content=load_fixture("gateway_error_500")["body"].encode())
        if path in ROUTE_FIXTURES:
            return httpx.Response(200, content=fixture_bytes(ROUTE_FIXTURES[path]))
        if path in EMPTY_ROUTES:
            return httpx.Response(200, content=b"")
        return httpx.Response(404, json={"code": 404, "message": f"unknown route {path}"})

    def _card_otp(self) -> bytes:
        from blupy.core.crypto import seal

        assert self.secret is not None
        window = load_fixture("card_otp_window")["json"]
        sealed = seal(self.secret, self.card_otp_code.encode())
        wrapped = Writer().bytes(1, sealed).build()
        return (
            Writer()
            .message(
                2,
                Writer()
                .text(1, window["otpRequest"])
                .message(2, Writer().varint(1, window["validFrom"]))
                .message(3, Writer().varint(1, window["expiresIn"])),
            )
            .message(3, wrapped)
            .build()
        )
