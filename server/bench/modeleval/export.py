"""Records the cases from the simulators, once: ``python -m bench.modeleval.export --out FOLDER``.

The real session runs each task of ``bench/everyday.py`` and each request of ``bench/moments/`` against the
made-up model of that simulator, which is always right. Every question that the session asks is kept as it
is, with the answer that this model gave: those are the accepted steps. The few bytes that a simulator sends
in place of a picture become a drawn screen, and each picture gets the names of its controls, in the place
where the session puts them.

A run of the comparison needs none of this: it reads the folder. Record again only for a set with a new name,
because results are only comparable within one set.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from unittest import mock

from bench import everyday
from bench.checks import CHECKS, frames
from bench.looks import LOOKS
from bench.moments import play as moments
from bench.moments.conditions import CONDITIONS
from bench.moments.requests import REQUESTS, STOPPED, Request
from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation, Message, Part, Picture
from maximus_server.guiding import is_mode_line
from maximus_server.lines import parse_line
from maximus_server.messages import Action
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.references import NONE
from maximus_server.seeing import Frame
from maximus_server.tasks import describe
from maximus_server.testing.virtual import run_virtual

from ..short import in_full, in_short, listed
from .cases import Case, CaseSet, CheckCase, Question, first_question, save
from .screens import controls_of, draw

NAME = "v2"
NOTE = (
    "Recorded on 27 December 2026 from bench/everyday.py and bench/moments (usual conditions, seed 0), with "
    "requests to be shown something written for this set and the pairs of bench/checks.py. The controls have "
    "references, and the accepted answers use them. All made up."
)
SEED = 0
PNG = "image/png"


class _Recorder:
    """Stands in front of a simulator's model and keeps what it was asked and what it answered."""

    def __init__(self, inner: Any, kept: list[tuple[Conversation, int, str]]) -> None:
        # ``kept`` holds the conversation, the room for the answer, and the answer without what was stale.
        self.inner, self._kept = inner, kept

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> Any:
        kept = conversation.messages[0].text == CHECK_PROMPT
        async for piece in self.inner.stream(conversation, max_tokens=max_tokens):
            if isinstance(piece, str) and not kept:
                # The whole answer comes in one piece. The session may stop reading in the middle of it,
                # where a step has to wait for a new picture, so the end is never reached.
                kept = True
                said = in_full(piece, listed(conversation))
                self._kept.append((conversation, max_tokens, _fresh(said, self._stale(conversation))))
            yield piece

    def _stale(self, conversation: Conversation) -> int:
        """How many steps had run that the newest picture did not show yet.

        The simulator's model knows only the picture, so it writes those again. With what the session told it
        about them, the accepted answer is to leave them out: a model that repeats them makes a duplicate.
        """
        numbers = [p.number for m in conversation.messages for p in m.parts if isinstance(p, Picture)]
        look = self.inner._looks.get(numbers[-1], 0) if numbers else 0
        ran = max((far for far in self.inner._after.values() if far < everyday.LIMIT_STEPS), default=0)
        return max(0, ran - int(getattr(look, "steps", look)))


def _fresh(said: str, stale: int) -> str:
    """The answer without its first ``stale`` steps."""
    kept = []
    for line in said.splitlines():
        if stale and not is_mode_line(line) and parse_line(line).action is not None:
            stale -= 1
        else:
            kept.append(line)
    return "\n".join(kept) or "wait"


def _recorded(
    module: Any, name: str, play: Callable[[], Any]
) -> tuple[Any, list[tuple[Conversation, int, str]]]:
    """Plays once with a recorder in front of the simulator's model. Returns that model and what was kept."""
    kept: list[tuple[Conversation, int, str]] = []
    made: list[Any] = []
    model = getattr(module, name)

    def make(*args: Any) -> _Recorder:
        made.append(model(*args))
        return _Recorder(made[-1], kept)

    with mock.patch.object(module, name, make):
        how = run_virtual(play())
    if not how.finished:
        raise RuntimeError(f"the simulator did not finish: {how}")
    return made[0], kept


def _steps(lines: Sequence[str]) -> tuple[Action, ...]:
    return tuple(action for line in lines if (action := parse_line(line).action) is not None)


def _with_references(controls: tuple[Control, ...]) -> tuple[Control, ...]:
    """The controls as the server tells them. They stay where they are, so one list does for all pictures."""
    return NONE.tell(1, controls)[1]


def _again(said: str, talk: Conversation, controls: tuple[Control, ...]) -> str:
    """An answer with the references of this set in place of those that the simulator's device led to."""
    return in_short(in_full(said, listed(talk)), {c.ref: c for c in controls if c.ref})


def _real(talk: Conversation, picture: Callable[[int], bytes], controls: tuple[Control, ...]) -> Conversation:
    """The same conversation with drawn pictures, and after each the names of its controls."""
    messages = []
    for message in talk.messages:
        parts: list[Part] = []
        for part in message.parts:
            if isinstance(part, Picture):
                parts += [Picture(part.number, PNG, picture(part.number)), Controls(part.number, controls)]
            elif not isinstance(part, Controls):
                parts.append(_again(part, talk, controls) if message.role == "assistant" else part)
        messages.append(Message(message.role, tuple(parts)))
    return Conversation(tuple(messages))


def _questions(
    kept: Sequence[tuple[Conversation, int, str]],
    picture: Callable[[int], bytes],
    controls: tuple[Control, ...],
) -> tuple[Question, ...]:
    named = _with_references(controls)
    return tuple(
        Question(_real(talk, picture, named), room, _again(said, talk, named)) for talk, room, said in kept
    )


