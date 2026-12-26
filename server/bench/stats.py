"""How sure a small number of tries makes us."""

from __future__ import annotations

import math

_Z = 1.96  # for 95 %


def between(hits: float, tries: float) -> tuple[float, float] | None:
    """The range that holds the true share 95 times out of 100 (Wilson). ``None`` without a try.

    It takes the tries for independent. Rounds of the same case are not quite, so the truth is a little wider.
    """
    if tries <= 0:
        return None
    share, z2 = hits / tries, _Z * _Z
    middle = (share + z2 / (2 * tries)) / (1 + z2 / tries)
    reach = _Z * math.sqrt(share * (1 - share) / tries + z2 / (4 * tries * tries)) / (1 + z2 / tries)
    return round(max(0.0, middle - reach), 4), round(min(1.0, middle + reach), 4)
