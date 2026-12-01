"""Transfer models, including the write-safety preview and outcome types."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field

from ..core.blocks import ProfileScope
from ..core.protobuf import Message
from ..utils import masking
from ..utils.masking import CardNumber, Iban
from .common import LabeledValue, Money, clean

METHOD_NAMES = {
    1: "blu-to-blu",
    24: "card-to-card",
    25: "instant (pol)",
    21: "paya",
    22: "satna",
}

METHOD_PREFERENCE: tuple[int, ...] = (1, 24, 25, 21, 22)

RECEIPT_SUCCESS = 1


class Outcome(enum.Enum):
    """Result class of a write operation.

    * ``SUCCESS``: a receipt confirms the operation.
    * ``FAILED``: the gateway refused it or its receipt reports failure; no
      money moved according to the gateway.
    * ``UNKNOWN``: no conclusive answer; look the operation up before retrying.
    """

    SUCCESS = "success"
    FAILED = "failed"
    UNKNOWN = "unknown"


class TransferMethod(int, enum.Enum):
    """Transfer method codes."""

    BLU_TO_BLU = 1
    CARD_TO_CARD = 24
    INSTANT = 25
    PAYA = 21
    SATNA = 22


@dataclass(frozen=True)
class SourceCard:
    """A transfer source: card number and bank code."""

    card: CardNumber
    bank: str


@dataclass(frozen=True)
class Destination:
    """A transfer destination as sent to the gateway."""

    target: CardNumber | Iban
    bank: str | None
    formatted: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class AvailableMethod:
    """One row of ``transfer/methods/list/available``."""

    code: int | None
    title: str | None
    fee: Money | None
    enabled: bool
    summary: str | None
    reason: str | None
    raw: Message = field(repr=False, compare=False)

    @property
    def name(self) -> str | None:
        """English name of the method code."""
        return METHOD_NAMES.get(self.code) if self.code is not None else None

    @classmethod
    def parse(cls, msg: Message) -> AvailableMethod:
        """``f1.f1`` code, ``f1.f15`` title, ``f4`` fee, ``f6 == 1`` enabled,
        ``f15``/``f10.f3`` text."""
        return cls(
            code=msg.integer(1, 1),
            title=msg.text(1, 15),
            fee=Money.parse(msg.message(4)),
            enabled=msg.integer(6) == 1,
            summary=msg.text(15),
            reason=msg.text(10, 3),
            raw=msg,
        )

    @classmethod
    def parse_list(cls, reply: Message) -> list[AvailableMethod]:
        """Every method in ``f2[]``."""
        return [cls.parse(m) for m in reply.messages(2)]


@dataclass(frozen=True)
class TransferPreview:
    """Everything a transfer will do, for the user to approve.

    Pass it unchanged to ``transfers.confirm``. A preview is single use, only
    valid for the client that issued it, and expires after
    ``BluConfig.preview_ttl`` seconds.
    """

    preview_id: str
    amount: int
    currency: str
    source: SourceCard
    destination: Destination
    destination_owner: str | None
    destination_bank_name: str | None
    method: AvailableMethod
    available_methods: tuple[AvailableMethod, ...]
    scope: ProfileScope
    created_at: float
    expires_at: float

    @property
    def fee(self) -> Money | None:
        """The fee the gateway quoted for the chosen method."""
        return self.method.fee

    def describe(self) -> str:
        """A one-line human summary suitable for a confirmation prompt."""
        owner = f" ({self.destination_owner})" if self.destination_owner else ""
        fee = f", fee {self.fee}" if self.fee and self.fee.value is not None else ""
        return (
            f"Send {self.amount:,} {self.currency} from {self.source.card.masked()} to "
            f"{self.destination.target.masked()}{owner} via {self.method.name or self.method.code}"
            f"{fee}"
        )


@dataclass(frozen=True)
class TransferReceipt:
    """The receipt block (``f3``) of a transfer reply."""

    reference: str | None
    label: str | None
    status_code: int | None
    status_text: str | None
    reason: str | None
    rows: tuple[LabeledValue, ...]
    text: str | None = field(repr=False)
    raw: Message = field(repr=False, compare=False)

    @property
    def succeeded(self) -> bool:
        """True only when the receipt outcome code is ``1`` (انتقال موفق)."""
        return self.status_code == RECEIPT_SUCCESS

    @classmethod
    def parse(cls, msg: Message) -> TransferReceipt:
        """``f1`` reference, ``f3`` label, ``f6`` outcome, ``f8[]`` rows, ``f15`` text."""
        return cls(
            reference=msg.text(1),
            label=msg.text(3),
            status_code=msg.integer(6, 1),
            status_text=msg.text(6, 2),
            reason=msg.text(6, 3),
            rows=LabeledValue.parse_rows(msg.messages(8)),
            text=msg.text(15),
            raw=msg,
        )


@dataclass(frozen=True)
class TransferResult:
    """The classified result of a transfer.

    ``outcome`` is ``SUCCESS`` only with a receipt whose outcome code is 1.
    For ``UNKNOWN``, check ``transfers.status(transfer_id)`` when an id is
    known and the transaction history otherwise, before trying again.
    """

    outcome: Outcome
    transfer_id: str | None
    receipt: TransferReceipt | None
    message: str | None
    http_status: int | None
    preview: TransferPreview = field(repr=False)
    raw: Message | None = field(default=None, repr=False, compare=False)

    @property
    def ok(self) -> bool:
        """True only for ``Outcome.SUCCESS``."""
        return self.outcome is Outcome.SUCCESS


@dataclass(frozen=True)
class TransferStatus:
    """Result of looking a transfer up by id."""

    outcome: Outcome
    transfer_id: str
    receipt: TransferReceipt | None
    message: str | None
    raw: Message | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class CancelResult:
    """Result of ``transfers.cancel``. The reply layout is undocumented."""

    outcome: Outcome
    transfer_id: str
    message: str | None
    http_status: int | None
    raw: Message | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class SavedDestination:
    """A recent transfer destination or contact."""

    card: CardNumber | None
    iban: Iban | None
    bank_code: str | None
    bank_name: str | None
    name: str | None
    formatted: str | None = field(repr=False)
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, msg: Message) -> SavedDestination:
        """``f1`` destination block (card ``f2``, IBAN ``f3``), ``f2.f3.f15`` name."""
        return cls(
            card=masking.card(msg.text(1, 2, 1)),
            iban=masking.iban(msg.text(1, 3, 1)),
            bank_code=msg.text(1, 2, 2, 1) or msg.text(1, 14, 1),
            bank_name=msg.text(1, 2, 2, 15) or msg.text(1, 14, 15),
            name=clean(msg.text(2, 3, 15)),
            formatted=msg.text(1, 15),
            raw=msg,
        )

    @classmethod
    def parse_list(cls, reply: Message) -> list[SavedDestination]:
        """Every row in ``f3[]``."""
        return [cls.parse(m) for m in reply.messages(3)]
