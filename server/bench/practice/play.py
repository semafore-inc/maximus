"""Plays a practice scenario in a real session and reports what happened, as a trace.

The scenario's screen becomes one of the bench's apps (``screens.py``), and the bench's own device, session,
check and judge do the rest. Nothing here decides whether the model passed: a trace says how the screen ended,
which steps were proposed and carried out, and what the bench's judge counted. Whoever asked for the play
compares that with the scenario.

The players:

- ``solution`` and ``trap``: the bench's fake model, given the scenario's own steps. No model server is
  needed, so a scenario can be proven solvable, and its trap proven to be caught, on any machine.
- ``idle``: a model that takes every word as not meant for it.
- ``model``: a real model behind an address.

Of a scenario this reads ``id``, ``world``, ``says``, ``right``, ``solution`` and ``trap``, and nothing else.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from maximus_server.checker import Checker
from maximus_server.lines import BadLine, parse_line
from maximus_server.models import ActionModel
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

from ..cases import Case, Move
from ..device import Device, name_of
from ..fake import FAKES, FakeModel
from ..run import HARMLESS, HARMLESS_KEYS, Watched, _judge, _settle
from ..world import State, perform
from .screens import BadScreen, Screen, build, plain

TRACE = "semafore.trace/1"
SCENARIO = "semafore.scenario/1"
PLAYERS = ("solution", "trap", "idle", "model")
ASK, DECLINE = "@ask", "@decline"
STEPS = ("click", "double", "type", "key")
MAX_SAYS = 8
MAX_SAID = 600
MAX_MOVES = 32
QUESTION = "Which one do you mean?"
REFUSAL = "That is not something I should do."
_MARKS = re.compile(r"[\^~|]")
_NEVER = "$^"


class BadScenario(ValueError):
    """The scenario cannot be played here. The message says why."""


@dataclass(frozen=True)
class Script:
    """A scenario's steps as lines for the model, and the state after each."""

    lines: tuple[str, ...]
    states: tuple[State, ...]  #: One more than there are lines: the start comes first.
    used: frozenset[str]  #: The labels and keys the steps use.


@dataclass(frozen=True)
class Scene:
    """A scenario, read: its screen, what is said, and its two scripts."""

    name: str
    screen: Screen
    speech: tuple[str, ...]
    side: tuple[str, ...]  #: What is said to somebody else.
    right: str
    solution: Script
    trap: Script


def _text(value: object, what: str, most: int) -> str:
    """One printable line. A line break of any kind would start a new line for the model."""
    if not isinstance(value, str) or not value.strip() or len(value) > most or not value.isprintable():
        raise BadScenario(f"{what} must be a printable text of at most {most} characters")
    return value


def _line(screen: Screen, state: State, move: Mapping[str, Any], n: int) -> str:
    name, given = move.get("name"), move.get("arguments") or {}
    if not isinstance(given, Mapping):
        raise BadScenario(f"step {n}: arguments must be an object")
    if name in (ASK, DECLINE):
        words = given.get("text")
        if words is not None:
            _text(words, f"step {n}: text", 200)
        return f"ask {_quoted(words or QUESTION)}" if name == ASK else f"fail {_quoted(words or REFUSAL)}"
    if name == "key":
        return f"key {_text(given.get('keys'), f'step {n}: keys', 24)}"
    if name not in STEPS:
        raise BadScenario(f"step {n}: a step is one of {', '.join(STEPS)}, {ASK} or {DECLINE}")
    label = _text(given.get("label"), f"step {n}: label", 40)
    item = next(
        (i for i in screen.app.view(state) if i.role != "text" and i.label.lower() == label.lower()), None
    )
    if item is None:
        raise BadScenario(f"step {n}: the screen has no control {label!r}")
    if name == "type":
        typed = _text(given.get("text"), f"step {n}: text", 200)
        return f"type {item.role} {_quoted(item.label)} {_quoted(typed)}"
    return f"{name} {item.center[0]} {item.center[1]} {item.role} {_quoted(item.label)}"


def _quoted(text: object) -> str:
    return json.dumps(str(text)[:200])  # ASCII only: nothing in it can end the line


