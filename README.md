<p align="center">
  <img src="assets/banner.png" alt="BluPy" width="100%">
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-1F6FE5">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-1F6FE5">
  <img alt="Typed" src="https://img.shields.io/badge/typing-mypy%20strict-1F6FE5">
  <img alt="HTTP/2" src="https://img.shields.io/badge/transport-HTTP%2F2-1F6FE5">
  <img alt="Status" src="https://img.shields.io/badge/status-unofficial%20alpha-0A2F73">
</p>

> **Unofficial.** BluPy is an independent project. It is not affiliated with,
> endorsed by or supported by Blu Bank or Saman Bank. Use it only with your own
> account and at your own risk.

## Table of contents

1. [Description](#description)
2. [Features](#features)
3. [Install](#install)
4. [Quick start](#quick-start)
5. [Authentication](#authentication)
6. [Session persistence](#session-persistence)
7. [Accounts](#accounts)
8. [Transactions](#transactions)
9. [Cards](#cards)
10. [Transfers](#transfers)
11. [Async](#async)
12. [Proxy](#proxy)
13. [Plugins](#plugins)
14. [Exceptions](#exceptions)
15. [Raw requests](#raw-requests)
16. [Config reference](#config-reference)
17. [Security](#security)
18. [API reference](#api-reference)
19. [Contributing](#contributing)
20. [License](#license)
21. [Disclaimer](#disclaimer)

## Description

BluPy is a native Python SDK for the Blu Bank mobile gateway. It speaks the
gateway's own protocol directly: HTTP/2, raw protobuf bodies, an ECDH P-256
session key, AES-256-GCM sealed secrets and a detached JWS on every call. There
is no browser, no scraping and no helper server.

It is a clean-room reimplementation of the behaviour documented by the public
[`blu-api`](https://github.com/ErfanRayan2/blu-api) project, whose Python
package only calls a Node.js server. The protocol notes are in
[docs/PROTOCOL.md](docs/PROTOCOL.md) and the route-by-route mapping is in
[docs/COVERAGE.md](docs/COVERAGE.md).

## Features

- Sync (`Blu`) and async (`AsyncBlu`) clients over one shared protocol core.
- Login, OTP, persistent device identity, automatic token renewal (shared by
  concurrent callers) and one retry after a revoked token.
- Encrypted, multi-account session storage in the OS keyring or behind a
  passphrase. Passwords and OTP codes are never written anywhere.
- Typed, frozen dataclass results with masked card and account numbers in
  `repr` and logs.
- Safe writes: transfers and payment links need `prepare()` then
  `confirm(preview)`, are never retried, and report `SUCCESS`, `FAILED` or
  `UNKNOWN`, with success only on a verified receipt.
- Every route the reference supports (37 of 38 gateway routes, see coverage).
- HTTP and SOCKS5 proxies with remote DNS, TLS verification always on,
  pooled connections, timeouts, read-only retries, redacted debug logging.
- A small plugin system (hooks, middleware, service groups, parsers).
- Strict typing (`mypy --strict`), ruff-clean, fully offline test suite.

## Install

BluPy is not published on PyPI yet. Install it from a clone:

```bash
git clone <repository-url> BluPy
cd BluPy
pip install .
```

Requirements: Python 3.10+, and the four runtime dependencies
`httpx[http2,socks]`, `cryptography`, `keyring` and `platformdirs`.

## Quick start

```python
from blupy import Blu

with Blu(proxy="socks5h://127.0.0.1:1080") as blu:
    result = blu.auth.login("your-username", "your-password")
    if result.otp_required:
        blu.auth.verify_otp(input("SMS code: "))

    summary = blu.account.balance()
    print(summary.total, summary.currency)

    for row in blu.transactions.list(size=5):
        print(row.date_label, row.type_label, row.amount)
```

Or from the shell:

```bash
export BLU_PROXY=socks5h://127.0.0.1:1080
blupy login your-username
blupy balance
```

## Authentication

```python
result = blu.auth.login(username, password)
if result.otp_required:
    blu.auth.verify_otp(code)
print(blu.auth.status())
blu.auth.logout()
```

- A fresh device gets an OTP challenge; once `verify_otp` succeeds the bank
  trusts the device id and later logins return a token directly.
- Tokens live about 15 minutes. BluPy renews them silently with a new key
  exchange and login. Concurrent calls share one renewal.
- The password used for renewal stays in process memory only
  (`keep_password_in_memory=True`, the default). After a restart, pass a
  `password_provider` (sync or async `callable(username) -> str`) or call
  `auth.login` again; otherwise an expired session raises
  `ReauthenticationRequired`.
- If a renewal is answered with an OTP challenge, the bank no longer trusts the
  device: BluPy raises `DeviceNotTrustedError` and keeps the challenge so
  `verify_otp(code)` can finish it. BluPy never assumes a device stays trusted
  and never bypasses OTP.
- `logout()` securely deletes the session including the device id, so the next
  login needs an OTP. `logout(forget_device=False)` keeps only the device id.

## Session persistence

Sessions are stored per account name, so several accounts can coexist:

```python
with Blu(account="personal") as blu: ...
with Blu(account="shop") as blu: ...
```

| backend | where the key lives | when |
| --- | --- | --- |
| `keyring` | random master key in the OS keyring | default when a real keyring backend exists |
| `passphrase` | scrypt over `BLU_SESSION_PASSPHRASE` | default when no keyring is usable |
| `memory` | nowhere, nothing is written | tests and short scripts |

Session files are AES-256-GCM encrypted, bound to their account name, written
atomically with mode `0600` in a `0700` directory under the platform data
directory (or `BLU_DATA_DIR`). A session holds the device id, the derived
session secret, the `kid`, the token and its expiry, the default profile scope
and, during a login, the OTP *challenge*. Logout overwrites the file with random
bytes before deleting it.

## Accounts

```python
blu.profiles.me()                 # UserProfile: username, party id, name, mobile
blu.profiles.list()               # ProfileList: profiles (personal/business/legal) and kinds
blu.profiles.use("business")      # make the business profile the default scope
blu.account.balance()             # BalanceSummary of the active profile
blu.account.balances()            # list[Deposit] of the active profile
blu.account.accounts()            # every deposit on the party, business included
blu.account.owner("6104...")      # Owner: name and bank of a card or IBAN
```

Any data call also accepts `scope=` (a `ProfileScope`) to act for another
profile without changing the default.

## Transactions

```python
page = blu.transactions.list(account=None, page=1, size=20)
detail = blu.transactions.get(page.items[0].id)        # receipt number, counterparty
found = blu.transactions.find("249042", pages=50)      # walk history by receipt number
blu.transactions.categories(kind=1)                    # merchant categories
```

`find` walks the history page by page because the gateway has no lookup by
receipt number. `pages` bounds the walk (at most 500).

## Cards

```python
blu.cards.list()                  # own cards with PAN, bank, account and balance
blu.cards.list("611828...")       # cards of one account
blu.cards.recent()                # recently used destination cards
otp = blu.cards.otp(pan)          # dynamic second password (رمز دوم پویا)
print(otp.code, otp.expires_in)
```

The dynamic password arrives sealed under the session key and is opened
locally. It is single use and valid for about two minutes.

## Transfers

Moving money always takes two explicit steps:

```python
from blupy import Outcome

preview = blu.transfers.prepare(100_000, "6104...", method=None)
print(preview.describe())   # amount, masked source and destination, owner, method, fee

result = blu.transfers.confirm(preview)
if result.outcome is Outcome.SUCCESS:
    print(result.receipt.reference)
elif result.outcome is Outcome.FAILED:
    print("not sent or refused:", result.message)
else:
    print("UNKNOWN: check before retrying", result.transfer_id)
```

- `prepare` looks up the owner and bank, picks your own card as the source
  (override with `source=SourceCard(...)`), and asks the gateway which methods
  are enabled. Methods: `1` Blu-to-Blu, `24` card-to-card, `25` instant (Pol),
  `21` Paya, `22` Satna. A requested method is used only if enabled; otherwise
  the first enabled one in the order 1, 24, 25, 21, 22. If none is enabled,
  `TransferNotAvailableError` is raised and nothing is sent.
- `confirm` accepts only an unmodified preview issued by the same client,
  once, within `preview_ttl` seconds (default 300). It sends exactly one
  request and never retries it.
- `SUCCESS` requires a receipt with outcome code 1. A refused request, a 4xx or
  a request that never left the machine is `FAILED`. A timeout after sending,
  a 5xx or a reply without a receipt (after a status lookup) is `UNKNOWN`:
  check `transfers.status(id)` and the transaction history before trying again.
- Other helpers: `transfers.methods(amount, to)`, `transfers.recent()`,
  `transfers.scheduled()`, `transfers.cancel(id, confirm=True)`.

Payment links on a business profile follow the same discipline:

```python
listing = blu.payment_links.list(count=20)
preview = blu.payment_links.prepare(1_000_000, "order 123")
result = blu.payment_links.confirm(preview)
blu.payment_links.validate(link_id, 1_000_000)
```

## Async

```python
import asyncio
from blupy import AsyncBlu

async def main() -> None:
    async with AsyncBlu() as blu:
        me, balance = await asyncio.gather(blu.profiles.me(), blu.account.balance())
        print(me.full_name, balance.total)

asyncio.run(main())
```

`Blu` runs an `AsyncBlu` on a background event loop, so both behave the same.

## Proxy

The gateway host uses split-horizon DNS and may only answer from an Iranian
IP address, so a proxy that exits in Iran is usually required:

```python
Blu(proxy="socks5h://127.0.0.1:1080")
Blu(proxy="http://user:pass@proxy.example:3128")
```

or `export BLU_PROXY=socks5h://127.0.0.1:1080`. `http`, `https`, `socks5` and
`socks5h` are supported; for SOCKS the hostname is resolved by the proxy
(remote DNS). Environment proxy variables such as `HTTPS_PROXY` are ignored on
purpose; only `BLU_PROXY` or `proxy=` apply. The gateway only speaks HTTP/2,
and BluPy only offers HTTP/2.

## Plugins

```python
from blupy import BluPlugin

class Timing(BluPlugin):
    name = "timing"

    def on_response(self, request, response):
        print(request.route.path, response.status, f"{response.elapsed:.3f}s")

blu = Blu(plugins=[Timing()])
blu.use(AnotherPlugin())
blu.remove_plugin("timing")
```

A plugin can implement `setup`/`teardown`, `on_request`/`on_response` hooks
(plain or `async`), an `async middleware(request, call_next)` that can observe
or short-circuit the send, `services` (new namespaces under `blu.ext.<name>`)
and `parsers` (used by `raw.call(..., parse=True)`). Requests reach plugins
already signed, so changing a body or request id breaks the signature.

## Exceptions

All errors derive from `BluError`:

| exception | meaning |
| --- | --- |
| `ConfigurationError` | invalid settings |
| `TransportError` → `RequestNotSentError`, `AmbiguousRequestError` | network failures, split by whether the request may have arrived |
| `GatewayError` → `UnauthorizedError`, `ClientRequestError`, `ServerSideError` | non-2xx replies; `.status`, `.message` (bank text), `.body` |
| `ProtocolError` | a reply could not be decoded as the route expects |
| `CryptoError` | key, seal or signature failure |
| `AuthError` → `NotLoggedInError`, `OTPRequiredError`, `NoPendingOTPError`, `ReauthenticationRequired`, `DeviceNotTrustedError` | session state problems |
| `SessionStoreError` → `PassphraseRequiredError` | storage problems |
| `WriteSafetyError` → `PreviewExpiredError`, `PreviewMismatchError` | a write refused by the safety rules |
| `TransferNotAvailableError` | no usable transfer method; nothing was sent |
| `NotFoundError` | missing profile, transaction or card |
| `PluginError` | plugin registration or lifecycle failure |

Write operations return outcomes instead of raising for gateway and transport
failures, so a timeout can never be mistaken for a clean failure.

## Raw requests

```python
reply = blu.raw.call(
    "account/deposit/list/all",
    "AccountListAllRequest",
    "AccountListAllResponse",
)
print(reply.message.text(3, 1, 1))   # typed accessors by field path
print(reply.tree())                  # lossy JSON-friendly view
```

The body is the shared app block (with the profile block unless
`profile_block=False`) followed by `body=` bytes. Type names may be short or
fully qualified; `version="v1"` targets the v1 root. Raw calls are not retried
unless `idempotent=True`. Routes whose replies are undocumented
(`cards.processed`, `cheques.list`, `transfers.scheduled`, ...) also return a
`RawResponse`.

## Config reference

| setting | env var | default |
| --- | --- | --- |
| `proxy` | `BLU_PROXY` | none |
| `data_dir` | `BLU_DATA_DIR` | platform user data dir |
| `session_backend` | `BLU_SESSION_BACKEND` | `auto` |
| `session_passphrase` | `BLU_SESSION_PASSPHRASE` | none |
| `timeout` | `BLU_TIMEOUT` | `30` s |
| `connect_timeout` | `BLU_CONNECT_TIMEOUT` | `15` s |
| `max_retries` | `BLU_MAX_RETRIES` | `2` (reads only) |
| `retry_backoff` | | `0.5` s, doubled per retry |
| `preview_ttl` | `BLU_PREVIEW_TTL` | `300` s |
| `debug` | `BLU_DEBUG` | `false` |
| `base_url` | `BLU_BASE_URL` | `https://openapi.sdb247.com/openapi/` (https only) |
| `keep_password_in_memory` | | `true` |
| `token_margin` | | `60` s |
| `default_token_ttl` | | `900` s |
| `app_version`, `platform`, `os_code`, `locale`, `user_agent`, `bundle`, ... | | values the PWA sends |

`BLU_CONFIG` points at a JSON file (or TOML on Python 3.11+, top level or a
`[blupy]` table). Precedence: defaults < file < environment < keyword arguments.

```python
from blupy import Blu, BluConfig
config = BluConfig.load("blupy.json", proxy="socks5h://127.0.0.1:1080")
blu = Blu(config=config)
```

## Security

- Passwords and OTP codes are never persisted; the password is sealed with
  AES-256-GCM before it leaves the process and kept in memory only for renewal.
- Session files are encrypted and authenticated, mode `0600`, and overwritten
  before deletion (best effort on SSDs and copy-on-write file systems).
- TLS verification cannot be disabled and `base_url` must be `https`.
- Card, account, IBAN and phone numbers are masked in `repr`; debug logs show
  only routes, status codes, sizes and redacted headers, never bodies.
- Writes need explicit confirmation, are never retried, and are reported as
  `UNKNOWN` whenever the outcome cannot be proven.
- Treat your session directory and keyring entry like your banking password.

## API reference

| namespace | methods |
| --- | --- |
| `auth` | `login`, `verify_otp`, `status`, `ensure`, `logout` |
| `account` | `deposits`, `balances`, `balance`, `accounts`, `owner` |
| `profiles` | `me`, `list`, `scope_for`, `use`, `business_scope`, `switch` |
| `cards` | `list`, `recent`, `processed`, `otp` |
| `transactions` | `list`, `get`, `find`, `categories`, `hashtags` |
| `transfers` | `recent`, `scheduled`, `methods`, `default_source`, `prepare`, `confirm`, `status`, `cancel` |
| `payment_links` | `list`, `general`, `prepare`, `confirm`, `validate`, `receipt` |
| `contacts` | `recent` |
| `bills` | `favorites` |
| `cashback` | `categories`, `vendors` |
| `cheques` | `list` |
| `banks` | `list` |
| `charge` | `recent_phones` |
| `internet` | `recent_phones` |
| `banners` | `list` |
| `onboarding` | `slides` |
| `junior` | `children` |
| `identities` | `get` |
| `raw` | `call`, `decode` |
| `ext` | service groups added by plugins |

Every method has a docstring and type hints; models live in `blupy.models`.
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the internals and
[examples/](examples) for runnable scripts.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). In short: run `ruff`, `mypy` and
`pytest`, keep Python files free of `#` comments, never invent protocol fields,
and keep the write-safety rules intact.

## License

MIT, see [LICENSE](LICENSE). Copyright (c) 2026 Hossein.

## Disclaimer

BluPy is an unofficial, independent project and is **not affiliated with,
endorsed by or supported by Blu Bank, Saman Bank or any of their partners**.
"Blu" and related names belong to their owners. The protocol was reconstructed
from public sources and may change without notice; behaviour that could not be
verified is documented as unknown in [docs/PROTOCOL.md](docs/PROTOCOL.md).
Using automated clients may conflict with the bank's terms. You are responsible
for your account and every operation you confirm. The software is provided
"as is", without warranty of any kind.
