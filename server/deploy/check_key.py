#!/usr/bin/env python3
"""Looks whether a new key of a hosted service is good for the app, before you store it.

    python3 server/deploy/check_key.py --usd-per-day 5

It asks for the key and shows nothing of it. It reads what the key and the account may still spend, and asks no model,
so it costs nothing. Do it before a deployment: on the platform, nobody can read what the server says about that.

Uses nothing but the standard library. The key is not stored, and goes only to the service.
"""

from __future__ import annotations

import argparse
import getpass
import http.client
import json
import math
import re
import sys
import urllib.error
import urllib.request
from typing import Any

URL = "https://openrouter.ai/api/v1"
NO_LIMIT = "The key has no credit limit that never resets, so the server would ask the model nothing. Set one there."
WANTED = (
    "The key has no credit limit that never resets. Only the limits of the server and the credit of the account hold."
)
UNKNOWN = "The service does not tell this key what the account has left. Look at its website before you deploy."


class Refused(Exception):
    """The service does not say what was asked."""

    def __init__(self, why: str, status: int = 0) -> None:
        super().__init__(why)
        self.status = status


class _StayHere(urllib.request.HTTPRedirectHandler):
    """The key would go to the new address too."""

    def redirect_request(self, *_: Any) -> None:
        """Follows nothing."""


def ask(path: str, key: str) -> dict[str, Any]:
    """What the service says there about the key or the account."""
    request = urllib.request.Request(f"{URL}{path}", headers={"Authorization": f"Bearer {key}"})  # noqa: S310
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}), _StayHere)
    try:
        with direct.open(request, timeout=15) as answer:
            content = json.loads(answer.read(1_000_000))
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 401:
            raise Refused("The service does not accept the key.", 401) from None
        raise Refused(f"The service answered {error.code}.", error.code) from None
    except (OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", error)
        raise Refused(f"The service could not be reached: {type(reason).__name__}.") from None
    except ValueError:
        raise Refused("The service sent something unreadable.") from None
    data = content.get("data") if isinstance(content, dict) else None
    return data if isinstance(data, dict) else {}


def _amount(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) else None
    except OverflowError:
        return None


def compared(who: str, left: float, day: float) -> bool:
    """Says what is left, and whether that is enough for a day."""
    said = f"The {who} has {math.floor(max(0.0, left) * 100) / 100:.2f} USD left."
    if left >= day:
        print(said)
        return True
    print(f"{said} That is less than the {day:.2f} USD that the app may spend in a day.")
    return False


def check(key: str, day: float, *, needs_limit: bool = True) -> int:
    """0 if nothing speaks against this key."""
    about = ask("/key", key)
    left = _amount(about.get("limit_remaining"))
    if not about:
        raise Refused("The service did not say anything about the key.")
    limited = _amount(about.get("limit")) is not None
    if not limited or about.get("limit_reset", "unknown") is not None:
        print(NO_LIMIT if needs_limit else WANTED)
        if needs_limit:
            return 1
    if left is None and (limited or needs_limit):
        raise Refused("The service did not say what the key has left.")
    enough = left is None or compared("key", left, day)
    try:
        account = ask("/credits", key)
    except Refused as refused:
        if refused.status not in (401, 403):  # it has just accepted this key, so it only may not see that
            raise
        account = {}
    bought, used = _amount(account.get("total_credits")), _amount(account.get("total_usage"))
    if bought is None or used is None:
        print(UNKNOWN)
        return 0 if enough else 1
    if not compared("account", bought - used, day) or not enough:
        return 1
    print("Good. Now you can store it.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--usd-per-day", type=float, default=5, help="as for release.py (default: 5)")
    parser.add_argument("--key-without-limit", action="store_true", help="as for release.py")
    args = parser.parse_args(argv)
    if not 0 < args.usd_per_day <= 1000:
        parser.error("--usd-per-day is above 0 and at most 1000")
    prompt = "The key of the service (nothing is shown while you paste it): "
    try:
        key = (getpass.getpass(prompt) if sys.stdin.isatty() else sys.stdin.readline()).strip()
        if not re.fullmatch("[!-~]{1,500}", key):
            raise Refused("That does not look like a key.")
        return check(key, args.usd_per_day, needs_limit=not args.key_without_limit)
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 1
    except (EOFError, KeyboardInterrupt):  # instead of a key
        return 130


if __name__ == "__main__":
    sys.exit(main())
