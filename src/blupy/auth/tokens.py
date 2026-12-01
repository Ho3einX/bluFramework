"""Token helpers: JWT expiry and locating a JWT inside a protobuf reply."""

from __future__ import annotations

import json
import time

from ..core.crypto import b64url_decode
from ..core.protobuf import LENGTH_DELIMITED, decode_prefix


def looks_like_jwt(text: str) -> bool:
    """Three dot-separated parts with a JSON header (``eyJ`` prefix)."""
    return text.startswith("eyJ") and text.count(".") == 2


def jwt_expiry(token: str, default_ttl: float, now: float | None = None) -> float:
    """Absolute expiry (epoch seconds) from the unverified ``exp`` claim.

    The signature is not checked: the token is opaque to the client and only
    its lifetime matters here. Falls back to ``now + default_ttl``.
    """
    current = time.time() if now is None else now
    parts = token.split(".")
    if len(parts) != 3:
        return current + default_ttl
    try:
        claims = json.loads(b64url_decode(parts[1]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return current + default_ttl
    exp = claims.get("exp") if isinstance(claims, dict) else None
    if isinstance(exp, (int, float)) and not isinstance(exp, bool):
        return float(exp)
    return current + default_ttl


def find_jwt(data: bytes, max_depth: int = 6) -> str | None:
    """Depth-first search for the first JWT-shaped text in a protobuf tree."""
    return _search(data, 0, max_depth)


def _search(data: bytes, depth: int, max_depth: int) -> str | None:
    if not data or depth > max_depth:
        return None
    fields, rest = decode_prefix(data)
    if rest:
        return None
    for item in fields:
        if item.wire != LENGTH_DELIMITED or not isinstance(item.value, bytes):
            continue
        try:
            text = item.value.decode("utf-8")
        except UnicodeDecodeError:
            text = ""
        if looks_like_jwt(text):
            return text
        nested = _search(item.value, depth + 1, max_depth)
        if nested:
            return nested
    return None
