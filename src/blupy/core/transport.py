"""HTTP/2 transport over httpx.

The gateway only accepts HTTP/2, so HTTP/1.1 is disabled and ALPN offers
``h2`` alone. TLS verification is always on. Proxies may be ``http``,
``https``, ``socks5`` or ``socks5h``; with httpx both SOCKS forms send the
hostname to the proxy, so DNS is resolved remotely.

This layer sends exactly one request per call and never retries; retry
policy lives in :mod:`blupy.core.engine`.
"""

from __future__ import annotations

import logging
import time

import httpx

from ..exceptions import AmbiguousRequestError, RequestNotSentError, TransportError
from .config import BluConfig
from .protocol import IncomingResponse, OutgoingRequest

log = logging.getLogger("blupy.http")

_NOT_SENT = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.ProxyError,
    httpx.UnsupportedProtocol,
    httpx.LocalProtocolError,
)


class Transport:
    """Owns one pooled ``httpx.AsyncClient`` speaking HTTP/2."""

    def __init__(
        self,
        config: BluConfig,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._config = config
        timeout = httpx.Timeout(config.timeout, connect=config.connect_timeout)
        limits = httpx.Limits(max_connections=10, max_keepalive_connections=5, keepalive_expiry=60)
        if http_transport is not None:
            self._client = httpx.AsyncClient(transport=http_transport, timeout=timeout)
        else:
            self._client = httpx.AsyncClient(
                http1=False,
                http2=True,
                verify=True,
                proxy=config.proxy,
                timeout=timeout,
                limits=limits,
                trust_env=False,
            )

    async def send(self, request: OutgoingRequest) -> IncomingResponse:
        """Send ``request`` once and return the raw reply.

        Raises:
            RequestNotSentError: the request did not leave this machine or
                was refused before reaching the gateway.
            AmbiguousRequestError: the request may have been delivered but no
                complete reply arrived.
        """
        started = time.monotonic()
        if self._config.debug:
            log.debug(
                "-> %s %s attempt=%d id=%s bytes=%d headers=%s",
                request.method,
                request.route.path,
                request.attempt,
                request.request_id,
                len(request.body),
                request.redacted_headers(),
            )
        try:
            reply = await self._client.request(
                request.method,
                request.url,
                headers=request.headers,
                content=request.body if request.method != "GET" else None,
            )
        except _NOT_SENT as exc:
            raise RequestNotSentError(
                f"request to {request.route.path} was not delivered: {type(exc).__name__}",
                path=request.route.path,
                request_id=request.request_id,
            ) from exc
        except httpx.TransportError as exc:
            raise AmbiguousRequestError(
                f"no complete reply from {request.route.path}: {type(exc).__name__}",
                path=request.route.path,
                request_id=request.request_id,
            ) from exc
        except httpx.HTTPError as exc:
            raise TransportError(
                f"HTTP failure on {request.route.path}: {exc}",
                path=request.route.path,
                request_id=request.request_id,
            ) from exc
        elapsed = time.monotonic() - started
        response = IncomingResponse(
            status=reply.status_code,
            headers=dict(reply.headers),
            body=reply.content,
            http_version=reply.http_version,
            elapsed=elapsed,
            request_id=request.request_id,
        )
        if self._config.debug:
            log.debug(
                "<- %s %d %s id=%s bytes=%d %.3fs",
                request.route.path,
                response.status,
                response.http_version,
                request.request_id,
                len(response.body),
                elapsed,
            )
        return response

    async def aclose(self) -> None:
        """Close pooled connections."""
        await self._client.aclose()
