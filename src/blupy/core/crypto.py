"""Transport cryptography used by the gateway.

* ECDH over P-256; the raw 32-byte shared secret is used directly, with no
  KDF, as both the AES-256-GCM key and the HMAC-SHA256 key.
* Sealed values are ``nonce(12) || ciphertext || tag(16)`` with no AAD.
* Authenticated requests carry an RFC 7797 detached JWS (``b64: false``)
  signed with HMAC-SHA256.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from collections.abc import Mapping
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..exceptions import CryptoError

NONCE_SIZE = 12
TAG_SIZE = 16
SECRET_SIZE = 32


def b64url_encode(data: bytes) -> str:
    """Base64url without padding."""
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    """Decode base64url, tolerating missing padding."""
    padded = text + "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


class EphemeralKey:
    """A P-256 key pair for one key exchange.

    BluPy creates a fresh key pair per key exchange and never persists the
    private key; only the derived secret is stored with the session.
    """

    __slots__ = ("_private",)

    def __init__(self, private_key: ec.EllipticCurvePrivateKey | None = None) -> None:
        self._private = private_key or ec.generate_private_key(ec.SECP256R1())

    @classmethod
    def from_private_value(cls, value: int) -> EphemeralKey:
        """Build a key from a raw private scalar (used by known-answer tests)."""
        return cls(ec.derive_private_key(value, ec.SECP256R1()))

    def public_spki(self) -> bytes:
        """The public key as DER SubjectPublicKeyInfo, as the gateway expects."""
        return self._private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )

    def shared_secret(self, peer_spki: bytes) -> bytes:
        """Raw ECDH output with the peer's DER SPKI public key."""
        peer = load_public_spki(peer_spki)
        return self._private.exchange(ec.ECDH(), peer)

    def __repr__(self) -> str:
        return "EphemeralKey(P-256)"


def load_public_spki(der: bytes) -> ec.EllipticCurvePublicKey:
    """Load a DER SPKI P-256 public key."""
    try:
        key = serialization.load_der_public_key(der)
    except ValueError as exc:
        raise CryptoError("server public key is not valid DER SPKI") from exc
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
        raise CryptoError("server public key is not a P-256 key")
    return key


def _check_key(key: bytes) -> None:
    if len(key) != SECRET_SIZE:
        raise CryptoError(f"session secret must be {SECRET_SIZE} bytes, got {len(key)}")


def seal(key: bytes, plaintext: bytes, nonce: bytes | None = None) -> bytes:
    """AES-256-GCM encrypt; return ``nonce || ciphertext || tag``."""
    _check_key(key)
    iv = nonce if nonce is not None else os.urandom(NONCE_SIZE)
    if len(iv) != NONCE_SIZE:
        raise CryptoError("nonce must be 12 bytes")
    return iv + AESGCM(key).encrypt(iv, plaintext, None)


def open_sealed(key: bytes, blob: bytes) -> bytes:
    """Inverse of :func:`seal`; raise :class:`CryptoError` if authentication fails."""
    _check_key(key)
    if len(blob) < NONCE_SIZE + TAG_SIZE:
        raise CryptoError("sealed value is too short")
    try:
        return AESGCM(key).decrypt(blob[:NONCE_SIZE], blob[NONCE_SIZE:], None)
    except InvalidTag as exc:
        raise CryptoError("sealed value failed authentication") from exc


def jws_header(kid: str, request_id: str) -> dict[str, Any]:
    """The protected header the gateway expects, bound to ``request_id``."""
    return {"alg": "HS256", "kid": kid, "crit": ["b64"], "b64": False, "requestId": request_id}


def _encode_header(header: Mapping[str, Any]) -> str:
    raw = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return b64url_encode(raw)


def sign_detached(key: bytes, header: Mapping[str, Any], payload: bytes) -> str:
    """Produce ``header..signature`` over the unencoded payload (RFC 7797)."""
    _check_key(key)
    encoded = _encode_header(header)
    mac = hmac.new(key, encoded.encode("ascii") + b"." + payload, hashlib.sha256).digest()
    return f"{encoded}..{b64url_encode(mac)}"


def verify_detached(key: bytes, token: str, payload: bytes) -> dict[str, Any]:
    """Check a detached JWS and return its header; raise :class:`CryptoError` if invalid."""
    parts = token.split(".")
    if len(parts) != 3 or parts[1] != "":
        raise CryptoError("not a detached JWS")
    expected = hmac.new(key, parts[0].encode("ascii") + b"." + payload, hashlib.sha256).digest()
    if not hmac.compare_digest(expected, b64url_decode(parts[2])):
        raise CryptoError("JWS signature mismatch")
    header = json.loads(b64url_decode(parts[0]).decode("utf-8"))
    if not isinstance(header, dict):
        raise CryptoError("JWS header is not an object")
    return header
