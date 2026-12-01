"""A small plugin system.

A plugin subclasses :class:`BluPlugin` and may:

* run code when it is registered (:meth:`BluPlugin.setup`) and removed
  (:meth:`BluPlugin.teardown`);
* observe every request and response (:meth:`BluPlugin.on_request`,
  :meth:`BluPlugin.on_response`); hooks may be plain or ``async`` functions;
* wrap the send step with :meth:`BluPlugin.middleware`, for metrics,
  recording, caching or short-circuiting;
* add service groups (:attr:`BluPlugin.services`), reachable as
  ``client.ext.<name>``;
* add parsers (:attr:`BluPlugin.parsers`) that turn a raw route reply into a
  model, used by ``client.raw.call(..., parse=True)``.

Requests reach plugins already signed. Changing a request's body or
``x-request-id`` in a hook invalidates its signature.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping
from typing import TYPE_CHECKING, Any, ClassVar

from .core.protobuf import Message
from .core.protocol import IncomingResponse, OutgoingRequest
from .exceptions import PluginError

if TYPE_CHECKING:
    from .services.base import Service

Send = Callable[[OutgoingRequest], Awaitable[IncomingResponse]]
Middleware = Callable[[OutgoingRequest, Send], Awaitable[IncomingResponse]]
Parser = Callable[[Message], Any]


class BluPlugin:
    """Base class for plugins. Override only what you need."""

    name: ClassVar[str] = "plugin"
    services: ClassVar[Mapping[str, type[Service]]] = {}
    parsers: ClassVar[Mapping[str, Parser]] = {}

    def setup(self, client: Any) -> None:
        """Called once when the plugin is registered on ``client``."""

    def teardown(self, client: Any) -> None:
        """Called once when the plugin is removed or the client closes."""

    def on_request(self, request: OutgoingRequest) -> Awaitable[None] | None:
        """Observe a request just before it is sent."""
        return None

    def on_response(
        self, request: OutgoingRequest, response: IncomingResponse
    ) -> Awaitable[None] | None:
        """Observe a raw reply, whatever its status."""
        return None

    async def middleware(self, request: OutgoingRequest, call_next: Send) -> IncomingResponse:
        """Wrap the send step. The default just calls ``call_next``."""
        return await call_next(request)


class PluginManager:
    """Holds registered plugins and runs their hooks in registration order."""

    def __init__(self) -> None:
        self._plugins: dict[str, BluPlugin] = {}

    def __contains__(self, name: object) -> bool:
        return name in self._plugins

    def __iter__(self) -> Any:
        return iter(list(self._plugins.values()))

    @property
    def names(self) -> list[str]:
        """Registered plugin names."""
        return list(self._plugins)

    def add(self, plugin: BluPlugin) -> None:
        """Register ``plugin``; names must be unique."""
        if not isinstance(plugin, BluPlugin):
            raise PluginError("plugins must subclass BluPlugin")
        if plugin.name in self._plugins:
            raise PluginError(f"a plugin named {plugin.name!r} is already registered")
        for service_name in plugin.services:
            if self.service(service_name) is not None:
                raise PluginError(f"service group {service_name!r} is already provided")
        self._plugins[plugin.name] = plugin

    def remove(self, name: str) -> BluPlugin:
        """Unregister and return the plugin called ``name``."""
        try:
            return self._plugins.pop(name)
        except KeyError as exc:
            raise PluginError(f"no plugin named {name!r}") from exc

    def service(self, name: str) -> type[Service] | None:
        """The service class registered under ``name`` by any plugin."""
        for plugin in self._plugins.values():
            if name in plugin.services:
                return plugin.services[name]
        return None

    def parser(self, route_path: str) -> Parser | None:
        """The parser registered for ``route_path``, if any."""
        for plugin in self._plugins.values():
            if route_path in plugin.parsers:
                return plugin.parsers[route_path]
        return None

    async def before_send(self, request: OutgoingRequest) -> None:
        """Run every ``on_request`` hook."""
        for plugin in list(self._plugins.values()):
            await _maybe_await(plugin.on_request(request))

    async def after_receive(self, request: OutgoingRequest, response: IncomingResponse) -> None:
        """Run every ``on_response`` hook."""
        for plugin in list(self._plugins.values()):
            await _maybe_await(plugin.on_response(request, response))

    def wrap(self, send: Send) -> Send:
        """Compose every plugin's middleware around ``send``; first registered is outermost."""
        wrapped = send
        for plugin in reversed(list(self._plugins.values())):
            wrapped = _bind(plugin, wrapped)
        return wrapped


def _bind(plugin: BluPlugin, inner: Send) -> Send:
    async def call(request: OutgoingRequest) -> IncomingResponse:
        return await plugin.middleware(request, inner)

    return call


async def _maybe_await(value: Awaitable[None] | None) -> None:
    if value is not None and inspect.isawaitable(value):
        await value
