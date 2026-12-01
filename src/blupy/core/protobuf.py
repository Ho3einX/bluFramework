"""A small, schema-less protobuf wire-format codec.

The gateway speaks plain protobuf with no published ``.proto``. Fields are
addressed by number, so this module offers two things:

* :class:`Writer`, a fluent encoder for building request bodies;
* :class:`Message`, a lazily decoded read-only view with path accessors that
  know how to read text, integers and nested messages.

Whether a length-delimited field is text or a nested message is decided by the
caller (the route schema), never guessed, except in :meth:`Message.to_tree`,
which renders a best-effort debugging view.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Union

from ..exceptions import ProtocolError

VARINT = 0
FIXED64 = 1
LENGTH_DELIMITED = 2
FIXED32 = 5

_MAX_U64 = (1 << 64) - 1

_Bytes = bytes

TreeValue = Union[str, None, "TreeDict", list["TreeValue"]]
TreeDict = dict[str, TreeValue]


def encode_varint(value: int) -> bytes:
    """Encode an integer as a protobuf varint.

    Negative values use 64-bit two's complement, as protobuf ``int64`` does.
    """
    if value < 0:
        value += 1 << 64
    if value > _MAX_U64:
        raise ValueError(f"varint out of range: {value}")
    out = bytearray()
    while value > 0x7F:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def encode_key(number: int, wire: int) -> bytes:
    """Encode a field key (field number and wire type)."""
    if number < 1:
        raise ValueError(f"field numbers start at 1, got {number}")
    return encode_varint((number << 3) | wire)


def read_varint(data: bytes, pos: int) -> tuple[int, int]:
    """Read a varint at ``pos``; return ``(value, next_pos)``."""
    result = 0
    shift = 0
    while True:
        if pos >= len(data):
            raise ProtocolError("truncated varint")
        byte = data[pos]
        pos += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise ProtocolError("varint longer than 10 bytes")


@dataclass(frozen=True)
class Field:
    """One decoded field.

    ``value`` is an ``int`` for varints and ``bytes`` for every other wire type.
    """

    number: int
    wire: int
    value: int | bytes


def _read_field(data: bytes, pos: int) -> tuple[Field, int]:
    key, pos = read_varint(data, pos)
    number, wire = key >> 3, key & 7
    if number < 1:
        raise ProtocolError("field number 0")
    if wire == VARINT:
        value, pos = read_varint(data, pos)
        return Field(number, wire, value), pos
    if wire == LENGTH_DELIMITED:
        size, pos = read_varint(data, pos)
        end = pos + size
        if end > len(data):
            raise ProtocolError("truncated length-delimited field")
        return Field(number, wire, bytes(data[pos:end])), end
    if wire == FIXED64:
        if pos + 8 > len(data):
            raise ProtocolError("truncated fixed64 field")
        return Field(number, wire, bytes(data[pos : pos + 8])), pos + 8
    if wire == FIXED32:
        if pos + 4 > len(data):
            raise ProtocolError("truncated fixed32 field")
        return Field(number, wire, bytes(data[pos : pos + 4])), pos + 4
    raise ProtocolError(f"unsupported wire type {wire}")


def decode_fields(data: bytes) -> list[Field]:
    """Decode every top-level field of ``data``; raise on malformed input."""
    fields: list[Field] = []
    pos = 0
    while pos < len(data):
        item, pos = _read_field(data, pos)
        fields.append(item)
    return fields


def decode_prefix(data: bytes) -> tuple[list[Field], bytes]:
    """Decode as many fields as possible; return them and the undecodable rest."""
    fields: list[Field] = []
    pos = 0
    while pos < len(data):
        try:
            item, nxt = _read_field(data, pos)
        except ProtocolError:
            return fields, bytes(data[pos:])
        fields.append(item)
        pos = nxt
    return fields, b""


class Writer:
    """Fluent protobuf encoder.

    Example::

        body = Writer().text(1, "main").varint(2, 1).message(3, Writer().text(1, acct))
    """

    __slots__ = ("_parts",)

    def __init__(self) -> None:
        self._parts: list[_Bytes] = []

    def varint(self, number: int, value: int) -> Writer:
        """Append a varint field."""
        self._parts.append(encode_key(number, VARINT) + encode_varint(int(value)))
        return self

    def bytes(self, number: int, value: _Bytes) -> Writer:
        """Append a length-delimited field holding raw bytes."""
        self._parts.append(encode_key(number, LENGTH_DELIMITED) + encode_varint(len(value)) + value)
        return self

    def text(self, number: int, value: str) -> Writer:
        """Append a UTF-8 text field."""
        return self.bytes(number, value.encode("utf-8"))

    def message(self, number: int, value: Writer | _Bytes) -> Writer:
        """Append a nested message, given as a :class:`Writer` or encoded bytes."""
        payload = value.build() if isinstance(value, Writer) else value
        return self.bytes(number, payload)

    def raw(self, encoded: _Bytes) -> Writer:
        """Append already-encoded fields verbatim."""
        self._parts.append(encoded)
        return self

    def build(self) -> _Bytes:
        """Return the encoded message."""
        return b"".join(self._parts)

    def __len__(self) -> int:
        return sum(len(p) for p in self._parts)


PathKey = int


class Message:
    """Read-only, lazily decoded view of a protobuf message.

    Accessors take a field path (``msg.text(3, 6, 2)`` reads field 3, then 6,
    then text field 2). A missing field anywhere on the path yields ``None``;
    a field that exists but cannot be read the requested way raises
    :class:`~blupy.exceptions.ProtocolError`.
    """

    __slots__ = ("_data", "_fields")

    def __init__(self, data: bytes) -> None:
        self._data = bytes(data)
        self._fields: list[Field] | None = None

    @property
    def data(self) -> bytes:
        """The encoded bytes."""
        return self._data

    def fields(self) -> list[Field]:
        """All top-level fields, decoding on first use."""
        if self._fields is None:
            self._fields = decode_fields(self._data)
        return self._fields

    def __bool__(self) -> bool:
        return bool(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Message) and other._data == self._data

    def __hash__(self) -> int:
        return hash(self._data)

    def __repr__(self) -> str:
        return f"Message({len(self._data)} bytes)"

    def first(self, number: int) -> Field | None:
        """The first occurrence of field ``number``, or ``None``."""
        for item in self.fields():
            if item.number == number:
                return item
        return None

    def all(self, number: int) -> list[Field]:
        """Every occurrence of field ``number``, in wire order."""
        return [item for item in self.fields() if item.number == number]

    def has(self, number: int) -> bool:
        """Whether field ``number`` is present."""
        return self.first(number) is not None

    def message(self, *path: PathKey) -> Message | None:
        """The nested message at ``path``, or ``None`` when absent."""
        current: Message | None = self
        for number in path:
            if current is None:
                return None
            item = current.first(number)
            if item is None:
                return None
            current = _as_message(item)
        return current

    def messages(self, *path: PathKey) -> list[Message]:
        """Every message at the last step of ``path`` (repeated field)."""
        if not path:
            return [self]
        parent = self.message(*path[:-1])
        if parent is None:
            return []
        return [_as_message(item) for item in parent.all(path[-1])]

    def field(self, *path: PathKey) -> Field | None:
        """The raw :class:`Field` at ``path``, or ``None``."""
        if not path:
            raise ValueError("empty path")
        parent = self.message(*path[:-1])
        return None if parent is None else parent.first(path[-1])

    def bytes_at(self, *path: PathKey) -> bytes | None:
        """The raw bytes of the length-delimited field at ``path``."""
        item = self.field(*path)
        if item is None:
            return None
        if not isinstance(item.value, bytes) or item.wire != LENGTH_DELIMITED:
            raise ProtocolError(f"field {path} is not length-delimited")
        return item.value

    def text(self, *path: PathKey) -> str | None:
        """The field at ``path`` as text.

        Varints are rendered in decimal, so numeric identifiers read the same
        whichever wire form the gateway chose.
        """
        item = self.field(*path)
        return None if item is None else field_text(item, path)

    def texts(self, *path: PathKey) -> list[str]:
        """Every occurrence of the repeated text field at ``path``."""
        if not path:
            raise ValueError("empty path")
        parent = self.message(*path[:-1])
        if parent is None:
            return []
        return [field_text(item, path) for item in parent.all(path[-1])]

    def integer(self, *path: PathKey) -> int | None:
        """The field at ``path`` as an integer (varint, or decimal text)."""
        item = self.field(*path)
        if item is None:
            return None
        if item.wire == VARINT and isinstance(item.value, int):
            return item.value
        if item.wire == LENGTH_DELIMITED and isinstance(item.value, bytes):
            raw = item.value.decode("ascii", errors="strict") if item.value.isascii() else ""
            if raw.lstrip("-").isdigit():
                return int(raw)
        raise ProtocolError(f"field {path} is not an integer")

    def walk_length_delimited(self) -> Iterator[bytes]:
        """Yield this message's bytes, then every nested length-delimited value.

        Order is depth-first, outer before inner. Values that do not decode as
        messages are yielded but not descended into.
        """
        yield from _walk(self._data, 0)

    def to_tree(self, max_depth: int = 12) -> TreeValue:
        """A lossy, JSON-friendly view for debugging and raw responses.

        Keys are field numbers as strings; varints become decimal strings;
        length-delimited values become text when they are valid UTF-8 without
        control characters, else nested dicts, else ``{"b64": ...}``. Repeated
        fields become lists. Because text and messages share a wire type this
        view can guess wrong; use the typed accessors for real parsing.
        """
        return _tree(self._data, 0, max_depth)


def _as_message(item: Field) -> Message:
    if item.wire != LENGTH_DELIMITED or not isinstance(item.value, bytes):
        raise ProtocolError(f"field {item.number} is not a message (wire {item.wire})")
    return Message(item.value)


def field_text(item: Field, path: tuple[int, ...] = ()) -> str:
    """Render one field as text, raising when it is not text-like."""
    if item.wire == VARINT and isinstance(item.value, int):
        return str(item.value)
    if item.wire == LENGTH_DELIMITED and isinstance(item.value, bytes):
        try:
            return item.value.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError(f"field {path or item.number} is not UTF-8 text") from exc
    raise ProtocolError(f"field {path or item.number} has fixed-width wire type {item.wire}")


def _walk(data: bytes, depth: int) -> Iterator[bytes]:
    if not data:
        return
    yield data
    if depth > 16:
        return
    fields, rest = decode_prefix(data)
    if rest:
        return
    for item in fields:
        if item.wire == LENGTH_DELIMITED and isinstance(item.value, bytes):
            yield from _walk(item.value, depth + 1)


_CONTROL = {*range(0x00, 0x09), 0x0B, 0x0C, *range(0x0E, 0x20)}


def looks_like_text(data: bytes) -> bool:
    """Heuristic used by :meth:`Message.to_tree` only."""
    if len(data) < 2:
        return False
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return not any(ord(ch) in _CONTROL for ch in decoded)


def _tree(data: bytes, depth: int, max_depth: int) -> TreeValue:
    if not data:
        return None
    if looks_like_text(data):
        return data.decode("utf-8")
    if depth > max_depth:
        return {"b64": base64.b64encode(data).decode("ascii")}
    fields, rest = decode_prefix(data)
    if not fields:
        return {"b64": base64.b64encode(data).decode("ascii")}
    out: TreeDict = {}
    for item in fields:
        value: TreeValue
        if isinstance(item.value, int):
            value = str(item.value)
        else:
            value = _tree(item.value, depth + 1, max_depth)
        key = str(item.number)
        if key not in out:
            out[key] = value
        else:
            existing = out[key]
            if isinstance(existing, list):
                existing.append(value)
            else:
                out[key] = [existing, value]
    if rest:
        out["_b64"] = base64.b64encode(rest).decode("ascii")
    return out
