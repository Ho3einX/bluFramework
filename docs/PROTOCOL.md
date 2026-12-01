# Blu gateway protocol notes

These are clean-room notes written while reading the public reference project
`ErfanRayan2/blu-api` (Node.js server, a thin Python client that calls that
server, and recorded example outputs). They describe behaviour, not code. Every
statement below is traceable to that source; anything the source does not pin
down is marked **unknown** and BluPy does not pretend to know it.

Notation: `f3.f6.f1` means "field 3, then field 6 inside it, then field 1".
`[]` marks a repeated field. "Text" means a length-delimited field holding UTF-8.

---

## 1. Hosts and transport

| item | value |
| --- | --- |
| gateway base | `https://openapi.sdb247.com/openapi/v0/` |
| v1 routes | the reference reaches some routes as `../v1/<route>` relative to the v0 base, i.e. `https://openapi.sdb247.com/openapi/v1/<route>` |
| `Origin` / `Referer` | `https://app.blubank.com` and `https://app.blubank.com/` (the PWA origin) |
| flags URL | `https://openapi.sdb247.com/openapi/v0/flags/` and an `ENV_KEY` are declared in the reference config but never used. BluPy does not use them. |

* **HTTP/2 only.** The reference notes that an HTTP/1.1 ClientHello is dropped at
  the TLS handshake, so it opens an HTTP/2 session and sends explicit
  pseudo-headers. One HTTP/2 session is reused and re-created when it closes.
* **Geo-fencing.** `openapi.sdb247.com` is split-horizon DNS; outside Iran it may
  resolve to a dead address. The reference routes all traffic through
  `BLU_PROXY`, an HTTP or SOCKS5 proxy that exits in Iran, and recommends
  `socks5h://` so DNS resolution happens at the proxy.
* **Rate sensitivity.** A burst of unknown routes can make the gateway answer
  500 for about a minute.
* All calls in the reference use `POST` (the transport supports other methods
  but no route uses them).

### Common request headers

| header | value |
| --- | --- |
| `user-agent` | an iPhone Mobile Safari UA string (iOS 17.5) |
| `accept-language` | `fa-IR` |
| `origin`, `referer` | PWA origin as above |
| `x-request-id` | a fresh random UUID per request |
| `content-type` | `application/x-protobuf;reqMsg="<RequestType>"; respMsg="<ResponseType>";` |
| `x-jws-signature` | detached JWS (authenticated calls and OTP verify only) |
| `authorization` | `Bearer <jwt>` when a token is held (signed calls only) |

Message type names live in the namespace `solutions.saman.bluebank.services.`.
The one JSON route (`identities/`) uses `content-type: application/json`.
When no type names are given, the reference sends a bare
`application/x-protobuf`.

---

## 2. Client constants

| name | value | where used |
| --- | --- | --- |
| app version | `3.11.0.30` (four varints) | version block |
| platform | `3` | key exchange `f4` |
| OS | `17` | client info / device block |
| locale | `fa_IR` | locale blocks |
| UA family | `Mobile Safari` | device block |
| bundle | `blu.saman.solutions` | device block |
| default profile id | `main` | login `f5`, profile block |
| deposit product | `41` (short-term deposit) | profile block `f10.f4` |
| account profile type | `1` personal, `2` personal-business, `3` legal | profile block `f10.f2` |
| bootstrap account number | the reference ships a placeholder (`611828001111111101`) used in the profile block before the real account number has been learned | see 5.1 |

---

## 3. Cryptography and authentication

### 3.1 Device identity

* A device id is a random UUID, created once and reused for as long as the
  session exists. On the wire it is the UUID's 16 raw bytes (hex without
  dashes, decoded).
* The reference reuses the stored device id when it creates fresh key material,
  and wipes it on logout (so the next login needs an OTP again).
* Trust is bound to the device id: a device that has completed one OTP is
  "trusted", and later logins with the same device id return a token directly.
  The reference README also shows a fresh process (new ECDH key pair, same
  device id) logging in without OTP, so trust does not appear to be bound to
  the ECDH key.

