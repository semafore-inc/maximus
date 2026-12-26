"""A model server of our own, asked in the same way as the hosted service: exam and old cases in one go.

The prompt, the names of the controls, the made-up times and the scores are those of a hosted run, so the
results can be put side by side. As there, the clock of the test stands still while the model works, and the
speed of a machine changes no result. How long each answer really took is noted beside it.

The server is vLLM, or anything else with an OpenAI-style address.
"""

from __future__ import annotations

import json
import math
import secrets
import signal
import sys
import threading
import time
from collections.abc import AsyncGenerator, Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import httpx

from maximus_server.conversation import Conversation, Picture
from maximus_server.lines import BadLine, parse_line
from maximus_server.models import End, ModelError, as_openai
from maximus_server.models.held import IN_PIXELS, IN_THOUSANDTHS
from maximus_server.models.profile import PIXELS, Profile, profile_from, read_profile
from maximus_server.prompt import ACTION_PROMPT, CHECK_PROMPT

from . import quality, scores, setup, speed
from .hosted import AGAIN, Answer, HostedModel, Route, Stopped
from .journal import read
from .more_cases import FULL
from .places import _line, _to_thousandths
from .setup import Unfit
from .world import HEIGHT, WIDTH, draw

TRIES = 4
TIMEOUT_S = (
    40.0  #: Without a word from the server. Short enough to stop in time when a machine is given back.
)
SHOWN = 300  #: So much of what the server says when it refuses a question.
#: The longest talks with real models had about 12. A server that takes fewer than this is refused at once.
PICTURES = 16
SETS = ("exam", "old")
#: What vLLM says about a question when it runs with ``--enable-per-request-metrics``.
SPENT = {"queue_ms": "queue_time_ms", "first_token_ms": "time_to_first_token_ms",
         "writing_ms": "generation_time_ms"}  # fmt: skip
#: For models whose file leaves some thinking on: how their chat template turns it off. By the file's name.
NO_THINKING: Mapping[str, Mapping[str, Any]] = {
    "inkling-2-small": {"chat_template_kwargs": {"reasoning_effort": "none"}},
}


@dataclass(frozen=True)
class Asked:
    """What the command changes about the way in which the model's file wants it asked."""

    request: Mapping[str, Any] = field(default_factory=dict)  #: More fields. They replace those of the file.
    no_thinking: bool = False
    held: bool = False  #: To the line format. The hosted runs could not do that, so it has to be asked for.

    def profile(self, name: str, file: Profile) -> Profile:
        """How the model is asked. ``name`` is that of its file."""
        request, room = dict(file.request), file.think_tokens
        if self.no_thinking and room:
            if name not in NO_THINKING:
                raise Unfit(f"nobody has written down how {name} stops thinking. Say it with --request")
            request, room = {**request, **NO_THINKING[name]}, 0
        told = {"request": {**request, **self.request}, "think_tokens": room, "held": self.held}
        return profile_from({**told, "temperature": file.temperature, "places": file.places})


class _Refused(Exception):
    """The server does not take this question. Another try would not help."""


class _Clock:
    """Notes when the pieces of one answer came. All in milliseconds since the question."""

    def __init__(self, conversation: Conversation, pixels: bool, clock: Callable[[], float]) -> None:
        self._clock, self._began = clock, clock()
        self._check = conversation.messages[0].text == CHECK_PROMPT
        self._convert = _to_thousandths(WIDTH, HEIGHT) if pixels else None
        self.text, self._judged = "", 0
        self._at: dict[str, float | None] = dict.fromkeys(
            ("first_token_ms", "first_line_ms", "first_step_ms")
        )

    def _note(self, what: str) -> None:
        if self._at[what] is None:
            self._at[what] = self._now()

    def _now(self) -> float:
        return round((self._clock() - self._began) * 1000, 2)

    def add(self, piece: str) -> None:
        """More of the answer. A line counts once it is whole, because nobody can act on half of one."""
        self._note("first_token_ms")
        self.text += piece
        *whole, _ = self.text.split("\n")
        self._judge(whole)

    def _judge(self, lines: list[str]) -> None:
        for line in lines[self._judged :]:
            self._judged += 1
            if self._check or not line.strip():
                continue
            try:
                found = parse_line(_line(line, self._convert) if self._convert else line)
            except BadLine:
                continue
            self._note("first_line_ms")
            if found.action is not None:
                self._note("first_step_ms")

    def end(self, engine: Mapping[str, float], *, whole: bool) -> dict[str, Any]:
        """What there is to know, at the end of the answer. Without ``whole``, its last line was cut off."""
        if whole:
            self._judge(self.text.split("\n"))
        kind = "check" if self._check else "action"
        return {"kind": kind, **self._at, "whole_ms": self._now(), "engine": dict(engine)}


