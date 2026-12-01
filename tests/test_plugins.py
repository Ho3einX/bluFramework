"""Plugins: hooks, middleware, service groups and parsers."""

from __future__ import annotations

from typing import Any, ClassVar

import httpx
import pytest

from blupy import AsyncBlu, BluPlugin
from blupy.core.protobuf import Message
from blupy.core.protocol import IncomingResponse, OutgoingRequest
from blupy.exceptions import PluginError
from blupy.plugins import Send
from blupy.services.base import Service
from tests.gateway import FakeGateway


class Recorder(BluPlugin):
    name = "recorder"

    def __init__(self) -> None:
        self.events: list[str] = []
        self.client: Any = None

    def setup(self, client: Any) -> None:
        self.client = client
        self.events.append("setup")

    def teardown(self, client: Any) -> None:
        self.events.append("teardown")

    def on_request(self, request: OutgoingRequest) -> None:
        assert "<redacted>" in str(request.redacted_headers()) or not request.route.signed
        self.events.append(f"req:{request.route.path}")

    async def on_response(self, request: OutgoingRequest, response: IncomingResponse) -> None:
        self.events.append(f"resp:{response.status}")


class BankCount(Service):
    async def count(self) -> int:
        return len(await self._ctx_banks())

    async def _ctx_banks(self) -> list[Any]:
        from blupy.core import routes
        from blupy.models.catalog import Bank

        return Bank.parse_list(await self._call(routes.BANKS))


class Extras(BluPlugin):
    name = "extras"
    services: ClassVar[dict[str, type[Service]]] = {"stats": BankCount}
    parsers: ClassVar[dict[str, Any]] = {
        "general/banks/list": lambda msg: [m.text(1, 1) for m in msg.messages(2)]
    }


class Cache(BluPlugin):
    name = "cache"

    def __init__(self) -> None:
        self.hits = 0

    async def middleware(self, request: OutgoingRequest, call_next: Send) -> IncomingResponse:
        if request.route.path == "general/banners/list":
            self.hits += 1
        response = await call_next(request)
        response.headers["x-plugin"] = "seen"
        return response


async def test_hooks_and_lifecycle(blu: AsyncBlu) -> None:
    recorder = Recorder()
    blu.use(recorder)
    assert recorder.client is blu
    await blu.banks.list()
    assert "req:general/banks/list" in recorder.events
    assert "resp:200" in recorder.events
    blu.remove_plugin("recorder")
    assert recorder.events[-1] == "teardown"
    with pytest.raises(PluginError):
        blu.remove_plugin("recorder")


async def test_service_group_and_parser(blu: AsyncBlu) -> None:
    blu.use(Extras())
    assert await blu.ext.stats.count() == 3
    codes = await blu.raw.call(
        "general/banks/list", "GeneralListBanksRequest", "GeneralListBanksResponse", parse=True
    )
    assert codes[0] == "SABCIRTHBJR"
    blu.remove_plugin("extras")
    with pytest.raises(AttributeError):
        getattr(blu.ext, "stats")
    with pytest.raises(LookupError):
        await blu.raw.call("general/banks/list", parse=True)


async def test_middleware_can_short_circuit(blu: AsyncBlu, trusted_gateway: FakeGateway) -> None:
    class Stub(BluPlugin):
        name = "stub"

        async def middleware(self, request: OutgoingRequest, call_next: Send) -> IncomingResponse:
            if request.route.path == "general/banks/list":
                return IncomingResponse(200, {}, b"", "HTTP/2", 0.0, request.request_id)
            return await call_next(request)

    before = trusted_gateway.count("general/banks/list")
    blu.use(Stub())
    assert await blu.banks.list() == []
    assert trusted_gateway.count("general/banks/list") == before


async def test_duplicate_and_bad_plugins(blu: AsyncBlu) -> None:
    blu.use(Cache())
    with pytest.raises(PluginError):
        blu.use(Cache())
    with pytest.raises(PluginError):
        blu.use(object())

    class Broken(BluPlugin):
        name = "broken"

        def setup(self, client: Any) -> None:
            raise RuntimeError("boom")

    with pytest.raises(PluginError):
        blu.use(Broken())
    assert "broken" not in blu.plugins


async def test_plugins_torn_down_on_close(
    trusted_gateway: FakeGateway, client_factory: Any
) -> None:
    recorder = Recorder()
    client = client_factory(trusted_gateway, plugins=[recorder])
    await client.aclose()
    assert recorder.events == ["setup", "teardown"]


def test_message_parser_signature() -> None:
    parser = Extras.parsers["general/banks/list"]
    assert parser(Message(b"")) == []
    assert httpx.Response(200).status_code == 200
