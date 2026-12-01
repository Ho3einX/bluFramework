"""``client.account``: deposits, balances and owner lookups."""

from __future__ import annotations

from ..core import routes
from ..core.blocks import ProfileScope
from ..core.protobuf import Writer
from ..models.account import BalanceSummary, Deposit, Owner, UserProfile
from .base import Service


class AccountService(Service):
    """Deposits and balances."""

    async def deposits(
        self, *, party_id: str | None = None, scope: ProfileScope | None = None
    ) -> list[Deposit]:
        """Deposits of the active profile, or of the whole party with ``party_id``.

        Asking by party id is what surfaces a business deposit that the plain
        list hides.
        """
        extra = Writer().message(3, Writer().text(5, party_id)).build() if party_id else b""
        reply = await self._call(routes.DEPOSIT_LIST, extra, scope=scope)
        return Deposit.parse_list(reply)

    async def balances(self, *, scope: ProfileScope | None = None) -> list[Deposit]:
        """Every deposit of the active profile with available and current balances."""
        return await self.deposits(scope=scope)

    async def balance(self, *, scope: ProfileScope | None = None) -> BalanceSummary:
        """Available balance summed over the active profile's deposits."""
        return BalanceSummary.of(await self.deposits(scope=scope))

    async def accounts(self) -> list[Deposit]:
        """Every deposit on the party, personal and business."""
        profile = UserProfile.parse(await self._call(routes.PROFILE_GET))
        return await self.deposits(party_id=profile.party_id)

    async def owner(self, identifier: str) -> Owner:
        """Resolve the owner name and bank of a card number or IBAN."""
        if not identifier.strip():
            raise ValueError("identifier is required")
        reply = await self._call(routes.OWNER_GET, Writer().text(3, identifier.strip()).build())
        return Owner.parse(reply)
