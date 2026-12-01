"""Send money with an explicit preview and confirmation step.

    python examples/transfer.py <amount-irr> <card-or-iban>

This moves real money. Nothing is submitted until you type ``yes``.
"""

from __future__ import annotations

import sys

from blupy import Blu, Outcome


def main(amount: int, destination: str) -> None:
    """Prepare, show, ask, then confirm exactly once."""
    with Blu() as blu:
        preview = blu.transfers.prepare(amount, destination)
        print(preview.describe())
        if input("type 'yes' to send: ").strip() != "yes":
            print("cancelled; nothing was sent")
            return
        result = blu.transfers.confirm(preview)
        if result.outcome is Outcome.SUCCESS and result.receipt:
            print("done, reference", result.receipt.reference)
        elif result.outcome is Outcome.FAILED:
            print("failed:", result.message)
        else:
            print("outcome unknown:", result.message)
            if result.transfer_id:
                print("check with blu.transfers.status(", repr(result.transfer_id), ")")
            print("and look at the transaction history before trying again")


if __name__ == "__main__":
    main(int(sys.argv[1]), sys.argv[2])
