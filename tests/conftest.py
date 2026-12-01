"""Shared fixtures: a fake gateway and clients wired to it."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

import pytest

from blupy import AsyncBlu, BluConfig
from blupy.core.store import MemoryBackend, SessionStore
from tests.gateway import FakeGateway


@pytest.fixture
def gateway() -> FakeGateway:
    """A fake gateway on a fresh (untrusted) device."""
    return FakeGateway()


@pytest.fixture
def trusted_gateway() -> FakeGateway:
    """A fake gateway that trusts every device (no OTP)."""
    return FakeGateway(trusted=True)


def make_config(**overrides: Any) -> BluConfig:
    """A config for offline tests: memory sessions, no backoff waits."""
    values: dict[str, Any] = {"session_backend": "memory", "retry_backoff": 0.0}
    values.update(overrides)
    return BluConfig(**values)


@pytest.fixture
def client_factory() -> Callable[..., AsyncBlu]:
    """Build an ``AsyncBlu`` wired to a fake gateway."""

    def build(gw: FakeGateway, store: SessionStore | None = None, **kwargs: Any) -> AsyncBlu:
        config = kwargs.pop("config", None) or make_config(**kwargs.pop("settings", {}))
        return AsyncBlu(
            config=config,
            store=store or SessionStore(MemoryBackend()),
            http_transport=gw.transport(),
            **kwargs,
        )

    return build


@pytest.fixture
async def blu(
    trusted_gateway: FakeGateway, client_factory: Callable[..., AsyncBlu]
) -> AsyncIterator[AsyncBlu]:
    """A logged-in client on a trusted device."""
    client = client_factory(trusted_gateway)
    await client.auth.login(trusted_gateway.username, trusted_gateway.password)
    yield client
    await client.aclose()
