"""Every gateway route BluPy knows, as data.

A :class:`Route` names the path, the protobuf message types for the
``content-type`` header, the API version, and whether the call only reads
(``idempotent``) and may therefore be retried on transient failures.
"""

from __future__ import annotations

from dataclasses import dataclass

from .blocks import qualified_type


@dataclass(frozen=True)
class Route:
    """One gateway route."""

    path: str
    request_type: str | None
    response_type: str | None
    version: str = "v0"
    idempotent: bool = True
    signed: bool = True
    json: bool = False

    @property
    def content_type(self) -> str:
        """The ``content-type`` header value for this route."""
        if self.json:
            return "application/json"
        if self.request_type and self.response_type:
            return (
                f'application/x-protobuf;reqMsg="{qualified_type(self.request_type)}"; '
                f'respMsg="{qualified_type(self.response_type)}";'
            )
        return "application/x-protobuf"


def _r(path: str, name: str, *, version: str = "v0", write: bool = False) -> Route:
    return Route(path, f"{name}Request", f"{name}Response", version=version, idempotent=not write)


KEY_EXCHANGE = Route(
    "session/key-exchange",
    "SessionKeyExchangeRequest",
    "SessionKeyExchangeResponse",
    idempotent=False,
    signed=False,
)
LOGIN = Route(
    "session/login", "SessionLoginRequest", "SessionLoginResponse", idempotent=False, signed=False
)
OTP_VERIFY = Route(
    "user/otp/verify", "UserOTPVerifyRequest", "UserOTPVerifyResponse", idempotent=False
)

PROFILE_GET = _r("user/profile/get", "UserGetProfile")
PROFILE_LIST = _r("account-profile/profile/list", "AccountProfileList")
PROFILE_SWITCH = _r("account-profile/profile/switch", "AccountProfileSwitch")
DEPOSIT_LIST = Route("account/deposit/list/all", "AccountListAllRequest", "AccountListAllResponse")
OWNER_GET = _r("account/owner/get", "AccountGetOwner")

RECENT_CARDS = _r("deposit-fund/recent-card/list", "DepositFundListRecentCards")
CARD_LIST = _r("account/card/list/all", "CardListAll")
CARD_PROCESSED = _r("account/card/list/processed", "AccountCardListProcessed", version="v1")
CARD_OTP = Route(
    "account/card/otp/generate",
    "CardGenerateOTPRequest",
    "CardGenerateOTPResponse",
    version="v1",
    idempotent=False,
)

TRANSACTION_LIST = _r("account/transaction/list/all", "AccountTransactionListAll")
MERCHANT_CATEGORIES = _r(
    "account/transaction/merchant-categories/list", "TransactionListMerchantCategories"
)
HASHTAGS = Route("account/transaction/hashtag/list", "ListHashtagRequest", "ListHashtagResponse")

PAYMENT_LINK_LIST = _r("payment-link/list", "PaymentLinkList", version="v1")
PAYMENT_LINK_CREATE = _r("payment-link/create", "PaymentLinkCreate", write=True)
PAYMENT_LINK_VALIDATE = _r("payment-link/validate", "PaymentLinkValidate")
PAYMENT_LINK_RECEIPT = Route(
    "payment-link/receipt", "PaymentLinkGetReceiptRequest", "PaymentLinkGetReceiptResponse"
)

TRANSFER_RECENT = _r("transfer/user-accounts/list/recent", "TransferListRecentUserAccounts")
TRANSFER_METHODS = _r("transfer/methods/list/available", "TransferListAvailableMethods")
TRANSFER_CREATE = _r("transfer/create", "TransferCreate", write=True)
TRANSFER_GET = _r("transfer/get", "TransferGet")
TRANSFER_CANCEL = _r("transfer/cancel", "TransferCancel", write=True)
TRANSFER_SCHEDULED = Route(
    "transfer/scheduled/contract/list/all", "ContractListAllRequest", "ContractListAllResponse"
)

CASHBACK_CATEGORIES = _r("cashback/category/list", "CashbackCategoryList")
CASHBACK_VENDORS = _r("cashback/vendor/list", "CashbackVendorList")
CHEQUES = _r("cheque/registry/list", "ChequeRegistryList")
CONTACTS = _r("contact/recent/list", "ContactRecentList")

CHARGE_RECENT = Route(
    "mobile-charge/payment/recent/phone/list",
    "PaymentListRecentPhonesRequest",
    "PaymentListRecentPhonesResponse",
)
INTERNET_RECENT = Route(
    "internet-package/payment/recent/phone/list",
    "PaymentListRecentPhonesRequest",
    "PaymentListRecentPhonesResponse",
)
BILL_FAVORITES = Route(
    "bill/favorite/list", "BillListFavoritesRequest", "BillListFavoritesResponse"
)

BANNERS = _r("general/banner/list", "GeneralListBanners")
ONBOARDING = _r("general/onboarding-slides/list", "GeneralListOnboardingSlides")
BANKS = _r("general/banks/list", "GeneralListBanks")
JUNIOR = _r("junior/children/list", "JuniorChildrenList")
IDENTITIES = Route("identities/", None, None, json=True)

ALL_ROUTES: tuple[Route, ...] = (
    KEY_EXCHANGE,
    LOGIN,
    OTP_VERIFY,
    PROFILE_GET,
    PROFILE_LIST,
    PROFILE_SWITCH,
    DEPOSIT_LIST,
    OWNER_GET,
    RECENT_CARDS,
    CARD_LIST,
    CARD_PROCESSED,
    CARD_OTP,
    TRANSACTION_LIST,
    MERCHANT_CATEGORIES,
    HASHTAGS,
    PAYMENT_LINK_LIST,
    PAYMENT_LINK_CREATE,
    PAYMENT_LINK_VALIDATE,
    PAYMENT_LINK_RECEIPT,
    TRANSFER_RECENT,
    TRANSFER_METHODS,
    TRANSFER_CREATE,
    TRANSFER_GET,
    TRANSFER_CANCEL,
    TRANSFER_SCHEDULED,
    CASHBACK_CATEGORIES,
    CASHBACK_VENDORS,
    CHEQUES,
    CONTACTS,
    CHARGE_RECENT,
    INTERNET_RECENT,
    BILL_FAVORITES,
    BANNERS,
    ONBOARDING,
    BANKS,
    JUNIOR,
    IDENTITIES,
)
