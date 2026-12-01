"""``client.cards``: own cards, recent cards and the dynamic second password."""

from __future__ import annotations

from ..core import routes
from ..core.blocks import ProfileScope
from ..core.crypto import open_sealed
from ..core.protobuf import Message, Writer
from ..exceptions import CryptoError, NotLoggedInError, ProtocolError
from ..models.card import Card, CardOtp, RecentCard
from ..models.common import RawResponse
from .base import Service


class CardService(Service):
    """Cards."""

    async def recent(self) -> list[RecentCard]:
        """Cards recently used as transfer destinations."""
        return RecentCard.parse_list(await self._call(routes.RECENT_CARDS))

    async def list(
        self, account: str | None = None, *, scope: ProfileScope | None = None
    ) -> list[Card]:
        """The user's own cards, optionally for one account number."""
        extra = (
            Writer().message(3, Writer().message(3, Writer().text(1, account))).build()
            if account
            else b""
        )
        return Card.parse_list(await self._call(routes.CARD_LIST, extra, scope=scope))

    async def processed(self) -> RawResponse:
        """Processed card orders. The layout is undocumented, so the reply is raw."""
        return RawResponse(routes.CARD_PROCESSED.path, await self._call(routes.CARD_PROCESSED))

    async def otp(self, pan: str) -> CardOtp:
        """Generate the dynamic second password (رمز دوم پویا) for card ``pan``.

        The six-digit code arrives sealed under the session key and is opened
        locally. It is single use and valid for about two minutes, so fetch it
        right before paying.
        """
        if not pan.strip():
            raise ValueError("card number is required")
        reply = await self._call(
            routes.CARD_OTP, Writer().message(2, Writer().text(1, pan.strip())).build()
        )
        state = self._ctx.auth.state
        if state is None or state.secret is None:
            raise NotLoggedInError("session has no key material")
        return decode_card_otp(reply, state.secret)


def decode_card_otp(reply: Message, secret: bytes) -> CardOtp:
    """Open the sealed code in ``f3`` and read the validity window in ``f2``.

    The sealed value often starts with bytes that parse as a protobuf header,
    so ``f3`` and every length-delimited value beneath it are tried in order,
    outer before inner; the first that authenticates is the code.
    """
    sealed_root = reply.bytes_at(3)
    if not sealed_root:
        raise ProtocolError("card OTP reply has no sealed value")
    attempts = 0
    code: str | None = None
    for candidate in Message(sealed_root).walk_length_delimited():
        attempts += 1
        try:
            plain = open_sealed(secret, candidate)
        except CryptoError:
            continue
        code = plain.decode("utf-8")
        break
    if code is None:
        raise CryptoError(f"no sealed candidate opened with the session key ({attempts} tried)")
    return CardOtp(
        code=code,
        otp_request=reply.text(2, 1),
        valid_from=reply.integer(2, 2, 1) or 0,
        expires_in=reply.integer(2, 3, 1) or 0,
    )
