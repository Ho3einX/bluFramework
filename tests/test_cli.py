"""The ``blupy`` command line tool."""

from __future__ import annotations

import json

import pytest

from blupy.cli import main


def test_status_without_session(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLU_SESSION_BACKEND", "memory")
    assert main(["status"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["logged_in"] is False


def test_errors_are_reported(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLU_SESSION_BACKEND", "memory")
    assert main(["balance"]) == 1
    assert "error:" in capsys.readouterr().err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--version"])
    assert "0.1.0" in capsys.readouterr().out
