"""Small read-only namespaces: contacts, bills, cashback, cheques, banks,
charge, internet, banners, onboarding, junior and identities."""

from __future__ import annotations

from ..core import blocks, routes
from ..core.protobuf import Writer
from ..exceptions import ProtocolError
from ..models.catalog import (
    Bank,
    Banner,
    CashbackCategory,
    CashbackVendorPage,
    Identities,
    RecentPhone,
)
from ..models.common import RawResponse
from ..models.transfer import SavedDestination
from .base import Service


class ContactService(Service):
    """``client.contacts``."""

    async def recent(self) -> list[SavedDestination]:
        """Recent contacts usable as transfer destinations."""
        return SavedDestination.parse_list(await self._call(routes.CONTACTS))


class BillService(Service):
    """``client.bills``."""

    async def favorites(self) -> RawResponse:
        """Saved bills. The layout is undocumented, so the reply is raw."""
        reply = await self._call(routes.BILL_FAVORITES, blocks.payment_service("bill"))
        return RawResponse(routes.BILL_FAVORITES.path, reply)


class CashbackService(Service):
    """``client.cashback``."""

    async def categories(self) -> list[CashbackCategory]:
        """Cashback categories."""
        return CashbackCategory.parse_list(await self._call(routes.CASHBACK_CATEGORIES))

    async def vendors(self) -> CashbackVendorPage:
        """Vendors taking part in cashback."""
        return CashbackVendorPage.parse(await self._call(routes.CASHBACK_VENDORS))


class ChequeService(Service):
    """``client.cheques``."""

    async def list(self) -> RawResponse:
        """The cheque registry. The layout is undocumented, so the reply is raw."""
        return RawResponse(routes.CHEQUES.path, await self._call(routes.CHEQUES))


class BankService(Service):
    """``client.banks``."""

    async def list(self) -> list[Bank]:
        """The bank directory."""
        return Bank.parse_list(await self._call(routes.BANKS))


class ChargeService(Service):
    """``client.charge``: mobile top-up."""

    async def recent_phones(self) -> list[RecentPhone]:
        """Recently topped-up mobile numbers."""
        reply = await self._call(routes.CHARGE_RECENT, blocks.payment_service("mobile-charge"))
        return RecentPhone.parse_list(reply)


class InternetService(Service):
    """``client.internet``: internet packages."""

    async def recent_phones(self) -> list[RecentPhone]:
        """Numbers that recently bought internet packages."""
        reply = await self._call(routes.INTERNET_RECENT, blocks.payment_service("internet-package"))
        return RecentPhone.parse_list(reply)


class BannerService(Service):
    """``client.banners``."""

    async def list(self) -> list[Banner]:
        """Dashboard banners."""
        extra = Writer().message(3, Writer().varint(2, 1)).build()
        return Banner.parse_list(await self._call(routes.BANNERS, extra))


class OnboardingService(Service):
    """``client.onboarding``."""

    async def slides(self) -> RawResponse:
        """Onboarding slides. The layout is undocumented, so the reply is raw."""
        return RawResponse(routes.ONBOARDING.path, await self._call(routes.ONBOARDING))


class JuniorService(Service):
    """``client.junior``."""

    async def children(self) -> RawResponse:
        """Junior (child) accounts. The layout is undocumented, so the reply is raw."""
        return RawResponse(routes.JUNIOR.path, await self._call(routes.JUNIOR))


class IdentityService(Service):
    """``client.identities``: the one JSON route."""

    async def get(self) -> Identities:
        """Send the identity traits and return the service's reply."""
        state = await self._ctx.auth.ensure()
        payload = {
            "identifier": state.username,
            "traits": [
                {"trait_key": "user_username", "trait_value": state.username},
                {"trait_key": "device_platform_os", "trait_value": "WEB"},
                {
                    "trait_key": "device_platform_version",
                    "trait_value": self._ctx.config.identity_platform_version,
                },
            ],
        }
        try:
            data = await self._call_json(routes.IDENTITIES, payload)
        except ValueError as exc:
            raise ProtocolError("identities reply is not valid JSON") from exc
        return Identities.parse(data)
