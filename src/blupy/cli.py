"""A small command line front end: ``blupy <command>``.

Commands: ``login``, ``otp``, ``status``, ``logout``, ``balance``,
``accounts``, ``profiles``, ``cards``, ``transactions``, ``find``, ``raw``.
Transfers are deliberately not exposed on the command line.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from collections.abc import Sequence
from typing import Any

from . import __version__
from .exceptions import BluError
from .sync import Blu
from .utils.serialize import to_jsonable


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="blupy", description="Unofficial Blu Bank SDK CLI")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--account", help="stored session name")
    parser.add_argument("--proxy", help="proxy URL, e.g. socks5h://127.0.0.1:1080")
    sub = parser.add_subparsers(dest="command", required=True)
    login = sub.add_parser("login", help="log in (prompts for the password and OTP)")
    login.add_argument("username")
    otp = sub.add_parser("otp", help="finish a pending login with the SMS code")
    otp.add_argument("code")
    sub.add_parser("status", help="show the stored session")
    sub.add_parser("logout", help="delete the stored session")
    sub.add_parser("balance", help="available balance")
    sub.add_parser("accounts", help="every deposit on the party")
    sub.add_parser("profiles", help="account profiles")
    cards = sub.add_parser("cards", help="own cards")
    cards.add_argument("account", nargs="?")
    tx = sub.add_parser("transactions", help="transaction history")
    tx.add_argument("--account")
    tx.add_argument("--page", type=int, default=1)
    tx.add_argument("--size", type=int, default=20)
    find = sub.add_parser("find", help="find a transaction by receipt number")
    find.add_argument("receipt")
    find.add_argument("--pages", type=int, default=50)
    raw = sub.add_parser("raw", help="call a gateway route with only the app block")
    raw.add_argument("path")
    raw.add_argument("request_type")
    raw.add_argument("response_type")
    raw.add_argument("--v1", action="store_true", help="use the v1 API root")
    return parser


def _run(blu: Blu, args: argparse.Namespace) -> Any:
    command = args.command
    if command == "login":
        result = blu.auth.login(args.username, getpass.getpass("password: "))
        if result.otp_required:
            result = blu.auth.verify_otp(input("SMS code: ").strip())
        return result
    if command == "otp":
        return blu.auth.verify_otp(args.code)
    if command == "status":
        return blu.auth.status()
    if command == "logout":
        blu.auth.logout()
        return {"logged_out": True}
    if command == "balance":
        return blu.account.balance()
    if command == "accounts":
        return blu.account.accounts()
    if command == "profiles":
        return blu.profiles.list()
    if command == "cards":
        return blu.cards.list(args.account)
    if command == "transactions":
        return blu.transactions.list(args.account, page=args.page, size=args.size)
    if command == "find":
        return blu.transactions.find(args.receipt, pages=args.pages)
    if command == "raw":
        reply = blu.raw.call(
            args.path, args.request_type, args.response_type, version="v1" if args.v1 else "v0"
        )
        return reply.tree()
    raise SystemExit(f"unknown command {command}")


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point of the ``blupy`` script."""
    args = _parser().parse_args(argv)
    settings: dict[str, Any] = {}
    if args.proxy:
        settings["proxy"] = args.proxy
    try:
        with Blu(account=args.account, **settings) as blu:
            result = _run(blu, args)
    except BluError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(to_jsonable(result), ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
