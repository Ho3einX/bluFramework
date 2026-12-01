# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-01

### Added

- Native protocol core: HTTP/2 transport over httpx, schema-less protobuf
  codec, ECDH P-256 key exchange, AES-256-GCM sealing, detached HS256 JWS
  signing bound to `x-request-id`.
- Authentication: login, OTP verification, persistent device id, token expiry
  tracking, single-flight silent renewal, one retry after a 401.
- Encrypted multi-account session store (OS keyring or passphrase), files at
  mode 0600, secure deletion on logout. Passwords and OTP codes are never stored.
- Namespaces: auth, account, profiles, cards, transactions, transfers,
  payment_links, contacts, bills, cashback, cheques, banks, charge, internet,
  banners, onboarding, junior, identities, raw.
- Two-step transfers and payment-link creation (`prepare` / `confirm`) with
  SUCCESS / FAILED / UNKNOWN outcomes and no automatic retries.
- Sync (`Blu`) and async (`AsyncBlu`) clients sharing one core.
- Plugin system with hooks, middleware, service groups and parsers.
- Configuration from keyword arguments, `BLU_*` environment variables and a
  JSON or TOML file.
- `blupy` command line tool for read-only tasks.
- Offline test suite on sanitized recorded responses; opt-in read-only live tests.