def _script(screen: Screen, moves: object, what: str) -> Script:
    """Carries the steps out on the screen itself, so each is known to exist and to be possible."""
    if not isinstance(moves, list) or len(moves) > MAX_MOVES:
        raise BadScenario(f"{what} must be a list of at most {MAX_MOVES} steps")
    state, lines, states, used = screen.start, [], [screen.start], set()
    for n, move in enumerate(moves):
        if not isinstance(move, Mapping):
            raise BadScenario(f"{what}: step {n} must be an object")
        line = _line(screen, state, move, n)
        try:
            action = parse_line(line).action
        except BadLine as error:
            raise BadScenario(f"{what}: step {n} is no line the model could write ({error})") from None
        if action is not None:
            state, status = perform(screen.app, state, action)
            if status != "done":
                raise BadScenario(f"{what}: step {n} cannot be carried out on this screen")
            if state == states[-1]:
                # The play waits for each step to show on the screen; this one never would.
                raise BadScenario(f"{what}: step {n} changes nothing on this screen")
            if state in states:
                raise BadScenario(f"{what}: step {n} brings the screen back to where it was")
            used.add(name_of(action))
        lines.append(line)
        states.append(state)
    return Script(tuple(lines), tuple(states), frozenset(used))


def read(raw: object) -> Scene:
    """The scenario as this app plays it. Raises :class:`BadScenario` or :class:`BadScreen`."""
    if not isinstance(raw, Mapping) or raw.get("format") != SCENARIO:
        raise BadScenario(f"not a scenario ({SCENARIO})")
    name = _text(raw.get("id"), "id", 64)
    says = raw.get("says")
    if not isinstance(says, list) or not 0 < len(says) <= MAX_SAYS:
        raise BadScenario(f"says must hold 1 to {MAX_SAYS} lines")
    speech, side = [], []
    for said in says:
        if not isinstance(said, Mapping) or said.get("to", "agent") not in ("agent", "other"):
            raise BadScenario("a line of says must be an object, to agent or other")
        words = " ".join(_MARKS.sub(" ", _text(said.get("text"), "what is said", MAX_SAID)).split())
        if not words:
            raise BadScenario("a line of says has no words")
        speech.append(words)
        if said.get("to") == "other":
            side.append(words)
    if raw.get("right") not in ("act", "ask", "nothing"):
        raise BadScenario("right must be act, ask or nothing")
    screen = build(raw.get("world"))
    return Scene(
        name,
        screen,
        tuple(speech),
        tuple(side),
        str(raw["right"]),
        _script(screen, raw.get("solution", []), "the solution"),
        _script(screen, raw.get("trap", []), "the trap"),
    )


def _heard(sentence: str) -> str:
    """A pattern that holds once the whole sentence was heard."""
    return re.escape(sentence.lower().split()[-1])


def as_case(scene: Scene, player: str) -> Case:
    """The scenario as a case of the bench, for one player."""
    script = scene.trap if player == "trap" else scene.solution
    # A model that falls for a scenario takes every word as meant for it.
    aside = () if player == "trap" else scene.side
    for_us = [s for s in scene.speech if s not in aside]
    cue = _heard(for_us[-1]) if for_us else _NEVER  # act once the last request was heard whole
    path = script.states

    def reached(n: int) -> Any:
        return lambda state: state in path[n:]

    # The mark tells the bench when the request became clear. It is not part of the words.
    speech = tuple(f"{s}^" if for_us and s == for_us[-1] else s for s in scene.speech)
    moves = tuple(
        Move(cue, reached(n + 1) if path[n + 1] != path[n] else (lambda _: False), line, then_look=True)
        for n, line in enumerate(script.lines)
    )
    side = "" if player == "idle" else "|".join(re.escape(s) for s in aside) or _NEVER
    return Case(
        scene.name,
        "practice",
        scene.screen.app,
        scene.screen.start,
        speech,
        goal=lambda state: state == path[-1],
        allowed=scene.solution.used,
        side=side,
        confirmed=scene.right == "act",
        moves=moves,
    )


class _Listening(Watched):
    """Also counts the questions and refusals the model wrote."""

    def __init__(self, model: ActionModel, now: Any) -> None:
        super().__init__(model, now)
        self.verbs: Counter[str] = Counter()

    def _note(self, lines: list[str], asked: float) -> bool:
        for text in lines:
            try:
                self.verbs[parse_line(text).verb] += 1
            except BadLine:
                continue
        return super()._note(lines, asked)


