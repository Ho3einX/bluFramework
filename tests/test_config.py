"""Configuration sources and validation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from blupy import BluConfig
from blupy.exceptions import ConfigurationError


def test_defaults() -> None:
    config = BluConfig()
    assert config.route_url("v0", "session/login") == (
        "https://openapi.sdb247.com/openapi/v0/session/login"
    )
    assert config.locale_header == "fa-IR"
    assert config.app_version == (3, 11, 0, 30)


def test_env_and_kwargs_precedence(tmp_path: Path) -> None:
    file = tmp_path / "blupy.json"
    file.write_text(json.dumps({"timeout": 5, "proxy": "http://file:1"}))
    env = {
        "BLU_CONFIG": str(file),
        "BLU_PROXY": "socks5h://127.0.0.1:1080",
        "BLU_DEBUG": "yes",
        "BLU_MAX_RETRIES": "4",
    }
    config = BluConfig.load(environ=env, max_retries=1)
    assert config.timeout == 5
    assert config.proxy == "socks5h://127.0.0.1:1080"
    assert config.debug is True
    assert config.max_retries == 1
    assert BluConfig.from_file(file).proxy == "http://file:1"


@pytest.mark.skipif(sys.version_info < (3, 11), reason="tomllib")
def test_toml_file(tmp_path: Path) -> None:
    file = tmp_path / "blupy.toml"
    file.write_text('[blupy]\nproxy = "socks5://10.0.0.1:1080"\napp_version = "3.11.0.31"\n')
    config = BluConfig.from_file(file)
    assert config.proxy == "socks5://10.0.0.1:1080"
    assert config.app_version == (3, 11, 0, 31)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"base_url": "http://insecure.example/"},
        {"proxy": "ftp://x:1"},
        {"session_backend": "plain"},
        {"timeout": 0},
        {"max_retries": -1},
    ],
)
def test_invalid(kwargs: dict[str, object]) -> None:
    with pytest.raises(ConfigurationError):
        BluConfig(**kwargs)


def test_bad_values(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError):
        BluConfig.load(environ={"BLU_DEBUG": "maybe"})
    with pytest.raises(ConfigurationError):
        BluConfig.load(environ={"BLU_TIMEOUT": "soon"})
    bad = tmp_path / "x.json"
    bad.write_text('{"nope": 1}')
    with pytest.raises(ConfigurationError):
        BluConfig.from_file(bad)
    with pytest.raises(ConfigurationError):
        BluConfig.from_file(tmp_path / "missing.json")


def test_passphrase_hidden() -> None:
    assert "hunter2" not in repr(BluConfig(session_passphrase="hunter2"))