### 3.2 Key exchange: `POST session/key-exchange` (unsigned)

Request `SessionKeyExchangeRequest`:

| field | content |
| --- | --- |
| `f1` | app block **without** profile block (section 4.1) |
| `f2` | device id, 16 raw bytes |
| `f3` | client ECDH P-256 public key, DER SubjectPublicKeyInfo |
| `f4` | platform, varint `3` |

Response `SessionKeyExchangeResponse`:

| field | content |
| --- | --- |
| `f2` | `kid` (text). If absent, the reference falls back to the device id hex without dashes. |
| `f3` | server ECDH public key, DER SPKI (required) |

The shared secret is the **raw ECDH output** (32 bytes). It is used directly,
with no KDF, both as the AES-256-GCM key and as the HMAC-SHA256 key.

### 3.3 AES-256-GCM sealing

`seal(plaintext) = nonce(12 random bytes) ‖ ciphertext ‖ tag(16)`, no AAD.
Used for the login password, the OTP code, and (server to client) the dynamic
card password.

### 3.4 Detached JWS signature (`x-jws-signature`)

* Protected header (JSON, key order as the reference builds it):
  `{"alg":"HS256","kid":<kid>,"crit":["b64"],"b64":false,"requestId":<x-request-id>}`
* Signing input: `BASE64URL(header_json) + "." + <raw request body bytes>`
  (RFC 7797 unencoded payload; an empty body signs an empty payload).
* Signature: HMAC-SHA256 over the signing input with the shared secret.
* Header value: `BASE64URL(header_json) + ".." + BASE64URL(signature)`
  (no padding).
* The `requestId` claim must equal the `x-request-id` header of the same
  request. The reference says a Bearer token alone is answered with 401.

### 3.5 Login: `POST session/login` (unsigned)

Request `SessionLoginRequest`:

| field | content |
| --- | --- |
| `f1` | app block without profile block |
| `f3` | `{ f3: { f1: username (text), f2: { f1: seal(password) } } }` |
| `f4` | device block (section 4.3) |
| `f5` | profile id text `main` |

Response `SessionLoginResponse`:

* If `f2.f3` is text with three dot-separated parts, it is the access token
  (trusted device, no OTP needed).
* Otherwise an OTP challenge is pending:
  * `f5.f1` is a navigation URI containing `otp_request=<value>`; the value is
    URL-encoded base64 of a protobuf whose `f1` is the OTP request id (text).
  * `f2.f3` is a session id (text), `f2.f1.f1` and `f2.f2.f1` are two
    timestamps (`ts1`, `ts2`) used when verifying.
  * If no `otp_request` is present the reference reports "no OTP request"
    (a null challenge). BluPy raises a protocol error in that case.

### 3.6 OTP verify: `POST user/otp/verify` (signed, no Bearer yet)

Request `UserOTPVerifyRequest`:

| field | content |
| --- | --- |
| `f1` | a variant of the app block: `f1` 16 random bytes; `f4 { f1 { f1 ts1 }, f2 { f1 ts2 }, f3 session id (or a new UUID when absent) }`; `f8` device sub-block; `f9` locale; `f11` client info |
| `f2` | `{ f1: otp request id, f2: { f1: ts1 }, f3: { f1: 119 } }`. The meaning of the constant `119` is **unknown** (possibly a validity window in seconds). |
| `f3` | `{ f1: seal(otp code) }` |

Response `UserOTPVerifyResponse`: the reference searches the whole protobuf
tree depth-first (max depth 6) for the first length-delimited value that is text
starting with `eyJ` and has three dot-separated parts, and uses it as the
token. The exact field path is **unknown**.

### 3.7 Token

* RS256 JWT issued by WSO2 API Manager, TTL 900 s according to the reference.
* Expiry is read from the JWT `exp` claim (payload decoded without verifying).
  If it cannot be read, 900 s is assumed.
* A token is considered fresh while `now < expiry - 60 s`.

### 3.8 Renewal, 401 handling and trusted devices

