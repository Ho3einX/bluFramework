# Contributing to BluPy

Thanks for helping. BluPy talks to a real bank, so correctness and safety come
before features.

## Setup

```bash
git clone <your fork> && cd BluPy
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

## Checks

Every change must pass:

```bash
ruff check src tests examples
ruff format --check src tests examples
mypy
pytest
```

The test suite is fully offline. Live tests are read-only and opt-in:

```bash
BLUPY_LIVE=1 BLU_PROXY=socks5h://127.0.0.1:1080 pytest -m live
```

Never add a live test that moves money or creates anything.

## House rules

- No `#` comments in Python files (shebangs excepted) and none in TOML files.
  Explain code with docstrings and clear names.
- Do not invent endpoints, fields or schemas. Every field path must be backed
  by the protocol notes in `docs/PROTOCOL.md`; undocumented replies stay raw.
- Write operations must keep the preview/confirm discipline, must never be
  retried automatically, and must never report success without a receipt.
- Never log or persist passwords, OTP codes, tokens or session secrets. Use the
  masked types in `blupy.utils.masking` for card and account numbers.
- Fixtures must be sanitized: no real names, card numbers, IBANs, phone numbers
  or tokens.
- Keep dependencies minimal (`httpx[http2,socks]`, `cryptography`, `keyring`,
  `platformdirs`).

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`,
`fix:`, `docs:`, `test:`, `refactor:`, `chore:`. Update `CHANGELOG.md` for
user-visible changes.

## Reporting security issues

Do not open a public issue for anything that could expose user credentials or
money. Contact the maintainer privately at ho3einx81@gmail.com.
