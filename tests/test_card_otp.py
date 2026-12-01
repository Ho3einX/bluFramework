"""Decryption of the dynamic second password."""

from __future__ import annotations

import pytest

from blupy.core.crypto import seal
from blupy.core.protobuf import Message, Writer
from blupy.exceptions import CryptoError, ProtocolError
from blupy.services.cards import decode_card_otp

SECRET = bytes(range(32))


def reply(f3: bytes) -> Message:
    window = Writer().text(1, "34819").message(2, Writer().varint(1, 1700000000))
    window.message(3, Writer().varint(1, 120))
    return Message(Writer().message(2, window).bytes(3, f3).build())


def test_sealed_value_at_top_level() -> None:
    otp = decode_card_otp(reply(seal(SECRET, b"654321")), SECRET)
    assert otp.code == "654321"
    assert otp.valid_from == 1700000000 and otp.expires_at == 1700000120


def test_sealed_value_nested() -> None:
    nested = Writer().message(1, Writer().bytes(2, seal(SECRET, b"111222"))).build()
    assert decode_card_otp(reply(nested), SECRET).code == "111222"


def test_wrong_key_and_missing() -> None:
    with pytest.raises(CryptoError):
        decode_card_otp(reply(seal(SECRET, b"654321")), bytes(32))
    with pytest.raises(ProtocolError):
        decode_card_otp(Message(b""), SECRET)