* Renewal is a full silent re-login (new key exchange + login) with the stored
  credentials. On a trusted device this returns a token without OTP.
* If renewal does not return a token (OTP demanded), the device is no longer
  trusted and the user must log in interactively.
* Concurrent callers share a single renewal in flight.
* Any authenticated call answered with HTTP 401 triggers one renewal and one
  retry of that call. The retry is signed again with a new request id.
* **BluPy difference:** the reference stores the password on disk to renew.
  BluPy never persists the password; renewal uses a password kept in memory
  for the life of the client, or a caller-supplied password provider. Without
  either, an expired session raises `ReauthenticationRequired`.

### 3.9 Logout

There is no logout route. Logout deletes the stored session (token, secret,
device id). The next login needs an OTP again.

---

## 4. Shared protobuf blocks

### 4.1 App block (`f1` of almost every request)

| field | content |
| --- | --- |
| `f1` | 16 random bytes (per request) |
| `f8` | device sub-block: `{ f10: 0, f998: device id bytes, f999: version block }` |
| `f9` | `{ f1: locale "fa_IR" }` |
| `f10` | profile block, only on data routes (4.2) |
| `f11` | client info `{ f1: 1, f2: 1, f3: { f1: OS 17 } }` |

Version block: `{ f1: 3, f2: 11, f3: 0, f4: 30 }`.

### 4.2 Profile block (`f1.f10`)

| field | content |
| --- | --- |
| `f1` | profile id text: `main` for the personal profile, a UUID for others |
| `f2` | account profile type varint (1/2/3), default 1 |
| `f3` | `{ f1: account number text }` the call is scoped to |
| `f4` | deposit product varint `41` |

### 4.3 Device block (login `f4`)

`{ f1: device id bytes, f2: { f1: version block, f3: bundle "blu.saman.solutions" },
f3: { f1: 1, f2: 1, f3: { f1: 17 } }, f5: "Mobile Safari", f7: { f1: "fa_IR" } }`

### 4.4 Money

Request form: `f2 { f1 { f1: value as decimal text }, f2 { f1: currency text, default "IRR" } }`.
Response form (as recorded): `{ f1 { f1 value text, f15 localized digits }, f2 { f1 currency, f15 localized currency }, f15 localized label }`.
Values arrive as decimal text such as `134021.000000`, `1000.0` or `11000.00`.

### 4.5 Transfer endpoints

* Source: `f3 { f3 { f1 { f1: card, f2 { f1: bank code } } } }`
* Destination: `f4 { f2 { f1: card or IBAN, f2 { f1: bank code } }, f14 { f1: bank code }, f15: formatted }`;
  the reference omits both bank sub-fields when the bank code is unknown and
  uses the card itself as `formatted` when no formatted form is known.

### 4.6 Response header

Most responses carry `f1`, seemingly response metadata: `f1.f1.f1 "200"` and
`f1.f1.f2 "OK"` on some, `f1.f2` a UUID-like text or an opaque cursor on
others. Semantics are **unknown**; BluPy exposes it only through the raw tree.

### 4.7 Wire format

Plain protobuf wire format with no `.proto`. Wire types seen: 0 (varint),
1 (fixed64), 2 (length-delimited), 5 (fixed32). Negative numbers are encoded as
64-bit two's complement varints. Strings and sub-messages are both wire type 2,
so whether a field is text or a message is a property of the route, not of the
bytes. The reference's generic JSON view guesses (UTF-8 without control bytes,
length >= 2, is text) and is therefore lossy; the recorded outputs in the
reference are that lossy view.

---

## 5. Gateway routes

All routes below are POST to the v0 base unless written `v1/`. "App+profile"
means `f1` is the app block with the profile block. Request/response type names
are prefixed with `solutions.saman.bluebank.services.`. All are signed with the
JWS header and Bearer token.

### 5.1 Account and profile

