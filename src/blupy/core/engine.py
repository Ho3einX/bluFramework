"""Request execution: signing per attempt, retry policy and 401 renewal.

Policy:

* idempotent reads are retried up to ``max_retries`` times on transport
  failures and on HTTP 502, 503 and 504, with exponential backoff;
* writes are never retried, for any reason;
* an HTTP 401 on a signed call renews the session once. A read is then
  retried once; a write raises :class:`~blupy.exceptions.UnauthorizedError`
  (it was rejected before execution, and the next attempt is the caller's
  decision);
* every attempt gets a fresh ``x-request-id`` and a fresh signature.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Protocol

from ..exceptions import AmbiguousRequestError, RequestNotSentError, gateway_error_for
from ..plugins import PluginManager
from .config import BluConfig
from .protocol import IncomingResponse, OutgoingRequest, SigningKeys, build_request
from .routes import Route
from .transport import Transport

RETRYABLE_STATUS = frozenset({502, 503, 504})

BodyFactory = Callable[[], bytes]


class KeySource(Protocol):
    """What the engine needs from the authentication layer."""

    async def signing_keys(self) -> SigningKeys:
        """Keys for a signed call, renewing an expired token first."""
        ...

    async def renew_after_unauthorized(self, rejected_token: str | None) -> None:
        """Renew once after a 401; concurrent callers share the renewal."""
        ...


class Engine:
    """Executes gateway calls for one client."""

    def __init__(
        self,
        config: BluConfig,
        transport: Transport,
        plugins: PluginManager,
        sleep: Callable[[float], object] | None = None,
    ) -> None:
        self.config = config
        self.transport = transport
        self.plugins = plugins
        self._keys: KeySource | None = None
        self._sleep = sleep or asyncio.sleep

    def bind_keys(self, keys: KeySource) -> None:
        """Attach the authentication layer."""
        self._keys = keys

    async def _raw_send(self, request: OutgoingRequest) -> IncomingResponse:
        await self.plugins.before_send(request)
        response = await self.transport.send(request)
        await self.plugins.after_receive(request, response)
        return response

    async def _pause(self, attempt: int) -> None:
        delay = self.config.retry_backoff * (2 ** (attempt - 1))
        result = self._sleep(delay)
        if asyncio.iscoroutine(result):
            await result

    async def call(
        self,
        route: Route,
        body: bytes | BodyFactory,
        *,
        keys: SigningKeys | None = None,
    ) -> IncomingResponse:
        """Send ``route`` and return its 2xx reply.

        Args:
            route: the gateway route.
            body: the encoded body, or a factory called once per attempt.
            keys: explicit signing keys (OTP verify); when omitted, signed
                routes take keys from the bound authentication layer and get
                the 401 renewal behaviour.

        Raises:
            GatewayError: a non-2xx reply after the retry policy ran.
            TransportError: a transport failure after the retry policy ran.
        """
        retries = self.config.max_retries if route.idempotent else 0
        managed = route.signed and keys is None
        send = self.plugins.wrap(self._raw_send)
        attempt = 0
        renewed = False
        while True:
            attempt += 1
            use_keys = keys
            if managed:
                if self._keys is None:
                    raise RuntimeError("engine has no key source bound")
                use_keys = await self._keys.signing_keys()
            payload = body() if callable(body) else body
            request = build_request(self.config, route, payload, use_keys, attempt=attempt)
            try:
                response = await send(request)
            except (RequestNotSentError, AmbiguousRequestError):
                if attempt <= retries:
                    await self._pause(attempt)
                    continue
                raise
            if response.status == 401 and managed and not renewed and self._keys is not None:
                renewed = True
                await self._keys.renew_after_unauthorized(use_keys.token if use_keys else None)
                if route.idempotent:
                    continue
            elif response.status in RETRYABLE_STATUS and attempt <= retries:
                await self._pause(attempt)
                continue
            if not response.ok:
                raise gateway_error_for(
                    response.status, route.path, response.body, request_id=request.request_id
                )
            return response
