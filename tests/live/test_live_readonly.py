"""Read-only checks against the real gateway.

Opt-in only: set ``BLUPY_LIVE=1`` and log in once with the ``blupy login``
command (or ``auth.login``) so a stored session exists. ``BLU_PROXY`` should
point at a proxy that exits in Iran. These tests never move money and never
create anything.
"""

from __future__ import annotations

import os

import pytest

from blupy import Blu

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("BLUPY_LIVE") != "1", reason="set BLUPY_LIVE=1 to run"),
]


@pytest.fixture(scope="module")
def blu() -> Blu:
    client = Blu(account=os.environ.get("BLUPY_LIVE_ACCOUNT"))
    yield client
    client.close()


def test_profile(blu: Blu) -> None:
    assert blu.profiles.me().username


def test_balance(blu: Blu) -> None:
    assert blu.account.balance().currency == "IRR"


def test_transactions(blu: Blu) -> None:
    assert blu.transactions.list(size=5).page == 1


def test_banks(blu: Blu) -> None:
    assert blu.banks.list()


def test_transfer_methods_are_quoted_without_sending(blu: Blu) -> None:
    recent = blu.transfers.recent()
    if not recent or not recent[0].card:
        pytest.skip("no recent destination to quote")
    methods = blu.transfers.methods(1000, str(recent[0].card), bank=recent[0].bank_code)
    assert methods