| route | types | extra request fields | response (as used) |
| --- | --- | --- | --- |
| `user/profile/get` | `UserGetProfileRequest/Response` | none | `f2.f1` username, `f2.f2` party id, `f2.f3.f15` full name (`f2.f3.f2` first, `f2.f3.f4` last), `f2.f5.f1` mobile, `f2.f5.f2` mobile in E.164, `f3.f3.f1.f1` birth date epoch seconds, `f3.f3.f2.f4` localized birth date |
| `account-profile/profile/list` | `AccountProfileListRequest/Response` | optional type filter `f3 { f3: type, ... }` (the reference server never sends it and filters locally because the gateway ignores it) | `f3[]` profiles: `f1` id, `f3` name, `f2.f1.f1` account number, `f2.f5.f1.f1` IBAN, `f2.f5.f2.f1` card, `f5.f1` type, `f5.f15` kind label, `f6.f15` completion label. `f4[]` openable kinds: `f1.f1` type, `f1.f15` label, `f2 == 1` available, `f3.f3` reason, `f15` description |
| `account-profile/profile/switch` | `AccountProfileSwitchRequest/Response` | `f2` device id bytes, `f3` profile id | a `blubank://...&profile-id=...` deep link; layout **unknown**, not recorded |
| `account/deposit/list/all` | `AccountListAllRequest/Response` | optional `f3 { f5: party id }` to list every deposit on the party | `f3[]` deposits: `f1.f1` deposit number, `f5.f1.f1` IBAN, `f15` type label, `f10.f2` owner, `f6.f1` available money, `f6.f2` current money |

The account number used in the profile block is learned from the first
deposit's `f3.f1.f1` the first time it is needed, and cached in the session.
That bootstrap call itself carries the placeholder account number (section 2);
whether the gateway needs a real value there is **unknown**.

### 5.2 Cards

| route | types | extra | response |
| --- | --- | --- | --- |
| `deposit-fund/recent-card/list` | `DepositFundListRecentCardsRequest/Response` | none | `f3[]`: `f1` card number, `f2.f1` masked, `f3.f1` bank slug, `f3.f15` bank name |
| `account/card/list/all` | `CardListAllRequest/Response` | optional `f3 { f3 { f1: account number } }` | `f3[]`: `f2.f1` PAN, `f2.f2.f1` bank code, `f2.f2.f15` bank name, `f4.f1.f1` account number, `f4.f4.f1` status, `f4.f6.f1` available money |
| `v1/account/card/list/processed` | `AccountCardListProcessedRequest/Response` | none | recorded as empty; layout **unknown** |
| `v1/account/card/otp/generate` | `CardGenerateOTPRequest/Response` | `f2 { f1: PAN }` | `f2.f1` otp request id, `f2.f2.f1` valid-from epoch seconds, `f2.f3.f1` duration seconds; `f3` holds the sealed 6-digit code (34 bytes: 12 nonce, 6 digits, 16 tag) somewhere beneath it |
| `account/owner/get` | `AccountGetOwnerRequest/Response` | `f3` card number or IBAN | `f2.f1` destination-shaped block (`f2.f1` card, `f2.f2.f1` bank code, `f14.f1` bank code, `f14.f15` bank name, `f15` formatted), `f2.f2.f3.f15` owner name |

Card OTP decryption: the sealed value often begins with bytes that parse as a
protobuf header. The reference therefore collects `f3` and every
length-delimited value nested beneath it (outer before inner) and tries to
AES-GCM-open each with the session secret; the first that authenticates is the
code. The validity window is `[valid_from, valid_from + duration]`.

**Source discrepancy (owner lookup):** the reference server reads the
destination bank code from `f2.f1.f2.f1` and the formatted form from `f2.f3`.
In the recorded owner response `f2.f1.f2.f1` is the card number itself and
`f2.f3` does not exist, so the reference effectively sends the card number as
the bank code and the card as the formatted form. The reference's own smoke test
builds a destination from a recent-transfer row using the real bank code
(`f1.f2.f2.f1`) and calls the methods route successfully. BluPy uses the bank
code from `f2.f1.f2.f2.f1` (falling back to `f2.f1.f14.f1`), lets the caller
override it, and shows it in the transfer preview. Which form the gateway
prefers is **not verified live**.

