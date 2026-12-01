"""``client.raw``: call any gateway route by name."""

from __future__ import annotations

from typing import Any

from ..core.blocks import ProfileScope
from ..core.protobuf import Message
from ..core.routes import Route
from ..models.common import RawResponse
from .base import Service


class RawService(Service):
    """Escape hatch for routes without a dedicated method.

    The body is the shared app block (with the profile block unless
    ``profile_block=False``) followed by ``body``, already protobuf-encoded.
    Raw calls are not retried unless ``idempotent=True``.
    """

    async def call(
        self,
        path: str,
        request_type: str | None = None,
        response_type: str | None = None,
        body: bytes = b"",
        *,
        version: str = "v0",
        profile_block: bool = True,
        idempotent: bool = False,
        scope: ProfileScope | None = None,
        parse: bool = False,
    ) -> Any:
        """Send ``body`` to ``path`` and return the reply.

        ``request_type``/``response_type`` may be short (``AccountListAllRequest``)
        or fully qualified. With ``parse=True`` a plugin parser registered for
        ``path`` turns the reply into its model; otherwise a
        :class:`RawResponse` is returned.
        """
        route = Route(
            path.strip("/"), request_type, response_type, version=version, idempotent=idempotent
        )
        reply = await self._call(route, body, scope=scope, profile_block=profile_block)
        if parse:
            parser = self._ctx.plugins.parser(route.path)
            if parser is None:
                raise LookupError(f"no plugin parser registered for {route.path!r}")
            return parser(reply)
        return RawResponse(route.path, reply)

    def decode(self, data: bytes) -> Message:
        """Wrap protobuf bytes in a :class:`Message` view."""
        return Message(data)
