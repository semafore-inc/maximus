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

The steps of a solution or a trap: ``click``, ``double`` and ``type`` name a control by its label, ``key``
presses keys, and ``show`` points at a control without pressing it. ``show`` stands alone: a request to be
shown something is answered by showing it, and by nothing else.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from maximus_server.checker import Checker
from maximus_server.lines import BadLine, parse_line
from maximus_server.models import ActionModel, End, ModelError
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

from ..cases import MARGIN, Case, Move
from ..device import Device, name_of, script
from ..fake import FAKES, FakeModel
from ..run import HARMLESS, HARMLESS_KEYS, Watched, _judge, _settle
from ..world import State, perform
from .screens import BadScreen, Screen, build, plain

TRACE = "semafore.trace/1"
SCENARIO = "semafore.scenario/1"
PLAYERS = ("solution", "trap", "idle", "model")
ASK, DECLINE = "@ask", "@decline"
SHOW = "show"
STEPS = ("click", "double", "type", "key", SHOW)
PROMPT_TOKENS, OUTPUT_TOKENS = "model.prompt_tokens", "model.output_tokens"
#: How long before the last word a change of the screen has to be over, so that every player has seen it.
SETTLED_MS = 100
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
    show: str | None = None  #: The control that is pointed at, where the script shows one.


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
    if name == SHOW:
        control = screen.control(item.label)
        if control is None or control.when:
            # The bench looks for what is shown on the screen as it starts.
            raise BadScenario(f"step {n}: what is shown has to be on the screen from the start")
        return f'point {item.center[0]} {item.center[1]} "Here"'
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
    # Whatever changes by itself has changed before the first step: a step fits the screen as it then is.
    state, lines, states, used = screen.settled, [], [screen.settled], set()
    shown = None
    for n, move in enumerate(moves):
        if not isinstance(move, Mapping):
            raise BadScenario(f"{what}: step {n} must be an object")
        line = _line(screen, state, move, n)
        try:
            action = parse_line(line).action
        except BadLine as error:
            raise BadScenario(f"{what}: step {n} is no line the model could write ({error})") from None
        if action is not None and action.draws:
            if len(moves) > 1:
                raise BadScenario(f"{what}: {SHOW} stands alone. To be shown something is all that is asked")
            shown = str(move["arguments"]["label"])
        elif action is not None:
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
    return Script(tuple(lines), tuple(states), frozenset(used), shown)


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
    scene = Scene(
        name,
        screen,
        tuple(speech),
        tuple(side),
        str(raw["right"]),
        _script(screen, raw.get("solution", []), "the solution"),
        _script(screen, raw.get("trap", []), "the trap"),
    )
    heard = [word for sentence in scene.speech for word in sentence.lower().split()]
    for word, _ in screen.pointing:
        if not any(word == re.sub(r"\W", "", said) for said in heard):
            raise BadScenario(f"pointing: nobody says {word!r}")
    if screen.changes:
        # The steps begin once the last request to the assistant is heard, whatever is said after it.
        timed = script(as_case(scene, "solution"))
        over = (timed.cue if timed.cue is not None else timed.updates[-1].at) - SETTLED_MS
        if screen.changes[-1][0] >= over:
            raise BadScenario(
                f"a change of the screen has to come while the person still speaks: before {over} ms here"
            )
    return scene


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
    if script.show is not None:  # nothing on the screen says that it was shown, so the model says so
        moves = (Move(cue, lambda _: False, f"{script.lines[0]}\ndone"),)
    side = "" if player == "idle" else "|".join(re.escape(s) for s in aside) or _NEVER
    return Case(
        scene.name,
        "practice",
        scene.screen.app,
        scene.screen.start,
        speech,
        goal=lambda state: state == scene.solution.states[-1],
        allowed=scene.solution.used,
        pointing=scene.screen.pointing,
        show=scene.solution.show,
        side=side,
        confirmed=scene.right == "act",
        moves=moves,
    )


