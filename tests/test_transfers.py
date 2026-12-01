"""Transfer preparation, confirmation and the write-safety rules."""

from __future__ import annotations

import dataclasses
from typing import Any

import httpx
import pytest

from blupy import AsyncBlu, Outcome
from blupy.core.protobuf import Writer
from blupy.exceptions import (
    PreviewExpiredError,
    PreviewMismatchError,
    TransferNotAvailableError,
    WriteSafetyError,
)
from blupy.models.transfer import AvailableMethod, SourceCard, TransferPreview
from blupy.services.transfers import choose_method, normalize_amount
from blupy.utils.masking import CardNumber
from tests.gateway import FakeGateway, Recorded, fixture_bytes, load_fixture

DEST = "6104000011112222"
CREATE = "transfer/create"


async def prepare(blu: AsyncBlu, **kwargs: Any) -> TransferPreview:
    return await blu.transfers.prepare(1000, DEST, **kwargs)


def receipt_reply(code: int, text: str, reason: str | None = None) -> bytes:
    outcome = Writer().varint(1, code).text(2, text)
    if reason:
        outcome.text(3, reason)
    receipt = Writer().text(1, "327093656866").text(3, "رسید").message(6, outcome)
    return (
        Writer()
        .message(2, Writer().text(1, "7bb1be13-f55b-4829-8eb9-d9b9a9c513cc"))
        .message(3, receipt)
        .build()
    )


def respond(content: bytes, status: int = 200) -> Any:
    def handler(_: Recorded) -> httpx.Response:
        return httpx.Response(status, content=content)

    return handler


def raise_(exc: Exception) -> Any:
    def handler(_: Recorded) -> httpx.Response:
        raise exc

    return handler