### 5.3 Transactions

| route | types | extra | response |
| --- | --- | --- | --- |
| `account/transaction/list/all` (list) | `AccountTransactionListAllRequest/Response` | `f2 { f1: size, f2: page (1-based) }`, optional `f3 { f2 { f1 { f1: account number } } }` | `f3[]` rows: `f1` row id (base64 text), `f2.f1.f1` IBAN, `f3.f2` type label, `f4.f1` amount money, `f4.f2` balance after, `f5.f1.f1.f1` epoch seconds, `f5.f1.f2.f4` localized date, `f5.f1.f3.f3` localized time, `f6.f1` direction code, `f6.f15` direction label, `f21` tracking (base64 text, present on some rows) |
| same route (detail) | same | `f3 { f1: row id }` | `f3` one full row: as above plus `f10.f1.f15` counterparty card, `f10.f2.f1` counterparty name, `f14` subject, `f15` description, `f17.f1` receipt number, `f17.f3` receipt status label, `f17.f5.f1.f1` receipt text |
| `account/transaction/merchant-categories/list` | `TransactionListMerchantCategoriesRequest/Response` | `f2 { f3: type }`, 1 debits (default), 2 credits | `f2[]`: `f1` id, `f3` title |
| `account/transaction/hashtag/list` | `ListHashtagRequest/Response` | optional `f3 { f1: token }` | recorded as empty; layout **unknown** |

The detail call does **not** add the paging block. The reference's find-by-
receipt walks the list (page size 20, default 50 pages, server cap 500), asks
for the detail of each row, and returns the first whose `f17.f1` equals the
receipt number. There is no gateway lookup by receipt.

### 5.4 Payment links (business profile)

The reference temporarily selects the business profile (type 2) in the profile
block for list, create and receipt, then restores the previous selection.
Validate uses the current profile.

| route | types | extra | response |
| --- | --- | --- | --- |
| `v1/payment-link/list` | `PaymentLinkListRequest/Response` | page oneof `f2 { f1: count }` or `f2 { f2: offset }` (count defaults to 50 in the API layer, 20 in the server), optional query `f3 { f1[]: id, f2[]: status, f3[]: type }` | `f3[]` links, `f4` creation restriction (`f4.f1` min money, `f4.f2` max money), `f5` general link (`f1` title, `f2.f1` URL, `f2.f15` display, `f4.f3` notice, `f5` status, `f6` share text) |
| `payment-link/create` | `PaymentLinkCreateRequest/Response` | money `f2`, optional `f3` description | `f2` the created link |
| `payment-link/validate` | `PaymentLinkValidateRequest/Response` | `f2` link id, optional money `f2`... see note | oneof `f2` transfer info (`f1` money, `f2.f15` owner, `f3` settle code, `f4` occurrence type) or `f3` invalid (`f1` title, `f2` message) |
| `payment-link/receipt` | `PaymentLinkGetReceiptRequest/Response` | `f2` link id | not recorded; layout **unknown** |

Link layout: `f1` id, `f2` title, `f4` money (with `f15` label), `f5` status,
`f7[]` detail rows `{ f1 label, f2 value }`, `f9.f1` URL, `f9.f15` display,
`f10` transaction id once paid, `f11` share text, `f12` type.
Status: 0 unknown, 1 waiting for payment, 2 paid, 3 settled, 4 expired,
5 canceled. Type: 0 unknown, 1 general, 2 unique. General link status: 1 active,
2 inactive.

Note on validate: the reference appends the money block as field `f2` after
the id, which is also `f2`. Both are encoded as written; what the gateway does
with the duplicated field number is **unknown**. BluPy reproduces the reference
encoding exactly.

The restriction on a fresh business profile was 1,000,000 to 100,000,000 IRR.
The server assigns the title and a 24 hour expiry.

### 5.5 Transfers

