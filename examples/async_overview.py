"""Fetch several read-only views concurrently with the async client."""

from __future__ import annotations

import asyncio

from blupy import AsyncBlu


async def main() -> None:
    """Profile, balance, cards and banks in parallel over one HTTP/2 connection."""
    async with AsyncBlu() as blu:
        profile, balance, cards, banks = await asyncio.gather(
            blu.profiles.me(),
            blu.account.balance(),
            blu.cards.list(),
            blu.banks.list(),
        )
        print(profile.full_name, balance.total, len(cards), "cards", len(banks), "banks")


if __name__ == "__main__":
    asyncio.run(main())
