# Route coverage

Every route in the reference project (`ErfanRayan2/blu-api`) mapped to its
BluPy method. "Gateway route" is the bank's own endpoint; "reference endpoint"
is the reference project's local HTTP wrapper, which BluPy replaces with
in-process methods.

## Summary

| | total | implemented | not implemented |
| --- | --- | --- | --- |
| gateway routes in the reference source | 38 | 37 | 1 (`payment/one-click/device/register`) |
| reference HTTP endpoints | 44 | 43 | 1 (`GET /health`, server liveness only, no SDK meaning) |

Routes whose reply layout the reference never documented or recorded return a
`RawResponse` (the undecoded protobuf with typed accessors and a lossy tree
view) instead of an invented model. They are marked *raw* below.

## Gateway routes

| # | gateway route | API | BluPy method | result |
| --- | --- | --- | --- | --- |
| 1 | `session/key-exchange` | v0 | `auth.login` (internal step) | session secret, `kid` |
| 2 | `session/login` | v0 | `auth.login` | `LoginResult` |
| 3 | `user/otp/verify` | v0 | `auth.verify_otp` | `LoginResult` |
| 4 | `user/profile/get` | v0 | `profiles.me` | `UserProfile` |
| 5 | `account-profile/profile/list` | v0 | `profiles.list`, `profiles.scope_for`, `profiles.use`, `profiles.business_scope` | `ProfileList` |
| 6 | `account-profile/profile/switch` | v0 | `profiles.switch` | raw |
| 7 | `account/deposit/list/all` | v0 | `account.deposits`, `account.balances`, `account.balance`, `account.accounts` | `Deposit`, `BalanceSummary` |
| 8 | `account/owner/get` | v0 | `account.owner` (also used by `transfers.prepare`) | `Owner` |
| 9 | `deposit-fund/recent-card/list` | v0 | `cards.recent` | `RecentCard` |
| 10 | `account/card/list/all` | v0 | `cards.list` (also `transfers.default_source`) | `Card` |
| 11 | `account/card/list/processed` | v1 | `cards.processed` | raw |
| 12 | `account/card/otp/generate` | v1 | `cards.otp` | `CardOtp` |
| 13 | `account/transaction/list/all` (list) | v0 | `transactions.list` | `TransactionPage` |
| 14 | `account/transaction/list/all` (detail) | v0 | `transactions.get`, `transactions.find` | `TransactionDetail` |
| 15 | `account/transaction/merchant-categories/list` | v0 | `transactions.categories` | `MerchantCategory` |
| 16 | `account/transaction/hashtag/list` | v0 | `transactions.hashtags` | raw |
| 17 | `payment-link/list` | v1 | `payment_links.list`, `payment_links.general` | `PaymentLinkList` |
| 18 | `payment-link/create` | v0 | `payment_links.prepare` + `payment_links.confirm` | `PaymentLinkResult` |
| 19 | `payment-link/validate` | v0 | `payment_links.validate` | `PaymentLinkValidity` |
| 20 | `payment-link/receipt` | v0 | `payment_links.receipt` | raw |
| 21 | `transfer/user-accounts/list/recent` | v0 | `transfers.recent` | `SavedDestination` |
| 22 | `transfer/methods/list/available` | v0 | `transfers.methods`, `transfers.prepare` | `AvailableMethod` |
| 23 | `transfer/create` | v0 | `transfers.confirm` | `TransferResult` |
| 24 | `transfer/get` | v0 | `transfers.status` (also after a receipt-less create) | `TransferStatus` |
| 25 | `transfer/cancel` | v0 | `transfers.cancel(confirm=True)` | `CancelResult` |
| 26 | `transfer/scheduled/contract/list/all` | v0 | `transfers.scheduled` | raw |
| 27 | `cashback/category/list` | v0 | `cashback.categories` | `CashbackCategory` |
| 28 | `cashback/vendor/list` | v0 | `cashback.vendors` | `CashbackVendorPage` |
| 29 | `cheque/registry/list` | v0 | `cheques.list` | raw |
| 30 | `contact/recent/list` | v0 | `contacts.recent` | `SavedDestination` |
| 31 | `mobile-charge/payment/recent/phone/list` | v0 | `charge.recent_phones` | `RecentPhone` |
| 32 | `internet-package/payment/recent/phone/list` | v0 | `internet.recent_phones` | `RecentPhone` |
| 33 | `bill/favorite/list` | v0 | `bills.favorites` | raw |
| 34 | `general/banner/list` | v0 | `banners.list` | `Banner` |
| 35 | `general/onboarding-slides/list` | v0 | `onboarding.slides` | raw |
| 36 | `general/banks/list` | v0 | `banks.list` | `Bank` |
| 37 | `junior/children/list` | v0 | `junior.children` | raw |
| 38 | `identities/` (JSON) | v0 | `identities.get` | `Identities` |
| — | `payment/one-click/device/register` | v0 | **not implemented** | defined in the reference API layer but never called by its server, CLI or tests; it registers a freshly generated key whose private half the reference discards, and no response was recorded. Its purpose and safety cannot be established from the source. `raw.call` can reach it if ever needed. |

