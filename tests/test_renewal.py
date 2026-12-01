"""Token expiry, single-flight renewal and the 401 retry."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx
import pytest

from blupy import AsyncBlu
from blupy.core.store import MemoryBackend, SessionStore
from blupy.exceptions import (
    DeviceNotTrustedError,
    ReauthenticationRequired,
    UnauthorizedError,
)
from tests.gateway import FakeGateway, Recorded

Factory = Callable[..., AsyncBlu]


def _expire(blu: AsyncBlu) -> None:
    state = blu._auth.state
    assert state is not None
    state.expires_at = 0.0


async def test_expired_token_renews_silently(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    logins = trusted_gateway.count("session/login")
    _expire(blu)
    await blu.profiles.me()
    assert trusted_gateway.count("session/login") == logins + 1
    assert (await blu.auth.status()).token_fresh


async def test_renewal_is_single_flight(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    await blu.profiles.me()
    trusted_gateway.login_delay = 0.05
    logins = trusted_gateway.count("session/login")
    exchanges = trusted_gateway.count("session/key-exchange")
    _expire(blu)
    results = await asyncio.gather(*(blu.profiles.me() for _ in range(8)))
    assert len(results) == 8
    assert trusted_gateway.count("session/login") == logins + 1
    assert trusted_gateway.count("session/key-exchange") == exchanges + 1


async def test_401_renews_once_and_retries_read(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    await blu.profiles.me()
    trusted_gateway.revoke_token()
    logins = trusted_gateway.count("session/login")
    calls = trusted_gateway.count("user/profile/get")
    profile = await blu.profiles.me()
    assert profile.username == "sample"
    assert trusted_gateway.count("session/login") == logins + 1
    assert trusted_gateway.count("user/profile/get") == calls + 2


async def test_concurrent_401s_share_one_renewal(
    blu: AsyncBlu, trusted_gateway: FakeGateway
) -> None:
    await blu.profiles.me()
    trusted_gateway.login_delay = 0.05
    trusted_gateway.revoke_token()
    logins = trusted_gateway.count("session/login")
    await asyncio.gather(*(blu.profiles.me() for _ in range(6)))
    assert trusted_gateway.count("session/login") == logins + 1


async def test_second_401_is_raised(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    await blu.profiles.me()

    def deny(_: Recorded) -> httpx.Response:
        return httpx.Response(401, json={"code": 401, "message": "no"})

    trusted_gateway.on("user/profile/get", deny, deny)
    with pytest.raises(UnauthorizedError):
        await blu.profiles.me()


async def test_no_password_means_reauthentication(
    trusted_gateway: FakeGateway, client_factory: Factory
) -> None:
    store = SessionStore(MemoryBackend())
    async with client_factory(trusted_gateway, store) as first:
        await first.auth.login(trusted_gateway.username, trusted_gateway.password)
    async with client_factory(trusted_gateway, store) as second:
        await second.profiles.me()
        _expire(second)
        with pytest.raises(ReauthenticationRequired):
            await second.profiles.me()


async def test_password_provider_renews(
    trusted_gateway: FakeGateway, client_factory: Factory
) -> None:
    store = SessionStore(MemoryBackend())
    async with client_factory(trusted_gateway, store) as first:
        await first.auth.login(trusted_gateway.username, trusted_gateway.password)
    asked: list[str] = []

    async def provider(username: str) -> str:
        asked.append(username)
        return trusted_gateway.password

    async with client_factory(trusted_gateway, store, password_provider=provider) as second:
        await second.auth.status()
        _expire(second)
        await second.profiles.me()
    assert asked == ["sample"]


async def test_untrusted_renewal_raises(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    trusted_gateway.trusted = False
    _expire(blu)
    with pytest.raises(DeviceNotTrustedError):
        await blu.profiles.me()
    status = await blu.auth.status()
    assert status.otp_pending
    await blu.auth.verify_otp(trusted_gateway.otp_code)
    assert (await blu.profiles.me()).username == "sample"


async def test_password_not_kept_when_disabled(
    trusted_gateway: FakeGateway, client_factory: Factory
) -> None:
    async with client_factory(
        trusted_gateway, settings={"keep_password_in_memory": False}
    ) as blu:
        await blu.auth.login(trusted_gateway.username, trusted_gateway.password)
        _expire(blu)
        with pytest.raises(ReauthenticationRequired):
            await blu.profiles.me()
