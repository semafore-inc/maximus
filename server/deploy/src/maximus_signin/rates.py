"""Counts how often something happens, for each address and for all together."""

from __future__ import annotations

import ipaddress
from collections import deque


class Rate:
    """At most ``each`` times a minute for one address, and ``all_together`` for all."""

    def __init__(self, each: int, all_together: int) -> None:
        self._each = each
        self._all = all_together
        self._seen: deque[tuple[float, str]] = deque()  # never more than ``all_together``

    def allows(self, address: str, now: float) -> bool:
        """Whether it may happen once more now. If so, it is counted."""
        while self._seen and self._seen[0][0] <= now - 60:
            self._seen.popleft()
        whose = _whose(address)
        if len(self._seen) >= self._all or sum(one == whose for _, one in self._seen) >= self._each:
            return False
        self._seen.append((now, whose))
        return True


def _whose(address: str) -> str:
    """One household has 2^64 addresses of the newer kind, so only the first half of these counts."""
    try:
        found = ipaddress.ip_address(address)
    except ValueError:
        return address
    return str(ipaddress.ip_network((found, 64), strict=False)) if found.version == 6 else address
