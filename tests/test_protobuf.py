"""The wire-format codec."""

from __future__ import annotations

import pytest

from blupy.core.protobuf import (
    Message,
    Writer,
    decode_fields,
    decode_prefix,
    encode_key,
    encode_varint,
    read_varint,
)
from blupy.exceptions import ProtocolError


@pytest.mark.parametrize(
    ("value", "encoded"),
    [
        (0, b"\x00"),
        (1, b"\x01"),
        (127, b"\x7f"),
        (128, b"\x80\x01"),
        (300, b"\xac\x02"),
        (2**63, b"\x80\x80\x80\x80\x80\x80\x80\x80\x80\x01"),
        (-1, b"\xff\xff\xff\xff\xff\xff\xff\xff\xff\x01"),
    ],
)
def test_varint_known_answers(value: int, encoded: bytes) -> None:
    assert encode_varint(value) == encoded
    decoded, pos = read_varint(encoded, 0)
    assert pos == len(encoded)
    assert decoded == (value if value >= 0 else value + 2**64)


def test_key_encoding() -> None:
    assert encode_key(1, 2) == b"\x0a"
    assert encode_key(998, 2) == encode_varint((998 << 3) | 2)
    with pytest.raises(ValueError):
        encode_key(0, 0)


def test_writer_and_message_round_trip() -> None:
    inner = Writer().text(1, "main").varint(2, 1).message(3, Writer().text(1, "acct"))
    data = Writer().message(10, inner).varint(4, 41).bytes(5, b"\x00\xff").text(6, "سلام").build()
    msg = Message(data)
    assert msg.text(10, 1) == "main"
    assert msg.integer(10, 2) == 1
    assert msg.text(10, 3, 1) == "acct"
    assert msg.integer(4) == 41
    assert msg.text(4) == "41"
    assert msg.bytes_at(5) == b"\x00\xff"
    assert msg.text(6) == "سلام"
    assert msg.text(99) is None
    assert msg.message(10, 99, 1) is None


def test_repeated_fields() -> None:
    data = Writer().text(3, "a").text(3, "b").message(4, Writer().varint(1, 7)).build()
    msg = Message(data)
    assert msg.texts(3) == ["a", "b"]
    assert [m.integer(1) for m in msg.messages(4)] == [7]
    assert msg.messages(9) == []


def test_integer_from_decimal_text() -> None:
    msg = Message(Writer().text(1, "42").text(2, "x").build())
    assert msg.integer(1) == 42
    with pytest.raises(ProtocolError):
        msg.integer(2)


def test_strict_decoding_errors() -> None:
    with pytest.raises(ProtocolError):
        decode_fields(b"\x0a\x05ab")
    with pytest.raises(ProtocolError):
        decode_fields(b"\x08")
    with pytest.raises(ProtocolError):
        decode_fields(b"\x0b")
    with pytest.raises(ProtocolError):
        Message(b"\x0a\x01\xff").text(1)


def test_fixed_width_fields() -> None:
    data = b"\x09" + b"\x00" * 8 + b"\x15" + b"\x01\x02\x03\x04"
    fields = decode_fields(data)
    assert [(f.number, f.wire) for f in fields] == [(1, 1), (2, 5)]
    with pytest.raises(ProtocolError):
        Message(data).text(1)


def test_decode_prefix_keeps_rest() -> None:
    good = Writer().text(1, "ok").build()
    fields, rest = decode_prefix(good + b"\x0a\x09short")
    assert len(fields) == 1
    assert rest == b"\x0a\x09short"


def test_non_message_path_raises() -> None:
    msg = Message(Writer().bytes(1, b"\xff\xff").build())
    with pytest.raises(ProtocolError):
        msg.text(1, 2)


def test_walk_yields_outer_before_inner() -> None:
    inner = Writer().bytes(1, b"leaf-bytes").build()
    data = Writer().bytes(2, inner).build()
    walked = list(Message(data).walk_length_delimited())
    assert walked[0] == data
    assert walked[1] == inner
    assert b"leaf-bytes" in walked


def test_tree_view() -> None:
    data = (
        Writer()
        .message(1, Writer().text(1, "hello").varint(2, 5))
        .text(3, "a1")
        .text(3, "b2")
        .bytes(4, b"\x00\x01")
        .build()
    )
    tree = Message(data).to_tree()
    assert tree == {"1": {"1": "hello", "2": "5"}, "3": ["a1", "b2"], "4": {"b64": "AAE="}}


def test_message_equality_and_repr() -> None:
    a = Message(b"\x08\x01")
    assert a == Message(b"\x08\x01")
    assert hash(a) == hash(Message(b"\x08\x01"))
    assert "2 bytes" in repr(a)
