"""List recent transactions and look one up by its receipt number.

python examples/transactions.py [receipt-number]
"""

from __future__ import annotations

import sys

from blupy import Blu


def main(receipt: str | None) -> None:
    """Print one page of history, then optionally search for ``receipt``."""
    with Blu() as blu:
        for row in blu.transactions.list(size=10):
            print(row.date_label, row.type_label, row.direction_label, row.amount)
        if receipt:
            found = blu.transactions.find(receipt, pages=20)
            print(found if found else f"no transaction with receipt {receipt}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
