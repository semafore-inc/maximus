"""How much later an answer comes because of what stands in front of the live server."""

from __future__ import annotations

import asyncio
import os
import statistics
import time
from collections.abc import Mapping, Sequence

from .device import PICTURE, Device

#: About what a screen takes as a compressed picture. The runtime takes one a second, of 256 KiB at most.
LARGE = PICTURE + os.urandom(200 * 1024)
EVERY = 1.1


async def measure(ways: Mapping[str, Device], rounds: int) -> dict[str, list[tuple[float, float]]]:
    """For each way in, the milliseconds from typed words to the first answer: alone, and behind a picture.

    The ways take turns within each second, so that whatever else this computer does falls on all of them alike.
    """
    found: dict[str, list[tuple[float, float]]] = {name: [] for name in ways}
    for number in range(rounds + 2):
        began = time.perf_counter()
        order = list(ways)
        shift = number % len(order)
        for name in order[shift:] + order[:shift]:
            alone = await _answer(ways[name], None)
            behind = await _answer(ways[name], LARGE)
            if number >= 2:  # the first ones warm up
                found[name].append((alone, behind))
        await asyncio.sleep(max(0, began + EVERY - time.perf_counter()))
    return found


async def _answer(device: Device, picture: bytes | None) -> float:
    sent = time.perf_counter()
    if picture is not None:
        device.show(picture)
    device.type("again")
    return (await device.task("listening") - sent) * 1000


def middle_and_late(values: Sequence[float]) -> str:
    """The median and the 95th percentile."""
    late = statistics.quantiles(values, n=20, method="inclusive")[-1]
    return f"{statistics.median(values):6.2f} {late:6.2f}"


def report(found: Mapping[str, list[tuple[float, float]]]) -> list[str]:
    """A table, in milliseconds."""
    lines = [f"{'':28}{'words alone':>14}{'behind 200 KB':>16}", f"{'':28}{'p50    p95':>14}{'p50    p95':>16}"]
    for name, pairs in found.items():
        alone, behind = zip(*pairs, strict=True)
        lines.append(f"{name:28}{middle_and_late(alone):>14}{middle_and_late(behind):>16}")
    first, *others = found.items()
    for name, pairs in others:
        added = [statistics.median(p[i] for p in pairs) - statistics.median(p[i] for p in first[1]) for i in (0, 1)]
        lines.append(f"{'added: ' + name:28}{added[0]:>+7.2f}{'':7}{added[1]:>+9.2f}")
    return lines
