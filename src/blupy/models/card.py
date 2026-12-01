"""Cards and the dynamic second password."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.protobuf import Message
from ..utils import masking
from ..utils.masking import AccountNumber, CardNumber
from .common import Money


@dataclass(frozen=True)
class Card:
    """One of the user's own cards (``account/card/list/all``)."""

    pan: CardNumber | None
    bank_code: str | None
    bank_name: str | None
    account_number: AccountNumber | None
    status: str | None
    available: Money | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, msg: Message) -> Card:
        """``f2.f1`` PAN, ``f2.f2`` bank, ``f4.f1.f1`` account, ``f4.f4.f1`` status,
        ``f4.f6.f1`` balance."""
        return cls(
            pan=masking.card(msg.text(2, 1)),
            bank_code=msg.text(2, 2, 1),
            bank_name=msg.text(2, 2, 15),
            account_number=masking.account(msg.text(4, 1, 1)),
            status=msg.text(4, 4, 1),
            available=Money.parse(msg.message(4, 6, 1)),
            raw=msg,
        )

    @classmethod
    def parse_list(cls, reply: Message) -> list[Card]:
        """Every card in ``f3[]``."""
        return [cls.parse(m) for m in reply.messages(3)]


@dataclass(frozen=True)
class RecentCard:
    """A card recently used as a transfer destination (``deposit-fund/recent-card/list``)."""

    number: CardNumber | None
    masked: str | None
    bank_slug: str | None
    bank_name: str | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, msg: Message) -> RecentCard:
        """``f1`` number, ``f2.f1`` masked form, ``f3.f1`` bank slug, ``f3.f15`` bank name."""
        return cls(
            number=masking.card(msg.text(1)),
            masked=msg.text(2, 1),
            bank_slug=msg.text(3, 1),
            bank_name=msg.text(3, 15),
            raw=msg,
        )

    @classmethod
    def parse_list(cls, reply: Message) -> list[RecentCard]:
        """Every row in ``f3[]``."""
        return [cls.parse(m) for m in reply.messages(3)]


@dataclass(frozen=True)
class CardOtp:
    """A dynamic second password (رمز دوم پویا).

    Single use, valid for ``expires_in`` seconds from ``valid_from``. The code
    itself is hidden from ``repr``.
    """

    code: str = field(repr=False)
    otp_request: str | None
    valid_from: int
    expires_in: int

    @property
    def expires_at(self) -> int | None:
        """Expiry as epoch seconds, or ``None`` without a start time."""
        return self.valid_from + self.expires_in if self.valid_from else None
