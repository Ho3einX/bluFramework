"""``client.transfers``: destinations, method selection and safe transfers.

Moving money takes two explicit steps::

    preview = await blu.transfers.prepare(amount=100_000, to="6104...")
    print(preview.describe())
    result = await blu.transfers.confirm(preview)

``confirm`` sends exactly one ``transfer/create`` request, never retries it,
and classifies the outcome as SUCCESS (receipt outcome 1), FAILED or UNKNOWN.
"""

from __future__ import annotations

import time
import uuid

from ..core import blocks, routes
from ..core.blocks import ProfileScope
from ..core.protobuf import Message, Writer, field_text
from ..exceptions import (
    NotFoundError,
    ProtocolError,
    TransferNotAvailableError,
    WriteSafetyError,
)
from ..models.account import Owner
from ..models.card import Card
from ..models.common import RawResponse
from ..models.transfer import (
    METHOD_PREFERENCE,
    AvailableMethod,
    CancelResult,
    Destination,
    Outcome,
    SavedDestination,
    SourceCard,
    TransferPreview,
    TransferReceipt,
    TransferResult,
    TransferStatus,
)
from ..utils import masking
from .base import ClientContext, Service
from .writes import SEND_FAILURES, PreviewRegistry, classify_failure


def normalize_amount(amount: int | str) -> int:
    """A positive whole number of IRR, from an int or a numeric string."""
    if isinstance(amount, bool):
        raise ValueError("amount must be a positive integer (IRR)")
    if isinstance(amount, str):
        text = masking.to_ascii_digits(amount.strip()).replace(",", "").replace("_", "")
        if not text.isdigit():
            raise ValueError("amount must be a positive integer (IRR)")
        amount = int(text)
    if not isinstance(amount, int) or amount <= 0:
        raise ValueError("amount must be a positive integer (IRR)")
    return amount


def choose_method(methods: list[AvailableMethod], requested: int | None) -> AvailableMethod:
    """Pick the transfer method the way the reference does.

    A requested method is used only when the gateway lists it as enabled.
    Otherwise the first enabled method in the order 1, 24, 25, 21, 22 wins.
    """
    reasons = [m.summary or m.reason for m in methods if (m.summary or m.reason)]
    first_reason = reasons[0] if reasons else None
    if requested is not None:
        match = next((m for m in methods if m.code == int(requested)), None)
        if match is not None and match.enabled:
            return match
        raise TransferNotAvailableError(
            f"transfer method {int(requested)} is not available for this destination",
            reason=(match.summary or match.reason) if match else first_reason,
            methods=tuple(methods),
        )
    enabled = {m.code: m for m in methods if m.enabled and m.code is not None}
    for code in METHOD_PREFERENCE:
        if code in enabled:
            return enabled[code]
    raise TransferNotAvailableError(
        "no transfer method is available for this destination",
        reason=first_reason,
        methods=tuple(methods),
    )


def read_transfer_id(reply: Message) -> tuple[str | None, str | None]:
    """The transfer id and any gateway message from ``f2``.

    ``f2`` is a message ``{1: id, 6: {15: message}}``; a bare text id is
    accepted as a fallback.
    """
    item = reply.field(2)
    if item is None:
        return None, None
    if isinstance(item.value, bytes):
        nested = Message(item.value)
        try:
            transfer_id = nested.text(1)
            message = nested.text(6, 15)
        except ProtocolError:
            return field_text(item), None
        if transfer_id:
            return transfer_id, message
    return field_text(item), None


def receipt_outcome(receipt: TransferReceipt | None) -> Outcome | None:
    """SUCCESS for outcome code 1, FAILED for any other code, ``None`` without one."""
    if receipt is None or receipt.status_code is None:
        return None
    return Outcome.SUCCESS if receipt.succeeded else Outcome.FAILED


