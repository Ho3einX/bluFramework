"""Shared plumbing for service namespaces."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
from collections.abc import Callable
from typing import Any

from ..auth.manager import AuthManager
from ..core import blocks, routes
from ..core.blocks import ProfileScope
from ..core.config import BluConfig
from ..core.engine import Engine
from ..core.protobuf import Message
from ..core.routes import Route
from ..plugins import PluginManager


class ClientContext:
    """What every service needs: config, engine, auth and plugins."""

    def __init__(
        self,
        config: BluConfig,
        engine: Engine,
        auth: AuthManager,
        plugins: PluginManager,
        rand: Callable[[int], bytes] = os.urandom,
    ) -> None:
        self.config = config
        self.engine = engine
        self.auth = auth
        self.plugins = plugins
        self.rand = rand
        self._scope_lock: asyncio.Lock | None = None

    async def default_scope(self) -> ProfileScope:
        """The session's scope, learning the account number on first use.

        The account number comes from the first deposit of
        ``account/deposit/list/all`` and is persisted with the session.
        """
        state = await self.auth.ensure()
        if state.scope.account_number:
            return state.scope
        if self._scope_lock is None:
            self._scope_lock = asyncio.Lock()
        async with self._scope_lock:
            state = await self.auth.ensure()
            if state.scope.account_number:
                return state.scope
            scope = state.scope
            device = state.device_id
            reply = await self.engine.call(
                routes.DEPOSIT_LIST,
                lambda: blocks.app_block(self.config, device, scope, self.rand),
            )
            number = Message(reply.body).text(3, 1, 1)
            if number:
                learned = dataclasses.replace(scope, account_number=number)
                await self.auth.set_scope(learned)
                return learned
            return scope


class Service:
    """Base class for a service namespace (``client.<namespace>``)."""

    def __init__(self, ctx: ClientContext) -> None:
        self._ctx = ctx

    async def _call(
        self,
        route: Route,
        *extra: bytes,
        scope: ProfileScope | None = None,
        profile_block: bool = True,
    ) -> Message:
        """Send the app block (with profile block) plus ``extra`` fields to ``route``."""
        state = await self._ctx.auth.ensure()
        use_scope = None
        if profile_block:
            use_scope = scope or await self._ctx.default_scope()
        device = state.device_id
        config = self._ctx.config
        rand = self._ctx.rand
        tail = b"".join(extra)

        def body() -> bytes:
            return blocks.app_block(config, device, use_scope, rand) + tail

        reply = await self._ctx.engine.call(route, body)
        return Message(reply.body)

    async def _call_json(self, route: Route, payload: dict[str, Any]) -> Any:
        """Send a signed JSON body and decode the JSON reply."""
        await self._ctx.auth.ensure()
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        reply = await self._ctx.engine.call(route, data)
        if not reply.body:
            return None
        return json.loads(reply.body.decode("utf-8"))