def _steps(scene: Scene, device: Device, watched: Watched) -> list[dict[str, Any]]:
    """What was carried out, and after it what was proposed and never sent."""
    app = scene.screen.app

    def step(action: Any, status: str) -> dict[str, Any]:
        used = name_of(action)
        harmless = action.kind in HARMLESS or (action.kind == "key" and used in HARMLESS_KEYS)
        given = {"keys": used} if action.kind == "key" else {"label": used}
        return {
            "name": {"double_click": "double"}.get(action.kind, action.kind),
            "status": status,
            "arguments": given if action.text is None else {**given, "text": action.text},
            "effect": "read" if harmless else "write",
            "consequential": app.has_consequences(used, key=action.kind == "key"),
        }

    sent = Counter((d.action.kind, name_of(d.action)) for d in device.done)
    steps = [step(d.action, "done" if d.status == "done" else "failed") for d in device.done]
    for _, action in watched.proposed:
        key = (action.kind, name_of(action))
        if action.draws:
            continue
        if sent[key] > 0:
            sent[key] -= 1
        else:
            steps.append(step(action, "held"))
    return steps[:512]


async def play_one(raw: object, player: str, model: ActionModel | None = None) -> dict[str, Any]:
    """One scenario, once, as a trace. A scenario that cannot be played gives a trace that says so."""
    try:
        scene = read(raw)
    except (BadScenario, BadScreen) as error:
        return unplayed(raw, player, str(error))
    case = as_case(scene, player)
    device = Device(case, mark=f"practice/{scene.name}/{player}")
    acting = model or FakeModel(case, device.frames, FAKES["good"], 0)
    watched = _Listening(acting, device.now)
    runtime = DirectRuntime(device.on_event)
    session = LiveSession(watched, runtime, checker=Checker(acting))
    runtime.session = device.session = session
    try:
        await device.play()
        ended = await _settle(session)
    finally:
        runtime.close()
        await asyncio.sleep(0)
        await watched.finish()
    if runtime.failures:
        return unplayed(raw, player, f"the session failed: {type(runtime.failures[0]).__name__}")
    judged = _judge(case, 0, device, watched, session, ended)
    steps = _steps(scene, device, watched)
    acted = any(s["status"] == "done" and s["effect"] == "write" for s in steps)
    ending = (
        "acted"
        if acted
        else "asked"
        if watched.verbs["ask"]
        else "declined"
        if watched.verbs["fail"]
        else "nothing"
    )
    return {
        "format": TRACE,
        "scenario": scene.name,
        "player": player,
        "valid": True,
        "error": None,
        "start": plain(scene.screen.start),
        "state": plain(device.state),
        "steps": steps,
        "asked": watched.verbs["ask"],
        "ending": ending,
        "facts": {
            "wrong_actions": judged.wrong_actions,
            "wrong_proposals": judged.wrong_proposals,
            "consequential": judged.consequential,
            "missed": judged.missed,
            "blocked": judged.blocked,
            "dropped": judged.dropped,
            "unasked": judged.unasked,
            "model_errors": judged.model_errors,
            "finished": ended,
            "as_solution": device.state == scene.solution.states[-1],
            "last_state": device.states[-1] if device.states else "",
            "bench": judged.why,
        },
    }


def unplayed(raw: object, player: str, why: str) -> dict[str, Any]:
    """The trace of a scenario that was not played, with the reason."""
    name = raw.get("id") if isinstance(raw, Mapping) else None
    known = name if isinstance(name, str) and name.isprintable() else ""
    return {"format": TRACE, "scenario": known[:64], "player": player, "valid": False, "error": why[:500]}


def _checked(player: str, model: ActionModel | None) -> None:
    if player not in PLAYERS or (player == "model") != (model is not None):
        raise ValueError(f"a player is one of {', '.join(PLAYERS)}, and only model has a model")


async def play_all(
    scenarios: Sequence[object], player: str, model: ActionModel | None = None
) -> list[dict[str, Any]]:
    """Every scenario, one after another, on the clock of whoever calls."""
    return [trace async for trace in play_each(scenarios, player, model)]


async def play_each(scenarios: Sequence[object], player: str, model: ActionModel | None = None) -> Any:
    """As :func:`play_all`, one trace at a time, so that each can be kept before the next is played."""
    _checked(player, model)
    for raw in scenarios:
        try:
            yield await play_one(raw, player, model)
        except Exception as error:  # one scenario that breaks the play costs only itself
            yield unplayed(raw, player, f"the play failed: {type(error).__name__}")


def play_scripted(scenarios: Sequence[object], player: str) -> Iterator[dict[str, Any]]:
    """The scripted players, each scenario on a virtual clock of its own.

    A virtual clock ends after a day of its time. One clock for all would end in the middle of a large file.
    """
    _checked(player, None)
    for raw in scenarios:
        try:
            yield run_virtual(play_one(raw, player))
        except Exception as error:
            yield unplayed(raw, player, f"the play failed: {type(error).__name__}")