class TransferService(Service):
    """Transfers."""

    def __init__(self, ctx: ClientContext) -> None:
        super().__init__(ctx)
        self._previews: PreviewRegistry[TransferPreview] = PreviewRegistry()

    async def recent(self) -> list[SavedDestination]:
        """Recently used destination accounts."""
        return SavedDestination.parse_list(await self._call(routes.TRANSFER_RECENT))

    async def scheduled(self) -> RawResponse:
        """Scheduled transfer contracts. The layout is undocumented, so the reply is raw."""
        return RawResponse(
            routes.TRANSFER_SCHEDULED.path, await self._call(routes.TRANSFER_SCHEDULED)
        )

    async def methods(
        self, amount: int | str, to: str, *, bank: str | None = None
    ) -> list[AvailableMethod]:
        """The methods the gateway offers for sending ``amount`` to ``to``, with fees."""
        value = normalize_amount(amount)
        reply = await self._call(
            routes.TRANSFER_METHODS,
            blocks.money(2, value),
            blocks.destination_endpoint(to, bank, None),
        )
        return AvailableMethod.parse_list(reply)

    async def default_source(self, scope: ProfileScope | None = None) -> SourceCard:
        """The first own card with both a PAN and a bank code."""
        cards = Card.parse_list(await self._call(routes.CARD_LIST, scope=scope))
        for item in cards:
            if item.pan and item.bank_code:
                return SourceCard(card=item.pan, bank=item.bank_code)
        raise NotFoundError("no source card with a PAN and bank code was found")

    async def prepare(
        self,
        amount: int | str,
        to: str,
        *,
        bank: str | None = None,
        method: int | None = None,
        source: SourceCard | None = None,
        scope: ProfileScope | None = None,
    ) -> TransferPreview:
        """Resolve everything a transfer needs without moving money.

        Looks up the destination owner and bank, picks the source card
        (your own card unless ``source`` is given) and asks the gateway which
        methods are enabled. Nothing is submitted.

        Raises:
            TransferNotAvailableError: no usable method; nothing was sent.
        """
        value = normalize_amount(amount)
        target = to.strip().replace(" ", "")
        if not target:
            raise ValueError("destination is required")
        use_scope = scope or await self._ctx.default_scope()
        owner = Owner.parse(
            await self._call(routes.OWNER_GET, Writer().text(3, target).build(), scope=use_scope)
        )
        dest_bank = bank or owner.bank_code
        destination = Destination(target=masking.destination(target), bank=dest_bank)
        src = source or await self.default_source(use_scope)
        if str(src.card) == target:
            raise ValueError("source and destination must differ")
        reply = await self._call(
            routes.TRANSFER_METHODS,
            blocks.money(2, value),
            blocks.destination_endpoint(target, dest_bank, None),
            scope=use_scope,
        )
        available = AvailableMethod.parse_list(reply)
        chosen = choose_method(available, method)
        now = time.time()
        preview = TransferPreview(
            preview_id=str(uuid.uuid4()),
            amount=value,
            currency="IRR",
            source=src,
            destination=destination,
            destination_owner=owner.name.strip() if owner.name else None,
            destination_bank_name=owner.bank_name,
            method=chosen,
            available_methods=tuple(available),
            scope=use_scope,
            created_at=now,
            expires_at=now + self._ctx.config.preview_ttl,
        )
        return self._previews.issue(preview)

    async def confirm(self, preview: TransferPreview) -> TransferResult:
        """Submit a prepared transfer exactly once and classify the outcome.

        Never retried. ``SUCCESS`` needs a receipt with outcome code 1. A reply
        without a receipt is looked up by transfer id; if that is inconclusive
        the result is ``UNKNOWN``.
        """
        issued = self._previews.consume(preview)
        if issued.method.code is None:
            raise WriteSafetyError("the preview has no method code")
        try:
            reply = await self._call(
                routes.TRANSFER_CREATE,
                blocks.money(2, issued.amount, issued.currency),
                blocks.source_endpoint(str(issued.source.card), issued.source.bank),
                blocks.destination_endpoint(
                    str(issued.destination.target),
                    issued.destination.bank,
                    issued.destination.formatted,
                ),
                Writer().varint(5, issued.method.code).build(),
                scope=issued.scope,
            )
        except SEND_FAILURES as exc:
            outcome, message, status = classify_failure(exc)
            return TransferResult(outcome, None, None, message, status, issued)
        try:
            return await self._classify(issued, reply)
        except ProtocolError as exc:
            return TransferResult(
                Outcome.UNKNOWN,
                None,
                None,
                f"the reply could not be decoded ({exc}); check the transaction history",
                None,
                issued,
                reply,
            )

    async def _classify(self, issued: TransferPreview, reply: Message) -> TransferResult:
        transfer_id, gateway_message = read_transfer_id(reply)
        receipt_msg = reply.message(3)
        receipt = TransferReceipt.parse(receipt_msg) if receipt_msg is not None else None
        outcome = receipt_outcome(receipt)
        if outcome is not None and receipt is not None:
            message = receipt.status_text or gateway_message
            if outcome is Outcome.FAILED and receipt.reason:
                message = f"{message}: {receipt.reason}" if message else receipt.reason
            return TransferResult(outcome, transfer_id, receipt, message, None, issued, reply)
        if transfer_id:
            try:
                looked_up = await self.status(transfer_id)
            except (*SEND_FAILURES, ProtocolError) as exc:
                return TransferResult(
                    Outcome.UNKNOWN,
                    transfer_id,
                    receipt,
                    f"no receipt in the reply and the status lookup failed: {exc}",
                    None,
                    issued,
                    reply,
                )
            if looked_up.outcome is not Outcome.UNKNOWN:
                return TransferResult(
                    looked_up.outcome,
                    transfer_id,
                    looked_up.receipt,
                    looked_up.message,
                    None,
                    issued,
                    reply,
                )
        return TransferResult(
            Outcome.UNKNOWN,
            transfer_id,
            receipt,
            gateway_message or "the reply carried no receipt; check the transaction history",
            None,
            issued,
            reply,
        )

    async def status(self, transfer_id: str) -> TransferStatus:
        """Look a transfer up by id (``transfer/get``).

        The reference notes that ids from ``transfer/create`` often answer 404
        or 500 here; such errors are raised to the caller.
        """
        reply = await self._call(routes.TRANSFER_GET, Writer().text(2, transfer_id).build())
        receipt_msg = reply.message(3)
        receipt = TransferReceipt.parse(receipt_msg) if receipt_msg is not None else None
        outcome = receipt_outcome(receipt) or Outcome.UNKNOWN
        message = receipt.status_text if receipt else None
        return TransferStatus(outcome, transfer_id, receipt, message, reply)

    async def cancel(self, transfer_id: str, *, confirm: bool = False) -> CancelResult:
        """Ask the gateway to cancel an unsettled transfer. Never retried.

        Requires ``confirm=True``. The reply layout is undocumented, so an
        accepted request is reported as ``UNKNOWN``; verify with :meth:`status`.
        """
        if not confirm:
            raise WriteSafetyError("cancel() changes a transfer; pass confirm=True to proceed")
        try:
            reply = await self._call(routes.TRANSFER_CANCEL, Writer().text(2, transfer_id).build())
        except SEND_FAILURES as exc:
            outcome, message, status = classify_failure(exc)
            return CancelResult(outcome, transfer_id, message, status)
        return CancelResult(
            Outcome.UNKNOWN,
            transfer_id,
            "the gateway accepted the request; its reply layout is undocumented, "
            "so verify with transfers.status()",
            None,
            reply,
        )