| route | types | extra | response |
| --- | --- | --- | --- |
| `transfer/user-accounts/list/recent` | `TransferListRecentUserAccountsRequest/Response` | none | `f3[]`: `f1` destination block (`f2.f1` card, `f2.f2.f1` bank code, `f2.f2.f15` bank name, `f3.f1` IBAN, `f14.f1` bank code, `f15` formatted), `f2.f3.f15` name |
| `transfer/methods/list/available` | `TransferListAvailableMethodsRequest/Response` | money `f2`, destination `f4` | `f2[]` methods: `f1.f1` method code, `f1.f15` title, `f4` fee money, `f6` enabled flag (`1` = enabled), `f10.f3` / `f15` reason or summary text; `f3` the amount echoed |
| `transfer/create` | `TransferCreateRequest/Response` | money `f2`, source `f3`, destination `f4`, method `f5` | `f2.f1` transfer id; on failure `f2.f6.f15` message; `f3` receipt: `f3.f1` reference, `f3.f3` receipt label, `f3.f6.f1` outcome (`1` success, `4` failed), `f3.f6.f2` outcome text, `f3.f6.f3` reason, `f3.f8[]` rows `{f1 label, f2 value}`, `f3.f15` receipt text |
| `transfer/get` | `TransferGetRequest/Response` | `f2` transfer id | same receipt shape under `f3` as create (as assumed by the reference); recorded only as a gateway 500 |
| `transfer/cancel` | `TransferCancelRequest/Response` | `f2` transfer id | recorded only as a gateway 500; layout **unknown** |
| `transfer/scheduled/contract/list/all` | `ContractListAllRequest/Response` | none | recorded with header only; layout **unknown** |

Method codes: `1` Blu-to-Blu (free), `24` card-to-card, `25` instant (Pol),
`21` Paya, `22` Satna. Selection in the reference: if the caller names a
method it is used only when the gateway lists it as enabled; otherwise the first
enabled method in the order `1, 24, 25, 21, 22`. If nothing is enabled, no
transfer is submitted and the first reason text is reported.

Outcome rules in the reference: success only when the receipt outcome is `1`
(«انتقال موفق»); any other outcome is a failure; a gateway HTTP error is a
rejection; no receipt at all triggers a `transfer/get` lookup and otherwise an
"unknown" result. The README states that `transfer/get` only resolves ids from a
two-step `transfer/init` + `submit` flow, which the reference does not
implement; ids from `transfer/create` typically answer 404 or 500. The
two-step flow's messages are **unknown** and BluPy does not implement it.

Reference quirk: the reference derives the lookup id from its lossy text view
and passes it with a leading length byte (`$`). BluPy reads `f2.f1` directly.

### 5.6 Payments, general, misc

| route | types | extra | response |
| --- | --- | --- | --- |
| `mobile-charge/payment/recent/phone/list` | `PaymentListRecentPhonesRequest/Response` | service URI `f3 { f3 { f1: "blubank://payment-service/mobile-charge" } }` | `f3[]`: `f1.f1` deep link, `f2.f1` phone, `f2.f2` E.164, `f3` operator |
| `internet-package/payment/recent/phone/list` | same | service URI `.../internet-package` | same |
| `bill/favorite/list` | `BillListFavoritesRequest/Response` | service URI `.../bill` | recorded as empty; layout **unknown** |
| `general/banner/list` | `GeneralListBannersRequest/Response` | `f3 { f2: 1 }` | `f3[]`: `f3.f1` link, `f5` name |
| `general/onboarding-slides/list` | `GeneralListOnboardingSlidesRequest/Response` | none | recorded as empty; layout **unknown** |
| `general/banks/list` | `GeneralListBanksRequest/Response` | none | `f2[]`: `f1.f1` bank code, `f1.f15` name, `f2[]` card number prefixes (inferred from values), `f3[]` codes of **unknown** meaning, `f7`..`f10` ranges `{ f1 min, f2 max, f4.f1 currency }` of **unknown** meaning |
| `junior/children/list` | `JuniorChildrenListRequest/Response` | none | recorded as empty; layout **unknown** |
| `cashback/category/list` | `CashbackCategoryListRequest/Response` | none | `f3[]`: `f2.f1` title |
| `cashback/vendor/list` | `CashbackVendorListRequest/Response` | none | `f2.f1` total (inferred), `f3[]`: `f1` id, `f2.f1` name, `f4.f2.f15` cashback label, `f7` branch (`f1` id, `f2` name, `f5.f2.f15` address, `f5.f2.f3` city, `f7.f1` notice) |
| `cheque/registry/list` | `ChequeRegistryListRequest/Response` | none | recorded with header and `f2 { f1, f2 }` only; layout **unknown** |
| `contact/recent/list` | `ContactRecentListRequest/Response` | none | same shape as recent transfer accounts |
| `identities/` | JSON | body `{"identifier": username, "traits": [{trait_key, trait_value}...]}` with `user_username`, `device_platform_os = WEB`, `device_platform_version = 17.5`; signed, `content-type: application/json` | JSON `{ "flags": [...], "traits": [...] }` |
| `payment/one-click/device/register` | `OneClickPaymentRegisterDeviceRequest/Response` | app+profile, `f2` device id bytes, `f3` a new SPKI | defined in the reference API layer but never called; the generated private key is discarded; no recorded response. **Not implemented** by BluPy. |