class HeldModel(HostedModel):
    """The model, held to the line format, and to the form of a check."""

    def __init__(self, service: OwnService, route: Route, pattern: str) -> None:
        super().__init__(service, route)
        self._pattern = pattern

    def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        return self._say(conversation, max_tokens, self._pattern)

    def stream_matching(
        self, conversation: Conversation, *, max_tokens: int, pattern: str
    ) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.TakesPattern`."""
        return self._say(conversation, max_tokens, pattern)


class OwnService:
    """Takes the place of :class:`bench.hosted.Service`. Several threads may use it."""

    def __init__(
        self, url: str, name: str, profile: Profile, *, key: str | None = None, minutes: float = math.inf,
        transport: httpx.BaseTransport | None = None, rest: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:  # fmt: skip
        self._fixed = {**profile.request, "model": name, "temperature": 0}
        # Temperature 0, as in the hosted runs, whatever the file says.
        # What the server remembers of an earlier run with the same questions would make this one look fast.
        self._fixed |= {"cache_salt": secrets.token_hex(16)}
        self._room, self._pixels = profile.think_tokens, profile.places == PIXELS
        self.pattern = (IN_PIXELS if self._pixels else IN_THOUSANDTHS) if profile.held else None
        self._http = httpx.Client(
            timeout=httpx.Timeout(TIMEOUT_S, connect=15), transport=transport, trust_env=False,
            headers={"Authorization": f"Bearer {key}"} if key else {},
        )  # fmt: skip
        self._url = f"{url.rstrip('/')}/chat/completions"
        self._rest, self._clock = rest, clock
        self._ends = time.monotonic() + minutes * 60
        self._lock = threading.Lock()
        self.stopped = ""
        self.tried_again = 0
        self.too_long = 0  #: Questions with more pictures than the server takes.
        self.providers: frozenset[str] = frozenset({"own server"})

    def close(self) -> None:
        """Closes the connections."""
        self._http.close()

    def model(self, route: Route) -> HostedModel:
        """The model, for one play."""
        return HeldModel(self, route, self.pattern) if self.pattern else HostedModel(self, route)

    def ask(
        self, route: Route, conversation: Conversation, max_tokens: int, pattern: str | None = None
    ) -> Answer:
        """See :class:`bench.hosted.Asks`."""
        body = {
            **self._fixed, "messages": json.loads(b"".join(as_openai(conversation))),
            "max_tokens": max_tokens + self._room,
            "stream": True, "stream_options": {"include_usage": True},
            **({"structured_outputs": {"regex": pattern}} if pattern else {}),
        }  # fmt: skip
        for attempt in range(TRIES):
            if not self.stopped and time.monotonic() >= self._ends:
                self.stopped = "the time is up"
            if self.stopped:
                raise Stopped(self.stopped)
            try:
                found = self._once(body, _Clock(conversation, self._pixels, self._clock))
            except _Refused as no:
                raise self._refused(str(no), conversation.pictures) from no
            if found is not None:
                return found
            with self._lock:
                self.tried_again += 1
            if attempt + 1 < TRIES:
                self._rest(2.0**attempt)
        raise self._stop("the model server gave no answer, also after several tries")

    def _refused(self, why: str, pictures: int) -> Exception:
        """A talk that grew too long is a fault of the model, and costs it the case. All else ends the run."""
        if pictures <= PICTURES:
            return self._stop(why)
        with self._lock:
            self.too_long += 1
        return ModelError(why)

    def _stop(self, why: str) -> Stopped:
        self.stopped = self.stopped or why
        return Stopped(self.stopped)

    def _once(self, body: Mapping[str, Any], clock: _Clock) -> Answer | None:
        """An answer, or nothing when it is worth another try."""
        try:
            with self._http.stream("POST", self._url, json=body) as response:
                if response.status_code in AGAIN:
                    return None
                if response.status_code != 200:
                    said = " ".join(response.read().decode("utf-8", "replace").split())[:SHOWN]
                    raise _Refused(f"the model server answered {response.status_code}: {said}")
                return _read(response.iter_lines(), clock)
        except (httpx.HTTPError, ModelError):
            return None


def _read(lines: Iterator[str], clock: _Clock) -> Answer | None:
    """Reads the stream. Nothing if it broke off."""
    reason, thought = None, False
    usage: Mapping[str, Any] = {}
    engine: dict[str, float] = {}
    for event in _events(lines):
        usage = event.get("usage") or usage
        engine = _spent(event.get("metrics")) or engine
        for choice in event.get("choices") or []:
            delta = choice.get("delta") or {}
            thought |= bool(delta.get("reasoning") or delta.get("reasoning_content"))
            reason = choice.get("finish_reason") or reason
            if text := delta.get("content"):
                clock.add(text)
    if reason not in ("stop", "length"):
        return None  # it broke off, or the server says "abort" or "error": not the model's fault
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    read, wrote = usage.get("prompt_tokens"), usage.get("completion_tokens")
    counts = {"cached_tokens": cached, "input_tokens": read, "output_tokens": wrote}
    took = clock.end({**engine, **{k: n for k, n in counts.items() if n is not None}}, whole=reason == "stop")
    return Answer(clock.text, End(reason == "stop", read, cached, wrote, thought), "own server", took)


def _events(lines: Iterator[str]) -> Iterator[Mapping[str, Any]]:
    for line in lines:
        data = line[5:].strip() if line.startswith("data:") else ""
        if data == "[DONE]":
            return
        if not data:
            continue
        try:
            event = json.loads(data)
        except ValueError:
            raise ModelError("the model server sent something unreadable") from None
        if not isinstance(event, dict) or event.get("error"):
            raise ModelError("the model server reported an error")
        yield event


def _spent(metrics: object) -> dict[str, float]:
    if not isinstance(metrics, Mapping):
        return {}
    said = {name: metrics.get(theirs) for name, theirs in SPENT.items()}
    return {name: float(ms) for name, ms in said.items() if isinstance(ms, int | float)}


# ---- the command -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """What the command says."""

    url: str
    served: str  #: The model's name, as the server knows it.
    file: Path
    facts: Mapping[str, str]  #: ``revision``, ``precision`` and ``hardware``.
    out: Path
    asked: Asked = Asked()
    at_once: int = 1
    minutes: float = math.inf
    key: str | None = None


def main(run: Run) -> int:
    """Plays what has no result yet, exam first. 0 when everything was played, 1 when it stopped before."""
    if run.at_once < 1:
        raise Unfit("--at-once must be at least 1")
    profile = run.asked.profile(run.file.stem, read_profile(run.file))
    facts = {**run.facts, "model": run.served}
    setup.real({**facts, "server": "not asked yet"}, 1, profile, FULL)  # refused before anything is sent
    about = {
        **setup.real(
            {**facts, "server": setup.ask_server(run.url, run.served, run.key, other=True)}, 1, profile, FULL
        ),
        "name": run.file.stem, "hosted": False, "at_once": run.at_once,
        "clock": "virtual, with made-up times for the model. The times in `took` are real",
    }  # fmt: skip
    about = {k: v for k, v in about.items() if k not in ("cases", "cases_hash")}
    thinks = "as its file says" if profile.think_tokens else "none"
    route = Route(run.served, run.facts["revision"], "own server", run.facts["precision"], thinks, {})
    with closing(OwnService(run.url, run.served, profile, key=run.key, minutes=run.minutes)) as service:
        end = _play(service, route, run, profile, about)
        if service.too_long:
            print(f"{service.too_long} questions had more pictures than the server takes", file=sys.stderr)
    text = report(run.out, run.at_once, no_thinking=run.asked.no_thinking)
    print(text)
    print(f"{run.file.stem}: {end}", file=sys.stderr)
    return int(end != "done")


def _play(
    service: OwnService, route: Route, run: Run, profile: Profile, about: Mapping[str, Any]
) -> str:  # fmt: skip
    _try_out(service, route)
    end = "done"
    with stoppable():
        for name, plan in zip(SETS, (quality.exam(), quality.old()), strict=True):
            plan = replace(plan, names=1, places=profile.places, at_once=run.at_once)
            try:
                end = quality.measure(service, route, run.out / f"{name}.jsonl", plan, about=about)
            except KeyboardInterrupt:
                end = "stopped: it was told to"
            if end != "done":
                break
    return end


def _try_out(service: OwnService, route: Route) -> None:
    """One question that is not counted. It warms the server up, and shows whether it takes what will come."""
    case = FULL[0]
    pictures = (Picture(n, "image/png", draw(case.app, case.start)) for n in range(1, PICTURES + 1))
    talk = Conversation().add("system", ACTION_PROMPT).add("user", 'typed: "wait"', *pictures)
    try:
        service.ask(route, talk, 16, service.pattern)
    except Stopped as no:
        if service.stopped == "the time is up":
            return  # the run says so itself
        hint = (
            f". The server has to take {PICTURES} pictures in a question. For vLLM: "
            f"--limit-mm-per-prompt '{{\"image\": {PICTURES}}}'"
        )
        raise Unfit(f"{no}{hint if isinstance(no.__cause__, _Refused) else ''}") from None


@contextmanager
def stoppable() -> Iterator[None]:
    """Being told to stop is like Ctrl+C: what was measured is kept."""

    def stop(*_: object) -> None:
        raise KeyboardInterrupt

    # Under `nohup` a closed terminal is to be ignored, and stays so.
    wanted = [n for n in (signal.SIGTERM, signal.SIGHUP) if signal.getsignal(n) != signal.SIG_IGN]
    before = {number: signal.signal(number, stop) for number in wanted}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def report(out: Path, at_once: int, *, no_thinking: bool = False) -> str:
    """Writes ``speed.json`` and ``report.md`` from the results that there are."""
    files = [file for name in SETS if (file := out / f"{name}.jsonl").exists()]
    found = {file.stem: read(file)[1] for file in files}
    rows = [row for name, records in found.items() for row in speed.rows(name, records)]
    (out / "speed.json").write_text(json.dumps({"arm": "exam", "people": at_once, "rows": rows}), "utf-8")
    played = [f for f in files if any(kind in ("case", "live") for kind, _ in found[f.stem])]
    answers = [
        a for records in found.values() for (kind, _), said in records.items() if kind == "raw" for a in said
    ]
    thought = sum(a["thought"] for a in answers)
    parts = [
        *(scores.table([f]).replace("## ", f"## {f.stem.capitalize()} cases: ", 1) for f in played),
        f"## Speed, {at_once} at once\n\n{speed.table(rows)}\n" if rows else "Nothing was played.\n",
        f"The model thought before {thought} of {len(answers)} answers.",
        *(["**So thinking was not off.**"] if no_thinking and thought else []),
    ]
    text = "\n".join(parts) + "\n"
    (out / "report.md").write_text(text, "utf-8")
    return text
