"""How long a hosted model takes for each step of a long task, in real time: ``python -m bench.pace``.

:mod:`bench.hosted` says how well a model does, on a clock that stands still. This says how fast it is. Each
way of asking plays the same made-up tasks, one step after another as the server does, so that the service
knows the beginning of every question from the one before. The ways take turns: a slow minute hits all.

The key is read from the standard input or the environment. All runs with one ``--out`` share one limit.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import secrets
import statistics
import sys
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation, Part, Picture
from maximus_server.lean import lean
from maximus_server.models.places import _line, _to_thousandths, in_pixels, size_of
from maximus_server.prompt import ACTION_PROMPT, quoted

from .hosted import FREE, KEY, Purse, Route, Service, Stopped, _cost, _most, body_of
from .looks import LOOKS
from .points import TARGETS, Target, _click
from .world import Item, draw

MODEL = "thinkingmachines/inkling-2-small"
MAX_TOKENS = 600
THINK_TOKENS = (
    1000  #: Set aside for each question. The most that a short answer of this model used was 1,431.
)
LEAVE = 1.0  #: USD that a test leaves in the account.
APART = 37  #: Between the controls of two steps, so that the screens differ.


@dataclass(frozen=True)
class Way:
    """One way of asking. ``newest`` pictures are kept besides the first one, or all of them."""

    name: str
    provider: str
    newest: int | None = None
    first: bool = True
    most: int | None = None  #: So many may gather before all but the ``newest`` go.
    width: int = 0  #: Pictures are made this wide. 0 leaves them as they are.

    def talk(self, whole: Conversation) -> Conversation:
        """The question as this way asks it."""
        return (
            whole
            if self.newest is None
            else lean(whole, first=self.first, newest=self.newest, most=self.most)
        )


@dataclass(frozen=True)
class Step:
    """One answer. Times are in milliseconds from asking."""

    way: str
    task: int
    step: int
    target: str
    hit: bool = False
    first_ms: float = 0
    line_ms: float = 0  #: Until the first step could be sent.
    end_ms: float = 0
    read: int = 0
    known: int = 0
    wrote: int = 0
    thought: int = 0
    cost: float = 0
    error: str = ""
    text: str = ""  #: The answer. The screens are made up, so nobody's own words are in it.


class Live(Service):
    """Asks once and takes the time. Nothing is asked again, because that would hide a slow answer."""

    def leave(self, usd: float, *, limit: float) -> None:
        """Stops, unless ``usd`` are left in the account after spending ``limit``. Others use it too."""
        about = self._get("/credits")
        try:
            left = float(about["total_credits"]) - float(about["total_usage"])
        except (KeyError, TypeError, ValueError):
            raise Stopped("the service does not say what is left in the account") from None
        if left < limit + usd:
            raise Stopped(f"the account has {left:.2f} USD left, too little for a test")

    def timed(self, route: Route, talk: Conversation, max_tokens: int = MAX_TOKENS) -> dict[str, Any]:
        """The times, the text and what the service says about it."""
        room = max_tokens + (THINK_TOKENS if route.thinks else 0)
        body = {**body_of(route, talk, room), "stream": True, "usage": {"include": True}}
        most = _most(route, talk, room)
        self.purse.set_aside(most)
        cost, began = most, time.monotonic()
        try:
            with self._http.stream("POST", "chat/completions", json=body) as response:
                if response.status_code != 200:
                    cost = 0.0 if response.status_code in FREE else most
                    return {"error": str(response.status_code)}
                found = _listen(response.iter_lines(), began)
            cost = _cost(found, most)
            return {**found, "cost": cost}
        except httpx.HTTPError as error:
            return {"error": type(error).__name__}
        finally:
            self.purse.settle(most, cost)


def _listen(lines: Iterable[str], began: float) -> dict[str, Any]:
    usage: Mapping[str, Any] = {}
    text, first, line = "", None, None
    for event in _events(lines):
        usage = event.get("usage") or usage
        if event.get("error"):
            return {"error": "in the answer", "usage": usage}
        piece = ((event.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
        now = (time.monotonic() - began) * 1000
        text += piece
        first = now if first is None and piece else first
        if line is None and "\n" in text.lstrip("\n"):
            line = now
    end = (time.monotonic() - began) * 1000
    return {"text": text, "first_ms": first or end, "line_ms": line or end, "end_ms": end, "usage": usage}


def _events(lines: Iterable[str]) -> Iterator[Mapping[str, Any]]:
    for line in lines:
        if line.startswith("data:") and line[5:].strip() != "[DONE]":
            yield json.loads(line[5:])


def made_up(count: int, steps: int, mark: str) -> list[list[tuple[Target, tuple[Part, ...]]]]:
    """Made-up tasks: in each step, the person asks for one control on a new screen of the same size."""
    made = []
    for task in range(count):
        mine = [t for t in TARGETS if t.name.startswith(f"{task % len(LOOKS)}/")]
        chosen = [mine[(task * 11 + step * APART) % len(mine)] for step in range(steps)]
        made.append([(t, _question(t, n, f"{mark}/{task}/{n}")) for n, t in enumerate(chosen, 1)])
    return made


def _question(target: Target, number: int, mark: str) -> tuple[Part, ...]:
    picture = Picture(number, "image/png", draw(target.app, target.state, mark))
    before = (f"a{number - 1} done",) if number > 1 else ()
    names = Controls(number, tuple(Control(i.label, i.role, *i.center) for i in _controls(target)))
    return (*before, f"typed: {quoted(f'click {target.item.label}')}", f"picture {number}:", picture, names)


def _controls(target: Target) -> list[Item]:
    return [i for i in target.app.view(target.state) if i.role != "text"]


@lru_cache(maxsize=512)
def _resized(data: bytes, width: int) -> bytes:
    image = Image.open(io.BytesIO(data)).convert("RGB")
    out = io.BytesIO()
    image.resize((width, round(image.height * width / image.width)), Image.Resampling.LANCZOS).save(
        out, "JPEG", quality=80
    )
    return out.getvalue()


def _sized(talk: Conversation, width: int) -> Conversation:
    if not width:
        return talk

    def part(p: Part) -> Part:
        return Picture(p.number, "image/jpeg", _resized(p.data, width)) if isinstance(p, Picture) else p

    return Conversation(tuple(replace(m, parts=tuple(map(part, m.parts))) for m in talk.messages))


def ask(
    service: Live, route: Route, way: Way, talk: Conversation, target: Target, where: tuple[int, int]
) -> Step:
    """One step of a task."""
    short = _sized(way.talk(talk), way.width)
    newest = next(p for p in reversed(short.messages[-1].parts) if isinstance(p, Picture))
    width, height = size_of(newest.data) or (1000, 1000)
    found = service.timed(route, in_pixels(short, width, height))
    usage = found.get("usage") or {}
    lines = [_line(line, _to_thousandths(width, height)) for line in found.get("text", "").split("\n")]
    click = next(filter(None, map(_click, filter(None, lines))), None)
    return Step(
        way.name, *where, target.name,
        hit=click is not None and target.item.holds(click.x or 0, click.y or 0),
        **{k: round(found.get(k, 0), 1) for k in ("first_ms", "line_ms", "end_ms")},
        read=usage.get("prompt_tokens") or 0,
        known=(usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0,
        wrote=usage.get("completion_tokens") or 0,
        thought=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0,
        cost=found.get("cost", 0), error=found.get("error", ""), text="\n".join(lines)[:300],
    )  # fmt: skip


def play(
    service: Live,
    ways: Sequence[Way],
    keep: Callable[[Step], None],
    *,
    tasks: int,
    steps: int,
    mark: str = "",
) -> None:
    """Every way does the same tasks. All see the right answers of the steps before, also after a miss."""
    routes = {provider: service.route(MODEL, provider) for provider in {w.provider for w in ways}}
    mark = mark or secrets.token_hex(4)
    out: set[str] = set()
    for number in range(tasks):
        # Each way has its own screens, equal to the eye, so that none profits from what another has asked.
        plans = {w.name: made_up(tasks, steps, f"{mark}/{w.name}")[number] for w in ways}
        talks = {w.name: Conversation().add("system", ACTION_PROMPT) for w in ways}
        for step in range(steps):
            turn = (number + step) % len(ways)
            for way in (*ways[turn:], *ways[:turn]):
                if way.name in out:
                    continue
                target, parts = plans[way.name][step]
                talk = talks[way.name].add("user", *parts)
                result = ask(service, routes[way.provider], way, talk, target, (number, step + 1))
                keep(result)
                if result.error.isdigit():
                    out.add(way.name)
                x, y = target.item.center
                talks[way.name] = talk.add(
                    "assistant", f"click {x} {y} {target.item.role} {quoted(target.item.label)}\ndone"
                )


def _share(values: Iterable[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))] if ordered else 0


def _middle(values: Iterable[float]) -> float:
    return statistics.median([*values] or [0])


def table(steps: Iterable[Step]) -> str:
    """One line for each way."""
    kept = list(steps)
    lines = [
        "| Way | Answers | Right | First step p50 | p95 | after step 8 p50 "
        "| Known | New | Thought | USD each | Errors |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in dict.fromkeys(s.way for s in kept):
        mine = [s for s in kept if s.way == name]
        good = [s for s in mine if not s.error]
        times, late = [s.line_ms for s in good], [s.line_ms for s in good if s.step > 8]
        waits = (_share(times, 0.5), _share(times, 0.95), _share(late, 0.5))
        tokens = (_middle(s.known for s in good), _middle(s.read - s.known for s in good))
        numbers = (*waits, *tokens, _middle(s.thought for s in good))
        each = sum(s.cost for s in good) / max(1, len(good))
        cells = (name, len(good), sum(s.hit for s in good), *(f"{n:.0f}" for n in numbers), f"{each:.5f}")
        lines.append(f"| {' | '.join(map(str, cells))} | {len(mine) - len(good)} |")
    return "\n".join(lines)


def way_from(text: str) -> Way:
    """``name=provider``, ``name=provider,newest=1,most=5,first=no,width=960``."""
    name, _, rest = text.partition("=")
    provider, *more = rest.split(",")
    given = dict(part.split("=", 1) for part in more)
    return Way(
        name,
        provider,
        newest=int(given["newest"]) if "newest" in given else None,
        first=given.get("first") != "no",
        most=int(given["most"]) if "most" in given else None,
        width=int(given.get("width", 0)),
    )


def main(arguments: Sequence[str] | None = None) -> int:
    """See the top of this file."""
    parser = argparse.ArgumentParser(prog="python -m bench.pace")
    parser.add_argument("--way", action="append", type=way_from, required=True)
    parser.add_argument("--tasks", type=int, default=1)
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--limit", type=float, required=True, help="USD, for all runs with this folder")
    parser.add_argument("--out", type=Path, required=True, help="a folder outside of this repository")
    args = parser.parse_args(arguments)
    key = os.environ.get(KEY) or sys.stdin.readline().strip()
    purse = Purse(args.limit, args.out / "purse.json")
    kept: list[Step] = []
    with purse.alone(), (args.out / "steps.jsonl").open("a", encoding="utf-8") as file:
        service = Live(key, purse)

        def keep(step: Step) -> None:
            kept.append(step)
            file.write(json.dumps(asdict(step)) + "\n")
            file.flush()

        try:
            service.leave(LEAVE, limit=max(0.0, args.limit - purse.spent))
            play(service, args.way, keep, tasks=args.tasks, steps=args.steps)
        finally:
            service.close()
            print(table(kept))
            print(f"spent in all: {purse.spent:.4f} USD")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