### 5.7 Raw escape hatch

The reference server exposes `GET /raw/{path}?req=&resp=`: it sends the app
block with profile block and nothing else, prefixing the type names with the
service namespace (so passing a fully qualified name there doubles the prefix).
The reference CLI `call` sends a caller-supplied base64 body with the given
type names as-is. BluPy accepts short or fully qualified type names.

---

## 6. Error handling in the reference

* Any non-2xx gateway answer becomes an error carrying status, raw body and
  path. Gateway error bodies are JSON such as
  `{"code":500,"message":"لطفا چند دقیقه دیگر مجدد تلاش کنید"}`.
* 401 on an authenticated call: one renewal and one retry.
* Renewal without a token: "device is no longer trusted".
* Transfer creation failures map to `ok:false` with the bank message; no
  receipt and no lookup result maps to `ok:null`.
* No automatic retry of any call besides the 401 renewal.

---

## 7. Configuration in the reference

| env var | meaning |
| --- | --- |
| `BLU_PROXY` | HTTP or SOCKS5 proxy exiting in Iran, `socks5h://` preferred |
| `BLU_DATA_DIR` | session directory (default `./data`) |
| `BLU_API_KEY`, `PORT` | reference HTTP server only (not applicable to an SDK) |
| `BLU_API_URL` | reference Python client: server URL |
| `BLU_USER`, `BLU_PASS`, `BLU_BASE` | reference example scripts only |

Session file: `data/sessions.json` (mode 0600), one slot per username plus a
"current" pointer; stores device id, ECDH private key, secret, kid, token,
expiry, username, **password**, selected profile, pending OTP challenge.

---

## 8. What the reference Python package delegates

The reference `python/bluapi` package contains no protocol code. Every method
is a `urllib` call to the Node server on `http://127.0.0.1:8088` (or
`BLU_API_URL`), so key exchange, signing, protobuf, sessions, renewal, transfer
method selection and outcome classification all live in Node. BluPy implements
all of it natively in Python.

---

## 9. Unknowns (not implemented as if known)

* Meaning of the OTP verify constant `119`.
* Exact token location in the OTP verify response (BluPy searches like the reference).
* Response header `f1` semantics.
* Layouts of: processed cards, hashtags, bill favorites, onboarding slides,
  junior children, cheques, scheduled transfers, transfer cancel,
  payment-link receipt, profile switch. BluPy returns these as raw messages.
* The two-step `transfer/init` + `submit` flow.
* Whether the profile block's account number must be real on the bootstrap
  deposit-list call.
* Meaning of bank list `f3` and `f7`..`f10`, transfer method `f2`, `f3`, `f8`.
* How the gateway treats the duplicated `f2` in payment-link validate.
* One-click device registration semantics.
