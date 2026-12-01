"""Print the available balance and every deposit on the party."""

from __future__ import annotations

from blupy import Blu


def main() -> None:
    """Show the summed balance and each account (personal and business)."""
    with Blu() as blu:
        summary = blu.account.balance()
        print(f"available: {summary.total:,} {summary.currency}")
        for deposit in blu.account.accounts():
            print(repr(deposit.number), deposit.type_label, deposit.available)


if __name__ == "__main__":
    main()