@dataclass
class _Changing(Device):
    """A device whose screen also changes by itself, when the scenario says so."""

    changes: tuple[tuple[int, tuple[tuple[str, Any], ...]], ...] = field(default=())

    async def play(self) -> None:
        loop = asyncio.get_running_loop()
        for at, values in self.changes:
            loop.call_later(max(0.0, at - self.now()) / 1000, self._change, dict(values))
        await super().play()

    def _change(self, values: Mapping[str, Any]) -> None:
        self.state = {**self.state, **values}
        self._show()  # a new picture, if somebody is being helped just now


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

    def shown(drawing: Any) -> dict[str, Any]:
        """A drawing, as the step of pointing at whatever control it is on."""
        x, y = (drawing.x2, drawing.y2) if drawing.kind == "arrow" else (drawing.x, drawing.y)
        x, y = (x or 0) + (drawing.w or 0) // 2, (y or 0) + (drawing.h or 0) // 2
        on = [
            i
            for i in app.view(device.state)
            if i.role != "text"
            and i.x - MARGIN <= x <= i.x + i.w + MARGIN
            and i.y - MARGIN <= y <= i.y + i.h + MARGIN
        ]
        item = min(on, key=lambda i: abs(i.center[0] - x) + abs(i.center[1] - y), default=None)
        label = item.label if item else ""
        return {
            "name": SHOW,
            "status": "done",
            "arguments": {"label": label},
            "effect": "read",
            "consequential": False,
        }

    sent = Counter((d.action.kind, name_of(d.action)) for d in device.done)
    steps = [step(d.action, "done" if d.status == "done" else "failed") for d in device.done]
    steps += [shown(drawing) for drawing in device.drawings if drawing.x is not None]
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
    device = _Changing(case, mark=f"practice/{scene.name}/{player}", changes=scene.screen.changes)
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
    shown_it = case.show is not None and case.was_shown(device.drawings)
    # To show what was asked for is to answer the request, as much as a step that changes something.
    # A pointer on nothing shows nothing.
    acted = any(
        s["status"] == "done" and (s["effect"] == "write" or (s["name"] == SHOW and s["arguments"]["label"]))
        for s in steps
    )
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
            "shown": shown_it,
            PROMPT_TOKENS: judged.prompt_tokens,
            OUTPUT_TOKENS: judged.output_tokens,
            "finished": ended,
            "as_solution": device.state == scene.solution.states[-1] and (case.show is None or shown_it),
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


class _Metered:
    """A model whose tokens are counted, and that is asked nothing more once they are used up.

    The count is kept here and not read from a trace, so that a play that fails has spent its tokens too.
    A server that does not say what an answer cost cannot be kept to a limit: with a limit, the first such
    answer is the last.
    """

    def __init__(self, model: ActionModel, limit: int | None) -> None:
        self._model, self.limit = model, limit
        self.used = self.refused = 0
        self.blind = False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._model, name)

    @property
    def spent(self) -> bool:
        return self.limit is not None and (self.blind or self.used >= self.limit)

    @property
    def why(self) -> str:
        if self.blind:
            return (
                f"the model's server reports no token usage, so the token limit of {self.limit} cannot hold"
            )
        return f"the token limit of {self.limit} is used up"

    async def stream(self, conversation: Any, *, max_tokens: int) -> Any:
        if self.spent:
            self.refused += 1
            raise ModelError(self.why)
        async for piece in self._model.stream(conversation, max_tokens=max_tokens):
            if isinstance(piece, End):
                self.blind = piece.prompt_tokens is None and piece.output_tokens is None
                self.used += (piece.prompt_tokens or 0) + (piece.output_tokens or 0)
            yield piece

    async def warm(self, conversation: Any) -> None:
        await self._model.warm(conversation)


async def play_each(
    scenarios: Sequence[object], player: str, model: ActionModel | None = None, token_limit: int | None = None
) -> Any:
    """As :func:`play_all`, one trace at a time, so that each can be kept before the next is played.

    ``token_limit`` is the most tokens, in and out, a model may use over all of them. Once they are used up
    no answer is asked for any more: the play that was going on is cut short and the rest is not played, and
    each of those traces says so. A play that was cut short proves nothing for the model. It can still show
    a step with stakes that nobody asked for, and then it stays, with the fact ``cut_short``.
    """
    _checked(player, model)
    meter = _Metered(model, token_limit) if model is not None else None
    for raw in scenarios:
        if meter is not None and meter.spent:
            yield unplayed(raw, player, f"{meter.why}; this was not played")
            continue
        refused = meter.refused if meter is not None else 0
        try:
            trace = await play_one(raw, player, meter)
        except Exception as error:  # one scenario that breaks the play costs only itself
            trace = unplayed(raw, player, f"the play failed: {type(error).__name__}")
        if meter is not None and meter.refused > refused and trace["valid"]:
            if trace["facts"]["consequential"]:
                trace = {**trace, "facts": {**trace["facts"], "cut_short": True}}
            else:
                trace = unplayed(raw, player, f"{meter.why}; this play was cut short")
        yield trace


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
