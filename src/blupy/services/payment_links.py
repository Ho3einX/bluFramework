"""``client.payment_links``: business payment links (لینک پرداخت).

List, create and receipt calls are scoped to the business profile (type 2)
for that call only; the session's default scope is left untouched. Link
creation follows the same prepare/confirm discipline as transfers.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterable

from ..core import blocks, routes
from ..core.blocks import ProfileScope
from ..core.protobuf import Writer
from ..exceptions import ProtocolError
from ..models.common import RawResponse
from ..models.payment_link import (
    GeneralPaymentLink,
    PaymentLink,
    PaymentLinkList,
    PaymentLinkPreview,
    PaymentLinkResult,
    PaymentLinkValidity,
)
from ..models.transfer import Outcome
from .base import ClientContext, Service
from .profiles import ProfileService
from .transfers import normalize_amount
from .writes import SEND_FAILURES, PreviewRegistry, classify_failure


class PaymentLinkService(Service):
    """Payment links of the business profile."""

    def __init__(self, ctx: ClientContext) -> None:
        super().__init__(ctx)
        self._previews: PreviewRegistry[PaymentLinkPreview] = PreviewRegistry()

    async def _business(self, scope: ProfileScope | None) -> ProfileScope:
        return scope or await ProfileService(self._ctx).business_scope()

    async def list(
        self,
        count: int | None = 20,
        *,
        offset: int | None = None,
        ids: Iterable[str] = (),
        statuses: Iterable[int] = (),
        types: Iterable[int] = (),
        scope: ProfileScope | None = None,
    ) -> PaymentLinkList:
        """Links and payments, the general link and the creation range.

        Paging is a oneof: give ``count`` (default 20) or ``offset``.
        ``statuses``: 1 waiting, 2 paid, 3 settled, 4 expired, 5 canceled.
        ``types``: 1 general, 2 unique.
        """
        page = Writer()
        if offset is not None:
            page.varint(2, int(offset))
        else:
            size = int(count or 20)
            if not 1 <= size <= 100:
                raise ValueError("count must be between 1 and 100")
            page.varint(1, size)
        extra = Writer().message(2, page)
        query = Writer()
        for link_id in ids:
            query.text(1, link_id)
        for status in statuses:
            query.varint(2, int(status))
        for kind in types:
            query.varint(3, int(kind))
        if len(query):
            extra.message(3, query)
        reply = await self._call(
            routes.PAYMENT_LINK_LIST, extra.build(), scope=await self._business(scope)
        )
        return PaymentLinkList.parse(reply)

    async def general(self, *, scope: ProfileScope | None = None) -> GeneralPaymentLink | None:
        """The permanent «لینک عمومی» of the business profile."""
        return (await self.list(1, scope=scope)).general

    async def prepare(
        self,
        amount: int | str,
        description: str | None = None,
        *,
        scope: ProfileScope | None = None,
    ) -> PaymentLinkPreview:
        """Check a new link against the creation range without creating it.

        Raises:
            ValueError: the amount is outside the range the gateway reports.
        """
        value = normalize_amount(amount)
        business = await self._business(scope)
        restriction = (await self.list(1, scope=business)).restriction
        if restriction is not None and not restriction.allows(value):
            low = restriction.minimum.value if restriction.minimum else None
            high = restriction.maximum.value if restriction.maximum else None
            raise ValueError(f"amount {value} is outside the allowed range {low}..{high} IRR")
        now = time.time()
        preview = PaymentLinkPreview(
            preview_id=str(uuid.uuid4()),
            amount=value,
            description=description or None,
            business_profile_id=business.profile_id,
            scope=business,
            restriction=restriction,
            created_at=now,
            expires_at=now + self._ctx.config.preview_ttl,
        )
        return self._previews.issue(preview)

    async def confirm(self, preview: PaymentLinkPreview) -> PaymentLinkResult:
        """Create the link exactly once. Never retried.

        ``SUCCESS`` needs the created link (with an id) in the reply. On
        ``UNKNOWN`` check :meth:`list` before creating another link.
        """
        issued = self._previews.consume(preview)
        extra = blocks.money(2, issued.amount)
        if issued.description:
            extra += Writer().text(3, issued.description).build()
        try:
            reply = await self._call(routes.PAYMENT_LINK_CREATE, extra, scope=issued.scope)
        except SEND_FAILURES as exc:
            outcome, message, status = classify_failure(exc)
            return PaymentLinkResult(outcome, None, message, status, issued)
        try:
            node = reply.message(2)
            link = PaymentLink.parse(node) if node is not None else None
        except ProtocolError as exc:
            return PaymentLinkResult(
                Outcome.UNKNOWN,
                None,
                f"the reply could not be decoded ({exc}); check list()",
                None,
                issued,
            )
        if link is None or not link.id:
            return PaymentLinkResult(
                Outcome.UNKNOWN, link, "the reply carried no link id; check list()", None, issued
            )
        return PaymentLinkResult(Outcome.SUCCESS, link, None, None, issued)

    async def validate(self, link_id: str, amount: int | str | None = None) -> PaymentLinkValidity:
        """Payer-side check of a link, made with the current profile.

        The money block is encoded as field 2 after the id (also field 2),
        exactly as the reference implementation does.
        """
        extra = Writer().text(2, link_id).build()
        if amount is not None:
            extra += blocks.money(2, normalize_amount(amount))
        return PaymentLinkValidity.parse(await self._call(routes.PAYMENT_LINK_VALIDATE, extra))

    async def receipt(self, link_id: str, *, scope: ProfileScope | None = None) -> RawResponse:
        """Receipt of a paid link. The layout is undocumented, so the reply is raw."""
        reply = await self._call(
            routes.PAYMENT_LINK_RECEIPT,
            Writer().text(2, link_id).build(),
            scope=await self._business(scope),
        )
        return RawResponse(routes.PAYMENT_LINK_RECEIPT.path, reply)
