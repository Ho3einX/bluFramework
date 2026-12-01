"""Deposits, balances, owner lookups, the user profile and account profiles."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from ..core.protobuf import Message
from ..utils import masking
from ..utils.masking import AccountNumber, CardNumber, Iban, PhoneNumber
from .common import Money, clean

PROFILE_TYPES = {1: "personal", 2: "personal-business", 3: "legal"}


@dataclass(frozen=True)
class Deposit:
    """One deposit account with its balances."""

    number: AccountNumber | None
    iban: Iban | None
    type_label: str | None
    owner: str | None
    available: Money | None
    current: Money | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, msg: Message) -> Deposit:
        """``f1.f1`` number, ``f5.f1.f1`` IBAN, ``f15`` type, ``f10.f2`` owner, ``f6`` balances."""
        return cls(
            number=masking.account(msg.text(1, 1)),
            iban=masking.iban(msg.text(5, 1, 1)),
            type_label=msg.text(15),
            owner=msg.text(10, 2),
            available=Money.parse(msg.message(6, 1)),
            current=Money.parse(msg.message(6, 2)),
            raw=msg,
        )

    @classmethod
    def parse_list(cls, reply: Message) -> list[Deposit]:
        """Every deposit in ``f3[]``."""
        return [cls.parse(m) for m in reply.messages(3)]


@dataclass(frozen=True)
class BalanceSummary:
    """Available balance summed over deposits (all in IRR)."""

    total: Decimal
    currency: str
    deposits: tuple[Deposit, ...]

    @classmethod
    def of(cls, deposits: list[Deposit]) -> BalanceSummary:
        """Sum ``available`` over ``deposits``; missing values count as zero."""
        total = sum(
            (
                (d.available.value if d.available and d.available.value is not None else Decimal(0))
                for d in deposits
            ),
            Decimal(0),
        )
        return cls(total=total, currency="IRR", deposits=tuple(deposits))


@dataclass(frozen=True)
class UserProfile:
    """The identity record from ``user/profile/get``."""

    username: str | None
    party_id: str | None
    full_name: str | None
    first_name: str | None
    last_name: str | None
    mobile: PhoneNumber | None
    mobile_e164: PhoneNumber | None
    birth_date: datetime | None
    birth_date_label: str | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, reply: Message) -> UserProfile:
        """Read the fields the reference project documents."""
        epoch = reply.integer(3, 3, 1, 1)
        return cls(
            username=reply.text(2, 1),
            party_id=reply.text(2, 2),
            full_name=reply.text(2, 3, 15),
            first_name=reply.text(2, 3, 2),
            last_name=reply.text(2, 3, 4),
            mobile=masking.phone(reply.text(2, 5, 1)),
            mobile_e164=masking.phone(reply.text(2, 5, 2)),
            birth_date=datetime.fromtimestamp(epoch, tz=timezone.utc) if epoch else None,
            birth_date_label=reply.text(3, 3, 2, 4),
            raw=reply,
        )


@dataclass(frozen=True)
class AccountProfile:
    """One profile on the party (personal, business or legal)."""

    id: str | None
    name: str | None
    account_number: AccountNumber | None
    iban: Iban | None
    card: CardNumber | None
    type: int | None
    kind: str | None
    completion: str | None
    raw: Message = field(repr=False, compare=False)

    @property
    def type_name(self) -> str | None:
        """``personal``, ``personal-business`` or ``legal``."""
        return PROFILE_TYPES.get(self.type) if self.type is not None else None

    @classmethod
    def parse(cls, msg: Message) -> AccountProfile:
        """``f1`` id, ``f3`` name, ``f2`` account block, ``f5`` type, ``f6`` completion."""
        return cls(
            id=msg.text(1),
            name=msg.text(3),
            account_number=masking.account(msg.text(2, 1, 1)),
            iban=masking.iban(msg.text(2, 5, 1, 1)),
            card=masking.card(msg.text(2, 5, 2, 1)),
            type=msg.integer(5, 1),
            kind=msg.text(5, 15),
            completion=msg.text(6, 15),
            raw=msg,
        )


@dataclass(frozen=True)
class AccountKind:
    """A profile kind the user may (or may not) still open."""

    type: int | None
    label: str | None
    available: bool
    reason: str | None
    description: str | None

    @classmethod
    def parse(cls, msg: Message) -> AccountKind:
        """``f1.f1`` type, ``f1.f15`` label, ``f2 == 1`` available, ``f3.f3`` reason."""
        return cls(
            type=msg.integer(1, 1),
            label=msg.text(1, 15),
            available=msg.integer(2) == 1,
            reason=msg.text(3, 3),
            description=msg.text(15),
        )


@dataclass(frozen=True)
class ProfileList:
    """Profiles on the party plus the kinds that may still be opened."""

    profiles: tuple[AccountProfile, ...]
    kinds: tuple[AccountKind, ...]
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, reply: Message) -> ProfileList:
        """``f3[]`` profiles and ``f4[]`` kinds."""
        return cls(
            profiles=tuple(AccountProfile.parse(m) for m in reply.messages(3)),
            kinds=tuple(AccountKind.parse(m) for m in reply.messages(4)),
            raw=reply,
        )

    def of_type(self, *types: int) -> tuple[AccountProfile, ...]:
        """Profiles whose type is in ``types``."""
        return tuple(p for p in self.profiles if p.type in types)


@dataclass(frozen=True)
class Owner:
    """Owner lookup result for a card or IBAN."""

    identifier: str | None
    bank_code: str | None
    bank_name: str | None
    name: str | None
    formatted: str | None = field(repr=False)
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, reply: Message) -> Owner:
        """Destination block at ``f2.f1`` and name at ``f2.f2.f3.f15``."""
        target = reply.message(2, 1)
        bank = None
        bank_name = None
        identifier = None
        formatted = None
        if target is not None:
            identifier = target.text(2, 1)
            bank = target.text(2, 2, 1) or target.text(14, 1)
            bank_name = target.text(14, 15) or target.text(2, 2, 15)
            formatted = target.text(15)
        return cls(
            identifier=masking.destination(identifier) if identifier else None,
            bank_code=bank,
            bank_name=bank_name,
            formatted=formatted,
            name=clean(reply.text(2, 2, 3, 15)),
            raw=reply,
        )
