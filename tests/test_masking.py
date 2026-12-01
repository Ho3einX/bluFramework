"""Masking of sensitive numbers."""

from __future__ import annotations

import json

from blupy.utils.masking import (
    AccountNumber,
    CardNumber,
    Iban,
    PhoneNumber,
    mask_card,
    mask_text,
    to_ascii_digits,
)
from blupy.utils.serialize import to_jsonable


def test_masked_reprs_keep_value() -> None:
    card = CardNumber("6104335551234567")
    assert repr(card) == "'610433******4567'"
    assert str(card) == "6104335551234567"
    assert card == "6104335551234567"
    assert repr(AccountNumber("611828001111111101")) == "'**************1101'"
    assert repr(Iban("IR000560611828001111111101")) == "'IR00******************1101'"
    assert repr(PhoneNumber("09121112233")) == "'*******2233'"
    assert json.dumps(to_jsonable({"c": card})) == '{"c": "6104335551234567"}'


def test_persian_digits() -> None:
    assert to_ascii_digits("۶۱۰۴") == "6104"
    assert mask_card("۶۱۰۴ ۳۳۵۵ ۵۱۲۳ ۴۵۶۷") == "610433******4567"


def test_mask_text() -> None:
    assert mask_text("card 6104-3355-5123-4567 ok") == "card 610433******4567 ok"
    assert mask_text("amount 1000") == "amount 1000"
