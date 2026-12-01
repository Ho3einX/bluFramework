"""The synchronous facade shares the async core."""

from __future__ import annotations

from decimal import Decimal

import pytest

from blupy import Blu, Outcome
from blupy.core.store import MemoryBackend, SessionStore
from blupy.exceptions import NotLoggedInError
from tests.conftest import make_config
from tests.gateway import FakeGateway


def make_sync(gw: FakeGateway, store: SessionStore | None = None) -> Blu:
    return Blu(
        config=make_config(),
        store=store or SessionStore(MemoryBackend()),
        http_transport=gw.transport(),
    )


def test_sync_login_and_reads() -> None:
    gw = FakeGateway()
    with make_sync(gw) as blu:
        result = blu.auth.login(gw.username, gw.password)
        assert result.otp_required
        blu.auth.verify_otp(gw.otp_code)
        assert blu.account.balance().total == Decimal("134021")
        assert blu.profiles.me().username == "sample"
        assert len(blu.transactions.list()) == 3
        assert blu.config.session_backend == "memory"
        assert "Sync(" in repr(blu.account)


def test_sync_transfer_flow() -> None:
    gw = FakeGateway(trusted=True)
    with make_sync(gw) as blu:
        blu.auth.login(gw.username, gw.password)
        preview = blu.transfers.prepare(1000, "6104000011112222")
        result = blu.transfers.confirm(preview)
        assert result.outcome is Outcome.SUCCESS


def test_sync_errors_propagate() -> None:
    gw = FakeGateway()
    blu = make_sync(gw)
    try:
        with pytest.raises(NotLoggedInError):
            blu.account.balance()
    finally:
        blu.close()
    blu.close()