async def test_prepare_resolves_everything_without_sending(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    preview = await prepare(blu)
    assert trusted_gateway.count(CREATE) == 0
    assert preview.amount == 1000
    assert preview.method.code == 24
    assert preview.method.enabled
    assert preview.fee is not None and preview.fee.value is not None
    assert preview.destination.bank == "BKMTIRTH"
    assert preview.destination_owner == "نام نمونه"
    assert preview.source.bank == "SABCIRTHBLU"
    assert {m.code for m in preview.available_methods} >= {24, 25}
    text = preview.describe()
    assert DEST not in text and "2222" in text
    assert DEST not in repr(preview)
    methods_call = trusted_gateway.last("transfer/methods/list/available").message
    assert methods_call.text(2, 1, 1) == "1000"
    assert methods_call.text(2, 2, 1) == "IRR"
    assert methods_call.text(4, 2, 1) == DEST
    assert methods_call.text(4, 2, 2, 1) == "BKMTIRTH"
    assert methods_call.text(4, 14, 1) == "BKMTIRTH"
    assert methods_call.text(4, 15) == DEST


async def test_confirm_success_requires_receipt(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    preview = await prepare(blu)
    result = await blu.transfers.confirm(preview)
    assert result.outcome is Outcome.SUCCESS and result.ok
    assert result.receipt is not None and result.receipt.succeeded
    assert result.receipt.status_text == "انتقال موفق"
    assert result.transfer_id is not None and len(result.transfer_id) == 36
    assert result.receipt.rows and result.receipt.rows[0].label == "زمان"
    sent = trusted_gateway.last(CREATE).message
    assert sent.text(2, 1, 1) == "1000"
    assert sent.text(3, 3, 1, 1) == str(preview.source.card)
    assert sent.text(3, 3, 1, 2, 1) == "SABCIRTHBLU"
    assert sent.text(4, 2, 1) == DEST
    assert sent.integer(5) == 24
    assert trusted_gateway.count(CREATE) == 1


async def test_failed_receipt(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    trusted_gateway.on(CREATE, respond(receipt_reply(4, "انتقال ناموفق", "موجودی کافی نیست")))
    result = await blu.transfers.confirm(await prepare(blu))
    assert result.outcome is Outcome.FAILED
    assert not result.ok
    assert result.message is not None and "موجودی" in result.message


@pytest.mark.parametrize(
    ("handler", "expected", "status"),
    [
        (raise_(httpx.ReadTimeout("slow")), Outcome.UNKNOWN, None),
        (raise_(httpx.RemoteProtocolError("reset")), Outcome.UNKNOWN, None),
        (raise_(httpx.ConnectError("refused")), Outcome.FAILED, None),
        (respond(b'{"code":500,"message":"later"}', 500), Outcome.UNKNOWN, 500),
        (respond(b'{"code":503,"message":"busy"}', 503), Outcome.UNKNOWN, 503),
        (respond(b'{"code":400,"message":"rejected"}', 400), Outcome.FAILED, 400),
        (respond(b'{"code":401,"message":"no"}', 401), Outcome.FAILED, 401),
    ],
)
async def test_failures_are_classified_and_never_retried(
    blu: AsyncBlu,
    trusted_gateway: FakeGateway,
    handler: Any,
    expected: Outcome,
    status: int | None,
) -> None:
    preview = await prepare(blu)
    trusted_gateway.on(CREATE, handler)
    result = await blu.transfers.confirm(preview)
    assert result.outcome is expected
    assert result.http_status == status
    assert trusted_gateway.count(CREATE) == 1
    assert not result.ok


async def test_no_receipt_looks_up_status_then_unknown(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    bare = Writer().message(2, Writer().text(1, "11111111-1111-4111-8111-111111111111")).build()
    trusted_gateway.on(CREATE, respond(bare))
    result = await blu.transfers.confirm(await prepare(blu))
    assert result.outcome is Outcome.UNKNOWN
    assert result.transfer_id == "11111111-1111-4111-8111-111111111111"
    assert trusted_gateway.count("transfer/get") == 1
    lookup = trusted_gateway.last("transfer/get").message
    assert lookup.text(2) == "11111111-1111-4111-8111-111111111111"


async def test_no_receipt_status_lookup_success(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    bare = Writer().message(2, Writer().text(1, "abc")).build()
    trusted_gateway.on(CREATE, respond(bare))
    trusted_gateway.on("transfer/get", respond(receipt_reply(1, "انتقال موفق")))
    result = await blu.transfers.confirm(await prepare(blu))
    assert result.outcome is Outcome.SUCCESS
    assert result.receipt is not None and result.receipt.succeeded


async def test_undecodable_reply_is_unknown(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    trusted_gateway.on(CREATE, respond(b"\x1a\x05\x08"))
    result = await blu.transfers.confirm(await prepare(blu))
    assert result.outcome is Outcome.UNKNOWN


async def test_preview_is_single_use(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    preview = await prepare(blu)
    await blu.transfers.confirm(preview)
    with pytest.raises(PreviewMismatchError):
        await blu.transfers.confirm(preview)
    assert trusted_gateway.count(CREATE) == 1


async def test_tampered_preview_is_refused(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    preview = await prepare(blu)
    forged = dataclasses.replace(preview, amount=10_000_000)
    with pytest.raises(PreviewMismatchError):
        await blu.transfers.confirm(forged)
    assert trusted_gateway.count(CREATE) == 0


async def test_foreign_preview_is_refused(
    blu: AsyncBlu, trusted_gateway: FakeGateway, client_factory: Any
) -> None:
    preview = await prepare(blu)
    async with client_factory(trusted_gateway) as other:
        await other.auth.login(trusted_gateway.username, trusted_gateway.password)
        with pytest.raises(PreviewMismatchError):
            await other.transfers.confirm(preview)


async def test_expired_preview(trusted_gateway: FakeGateway, client_factory: Any) -> None:
    async with client_factory(trusted_gateway, settings={"preview_ttl": 0.0001}) as blu:
        await blu.auth.login(trusted_gateway.username, trusted_gateway.password)
        preview = await prepare(blu)
        import asyncio

        await asyncio.sleep(0.01)
        with pytest.raises(PreviewExpiredError):
            await blu.transfers.confirm(preview)
    assert trusted_gateway.count(CREATE) == 0


async def test_requested_method_must_be_enabled(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    with pytest.raises(TransferNotAvailableError) as info:
        await prepare(blu, method=25)
    assert info.value.reason == "برای این انتقال غیرفعال است."
    preview = await prepare(blu, method=24)
    assert preview.method.code == 24
    assert trusted_gateway.count(CREATE) == 0


def test_method_preference_order() -> None:
    def method(code: int, enabled: bool) -> AvailableMethod:
        raw = Writer().message(1, Writer().varint(1, code)).varint(6, 1 if enabled else 12)
        from blupy.core.protobuf import Message

        return AvailableMethod.parse(Message(raw.build()))

    rows = [method(21, True), method(25, True), method(24, True), method(1, False)]
    assert choose_method(rows, None).code == 24
    rows.append(method(1, True))
    assert choose_method(rows, None).code == 1
    with pytest.raises(TransferNotAvailableError):
        choose_method([method(24, False)], None)


def test_recorded_method_table() -> None:
    from blupy.core.protobuf import Message

    methods = AvailableMethod.parse_list(Message(fixture_bytes("transfer_methods")))
    assert [m.code for m in methods][:2] == [24, 25]
    assert methods[0].enabled and not methods[1].enabled
    assert methods[0].fee is not None and str(methods[0].fee.value) == "11000.00"
    assert load_fixture("transfer_methods")["tree"]["2"][0]["6"] == "1"


def test_amount_rules() -> None:
    assert normalize_amount("۱۰۰۰") == 1000
    assert normalize_amount("1,000") == 1000
    for bad in (0, -5, "1.5", "abc", True, 1.0):
        with pytest.raises(ValueError):
            normalize_amount(bad)


async def test_source_must_differ(blu: AsyncBlu) -> None:
    source = SourceCard(card=CardNumber(DEST), bank="X")
    with pytest.raises(ValueError):
        await prepare(blu, source=source)


async def test_cancel_requires_confirmation(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    with pytest.raises(WriteSafetyError):
        await blu.transfers.cancel("abc")
    assert trusted_gateway.count("transfer/cancel") == 0
    result = await blu.transfers.cancel("abc", confirm=True)
    assert result.outcome is Outcome.UNKNOWN
    trusted_gateway.on("transfer/cancel", respond(b'{"message":"settled"}', 400))
    rejected = await blu.transfers.cancel("abc", confirm=True)
    assert rejected.outcome is Outcome.FAILED and rejected.message == "settled"
    trusted_gateway.on("transfer/cancel", raise_(httpx.ReadTimeout("slow")))
    unknown = await blu.transfers.cancel("abc", confirm=True)
    assert unknown.outcome is Outcome.UNKNOWN
    assert trusted_gateway.count("transfer/cancel") == 3


async def test_status_lookup_error_surfaces(blu: AsyncBlu) -> None:
    from blupy.exceptions import ServerSideError

    with pytest.raises(ServerSideError) as info:
        await blu.transfers.status("x")
    assert info.value.message == "لطفا چند دقیقه دیگر مجدد تلاش کنید"
