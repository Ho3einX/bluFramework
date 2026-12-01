"""Repository rules: no '#' comments in Python, no secrets in fixtures."""

from __future__ import annotations

import io
import re
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY_DIRS = ("src", "tests", "examples")


def python_files() -> list[Path]:
    return [p for d in PY_DIRS for p in (ROOT / d).rglob("*.py")]


def test_no_hash_comments() -> None:
    offenders = []
    for path in python_files():
        source = path.read_text("utf-8")
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT and not (
                token.start[0] == 1 and token.string.startswith("#!")
            ):
                offenders.append(f"{path.relative_to(ROOT)}:{token.start[0]}")
    assert offenders == []


def test_no_comments_in_toml() -> None:
    for line in (ROOT / "pyproject.toml").read_text("utf-8").splitlines():
        assert not line.lstrip().startswith("#")


def test_fixtures_hold_no_tokens_or_real_looking_secrets() -> None:
    for path in (ROOT / "tests" / "fixtures").glob("*.json"):
        text = path.read_text("utf-8")
        assert "eyJ" not in text, path
        assert "BEGIN" not in text and "PRIVATE KEY" not in text, path
        assert not re.search(r"password", text, re.I), path
