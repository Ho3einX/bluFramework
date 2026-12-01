"""The asynchronous client, :class:`AsyncBlu`."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from types import TracebackType
from typing import Any

import httpx

from .auth.manager import AuthManager, PasswordProvider
from .core.config import BluConfig
from .core.engine import Engine
from .core.store import SessionStore
from .core.transport import Transport
from .exceptions import PluginError
from .plugins import BluPlugin, PluginManager
from .services import (
    AccountService,
    AuthService,
    BankService,
    BannerService,
    BillService,
    CardService,
    CashbackService,
    ChargeService,
    ChequeService,
    ClientContext,
    ContactService,
    IdentityService,
    InternetService,
    JuniorService,
    OnboardingService,
    PaymentLinkService,
    ProfileService,
    RawService,
    Service,
    TransactionService,
    TransferService,
)


class Extensions:
    """Service groups contributed by plugins, as ``client.ext.<name>``."""

    def __init__(self, ctx: ClientContext) -> None:
        self._ctx = ctx
        self._cache: dict[str, Service] = {}

    def __getattr__(self, name: str) -> Service:
        if name.startswith("_"):
            raise AttributeError(name)
        cls = self._ctx.plugins.service(name)
        if cls is None:
            self._cache.pop(name, None)
            raise AttributeError(f"no plugin provides a service group named {name!r}")
        cached = self._cache.get(name)
        if cached is None or type(cached) is not cls:
            cached = cls(self._ctx)
            self._cache[name] = cached
        return cached

    def forget(self, names: Iterable[str]) -> None:
        """Drop cached instances (after a plugin is removed)."""
        for name in names:
            self._cache.pop(name, None)


class AsyncBlu:
    """Asynchronous Blu Bank client.

    Example::

        async with AsyncBlu() as blu:
            result = await blu.auth.login("user", "password")
            if result.otp_required:
                await blu.auth.verify_otp(input("code: "))
            print(await blu.account.balance())

    Args:
        account: name of the stored session to use (defaults to the most
            recently used one, or the username at login).
        config: a :class:`BluConfig`; when omitted it is loaded from the
            environment (and ``$BLU_CONFIG``), with ``**settings`` on top.
        store: a custom :class:`SessionStore`.
        password_provider: ``callable(username) -> password`` (sync or async)
            used to renew a session when no password is held in memory.
        plugins: plugins to register.
        http_transport: an ``httpx`` transport, for tests (``httpx.MockTransport``).
        **settings: :class:`BluConfig` fields, for example ``proxy=...``.
    """

    def __init__(
        self,
        *,
        account: str | None = None,
        config: BluConfig | None = None,
        store: SessionStore | None = None,
        password_provider: PasswordProvider | None = None,
        plugins: Iterable[BluPlugin] = (),
        http_transport: httpx.AsyncBaseTransport | None = None,
        rand: Callable[[int], bytes] = os.urandom,
        **settings: Any,
    ) -> None:
        if config is None:
            config = BluConfig.load(**settings)
        elif settings:
            config = config.replace(**settings)
        self.config = config
        self.plugins = PluginManager()
        self._transport = Transport(config, http_transport=http_transport)
        self._engine = Engine(config, self._transport, self.plugins)
        self._store = store or SessionStore.from_config(config)
        self._auth = AuthManager(
            config,
            self._engine,
            self._store,
            account=account,
            password_provider=password_provider,
            rand=rand,
        )
        ctx = ClientContext(config, self._engine, self._auth, self.plugins, rand)
        self._ctx = ctx
        self.auth = AuthService(self._auth)
        self.account = AccountService(ctx)
        self.profiles = ProfileService(ctx)
        self.cards = CardService(ctx)
        self.transactions = TransactionService(ctx)
        self.transfers = TransferService(ctx)
        self.payment_links = PaymentLinkService(ctx)
        self.contacts = ContactService(ctx)
        self.bills = BillService(ctx)
        self.cashback = CashbackService(ctx)
        self.cheques = ChequeService(ctx)
        self.banks = BankService(ctx)
        self.charge = ChargeService(ctx)
        self.internet = InternetService(ctx)
        self.banners = BannerService(ctx)
        self.onboarding = OnboardingService(ctx)
        self.junior = JuniorService(ctx)
        self.identities = IdentityService(ctx)
        self.raw = RawService(ctx)
        self.ext = Extensions(ctx)
        self._closed = False
        for plugin in plugins:
            self.use(plugin)

    @property
    def session_store(self) -> SessionStore:
        """The session store in use."""
        return self._store

    def use(self, plugin: BluPlugin) -> BluPlugin:
        """Register ``plugin`` and run its ``setup``."""
        self.plugins.add(plugin)
        try:
            plugin.setup(self)
        except Exception as exc:
            self.plugins.remove(plugin.name)
            raise PluginError(f"plugin {plugin.name!r} failed during setup") from exc
        return plugin

    def remove_plugin(self, name: str) -> BluPlugin:
        """Unregister the plugin called ``name`` and run its ``teardown``."""
        plugin = self.plugins.remove(name)
        self.ext.forget(plugin.services)
        plugin.teardown(self)
        return plugin

    async def aclose(self) -> None:
        """Tear down plugins, wipe the in-memory password and close connections."""
        if self._closed:
            return
        self._closed = True
        errors: list[BaseException] = []
        for name in list(self.plugins.names):
            try:
                self.remove_plugin(name)
            except Exception as exc:
                errors.append(exc)
        self._auth.close()
        await self._transport.aclose()
        if errors:
            raise PluginError(f"{len(errors)} plugin(s) failed during teardown") from errors[0]

    async def __aenter__(self) -> AsyncBlu:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    def __repr__(self) -> str:
        return f"AsyncBlu(account={self._auth.account!r})"
