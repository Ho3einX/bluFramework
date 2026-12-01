"""Transaction history rows and details."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone

from ..core.protobuf import Message
from ..utils import masking
from ..utils.masking import Iban
from .common import Money


@dataclass(frozen=True)
class Transaction:
    """One history row (``account/transaction/list/all``).

    ``id`` is the row id to pass to ``transactions.get``. ``direction`` is the
    gateway's code (the recorded debit row carries ``1``) and
    ``direction_label`` its Persian label.
    """

    id: str | None
    account_iban: Iban | None
    type_label: str | None
    amount: Money | None
    balance_after: Money | None
    timestamp: datetime | None
    date_label: str | None
    time_label: str | None
    direction: int | None
    direction_label: str | None
    tracking: str | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, row: Message) -> Transaction:
        """Read a row by the field paths in the protocol notes."""
        epoch = row.integer(5, 1, 1, 1)
        return cls(
            id=row.text(1),
            account_iban=masking.iban(row.text(2, 1, 1)),
            type_label=row.text(3, 2),
            amount=Money.parse(row.message(4, 1)),
            balance_after=Money.parse(row.message(4, 2)),
            timestamp=datetime.fromtimestamp(epoch, tz=timezone.utc) if epoch else None,
            date_label=row.text(5, 1, 2, 4),
            time_label=row.text(5, 1, 3, 3),
            direction=row.integer(6, 1),
            direction_label=row.text(6, 15),
            tracking=row.text(21),
            raw=row,
        )


@dataclass(frozen=True)
class TransactionPage:
    """One page of history."""

    page: int
    size: int
    items: tuple[Transaction, ...]
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, reply: Message, page: int, size: int) -> TransactionPage:
        """Rows are in ``f3[]``."""
        return cls(
            page=page,
            size=size,
            items=tuple(Transaction.parse(m) for m in reply.messages(3)),
            raw=reply,
        )

    def __iter__(self) -> Iterator[Transaction]:
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)


@dataclass(frozen=True)
class TransactionDetail:
    """A full transaction with its receipt (the detail form of the list route)."""

    receipt_number: str | None
    receipt_status: str | None
    type_label: str | None
    amount_label: str | None
    currency_label: str | None
    date_label: str | None
    time_label: str | None
    direction_label: str | None
    counterparty: str | None
    subject: str | None
    tracking: str | None
    counterparty_card: str | None = field(repr=False)
    description: str | None = field(repr=False)
    receipt_text: str | None = field(repr=False)
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, row: Message) -> TransactionDetail:
        """Receipt at ``f17``, counterparty at ``f10``, texts at ``f14``/``f15``."""
        return cls(
            receipt_number=row.text(17, 1),
            receipt_status=row.text(17, 3),
            type_label=row.text(3, 2),
            amount_label=row.text(4, 1, 15),
            currency_label=row.text(4, 1, 2, 15),
            date_label=row.text(5, 1, 2, 4),
            time_label=row.text(5, 1, 3, 3),
            direction_label=row.text(6, 15),
            counterparty=row.text(10, 2, 1),
            subject=row.text(14),
            tracking=row.text(1),
            counterparty_card=row.text(10, 1, 15),
            description=row.text(15),
            receipt_text=row.text(17, 5, 1, 1),
            raw=row,
        )


@dataclass(frozen=True)
class MerchantCategory:
    """A merchant category (``f2[]``: ``f1`` id, ``f3`` title)."""

    id: str | None
    title: str | None

    @classmethod
    def parse_list(cls, reply: Message) -> list[MerchantCategory]:
        """Every category in ``f2[]``."""
        return [cls(id=m.text(1), title=m.text(3)) for m in reply.messages(2)]
