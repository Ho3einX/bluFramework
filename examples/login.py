"""Log in once; finish with the SMS code on a fresh device.

BLU_PROXY=socks5h://127.0.0.1:1080 python examples/login.py <username>
"""

from __future__ import annotations

import getpass
import sys

from blupy import Blu


def main(username: str) -> None:
    """Log in and store the session for later scripts."""
    with Blu() as blu:
        result = blu.auth.login(username, getpass.getpass("password: "))
        if result.otp_required:
            blu.auth.verify_otp(input("SMS code: ").strip())
        status = blu.auth.status()
        print(f"logged in as {status.username}; token valid for {status.expires_in:.0f}s")


if __name__ == "__main__":
    main(sys.argv[1])