Rows 13 and 14 are one gateway route used two ways, so the reference has 38
distinct gateway paths across 39 rows here, counting the unimplemented one.

## Reference HTTP endpoints

| reference endpoint | BluPy |
| --- | --- |
| `GET /health` | not applicable (no local server) |
| `GET /status` | `auth.status()` |
| `POST /login` | `auth.login(username, password)` |
| `POST /otp` | `auth.verify_otp(code)` |
| `POST /logout` | `auth.logout()` |
| `GET /profile` | `profiles.me()` |
| `GET /profiles?types=` | `profiles.list(types=...)` |
| `GET /profiles/summary` | `profiles.list()` (`profiles` and `kinds`) |
| `GET /accounts` | `account.accounts()` |
| `GET /balance` | `account.balance()` |
| `GET /balances` | `account.balances()` |
| `GET /cards` | `cards.recent()` |
| `GET /cards/all?account=` | `cards.list(account)` |
| `GET /cards/processed` | `cards.processed()` |
| `GET /cards/:card/otp` | `cards.otp(pan)` |
| `GET /owner/:identifier` | `account.owner(identifier)` |
| `GET /transactions?account=&page=&size=` | `transactions.list(account, page=, size=)` |
| `GET /transactions/detail/:id` | `transactions.get(id)` |
| `GET /transactions/find/:code?pages=` | `transactions.find(code, pages=)` |
| `GET /transactions/categories` | `transactions.categories()` |
| `GET /transactions/hashtags` | `transactions.hashtags()` |
| `GET /payment-links?count=` | `payment_links.list(count)` |
| `GET /payment-links/general` | `payment_links.general()` |
| `POST /payment-links/create` | `payment_links.prepare(...)` then `payment_links.confirm(preview)` |
| `POST /payment-links/validate` | `payment_links.validate(id, amount)` |
| `GET /payment-links/:id/receipt` | `payment_links.receipt(id)` |
| `GET /transfers/recent` | `transfers.recent()` |
| `GET /transfers/scheduled` | `transfers.scheduled()` |
| `GET /transfers/:id` | `transfers.status(id)` |
| `POST /transfers/:id/cancel` | `transfers.cancel(id, confirm=True)` |
| `POST /transfers` | `transfers.prepare(...)` then `transfers.confirm(preview)` |
| `GET /charge/recent-phones` | `charge.recent_phones()` |
| `GET /internet/recent-phones` | `internet.recent_phones()` |
| `GET /bill/favorites` | `bills.favorites()` |
| `GET /banks` | `banks.list()` |
| `GET /banners` | `banners.list()` |
| `GET /onboarding` | `onboarding.slides()` |
| `GET /junior` | `junior.children()` |
| `GET /identities` | `identities.get()` |
| `GET /cashback/categories` | `cashback.categories()` |
| `GET /cashback/vendors` | `cashback.vendors()` |
| `GET /cheques` | `cheques.list()` |
| `GET /contacts` | `contacts.recent()` |
| `GET /raw/{path}?req=&resp=` | `raw.call(path, request_type, response_type)` |

The reference CLI's `call <path> <json>` (raw body in base64) is covered by
`raw.call(path, request_type, response_type, body=...)`.

## Deliberate differences from the reference

* Transfers and link creation need a preview and an explicit confirm; they are
  never retried, and outcomes are `SUCCESS` / `FAILED` / `UNKNOWN`. A 5xx on a
  create is `UNKNOWN` (the reference reports it as a rejection).
* `transfers.cancel` needs `confirm=True` and reports an accepted cancel as
  `UNKNOWN`, because its reply layout is undocumented.
* The password is never written to disk; see `docs/PROTOCOL.md` section 3.8.
* Payment-link calls pass the business scope per call instead of mutating the
  stored profile selection.
* Owner lookups read the bank code from the destination block's bank field
  (see `docs/PROTOCOL.md` section 5.2 for the source discrepancy).
