"""Client configuration.

Values come from, in increasing precedence: built-in defaults, an optional
JSON or TOML file, ``BLU_*`` environment variables, and keyword arguments.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..exceptions import ConfigurationError

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)

SESSION_BACKENDS = ("auto", "keyring", "passphrase", "memory")
PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")

ENV_MAP: dict[str, str] = {
    "BLU_PROXY": "proxy",
    "BLU_DATA_DIR": "data_dir",
    "BLU_BASE_URL": "base_url",
    "BLU_TIMEOUT": "timeout",
    "BLU_CONNECT_TIMEOUT": "connect_timeout",
    "BLU_MAX_RETRIES": "max_retries",
    "BLU_SESSION_BACKEND": "session_backend",
    "BLU_SESSION_PASSPHRASE": "session_passphrase",
    "BLU_DEBUG": "debug",
    "BLU_PREVIEW_TTL": "preview_ttl",
}


@dataclass(frozen=True)
class BluConfig:
    """Immutable settings for one client.

    Attributes:
        base_url: gateway root; routes are joined as ``<base>/<v0|v1>/<path>``.
        origin: PWA origin sent as ``Origin`` and ``Referer``.
        user_agent: browser user agent the PWA sends.
        app_version: four-part app version carried in every request.
        platform: platform code sent in the key exchange.
        os_code: OS code inside the client-info block.
        locale: locale code (``fa_IR``).
        ua_family: user-agent family in the device block.
        bundle: bundle id in the device block.
        default_profile_id: profile id of the personal profile.
        default_profile_type: account profile type of the personal profile.
        deposit_product: deposit product code in the profile block.
        bootstrap_account_number: account number sent before the real one is
            learned; the reference implementation uses this placeholder.
        identity_platform_version: version trait sent to ``identities/``.
        proxy: ``http``, ``https``, ``socks5`` or ``socks5h`` proxy URL.
        timeout: read/write/pool timeout in seconds.
        connect_timeout: connect timeout in seconds.
        max_retries: retries for idempotent reads on transient failures.
        retry_backoff: base backoff in seconds, doubled per retry.
        token_margin: seconds before expiry at which a token counts as stale.
        default_token_ttl: assumed lifetime when the JWT has no ``exp``.
        preview_ttl: lifetime in seconds of a write preview.
        data_dir: where session files live; ``None`` uses the platform data dir.
        session_backend: ``auto``, ``keyring``, ``passphrase`` or ``memory``.
        session_passphrase: passphrase for the encrypted-file fallback.
        keep_password_in_memory: keep the password in process memory (never on
            disk) so an expired token can be renewed silently.
        debug: log redacted request and response metadata.
    """

    base_url: str = "https://openapi.sdb247.com/openapi/"
    origin: str = "https://app.blubank.com"
    user_agent: str = DEFAULT_USER_AGENT
    app_version: tuple[int, int, int, int] = (3, 11, 0, 30)
    platform: int = 3
    os_code: int = 17
    locale: str = "fa_IR"
    ua_family: str = "Mobile Safari"
    bundle: str = "blu.saman.solutions"
    default_profile_id: str = "main"
    default_profile_type: int = 1
    deposit_product: int = 41
    bootstrap_account_number: str = "611828001111111101"
    identity_platform_version: str = "17.5"
    proxy: str | None = None
    timeout: float = 30.0
    connect_timeout: float = 15.0
    max_retries: int = 2
    retry_backoff: float = 0.5
    token_margin: float = 60.0
    default_token_ttl: float = 900.0
    preview_ttl: float = 300.0
    data_dir: str | None = None
    session_backend: str = "auto"
    session_passphrase: str | None = field(default=None, repr=False)
    keep_password_in_memory: bool = True
    debug: bool = False

    def __post_init__(self) -> None:
        if not self.base_url.startswith("https://"):
            raise ConfigurationError("base_url must use https; TLS verification is always on")
        if not self.base_url.endswith("/"):
            object.__setattr__(self, "base_url", self.base_url + "/")
        if self.session_backend not in SESSION_BACKENDS:
            raise ConfigurationError(
                f"session_backend must be one of {SESSION_BACKENDS}, got {self.session_backend!r}"
            )
        if self.proxy:
            scheme = urlsplit(self.proxy).scheme.lower()
            if scheme not in PROXY_SCHEMES:
                raise ConfigurationError(
                    f"proxy scheme must be one of {PROXY_SCHEMES}, got {scheme!r}"
                )
        if self.timeout <= 0 or self.connect_timeout <= 0:
            raise ConfigurationError("timeouts must be positive")
        if self.max_retries < 0:
            raise ConfigurationError("max_retries cannot be negative")
        if len(self.app_version) != 4:
            raise ConfigurationError("app_version needs four parts")

    @property
    def locale_header(self) -> str:
        """``fa_IR`` written as an HTTP language tag (``fa-IR``)."""
        return self.locale.replace("_", "-")

    def route_url(self, version: str, path: str) -> str:
        """Absolute URL of a gateway route."""
        return f"{self.base_url}{version}/{path}"

    def replace(self, **changes: Any) -> BluConfig:
        """A copy with ``changes`` applied."""
        return dataclasses.replace(self, **_coerce(changes))

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, **overrides: Any) -> BluConfig:
        """Defaults, then ``BLU_*`` variables, then ``overrides``."""
        return cls.load(environ=environ, **overrides)

    @classmethod
    def from_file(cls, path: str | os.PathLike[str], **overrides: Any) -> BluConfig:
        """Defaults, then the file at ``path``, then ``overrides`` (no environment)."""
        values = read_config_file(Path(path))
        values.update(overrides)
        return cls(**_coerce(values))

    @classmethod
    def load(
        cls,
        path: str | os.PathLike[str] | None = None,
        environ: Mapping[str, str] | None = None,
        **overrides: Any,
    ) -> BluConfig:
        """Merge file (``path`` or ``$BLU_CONFIG``), environment and ``overrides``."""
        env = os.environ if environ is None else environ
        values: dict[str, Any] = {}
        file_path = path if path is not None else env.get("BLU_CONFIG")
        if file_path:
            values.update(read_config_file(Path(file_path)))
        for name, attr in ENV_MAP.items():
            if name in env and env[name] != "":
                values[attr] = env[name]
        values.update({k: v for k, v in overrides.items() if v is not None})
        return cls(**_coerce(values))


def read_config_file(path: Path) -> dict[str, Any]:
    """Read a JSON file, or a TOML file on Python 3.11+.

    A TOML file may hold the settings at top level or under ``[blupy]``.
    """
    if not path.is_file():
        raise ConfigurationError(f"config file not found: {path}")
    raw = path.read_bytes()
    data: Any
    if path.suffix.lower() == ".toml":
        if sys.version_info < (3, 11):
            raise ConfigurationError("TOML config files need Python 3.11+; use JSON instead")
        toml = importlib.import_module("tomllib")
        data = toml.loads(raw.decode("utf-8"))
        data = data.get("blupy", data)
    else:
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError as exc:
            raise ConfigurationError(f"config file is not valid JSON: {path}") from exc
    if not isinstance(data, dict):
        raise ConfigurationError("config file must contain an object")
    known = {f.name for f in dataclasses.fields(BluConfig)}
    unknown = set(data) - known
    if unknown:
        raise ConfigurationError(f"unknown config keys: {sorted(unknown)}")
    return dict(data)


_BOOL_TRUE = {"1", "true", "yes", "on"}
_BOOL_FALSE = {"0", "false", "no", "off", ""}


def _coerce(values: Mapping[str, Any]) -> dict[str, Any]:
    """Convert string values (from env or files) to each field's type."""
    types = {f.name: f.type for f in dataclasses.fields(BluConfig)}
    out: dict[str, Any] = {}
    for key, value in values.items():
        if key not in types:
            raise ConfigurationError(f"unknown config key: {key}")
        kind = str(types[key])
        if isinstance(value, str):
            if kind == "bool":
                lowered = value.strip().lower()
                if lowered not in _BOOL_TRUE | _BOOL_FALSE:
                    raise ConfigurationError(f"{key} expects a boolean, got {value!r}")
                value = lowered in _BOOL_TRUE
            elif kind == "float":
                value = _number(key, value, float)
            elif kind == "int":
                value = _number(key, value, int)
        if key == "app_version" and isinstance(value, (list, str)):
            parts = value.split(".") if isinstance(value, str) else value
            value = tuple(int(p) for p in parts)
        out[key] = value
    return out


def _number(key: str, value: str, kind: type[int] | type[float]) -> int | float:
    try:
        return kind(value)
    except ValueError as exc:
        raise ConfigurationError(f"{key} expects a number, got {value!r}") from exc
