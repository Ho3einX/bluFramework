"""Login, OTP, device identity and logout against the fake gateway."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from blupy import AsyncBlu
from blupy.auth.manager import LoginStatus
from blupy.core.store import MemoryBackend, SessionStore
from blupy.exceptions import (
    ClientRequestError,
    NoPendingOTPError,
    NotLoggedInError,
    OTPRequiredError,
)
from tests.gateway import FakeGateway

Factory = Callable[..., AsyncBlu]


async def test_fresh_device_needs_otp(gateway: FakeGateway, client_factory: Factory) -> None:
    store = SessionStore(MemoryBackend())
    async with client_factory(gateway, store) as blu:
        result = await blu.auth.login(gateway.username, gateway.password)
        assert result.status is LoginStatus.OTP_REQUIRED
        assert result.otp_required
        assert result.otp_request_id == "otp-request-1"
        with pytest.raises(OTPRequiredError):
            await blu.account.balance()
        done = await blu.auth.verify_otp(gateway.otp_code)
        assert done.status is LoginStatus.AUTHENTICATED
        status = await blu.auth.status()
        assert status.logged_in and status.token_fresh and not status.otp_pending
        balance = await blu.account.balance()
        assert balance.total > 0


async def test_session_never_stores_password_or_code(
    gateway: FakeGateway, client_factory: Factory
) -> None:
    backend = MemoryBackend()
    async with client_factory(gateway, SessionStore(backend)) as blu:
        await blu.auth.login(gateway.username, gateway.password)
        await blu.auth.verify_otp(gateway.otp_code)
    stored = backend.read(gateway.username)
    assert stored is not None
    assert gateway.password.encode() not in stored
    assert gateway.otp_code.encode() not in stored
    assert b"password" not in stored


async def test_trusted_device_skips_otp_and_reuses_device_id(
    gateway: FakeGateway, client_factory: Factory
) -> None:
    store = SessionStore(MemoryBackend())
    async with client_factory(gateway, store) as blu:
        await blu.auth.login(gateway.username, gateway.password)
        await blu.auth.verify_otp(gateway.otp_code)
        first_device = (await blu.auth.status()).device_id
    async with client_factory(gateway, store) as again:
        result = await again.auth.login(gateway.username, gateway.password)
        assert result.status is LoginStatus.AUTHENTICATED
        assert (await again.auth.status()).device_id == first_device


async def test_wrong_otp_is_a_gateway_error(gateway: FakeGateway, client_factory: Factory) -> None:
    async with client_factory(gateway) as blu:
        await blu.auth.login(gateway.username, gateway.password)
        with pytest.raises(ClientRequestError) as info:
            await blu.auth.verify_otp("000000")
        assert info.value.message == "wrong code"
        assert (await blu.auth.status()).otp_pending


async def test_verify_without_login(gateway: FakeGateway, client_factory: Factory) -> None:
    async with client_factory(gateway) as blu:
        with pytest.raises(NoPendingOTPError):
            await blu.auth.verify_otp("123456")


async def test_bad_password(gateway: FakeGateway, client_factory: Factory) -> None:
    async with client_factory(gateway) as blu:
        with pytest.raises(ClientRequestError):
            await blu.auth.login(gateway.username, "nope")


async def test_logout_forgets_everything(
    trusted_gateway: FakeGateway, client_factory: Factory
) -> None:
    backend = MemoryBackend()
    async with client_factory(trusted_gateway, SessionStore(backend)) as blu:
        await blu.auth.login(trusted_gateway.username, trusted_gateway.password)
        await blu.auth.logout()
        assert backend.read(trusted_gateway.username) is None
        assert (await blu.auth.status()).logged_in is False
        with pytest.raises(NotLoggedInError):
            await blu.account.balance()


async def test_logout_keep_device(trusted_gateway: FakeGateway, client_factory: Factory) -> None:
    store = SessionStore(MemoryBackend())
    async with client_factory(trusted_gateway, store) as blu:
        await blu.auth.login(trusted_gateway.username, trusted_gateway.password)
        device = (await blu.auth.status()).device_id
        await blu.auth.logout(forget_device=False)
    kept = store.load(trusted_gateway.username)
    assert kept is not None and kept.device_id == device
    assert kept.token is None and kept.secret is None


async def test_request_shapes(trusted_gateway: FakeGateway, client_factory: Factory) -> None:
    async with client_factory(trusted_gateway) as blu:
        await blu.auth.login(trusted_gateway.username, trusted_gateway.password)
        login = trusted_gateway.last("session/login")
        assert "SessionLoginRequest" in login.headers["content-type"]
        assert "x-jws-signature" not in login.headers
        await blu.profiles.me()
        call = trusted_gateway.last("user/profile/get")
        assert call.headers["authorization"].startswith("Bearer ")
        assert call.headers["accept-language"] == "fa-IR"
        assert call.headers["origin"] == "https://app.blubank.com"
        assert call.jws_header is not None
        assert call.jws_header["requestId"] == call.headers["x-request-id"]
        app = call.message.message(1)
        assert app is not None
        assert app.text(10, 1) == "main"
        assert app.integer(10, 2) == 1
        assert app.integer(10, 4) == 41
        assert app.text(9, 1) == "fa_IR"
        assert app.integer(11, 3, 1) == 17
        assert app.integer(8, 999, 1) == 3
        assert len(app.bytes_at(1) or b"") == 16


async def test_multiple_accounts_in_one_store(client_factory: Factory) -> None:
    store = SessionStore(MemoryBackend())
    alice = FakeGateway(username="alice", trusted=True)
    bob = FakeGateway(username="bob", trusted=True)
    async with client_factory(alice, store) as first:
        await first.auth.login("alice", alice.password)
        alice_device = (await first.auth.status()).device_id
    async with client_factory(bob, store) as second:
        await second.auth.login("bob", bob.password)
        bob_device = (await second.auth.status()).device_id
    assert store.accounts() == ["alice", "bob"]
    stored_alice = store.load("alice")
    assert stored_alice is not None and stored_alice.device_id == alice_device
    assert alice_device != bob_device
    async with client_factory(alice, store, account="alice") as again:
        status = await again.auth.status()
        assert status.username == "alice" and status.token_fresh
