"""``client.transactions``: history, details, receipt search, categories."""

from __future__ import annotations

import builtins

from ..core import routes
from ..core.blocks import ProfileScope
from ..core.protobuf import Writer
from ..exceptions import NotFoundError
from ..models.common import RawResponse
from ..models.transaction import MerchantCategory, TransactionDetail, TransactionPage
from .base import Service

MAX_FIND_PAGES = 500


def _paging(size: int, page: int) -> bytes:
    return Writer().message(2, Writer().varint(1, size).varint(2, page)).build()


def _account_query(account: str) -> bytes:
    return (
        Writer()
        .message(3, Writer().message(2, Writer().message(1, Writer().text(1, account))))
        .build()
    )


class TransactionService(Service):
    """Transaction history."""

    async def list(
        self,
        account: str | None = None,
        *,
        page: int = 1,
        size: int = 20,
        scope: ProfileScope | None = None,
    ) -> TransactionPage:
        """One page of history, newest first.

        Args:
            account: limit to one account number (a business account works too).
            page: 1-based page number.
            size: rows per page, 1 to 100.
        """
        if page < 1:
            raise ValueError("page starts at 1")
        if not 1 <= size <= 100:
            raise ValueError("size must be between 1 and 100")
        extra = _paging(size, page) + (_account_query(account) if account else b"")
        reply = await self._call(routes.TRANSACTION_LIST, extra, scope=scope)
        return TransactionPage.parse(reply, page, size)

    async def get(self, transaction_id: str) -> TransactionDetail:
        """A full transaction (with receipt number) by its row id.

        Raises:
            NotFoundError: the gateway returned no row.
        """
        detail = await self._detail(transaction_id)
        if detail is None:
            raise NotFoundError(f"no transaction with id {transaction_id!r}")
        return detail

    async def _detail(self, transaction_id: str) -> TransactionDetail | None:
        extra = Writer().message(3, Writer().text(1, transaction_id)).build()
        reply = await self._call(routes.TRANSACTION_LIST, extra)
        row = reply.message(3)
        return None if row is None else TransactionDetail.parse(row)

    async def find(
        self, receipt: str, *, pages: int = 50, size: int = 20
    ) -> TransactionDetail | None:
        """Find a transaction by its receipt number (کد پیگیری).

        The gateway has no lookup by receipt, so this walks the history page by
        page and asks for each row's detail. ``pages`` bounds the walk (at most
        500). Returns ``None`` when nothing matches.
        """
        if not 1 <= pages <= MAX_FIND_PAGES:
            raise ValueError(f"pages must be between 1 and {MAX_FIND_PAGES}")
        wanted = str(receipt).strip()
        for page in range(1, pages + 1):
            listing = await self.list(page=page, size=size)
            if not listing.items:
                return None
            for row in listing.items:
                if not row.id:
                    continue
                detail = await self._detail(row.id)
                if detail is not None and detail.receipt_number == wanted:
                    return detail
        return None

    async def categories(self, kind: int = 1) -> builtins.list[MerchantCategory]:
        """Merchant categories; ``kind`` 1 for debits (default), 2 for credits."""
        if kind not in (1, 2):
            raise ValueError("kind is 1 (debits) or 2 (credits)")
        extra = Writer().message(2, Writer().varint(3, kind)).build()
        return MerchantCategory.parse_list(await self._call(routes.MERCHANT_CATEGORIES, extra))

    async def hashtags(self, token: str | None = None) -> RawResponse:
        """Hashtags. The layout is undocumented, so the reply is raw."""
        extra = Writer().message(3, Writer().text(1, token)).build() if token else b""
        return RawResponse(routes.HASHTAGS.path, await self._call(routes.HASHTAGS, extra))
