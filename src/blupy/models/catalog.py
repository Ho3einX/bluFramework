"""Directory-style replies: banks, banners, cashback, recent phones, identities."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..core.protobuf import Message
from ..utils import masking
from ..utils.masking import PhoneNumber


@dataclass(frozen=True)
class AmountRange:
    """A ``{1: min, 2: max, 4: {1: currency}}`` block."""

    minimum: str | None
    maximum: str | None
    currency: str | None


@dataclass(frozen=True)
class Bank:
    """A bank from ``general/banks/list``.

    ``card_prefixes`` is ``f2[]`` (named from its values, which are card BIN
    prefixes). ``codes`` is ``f3[]`` and ``ranges`` maps the field numbers
    ``7``..``10`` to their min/max blocks; their meaning is undocumented.
    """

    code: str | None
    name: str | None
    card_prefixes: tuple[str, ...]
    codes: tuple[str, ...]
    ranges: dict[int, AmountRange]
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, msg: Message) -> Bank:
        """``f1.f1`` code, ``f1.f15`` name, ``f2[]``, ``f3[]``, ``f7``..``f10``."""
        ranges: dict[int, AmountRange] = {}
        for number in (7, 8, 9, 10):
            block = msg.message(number)
            if block is not None:
                ranges[number] = AmountRange(block.text(1), block.text(2), block.text(4, 1))
        return cls(
            code=msg.text(1, 1),
            name=msg.text(1, 15),
            card_prefixes=tuple(msg.texts(2)),
            codes=tuple(msg.texts(3)),
            ranges=ranges,
            raw=msg,
        )

    @classmethod
    def parse_list(cls, reply: Message) -> list[Bank]:
        """Every bank in ``f2[]``."""
        return [cls.parse(m) for m in reply.messages(2)]


@dataclass(frozen=True)
class Banner:
    """A dashboard banner: ``f5`` name and ``f3.f1`` navigation link."""

    name: str | None
    link: str | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse_list(cls, reply: Message) -> list[Banner]:
        """Every banner in ``f3[]``."""
        return [cls(name=m.text(5), link=m.text(3, 1), raw=m) for m in reply.messages(3)]


@dataclass(frozen=True)
class CashbackCategory:
    """A cashback category; only its title (``f2.f1``) is documented."""

    title: str | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse_list(cls, reply: Message) -> list[CashbackCategory]:
        """Every category in ``f3[]``."""
        return [cls(title=m.text(2, 1), raw=m) for m in reply.messages(3)]


@dataclass(frozen=True)
class CashbackVendor:
    """A cashback vendor and its branch."""

    id: str | None
    name: str | None
    cashback_label: str | None
    branch_id: str | None
    branch_name: str | None
    branch_address: str | None
    branch_city: str | None
    notice: str | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, msg: Message) -> CashbackVendor:
        """``f1`` id, ``f2.f1`` name, ``f4.f2.f15`` rate label, ``f7`` branch."""
        return cls(
            id=msg.text(1),
            name=msg.text(2, 1),
            cashback_label=msg.text(4, 2, 15),
            branch_id=msg.text(7, 1),
            branch_name=msg.text(7, 2),
            branch_address=msg.text(7, 5, 2, 15),
            branch_city=msg.text(7, 5, 2, 3),
            notice=msg.text(7, 7, 1),
            raw=msg,
        )


@dataclass(frozen=True)
class CashbackVendorPage:
    """Vendors plus the ``f2.f1`` value the recording suggests is a total."""

    total: int | None
    vendors: tuple[CashbackVendor, ...]
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, reply: Message) -> CashbackVendorPage:
        """``f2.f1`` total (inferred) and ``f3[]`` vendors."""
        return cls(
            total=reply.integer(2, 1),
            vendors=tuple(CashbackVendor.parse(m) for m in reply.messages(3)),
            raw=reply,
        )


@dataclass(frozen=True)
class RecentPhone:
    """A recently topped-up phone or internet-package number."""

    phone: PhoneNumber | None
    phone_e164: PhoneNumber | None
    operator: str | None
    link: str | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse_list(cls, reply: Message) -> list[RecentPhone]:
        """``f3[]``: ``f1.f1`` link, ``f2.f1`` phone, ``f2.f2`` E.164, ``f3`` operator."""
        return [
            cls(
                phone=masking.phone(m.text(2, 1)),
                phone_e164=masking.phone(m.text(2, 2)),
                operator=m.text(3),
                link=m.text(1, 1),
                raw=m,
            )
            for m in reply.messages(3)
        ]


@dataclass(frozen=True)
class Identities:
    """The JSON identity-service reply."""

    flags: tuple[Any, ...]
    traits: dict[str, Any]
    data: Any = field(repr=False)

    @classmethod
    def parse(cls, data: Any) -> Identities:
        """``{"flags": [...], "traits": [{"trait_key", "trait_value"}]}``."""
        flags: tuple[Any, ...] = ()
        traits: dict[str, Any] = {}
        if isinstance(data, dict):
            raw_flags = data.get("flags")
            flags = tuple(raw_flags) if isinstance(raw_flags, list) else ()
            raw_traits = data.get("traits")
            if isinstance(raw_traits, list):
                for item in raw_traits:
                    if isinstance(item, dict) and "trait_key" in item:
                        traits[str(item["trait_key"])] = item.get("trait_value")
        return cls(flags=flags, traits=traits, data=data)
