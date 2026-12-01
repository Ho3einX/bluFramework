"""Every read service parses its sanitized recorded reply."""

from __future__ import annotations

from decimal import Decimal

import pytest

from blupy import AsyncBlu
from blupy.exceptions import NotFoundError
from blupy.models import RawResponse
from tests.gateway import FakeGateway


async def test_profile(blu: AsyncBlu) -> None:
    me = await blu.profiles.me()
    assert me.username == "sample"
    assert me.full_name == "نام نمونه"
    assert me.party_id == "12345678"
    assert me.mobile is not None and len(me.mobile) == 11
    assert me.birth_date is not None and me.birth_date.year == 1991
    assert str(me.mobile) not in repr(me)


async def test_profiles_and_kinds(blu: AsyncBlu) -> None:
    listing = await blu.profiles.list()
    assert listing.profiles[0].id == "main"
    assert listing.profiles[0].type == 1
    assert listing.profiles[0].type_name == "personal"
    assert listing.profiles[0].kind == "حساب شخصی"
    assert listing.profiles[0].iban is not None and listing.profiles[0].iban.startswith("IR")
    kinds = {k.type: k for k in listing.kinds}
    assert kinds[2].available is True
    assert kinds[1].available is False
    assert kinds[1].reason == "حساب شخصی فعال دارید"
    assert (await blu.profiles.list(types=[2])).profiles == ()


