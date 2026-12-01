"""Payment links (لینک پرداخت) of a business profile."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.blocks import ProfileScope
from ..core.protobuf import Message
from .common import LabeledValue, Money
from .transfer import Outcome

LINK_STATUS = {
    0: "unknown",
    1: "waiting for payment",
    2: "paid",
    3: "settled",
    4: "expired",
    5: "canceled",
}
LINK_TYPE = {0: "unknown", 1: "general", 2: "unique"}
GENERAL_STATUS = {0: "unknown", 1: "active", 2: "inactive"}


@dataclass(frozen=True)
class PaymentLink:
    """A created link, or a payment row once a link is paid."""

    id: str | None
    title: str | None
    amount: Money | None
    status: int | None
    type: int | None
    url: str | None
    display: str | None
    transaction_id: str | None
    share_text: str | None
    details: tuple[LabeledValue, ...]
    raw: Message = field(repr=False, compare=False)

    @property
    def status_name(self) -> str | None:
        """English name of :attr:`status`."""
        return LINK_STATUS.get(self.status) if self.status is not None else None

    @property
    def type_name(self) -> str | None:
        """``general`` or ``unique``."""
        return LINK_TYPE.get(self.type) if self.type is not None else None

    def detail(self, label: str) -> str | None:
        """The value of a detail row by its Persian label (``مبلغ``, ``وضعیت``...)."""
        for row in self.details:
            if row.label == label:
                return row.value
        return None

    @classmethod
    def parse(cls, msg: Message) -> PaymentLink:
        """``f1`` id, ``f2`` title, ``f4`` money, ``f5`` status, ``f7[]`` details,
        ``f9`` link, ``f10`` transaction id, ``f11`` share text, ``f12`` type."""
        return cls(
            id=msg.text(1),
            title=msg.text(2),
            amount=Money.parse(msg.message(4)),
            status=msg.integer(5),
            type=msg.integer(12),
            url=msg.text(9, 1),
            display=msg.text(9, 15),
            transaction_id=msg.text(10),
            share_text=msg.text(11),
            details=LabeledValue.parse_rows(msg.messages(7)),
            raw=msg,
        )


@dataclass(frozen=True)
class GeneralPaymentLink:
    """The permanent «لینک عمومی» of a business profile."""

    title: str | None
    url: str | None
    display: str | None
    status: int | None
    notice: str | None
    share_text: str | None

    @property
    def status_name(self) -> str | None:
        """``active`` or ``inactive``."""
        return GENERAL_STATUS.get(self.status) if self.status is not None else None

    @classmethod
    def parse(cls, msg: Message) -> GeneralPaymentLink:
        """``f1`` title, ``f2`` link, ``f4.f3`` notice, ``f5`` status, ``f6`` share text."""
        return cls(
            title=msg.text(1),
            url=msg.text(2, 1),
            display=msg.text(2, 15),
            status=msg.integer(5),
            notice=msg.text(4, 3),
            share_text=msg.text(6),
        )


@dataclass(frozen=True)
class AmountRestriction:
    """The amount range a new link must fall inside."""

    minimum: Money | None
    maximum: Money | None

    def allows(self, amount: int) -> bool:
        """Whether ``amount`` (IRR) lies inside the range; unknown bounds allow."""
        low = self.minimum.value if self.minimum else None
        high = self.maximum.value if self.maximum else None
        return (low is None or amount >= low) and (high is None or amount <= high)


@dataclass(frozen=True)
class PaymentLinkList:
    """The «لینک‌ها و پرداخت‌ها» tab in one reply."""

    links: tuple[PaymentLink, ...]
    general: GeneralPaymentLink | None
    restriction: AmountRestriction | None
    raw: Message = field(repr=False, compare=False)

    @classmethod
    def parse(cls, reply: Message) -> PaymentLinkList:
        """``f3[]`` links, ``f4`` restriction, ``f5`` general link."""
        general = reply.message(5)
        restriction = reply.message(4)
        return cls(
            links=tuple(PaymentLink.parse(m) for m in reply.messages(3)),
            general=GeneralPaymentLink.parse(general) if general is not None else None,
            restriction=None
            if restriction is None
            else AmountRestriction(
                Money.parse(restriction.message(1)), Money.parse(restriction.message(2))
            ),
            raw=reply,
        )


@dataclass(frozen=True)
class PaymentLinkValidity:
    """Payer-side validation of a link."""

    valid: bool
    amount: Money | None
    owner: str | None
    settle_code: str | None
    occurrence_type: str | None
    invalid_title: str | None
    invalid_message: str | None

    @classmethod
    def parse(cls, reply: Message) -> PaymentLinkValidity:
        """Oneof: ``f2`` payable transfer info or ``f3`` reason it cannot be paid."""
        transfer = reply.message(2)
        invalid = reply.message(3)
        return cls(
            valid=transfer is not None and invalid is None,
            amount=Money.parse(transfer.message(1)) if transfer is not None else None,
            owner=transfer.text(2, 15) if transfer is not None else None,
            settle_code=transfer.text(3) if transfer is not None else None,
            occurrence_type=transfer.text(4) if transfer is not None else None,
            invalid_title=invalid.text(1) if invalid is not None else None,
            invalid_message=invalid.text(2) if invalid is not None else None,
        )


@dataclass(frozen=True)
class PaymentLinkPreview:
    """A pending link creation, to approve and pass to ``payment_links.confirm``."""

    preview_id: str
    amount: int
    description: str | None
    business_profile_id: str
    scope: ProfileScope
    restriction: AmountRestriction | None
    created_at: float
    expires_at: float


@dataclass(frozen=True)
class PaymentLinkResult:
    """Classified result of a link creation.

    ``SUCCESS`` requires the reply to contain the created link with an id.
    """

    outcome: Outcome
    link: PaymentLink | None
    message: str | None
    http_status: int | None
    preview: PaymentLinkPreview = field(repr=False)

    @property
    def ok(self) -> bool:
        """True only for ``Outcome.SUCCESS``."""
        return self.outcome is Outcome.SUCCESS
