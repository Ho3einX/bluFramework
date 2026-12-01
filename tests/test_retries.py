"""Retry policy: reads retry on transient failures, writes never do."""

from __future__ import annotations

import httpx
import pytest

from blupy import AsyncBlu
from blupy.exceptions import AmbiguousRequestError, ServerSideError
from tests.gateway import FakeGateway, Recorded


def unavailable(_: Recorded) -> httpx.Response:
    return httpx.Response(503, json={"code": 503, "message": "busy"})


def timeout(_: Recorded) -> httpx.Response:
    raise httpx.ReadTimeout("slow")


async def test_read_retries_on_503(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    trusted_gateway.on("general/banks/list", unavailable, unavailable)
    banks = await blu.banks.list()
    assert banks
    assert trusted_gateway.count("general/banks/list") == 3


async def test_read_gives_up_after_max_retries(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    trusted_gateway.on("general/banks/list", unavailable, unavailable, unavailable)
    with pytest.raises(ServerSideError) as info:
        await blu.banks.list()
    assert info.value.status == 503
    assert trusted_gateway.count("general/banks/list") == 3


async def test_read_retries_on_timeout(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    trusted_gateway.on("general/banks/list", timeout)
    assert await blu.banks.list()
    assert trusted_gateway.count("general/banks/list") == 2


async def test_500_is_not_retried(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    def broken(_: Recorded) -> httpx.Response:
        return httpx.Response(500, json={"code": 500, "message": "later"})

    trusted_gateway.on("general/banks/list", broken)
    with pytest.raises(ServerSideError) as info:
        await blu.banks.list()
    assert info.value.message == "later"
    assert trusted_gateway.count("general/banks/list") == 1


async def test_key_exchange_is_not_retried(
    trusted_gateway: FakeGateway, client_factory
) -> None:
    trusted_gateway.on("session/key-exchange", timeout)
    async with client_factory(trusted_gateway) as blu:
        with pytest.raises(AmbiguousRequestError):
            await blu.auth.login(trusted_gateway.username, trusted_gateway.password)
    assert trusted_gateway.count("session/key-exchange") == 1
