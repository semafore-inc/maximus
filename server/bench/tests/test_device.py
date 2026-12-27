"""The scripted computer of the model comparison."""

from __future__ import annotations

import asyncio
from itertools import pairwise
from types import SimpleNamespace
from typing import Any, cast

import pytest

from bench.cases import CASES
from bench.device import ACT_S, Device
from maximus_server import messages as m
from maximus_server.testing.virtual import run_virtual

CHART = next(case for case in CASES if case.name == "find_button")


def _click(number: int) -> dict[str, Any]:
    where = {"x": 990, "y": 990, "target": {"label": "", "role": ""}}
    return {"id": f"a{number}", "ask": 1, "rev": 1, "kind": "click", **where}


@pytest.mark.parametrize("count", range(2, 7))
def test_steps_that_come_together_run_one_after_another(count: int) -> None:
    """As on the real device. Otherwise a later step could run before the one that it builds on."""
    ended: list[tuple[str, float]] = []

    async def scene() -> None:
        now = asyncio.get_running_loop().time
        quiet = SimpleNamespace(
            result=lambda one: ended.append((one.id, now())), control=lambda _: None, picture=lambda _: None
        )
        device = Device(CHART, cast(Any, quiet))
        device._speak_up()
        for number in range(count):
            device.on_event(m.ACTION, _click(number))
        await asyncio.sleep(1)

    run_virtual(scene())
    assert [name for name, _ in ended] == [f"a{number}" for number in range(count)]
    apart = [later - earlier for (_, earlier), (_, later) in pairwise(ended)]
    assert apart == pytest.approx([ACT_S] * (count - 1))