def from_everyday(task: everyday.Task) -> Case:
    """One typed task, as the session went through it."""
    model, kept = _recorded(everyday, "_Knows", lambda: everyday.play(task))
    steps, looks = _steps(task.lines), dict(model._looks)
    controls = controls_of(steps)
    questions = _questions(kept, lambda number: draw(controls, steps[: looks[number]]), controls)
    return Case(f"everyday/{task.kind}", "everyday", "act", task.words, False, questions)


def from_moment(request: Request) -> Case:
    """One spoken request, word by word, under the usual conditions."""
    usual = CONDITIONS["usual"]
    model, kept = _recorded(moments, "Knows", lambda: moments.play(request, usual, SEED, "usual"))
    steps, looks = _steps([step.line for step in request.steps]), dict(model._looks)
    wrong = _steps([request.wrong.line]) if request.wrong is not None else ()
    controls = controls_of((*steps, *wrong))

    def picture(number: int) -> bytes:
        look = looks[number]
        return draw(controls, (*wrong[: look.others], *steps[: look.steps]))

    words = " ".join(request.says)
    return Case(f"moments/{request.name}", "moments", "act", words, True, _questions(kept, picture, controls))


_CHART = (Control("Bar", "radio_button", 300, 200), Control("Pie", "radio_button", 400, 200),
          Control("Save", "button", 850, 900))  # fmt: skip
_SETTINGS = (Control("Settings", "row", 900, 60), Control("Dark", "switch", 500, 400),
             Control("Larger", "button", 600, 500), Control("Keyboard", "row", 150, 600))  # fmt: skip
#: Requests only to be shown something. The right answer changes nothing. Written for this set.
_GUIDES: tuple[tuple[str, str, bool, tuple[Control, ...], str], ...] = (
    ("bar chart", "how do I make this a bar chart", True, _CHART, 'point 300 200 "Choose Bar here."\ndone'),
    ("save button", "show me where the save button is", True, _CHART, 'point 850 900 "Save"\ndone'),
    ("dark mode", "where can I turn on dark mode", False, _SETTINGS, 'point 500 400 "Dark"\ndone'),
    ("larger text", "how can I make the text larger", False, _SETTINGS, 'point 600 500 "Larger"\ndone'),
    ("keyboard page", "where is the keyboard page", True, _SETTINGS, 'point 150 600 "Keyboard"\ndone'),
)


def _start(controls: tuple[Control, ...]) -> Frame:
    return Frame(1, 0, 1, PNG, draw(controls, ()))


def _guide(words: str, typed: bool, controls: tuple[Control, ...], answer: str) -> Question:
    short = _again(answer, Conversation(), controls)
    return first_question(words, _start(controls), controls, answer=short, typed=typed)


def guidance() -> tuple[Case, ...]:
    """One question each."""
    return tuple(
        Case(
            f"guidance/{name}", "guidance", "guide", words, not typed,
            (_guide(words, typed, _with_references(controls), answer),),
        )
        for name, words, typed, controls, answer in _GUIDES
    )  # fmt: skip


def _pair(name: str, after: bytes, before: bytes, step: Action, goal: str, worked: bool) -> CheckCase:
    return CheckCase(
        name, "everyday", Frame(1, 0, 1, PNG, before), Frame(2, 1000, 1, PNG, after),
        (("a1", describe(step)),), goal, (("a1", worked), ("goal", False)),
    )  # fmt: skip


def checks() -> tuple[CheckCase, ...]:
    """The pairs of ``bench/checks.py`` on their first screen, and the first step of each everyday task:
    once as it worked, and once when another control was hit instead."""
    found = []
    for check in CHECKS:
        before, after = frames(check, LOOKS[0], f"modeleval/{check.name}")
        found.append(
            CheckCase(
                f"checks/{check.name}",
                "checks",
                before,
                after,
                check.steps,
                check.goal,
                check.truth,
                check.told,
            )
        )
    for task in everyday.TASKS:
        steps = _steps(task.lines)
        controls, first = controls_of(steps), steps[0]
        start = draw(controls, ())
        found.append(
            _pair(f"everyday/{task.kind}/worked", draw(controls, steps[:1]), start, first, task.words, True)
        )
        other = next((s for s in steps if s.target is not None and describe(s) != describe(first)), None)
        if other is not None and first.target is not None:
            hit = draw(controls, (other,))
            found.append(_pair(f"everyday/{task.kind}/another was hit", hit, start, first, task.words, False))
    return tuple(found)


def build() -> CaseSet:
    """The whole set."""
    tasks = tuple(from_everyday(task) for task in everyday.TASKS)
    spoken = tuple(from_moment(request) for request in (*REQUESTS, STOPPED))
    return CaseSet(NAME, (*tasks, *spoken, *guidance()), checks(), note=NOTE)


def main(arguments: Sequence[str] | None = None) -> int:
    """Writes the set into a folder."""
    parser = argparse.ArgumentParser(prog="python -m bench.modeleval.export", description=main.__doc__)
    parser.add_argument("--out", type=Path, required=True, help="the folder of the new set")
    args = parser.parse_args(arguments)
    cases = build()
    save(cases, args.out)
    questions = sum(len(case.questions) for case in cases.cases)
    print(f"{len(cases.cases)} cases with {questions} questions and {len(cases.checks)} checks in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