async def test_deposits_balance_and_accounts(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    balance = await blu.account.balance()
    assert balance.total == Decimal("134021")
    assert balance.currency == "IRR"
    deposit = balance.deposits[0]
    assert deposit.type_label == "حساب کوتاه\u200cمدت"
    assert deposit.available is not None and deposit.available.currency == "IRR"
    assert str(deposit.number) not in repr(deposit)
    accounts = await blu.account.accounts()
    assert len(accounts) == 2
    assert sum(a.available.value for a in accounts if a.available and a.available.value) == Decimal(
        "85250000"
    )
    party_call = trusted_gateway.last("account/deposit/list/all")
    assert party_call.message.text(3, 5) == "12345678"


async def test_owner(blu: AsyncBlu) -> None:
    owner = await blu.account.owner("6104000000000000")
    assert owner.bank_code == "BKMTIRTH"
    assert owner.bank_name == "بانک ملت"
    assert owner.name == "نام نمونه"
    assert owner.identifier is not None and len(owner.identifier) == 16


async def test_cards(blu: AsyncBlu) -> None:
    cards = await blu.cards.list()
    assert cards[0].bank_code == "SABCIRTHBLU"
    assert cards[0].available is not None and cards[0].available.value == Decimal("134021")
    assert cards[0].pan is not None and "******" in repr(cards[0])
    recent = await blu.cards.recent()
    assert recent[0].bank_slug == "mellat"
    assert recent[0].bank_name == "بانک ملت"
    scoped = await blu.cards.list("611828002222222202")
    assert scoped
    processed = await blu.cards.processed()
    assert isinstance(processed, RawResponse) and processed.is_empty


async def test_card_otp(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    otp = await blu.cards.otp("6219860000000000")
    assert otp.code == trusted_gateway.card_otp_code
    assert otp.otp_request == "34819"
    assert otp.expires_in == 120
    assert otp.expires_at == otp.valid_from + 120
    assert otp.code not in repr(otp)
    sent = trusted_gateway.last("account/card/otp/generate")
    assert sent.version == "v1"
    assert sent.message.text(2, 1) == "6219860000000000"


async def test_transactions(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    page = await blu.transactions.list(size=5, page=2)
    assert len(page) == 3
    first = page.items[0]
    assert first.type_label == "انتقال به کارت"
    assert first.amount is not None and first.amount.value == Decimal("1000")
    assert first.direction == 1 and first.direction_label == "بدهکار"
    assert first.timestamp is not None
    assert any(t.tracking for t in page)
    sent = trusted_gateway.last("account/transaction/list/all")
    assert sent.message.integer(2, 1) == 5 and sent.message.integer(2, 2) == 2
    await blu.transactions.list("611828002222222202")
    scoped = trusted_gateway.last("account/transaction/list/all")
    assert scoped.message.text(3, 2, 1, 1) == "611828002222222202"


async def test_transaction_detail_and_find(blu: AsyncBlu) -> None:
    detail = await blu.transactions.get("row-id")
    assert detail.receipt_number == "249042"
    assert detail.receipt_status == "رسید"
    assert detail.counterparty == "نام نمونه"
    assert detail.description is not None and "شماره پیگیری" in detail.description
    found = await blu.transactions.find("249042", pages=1)
    assert found is not None and found.receipt_number == "249042"
    assert await blu.transactions.find("000000", pages=1) is None
    with pytest.raises(ValueError):
        await blu.transactions.find("1", pages=501)


async def test_transaction_get_missing(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    trusted_gateway.on("account/transaction/list/all", lambda _: __import__("httpx").Response(200))
    with pytest.raises(NotFoundError):
        await blu.transactions.get("missing")


async def test_categories_and_hashtags(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    categories = await blu.transactions.categories()
    assert categories[0].id == "100"
    assert categories[0].title == "خرید روزانه"
    assert (
        trusted_gateway.last("account/transaction/merchant-categories/list").message.integer(2, 3)
        == 1
    )
    assert (await blu.transactions.hashtags()).is_empty


async def test_saved_destinations(blu: AsyncBlu) -> None:
    for rows in (await blu.transfers.recent(), await blu.contacts.recent()):
        assert len(rows) == 3
        assert rows[0].bank_code == "BKMTIRTH"
        assert rows[0].name == "نام نمونه"
        assert rows[0].card is not None and len(rows[0].card) == 16


async def test_directory_routes(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    banks = await blu.banks.list()
    assert banks[0].code == "SABCIRTHBJR"
    assert banks[0].name == "بلوجونیور"
    assert banks[0].card_prefixes[0].startswith("621986")
    assert banks[0].ranges[7].minimum == "1000"
    banners = await blu.banners.list()
    assert banners[0].name == "Ref300"
    assert banners[0].link is not None and banners[0].link.startswith("https://app.blubank.com")
    assert trusted_gateway.last("general/banner/list").message.integer(3, 2) == 1
    categories = await blu.cashback.categories()
    assert categories[0].title == "خرید روزانه"
    vendors = await blu.cashback.vendors()
    assert vendors.total == 4320
    assert vendors.vendors[0].name == "بام سوخاری مرزداران"
    assert vendors.vendors[0].cashback_label == "۳٪"
    assert vendors.vendors[0].branch_city == "تهران"
    charge = await blu.charge.recent_phones()
    assert charge[0].operator == "همراه اول"
    assert charge[0].link is not None and "mobile-charge" in charge[0].link
    service = trusted_gateway.last("mobile-charge/payment/recent/phone/list").message
    assert service.text(3, 3, 1) == "blubank://payment-service/mobile-charge"
    internet = await blu.internet.recent_phones()
    assert internet[0].link is not None and "internet-package" in internet[0].link
    bills = await blu.bills.favorites()
    assert trusted_gateway.last("bill/favorite/list").message.text(3, 3, 1).endswith("/bill")
    assert bills.is_empty


async def test_raw_routes(blu: AsyncBlu) -> None:
    for result in (
        await blu.cheques.list(),
        await blu.transfers.scheduled(),
        await blu.onboarding.slides(),
        await blu.junior.children(),
        await blu.profiles.switch("main"),
    ):
        assert isinstance(result, RawResponse)
    cheques = await blu.cheques.list()
    assert isinstance(cheques.tree(), dict)


async def test_identities(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    identities = await blu.identities.get()
    assert identities.traits["device_platform_os"] == "WEB"
    sent = trusted_gateway.last("identities/")
    assert sent.headers["content-type"] == "application/json"
    assert b'"identifier":"sample"' in sent.body
    assert sent.jws_header is not None


async def test_raw_call(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    reply = await blu.raw.call(
        "general/banks/list", "GeneralListBanksRequest", "GeneralListBanksResponse"
    )
    assert reply.message.text(2, 1, 1) == "SABCIRTHBJR"
    sent = trusted_gateway.last("general/banks/list")
    assert (
        'reqMsg="solutions.saman.bluebank.services.GeneralListBanksRequest"'
        in sent.headers["content-type"]
    )
    await blu.raw.call("general/banks/list", "a.b.FullRequest", "a.b.FullResponse")
    assert (
        'reqMsg="a.b.FullRequest"'
        in trusted_gateway.last("general/banks/list").headers["content-type"]
    )


async def test_profile_scope_use(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    scope = await blu.profiles.use("personal")
    assert scope.profile_id == "main"
    status = await blu.auth.status()
    assert status.scope == scope
    with pytest.raises(NotFoundError):
        await blu.profiles.use("legal")
