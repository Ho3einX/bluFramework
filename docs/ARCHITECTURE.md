# Architecture

BluPy is one asynchronous protocol core with a thin synchronous facade.

```
blupy/
├── __init__.py        public API: Blu, AsyncBlu, BluPlugin, BluConfig, exceptions
├── client.py          AsyncBlu: wires core, auth and namespaces together
├── sync.py            Blu: runs one AsyncBlu on a private loop thread
├── cli.py             optional `blupy` command (read-only commands only)
├── exceptions.py      exception hierarchy
├── plugins.py         BluPlugin, PluginManager (hooks, middleware, services, parsers)
├── core/
│   ├── config.py      BluConfig (defaults < file < env < kwargs)
│   ├── protobuf.py    Writer (encoder) and Message (lazy typed reader)
│   ├── crypto.py      ECDH P-256, AES-256-GCM seal/open, detached HS256 JWS
│   ├── blocks.py      sans-IO builders: app, profile, device, money, endpoints
│   ├── routes.py      every gateway route as data (path, types, version, idempotency)
│   ├── protocol.py    sans-IO request assembly: headers, request id, signature
│   ├── transport.py   httpx HTTP/2 client: proxy, TLS, timeouts, redacted debug log
│   ├── engine.py      retry policy, per-attempt signing, single 401 renewal
│   ├── session.py     SessionState and its JSON form
│   └── store.py       encrypted session files, keyring or passphrase key, secure delete
├── auth/
│   ├── manager.py     login, OTP, expiry, single-flight renewal, logout
│   ├── challenge.py   OTP challenge parsing
│   └── tokens.py      JWT expiry and JWT search
├── services/          one module per namespace, all built on services/base.py
│   └── writes.py      preview registry and conservative outcome classification
├── models/            frozen dataclasses parsed from replies
└── utils/             masking (card/account/IBAN/phone), JSON serialisation
```

## Request path

1. A service method builds route-specific fields with `Writer` and calls
   `Service._call(route, *extra, scope=...)`.
2. `_call` makes sure a fresh session exists (`AuthManager.ensure`), resolves the
   profile scope (learning the account number once), and hands the engine a
   body factory: app block + profile block + extra fields.
3. `Engine.call` runs one attempt at a time: it fetches signing keys, builds the
   body, assembles headers and a detached JWS bound to a new `x-request-id`
   (`protocol.build_request`), passes the request through plugin middleware and
   hooks, and sends it with `Transport`.
4. Reads are retried on transport failures and 502/503/504; writes never are.
   A 401 triggers one shared renewal; reads are then retried once.
5. The 2xx body comes back as a `Message`; the service parses it into a model.

## Sync and async

`AsyncBlu` owns all state. `Blu` starts a daemon thread with its own event
loop, constructs the `AsyncBlu` inside it, and wraps every namespace so that
coroutine methods become blocking calls. There is one implementation of every
route.

## Write safety

`transfers.prepare` and `payment_links.prepare` gather everything and return a
frozen preview registered in a per-client `PreviewRegistry`. `confirm` accepts
only an unmodified, unexpired, unused preview from the same client, sends one
request, and maps the result:

| situation | outcome |
| --- | --- |
| receipt outcome code 1 (transfers) / created link with id (links) | SUCCESS |
| other receipt outcome code, 4xx, 401, request not sent | FAILED |
| 5xx, timeout after sending, broken reply, no receipt and no conclusive lookup | UNKNOWN |

## Sessions

`SessionStore` keeps named sessions (one per account) and a small index of
names. Each session is one AES-256-GCM file bound to its account name as
associated data. The key is HMAC-derived from a random master key in the OS
keyring, or derived with scrypt from a passphrase when no keyring is usable.
Passwords and OTP codes are never part of a session.
