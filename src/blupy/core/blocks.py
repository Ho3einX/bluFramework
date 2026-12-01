"""Sans-IO builders for the protobuf blocks every request shares.

These functions only produce bytes; they never touch the network. Randomness
comes from a ``rand`` callable so tests can make output deterministic.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from .config import BluConfig
from .protobuf import Writer

RandomBytes = Callable[[int], bytes]

SERVICE_NAMESPACE = "solutions.saman.bluebank.services."


@dataclass(frozen=True)
class ProfileScope:
    """Which profile and account a data call acts for.

    Attributes:
        profile_id: ``main`` for the personal profile, a UUID for the others.
        profile_type: account profile type, 1 personal, 2 personal-business,
            3 legal.
        account_number: the account number the call is scoped to; ``None``
            until it has been learned from the deposit list.
    """

    profile_id: str = "main"
    profile_type: int = 1
    account_number: str | None = None

    def __repr__(self) -> str:
        from ..utils.masking import mask_account

        acct = mask_account(self.account_number) if self.account_number else None
        return (
            f"ProfileScope(profile_id={self.profile_id!r}, type={self.profile_type}, "
            f"account={acct!r})"
        )


def device_id_bytes(device_id: str) -> bytes:
    """A device UUID as its 16 raw bytes."""
    return uuid.UUID(device_id).bytes


def version_block(config: BluConfig) -> Writer:
    """``{1: major, 2: minor, 3: patch, 4: build}``."""
    major, minor, patch, build = config.app_version
    return Writer().varint(1, major).varint(2, minor).varint(3, patch).varint(4, build)


def client_info(config: BluConfig) -> Writer:
    """Client-info block ``{1: 1, 2: 1, 3: {1: os}}``."""
    return Writer().varint(1, 1).varint(2, 1).message(3, Writer().varint(1, config.os_code))


def device_sub_block(config: BluConfig, device_id: str) -> Writer:
    """App block field 8: ``{10: 0, 998: device id, 999: version}``."""
    return (
        Writer()
        .varint(10, 0)
        .bytes(998, device_id_bytes(device_id))
        .message(999, version_block(config))
    )


def locale_block(config: BluConfig) -> Writer:
    """``{1: locale}``."""
    return Writer().text(1, config.locale)


def profile_block(config: BluConfig, scope: ProfileScope) -> Writer:
    """App block field 10, scoping a data call to one profile and account."""
    account = scope.account_number or config.bootstrap_account_number
    return (
        Writer()
        .text(1, scope.profile_id)
        .varint(2, scope.profile_type)
        .message(3, Writer().text(1, account))
        .varint(4, config.deposit_product)
    )


def app_block(
    config: BluConfig,
    device_id: str,
    scope: ProfileScope | None = None,
    rand: RandomBytes = os.urandom,
) -> bytes:
    """Field 1 of almost every request, with the profile block when ``scope`` is given."""
    inner = (
        Writer()
        .bytes(1, rand(16))
        .message(8, device_sub_block(config, device_id))
        .message(9, locale_block(config))
    )
    if scope is not None:
        inner.message(10, profile_block(config, scope))
    inner.message(11, client_info(config))
    return Writer().message(1, inner).build()


def device_block(config: BluConfig, device_id: str) -> Writer:
    """Login field 4: device identity, app version, bundle, client info, UA, locale."""
    return (
        Writer()
        .bytes(1, device_id_bytes(device_id))
        .message(2, Writer().message(1, version_block(config)).text(3, config.bundle))
        .message(3, client_info(config))
        .text(5, config.ua_family)
        .message(7, locale_block(config))
    )


def money(field_number: int, value: int | str | Decimal, currency: str = "IRR") -> bytes:
    """``{field: {1: {1: value}, 2: {1: currency}}}``."""
    amount = Writer().text(1, str(value))
    return (
        Writer()
        .message(field_number, Writer().message(1, amount).message(2, Writer().text(1, currency)))
        .build()
    )


def source_endpoint(card: str, bank: str) -> bytes:
    """Transfer source, field 3: ``{3: {1: {1: card, 2: {1: bank}}}}``."""
    card_block = Writer().text(1, card).message(2, Writer().text(1, bank))
    return Writer().message(3, Writer().message(3, Writer().message(1, card_block))).build()


def destination_endpoint(card: str, bank: str | None, formatted: str | None) -> bytes:
    """Transfer destination, field 4.

    Bank sub-fields are omitted when the bank code is unknown, and the card is
    used as the formatted form when none is given, as the reference does.
    """
    target = Writer().text(1, card)
    if bank:
        target.message(2, Writer().text(1, bank))
    block = Writer().message(2, target)
    if bank:
        block.message(14, Writer().text(1, bank))
    block.text(15, formatted or card)
    return Writer().message(4, block).build()


def payment_service(service: str) -> bytes:
    """Payment routes' service URI, two levels deep in field 3."""
    uri = f"blubank://payment-service/{service}"
    return Writer().message(3, Writer().message(3, Writer().text(1, uri))).build()


def qualified_type(name: str) -> str:
    """Prefix a short message type name with the service namespace."""
    return name if "." in name else SERVICE_NAMESPACE + name
