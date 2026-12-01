"""Conversion of models to JSON-friendly structures."""

from __future__ import annotations

import dataclasses
import enum
from decimal import Decimal
from typing import Any

from ..core.protobuf import Message


def to_jsonable(value: Any) -> Any:
    """Recursively convert dataclasses, enums, decimals and tuples.

    ``Message`` values (the raw replies kept on models) are skipped, and masked
    string types are emitted in full, because this is the caller's own data.
    """
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        out: dict[str, Any] = {}
        for item in dataclasses.fields(value):
            child = getattr(value, item.name)
            if isinstance(child, Message):
                continue
            out[item.name] = to_jsonable(child)
        return out
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, str):
        return str(value)
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, Message):
        return None
    return value
