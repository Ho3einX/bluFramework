"""Call a gateway route by name and inspect the undecoded reply.

    python examples/raw_call.py account/deposit/list/all \\
        AccountListAllRequest AccountListAllResponse
"""

from __future__ import annotations

import json
import sys

from blupy import Blu


def main(path: str, request_type: str, response_type: str) -> None:
    """Send the shared app block to ``path`` and print a lossy tree view."""
    with Blu() as blu:
        reply = blu.raw.call(path, request_type, response_type)
        print(json.dumps(reply.tree(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(*sys.argv[1:4])
