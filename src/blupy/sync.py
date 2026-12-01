"""The synchronous client, :class:`Blu`.

``Blu`` is a thin facade: it runs one :class:`~blupy.client.AsyncBlu` on a
private event loop in a background thread and forwards every call to it, so
both clients share the same protocol core.
"""

from __future__ import annotations

import asyncio
import functools
import inspect
import threading
from collections.abc import Awaitable, Callable, Coroutine
from types import TracebackType
from typing import Any, TypeVar

from .client import AsyncBlu
from .plugins import BluPlugin

T = TypeVar("T")


class _LoopThread:
    """An event loop running forever in a daemon thread."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="blupy-loop", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro: Coroutine[Any, Any, T]) -> T:
        """Run ``coro`` on the loop and block for its result."""
        if threading.current_thread() is self._thread:
            coro.close()
            raise RuntimeError("synchronous Blu methods cannot be called from its own loop")
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result()

    def stop(self) -> None:
        """Stop the loop and join the thread."""
        if self.loop.is_closed():
            return
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=10)
        self.loop.close()


class SyncNamespace:
    """Wraps an async namespace; coroutine methods become blocking calls."""

    def __init__(self, target: Any, runner: _LoopThread) -> None:
        self._target = target
        self._runner = runner

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._target, name)
        if inspect.iscoroutinefunction(attr):
            return _blocking(attr, self._runner)
        return attr

    def __repr__(self) -> str:
        return f"Sync({self._target.__class__.__name__})"


def _blocking(func: Callable[..., Awaitable[T]], runner: _LoopThread) -> Callable[..., T]:
    @functools.wraps(func)
    def call(*args: Any, **kwargs: Any) -> T:
        async def invoke() -> T:
            return await func(*args, **kwargs)

        return runner.run(invoke())

    return call


class _SyncExtensions:
    def __init__(self, client: AsyncBlu, runner: _LoopThread) -> None:
        self._client = client
        self._runner = runner

    def __getattr__(self, name: str) -> SyncNamespace:
        return SyncNamespace(getattr(self._client.ext, name), self._runner)


NAMESPACES = (
    "auth",
    "account",
    "profiles",
    "cards",
    "transactions",
    "transfers",
    "payment_links",
    "contacts",
    "bills",
    "cashback",
    "cheques",
    "banks",
    "charge",
    "internet",
    "banners",
    "onboarding",
    "junior",
    "identities",
    "raw",
)


class Blu:
    """Synchronous Blu Bank client; same arguments and namespaces as :class:`AsyncBlu`.

    Example::

        with Blu() as blu:
            result = blu.auth.login("user", "password")
            if result.otp_required:
                blu.auth.verify_otp(input("code: "))
            print(blu.account.balance().total)

    Namespace methods return the same typed models as the async client.
    """

    auth: Any
    account: Any
    profiles: Any
    cards: Any
    transactions: Any
    transfers: Any
    payment_links: Any
    contacts: Any
    bills: Any
    cashback: Any
    cheques: Any
    banks: Any
    charge: Any
    internet: Any
    banners: Any
    onboarding: Any
    junior: Any
    identities: Any
    raw: Any

    def __init__(self, **kwargs: Any) -> None:
        self._runner = _LoopThread()
        try:
            self._async = self._runner.run(_build(kwargs))
        except BaseException:
            self._runner.stop()
            raise
        for name in NAMESPACES:
            setattr(self, name, SyncNamespace(getattr(self._async, name), self._runner))
        self.ext = _SyncExtensions(self._async, self._runner)
        self._closed = False

    @property
    def async_client(self) -> AsyncBlu:
        """The underlying :class:`AsyncBlu` (only use it from its own loop)."""
        return self._async

    @property
    def config(self) -> Any:
        """The client's :class:`~blupy.core.config.BluConfig`."""
        return self._async.config

    def use(self, plugin: BluPlugin) -> BluPlugin:
        """Register a plugin."""
        return self._async.use(plugin)

    def remove_plugin(self, name: str) -> BluPlugin:
        """Unregister a plugin."""
        return self._async.remove_plugin(name)

    def close(self) -> None:
        """Close the async client and stop the background loop."""
        if self._closed:
            return
        self._closed = True
        try:
            self._runner.run(self._async.aclose())
        finally:
            self._runner.stop()

    def __enter__(self) -> Blu:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"Blu({self._async!r})"


async def _build(kwargs: dict[str, Any]) -> AsyncBlu:
    return AsyncBlu(**kwargs)
