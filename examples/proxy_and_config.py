"""Configure a proxy, timeouts and session storage explicitly."""

from __future__ import annotations

from blupy import Blu, BluConfig


def main() -> None:
    """Keyword settings override environment variables and config files."""
    config = BluConfig.load(
        proxy="socks5h://127.0.0.1:1080",
        timeout=20,
        max_retries=2,
    )
    with Blu(config=config, account="personal") as blu:
        print(blu.auth.status())


if __name__ == "__main__":
    main()
