"""Known-answer and round-trip tests for the transport crypto."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from blupy.core.crypto import (
    EphemeralKey,
    b64url_decode,
    b64url_encode,
    jws_header,
    load_public_spki,
    open_sealed,
    seal,
    sign_detached,
    verify_detached,
)
from blupy.exceptions import CryptoError


def test_aes_gcm_known_answer_empty_plaintext() -> None:
    key = bytes(32)
    nonce = bytes(12)
    assert (
        seal(key, b"", nonce).hex()
        == "000000000000000000000000" + "530f8afbc74536b9a963b4f1c4cb738b"
    )


def test_aes_gcm_known_answer_zero_block() -> None:
    key = bytes(32)
    blob = seal(key, bytes(16), bytes(12))
    assert blob[12:28].hex() == "cea7403d4d606b6e074ec5d3baf39d18"
    assert blob[28:].hex() == "d0d1c8a799996bf0265b98b5d48ab919"
    assert open_sealed(key, blob) == bytes(16)


def test_seal_round_trip_and_tamper() -> None:
    key = bytes(range(32))
    blob = seal(key, "رمز".encode())
    assert len(blob) == 12 + len("رمز".encode()) + 16
    assert open_sealed(key, blob).decode() == "رمز"
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(CryptoError):
        open_sealed(key, tampered)
    with pytest.raises(CryptoError):
        open_sealed(bytes(32), blob)
    with pytest.raises(CryptoError):
        seal(b"short", b"x")


def test_ecdh_rfc5903_known_answer() -> None:
    i = int("C88F01F510D9AC3F70A292DAA2316DE544E9AAB8AFE84049C62A9C57862D1433", 16)
    r = int("C6EF9C5D78AE012A011164ACB397CE2088685D8F06BF9BE0B283AB46476BEE53", 16)
    initiator = EphemeralKey.from_private_value(i)
    responder = EphemeralKey.from_private_value(r)
    expected = "D6840F6B42F6EDAFD13116E0E12565202FEF8E9ECE7DCE03812464D04B9442DE".lower()
    assert initiator.shared_secret(responder.public_spki()).hex() == expected
    assert responder.shared_secret(initiator.public_spki()).hex() == expected


def test_ecdh_round_trip_and_spki() -> None:
    a, b = EphemeralKey(), EphemeralKey()
    assert a.shared_secret(b.public_spki()) == b.shared_secret(a.public_spki())
    assert len(a.shared_secret(b.public_spki())) == 32
    spki = a.public_spki()
    assert spki[:2] == b"\x30\x59"
    load_public_spki(spki)
    with pytest.raises(CryptoError):
        load_public_spki(b"not der")


def test_b64url() -> None:
    assert b64url_encode(b"\xfb\xff") == "-_8"
    assert b64url_decode("-_8") == b"\xfb\xff"


def test_detached_jws_known_answer() -> None:
    key = bytes([0x0B]) * 32
    header = jws_header("kid-1", "11111111-2222-3333-4444-555555555555")
    payload = b"\x0a\x02hi"
    token = sign_detached(key, header, payload)
    encoded_header, empty, signature = token.split(".")
    assert empty == ""
    expected_header = (
        '{"alg":"HS256","kid":"kid-1","crit":["b64"],"b64":false,'
        '"requestId":"11111111-2222-3333-4444-555555555555"}'
    )
    assert base64.urlsafe_b64decode(encoded_header + "==").decode() == expected_header
    mac = hmac.new(key, encoded_header.encode() + b"." + payload, hashlib.sha256).digest()
    assert signature == base64.urlsafe_b64encode(mac).rstrip(b"=").decode()
    assert token == (
        "eyJhbGciOiJIUzI1NiIsImtpZCI6ImtpZC0xIiwiY3JpdCI6WyJiNjQiXSwiYjY0IjpmYWxzZSwicmVxdWVzdElk"
        "IjoiMTExMTExMTEtMjIyMi0zMzMzLTQ0NDQtNTU1NTU1NTU1NTU1In0.." + signature
    )
    assert verify_detached(key, token, payload)["requestId"].startswith("1111")
    with pytest.raises(CryptoError):
        verify_detached(key, token, payload + b"x")


def test_empty_body_signature() -> None:
    key = bytes(32)
    token = sign_detached(key, {"alg": "HS256"}, b"")
    header = json.loads(b64url_decode(token.split(".")[0]))
    assert header == {"alg": "HS256"}
    assert verify_detached(key, token, b"") == header
