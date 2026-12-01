"""Fetch the dynamic second password (رمز دوم پویا) for your first card."""

from __future__ import annotations

from blupy import Blu


def main() -> None:
    """Generate a one-time code right before paying."""
    with Blu() as blu:
        card = next(c for c in blu.cards.list() if c.pan)
        otp = blu.cards.otp(str(card.pan))
        print(f"code {otp.code}, valid for {otp.expires_in}s")


if __name__ == "__main__":
    main()
