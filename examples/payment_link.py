"""Create a payment link on the business profile, with confirmation.

python examples/payment_link.py <amount-irr> [description]
"""

from __future__ import annotations

import sys

from blupy import Blu, Outcome


def main(amount: int, description: str | None) -> None:
    """Show the allowed range, ask, then create the link once."""
    with Blu() as blu:
        listing = blu.payment_links.list(count=5)
        for link in listing.links:
            print(link.title, link.amount, link.status_name, link.url)
        preview = blu.payment_links.prepare(amount, description)
        if input(f"create a link for {preview.amount:,} IRR? (yes) ").strip() != "yes":
            return
        result = blu.payment_links.confirm(preview)
        if result.outcome is Outcome.SUCCESS and result.link:
            print("link:", result.link.url)
        else:
            print(result.outcome.value, result.message)


if __name__ == "__main__":
    main(int(sys.argv[1]), " ".join(sys.argv[2:]) or None)
