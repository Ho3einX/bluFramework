"""Payment links: business scoping, parsing and safe creation."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import httpx
import pytest

from blupy import AsyncBlu, Outcome
from blupy.core.protobuf import Writer
from blupy.exceptions import PreviewMismatchError
from tests.gateway import FakeGateway, Recorded

BUSINESS_ID = "00000000-0000-4000-8000-000000000002"
BUSINESS_ACCOUNT = "611828002222222202"


def business_profiles() -> bytes:
    def profile(pid: str, kind: int, account: str) -> Writer:
        return (
            Writer()
            .text(1, pid)
            .message(2, Writer().message(1, Writer().text(1, account)))
            .text(3, "فروشگاه نمونه")
            .message(5, Writer().varint(1, kind))
        )

    return (
        Writer()
        .message(3, profile("main", 1, "611828001111111101"))
        .message(3, profile(BUSINESS_ID, 2, BUSINESS_ACCOUNT))
        .build()
    )


@pytest.fixture
def business_gateway(trusted_gateway: FakeGateway) -> FakeGateway:
    trusted_gateway.routes["account-profile/profile/list"] = business_profiles()
    return trusted_gateway


@pytest.fixture
async def biz(business_gateway: FakeGateway, client_factory: Any) -> Any:
    client = client_factory(business_gateway)
    await client.auth.login(business_gateway.username, business_gateway.password)
    yield client
    await client.aclose()


def assert_business_scope(record: Recorded) -> None:
    app = record.message.message(1)
    assert app is not None
    assert app.text(10, 1) == BUSINESS_ID
    assert app.integer(10, 2) == 2
    assert app.text(10, 3, 1) == BUSINESS_ACCOUNT


async def test_list_parses_links(biz: AsyncBlu, business_gateway: FakeGateway) -> None:
    listing = await biz.payment_links.list(count=20, statuses=[1, 2])
    assert len(listing.links) == 2
    paid = listing.links[0]
    assert paid.status == 2 and paid.status_name == "paid"
    assert paid.type_name == "unique"
    assert paid.amount is not None and paid.amount.value == Decimal("2500000")
    assert paid.transaction_id is not None
    assert paid.detail("وضعیت") == "پرداخت\u200cشده"
    assert listing.restriction is not None
    assert listing.restriction.allows(1_000_000) and not listing.restriction.allows(999)
    assert listing.general is not None and listing.general.status_name == "active"
    sent = business_gateway.last("payment-link/list")
    assert sent.version == "v1"
    assert_business_scope(sent)
    assert sent.message.integer(2, 1) == 20
    assert [f.value for f in sent.message.message(3).all(2)] == [1, 2]
    status = await biz.auth.status()
    assert status.scope is not None and status.scope.profile_id == "main"


async def test_offset_paging(biz: AsyncBlu, business_gateway: FakeGateway) -> None:
    await biz.payment_links.list(offset=40)
    sent = business_gateway.last("payment-link/list").message
    assert sent.integer(2, 2) == 40 and sent.integer(2, 1) is None


async def test_general_link(biz: AsyncBlu) -> None:
    general = await biz.payment_links.general()
    assert general is not None
    assert general.url is not None and general.url.startswith("https://")


async def test_prepare_checks_range(biz: AsyncBlu, business_gateway: FakeGateway) -> None:
    with pytest.raises(ValueError):
        await biz.payment_links.prepare(500)
    preview = await biz.payment_links.prepare(1_000_000, "سفارش ۱۲۳")
    assert business_gateway.count("payment-link/create") == 0
    result = await biz.payment_links.confirm(preview)
    assert result.outcome is Outcome.SUCCESS
    assert result.link is not None and result.link.status_name == "waiting for payment"
    sent = business_gateway.last("payment-link/create")
    assert_business_scope(sent)
    assert sent.message.text(2, 1, 1) == "1000000"
    assert sent.message.text(3) == "سفارش ۱۲۳"
    with pytest.raises(PreviewMismatchError):
        await biz.payment_links.confirm(preview)


async def test_create_timeout_is_unknown(biz: AsyncBlu, business_gateway: FakeGateway) -> None:
    def slow(_: Recorded) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    preview = await biz.payment_links.prepare(1_000_000)
    business_gateway.on("payment-link/create", slow)
    result = await biz.payment_links.confirm(preview)
    assert result.outcome is Outcome.UNKNOWN
    assert business_gateway.count("payment-link/create") == 1


async def test_create_without_link_is_unknown(biz: AsyncBlu, business_gateway: FakeGateway) -> None:
    preview = await biz.payment_links.prepare(1_000_000)
    business_gateway.on("payment-link/create", lambda _: httpx.Response(200, content=b""))
    result = await biz.payment_links.confirm(preview)
    assert result.outcome is Outcome.UNKNOWN and not result.ok


async def test_validate_uses_current_profile(biz: AsyncBlu, business_gateway: FakeGateway) -> None:
    validity = await biz.payment_links.validate("link-1", 1_000_000)
    assert validity.valid is False
    assert validity.invalid_title == "امکان پرداخت این لینک وجود ندارد"
    sent = business_gateway.last("payment-link/validate").message
    assert sent.text(1, 10, 1) == "main"
    second_fields = sent.all(2)
    assert len(second_fields) == 2
    assert second_fields[0].value == b"link-1"


async def test_receipt_is_raw(biz: AsyncBlu, business_gateway: FakeGateway) -> None:
    receipt = await biz.payment_links.receipt("link-1")
    assert receipt.is_empty
    assert_business_scope(business_gateway.last("payment-link/receipt"))


async def test_no_business_profile(blu: AsyncBlu) -> None:
    from blupy.exceptions import NotFoundError

    with pytest.raises(NotFoundError):
        await blu.payment_links.list()
