"""Shared value types."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from ..core.protobuf import Message, TreeValue
from ..utils.masking import to_ascii_digits


def decimal_or_none(text: str | None) -> Decimal | None:
    """Parse a gateway decimal string such as ``134021.000000``."""
    if text is None or text == "":
        return None
    try:
        return Decimal(to_ascii_digits(text).replace(",", ""))
    except InvalidOperation:
        return None


def clean(text: str | None) -> str | None:
    """Strip surrounding whitespace (including no-break spaces); empty becomes ``None``."""
    if text is None:
        return None
    stripped = text.strip()
    return stripped or None


@dataclass(frozen=True)
class Money:
    """An amount as the gateway reports it.

    Attributes:
        value: the numeric amount, ``None`` if absent or unparsable.
        currency: ISO code such as ``IRR``.
        label: the localised display string, for example ``۱۰٬۰۰۰ ریال``.
    """

    value: Decimal | None
    currency: str | None
    label: str | None = None

    @classmethod
    def parse(cls, msg: Message | None) -> Money | None:
        """Read ``{1: {1: value, 15: label}, 2: {1: currency}, 15: label}``."""
        if msg is None:
            return None
        return cls(
            value=decimal_or_none(msg.text(1, 1)),
            currency=msg.text(2, 1),
            label=msg.text(15),
        )

    def __str__(self) -> str:
        if self.value is None:
            return self.label or ""
        return f"{self.value.normalize():f} {self.currency or ''}".strip()


@dataclass(frozen=True)
class LabeledValue:
    """A ``{1: label, 2: value}`` row as used in receipts and link details."""

    label: str
    value: str | None

    @classmethod
    def parse_rows(cls, rows: list[Message]) -> tuple[LabeledValue, ...]:
        """Parse repeated rows, skipping rows without a label."""
        out = []
        for row in rows:
            label = row.text(1)
            if label:
                out.append(cls(label=label, value=row.text(2)))
        return tuple(out)


@dataclass(frozen=True)
class RawResponse:
    """A reply whose layout the reference project does not document.

    BluPy returns these routes undecoded rather than guess a schema. Use
    :attr:`message` with the typed accessors, or :meth:`tree` for a lossy view.
    """

    route: str
    message: Message = field(repr=False)

    def tree(self) -> TreeValue:
        """Lossy JSON-friendly view of the reply."""
        return self.message.to_tree()

    @property
    def is_empty(self) -> bool:
        """True when the reply body is empty."""
        return not self.message

    def __repr__(self) -> str:
        return f"RawResponse(route={self.route!r}, bytes={len(self.message)})"


@dataclass(frozen=True)
class JsonResponse:
    """A JSON reply (the ``identities/`` route)."""

    route: str
    data: Any
