"""Masking of card numbers, account numbers, IBANs and phone numbers.

The ``CardNumber``, ``AccountNumber``, ``Iban`` and ``PhoneNumber`` types are
``str`` subclasses: they compare, hash and print (``str()``) as the full value,
but their ``repr()`` is masked, so dataclass reprs and ``%r`` log lines never
show the whole number.
"""

from __future__ import annotations

import re

_DIGITS = re.compile(r"\d")
_PERSIAN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def to_ascii_digits(text: str) -> str:
    """Convert Persian and Arabic-Indic digits to ASCII."""
    return text.translate(_PERSIAN)


def mask_card(value: str) -> str:
    """Keep the first six and last four digits: ``610433******4567``."""
    digits = re.sub(r"\D", "", to_ascii_digits(value))
    if len(digits) < 12:
        return _mask_tail(digits, 4)
    return digits[:6] + "*" * (len(digits) - 10) + digits[-4:]


def mask_account(value: str) -> str:
    """Keep the last four characters."""
    return _mask_tail(to_ascii_digits(value).replace(" ", ""), 4)


def mask_iban(value: str) -> str:
    """Keep the country code, check digits and last four digits."""
    compact = to_ascii_digits(value).replace(" ", "").replace("-", "").upper()
    if len(compact) < 10:
        return _mask_tail(compact, 2)
    return compact[:4] + "*" * (len(compact) - 8) + compact[-4:]


def mask_phone(value: str) -> str:
    """Keep the last four digits."""
    return _mask_tail(to_ascii_digits(value), 4)


def _mask_tail(value: str, keep: int) -> str:
    if len(value) <= keep:
        return "*" * len(value)
    return "*" * (len(value) - keep) + value[-keep:]


def mask_text(text: str) -> str:
    """Mask every run of 12 or more digits inside free text (logs, messages)."""
    ascii_text = to_ascii_digits(text)

    def repl(match: re.Match[str]) -> str:
        return mask_card(match.group(0))

    return re.sub(r"(?:\d[ \-*]?){12,}\d", repl, ascii_text)


class _Sensitive(str):
    """Base for strings whose ``repr`` is masked."""

    __slots__ = ()

    def masked(self) -> str:
        """The masked form."""
        raise NotImplementedError

    def __repr__(self) -> str:
        return repr(self.masked())


class CardNumber(_Sensitive):
    """A card PAN; ``repr`` shows ``610433******4567``."""

    __slots__ = ()

    def masked(self) -> str:
        return mask_card(self)


class AccountNumber(_Sensitive):
    """An account (deposit) number; ``repr`` shows only the last four digits."""

    __slots__ = ()

    def masked(self) -> str:
        return mask_account(self)


class Iban(_Sensitive):
    """An IBAN (Sheba); ``repr`` shows ``IR00**********1101``."""

    __slots__ = ()

    def masked(self) -> str:
        return mask_iban(self)


class PhoneNumber(_Sensitive):
    """A phone number; ``repr`` shows only the last four digits."""

    __slots__ = ()

    def masked(self) -> str:
        return mask_phone(self)


def card(value: str | None) -> CardNumber | None:
    """Wrap ``value`` as :class:`CardNumber` (``None`` stays ``None``)."""
    return None if value is None else CardNumber(value)


def account(value: str | None) -> AccountNumber | None:
    """Wrap ``value`` as :class:`AccountNumber`."""
    return None if value is None else AccountNumber(value)


def iban(value: str | None) -> Iban | None:
    """Wrap ``value`` as :class:`Iban`."""
    return None if value is None else Iban(value)


def phone(value: str | None) -> PhoneNumber | None:
    """Wrap ``value`` as :class:`PhoneNumber`."""
    return None if value is None else PhoneNumber(value)


def destination(value: str) -> CardNumber | Iban:
    """A transfer target: an IBAN when it starts with ``IR``, else a card."""
    return Iban(value) if value.upper().startswith("IR") else CardNumber(value)
