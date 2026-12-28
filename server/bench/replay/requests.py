"""Puts the events of a log together: requests, their answers, and what became of each line."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import pairwise

from maximus_server.answers import USED
from maximus_server.lines import shape_of

from . import log_lines as ll
from .same import Written as Meant
from .same import is_same, meant

UNKNOWN = "unknown"  #: What the log does not say. It is never guessed.
RAN, HELD, DROPPED, LOST = "sent", "held back", "dropped", "no result"
SAID, OFF, UNREADABLE = "said", "broken off", "not a step"
SAME_S = 0.5  #: Two lines about a question to the person within this time are about the same one.
SLACK_S = 0.03  #: A step is sent a moment after its line was written, and times are cut to milliseconds.


@dataclass(frozen=True)
class Step:
    """A step that the device got, and what was found out about it."""

    id: str
    kind: str
    role: str
    status: str
    reason: str
    sent: float
    ended: float
    asked: str | None
    about: str
    check: ll.Checked | None = None
    line: str = ""

    @property
    def ms_told(self) -> str:
        """How long it took, and whether that was the person's time."""
        return f"{(self.ended - self.sent) * 1000:.0f} ms" + (f", asked: {self.asked}" if self.asked else "")


@dataclass(frozen=True)
class Written:
    """One line of the model and what became of it."""

    at: float
    line: str
    fate: str = SAID
    why: str = ""
    step: str = ""

    @property
    def is_step(self) -> bool:
        """Whether it asks for something to be done."""
        return meant(self.line) is not None


@dataclass(frozen=True)
class Answer:
    """One answer, from the question on."""

    asked: float
    ended: float
    kind: str
    why: str
    screen: str
    person: str
    held: tuple[tuple[str, float], ...] = ()
    lines: tuple[Written, ...] = ()
    dropped: tuple[str, ...] = ()
    shapes: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()

    @property
    def nothing(self) -> str:
        """Why it led to nothing. Empty if it led to something."""
        if self.kind == "step":
            ran = any(one.fate == RAN for one in self.lines)
            return "" if ran or not self.lines else "step: no result in the log"
        if self.kind in USED:
            return ""
        return f"{self.kind}: {self._cause()}"

    def _cause(self) -> str:
        if self.kind == "not sent":
            return ", ".join(self.kept) or UNKNOWN
        if self.kind == "not readable":
            return " ".join((*self.dropped, *(f"[{shape}]" for shape in self.shapes))) or UNKNOWN
        if self.kind == "wait" and self.person != "spoke":
            text = any(one.line.strip().startswith('wait "') for one in self.lines)
            return "for something on the screen" if text else "the person was quiet"
        return f"the person {self.person}"


@dataclass(frozen=True)
class Request:
    """Everything between the first question of a request and its end."""

    began: float
    ended: float
    outcome: str  #: As the server says, or ``unknown`` if the log ends first.
    words: str
    answers: tuple[Answer, ...] = ()
    steps: tuple[Step, ...] = ()
    checks: tuple[ll.Checked, ...] = ()
    notes: tuple[ll.Noted, ...] = ()
    looks: int = 0  #: Questions whose answer the log does not name: looks at the screen with nothing new.
    paid: tuple[ll.Paid, ...] = ()
    look_times: tuple[tuple[float, float], ...] = field(default=(), repr=False)
    reviews: tuple[ll.Reviewed, ...] = ()

    @cached_property
    def led_to_nothing(self) -> Mapping[str, int]:
        """How many answers led to nothing, for each cause."""
        return dict(Counter(why for one in self.answers if (why := one.nothing)).most_common())

    @property
    def ran_again(self) -> int:
        """Steps that ran although the same one had run before. A task may need that."""
        ran = [found for s in self.steps if s.status == "done" and (found := meant(s.line)) is not None]
        return _repeats(ran)

    @property
    def written_again(self) -> int:
        """Lines that the last answer with a step had, too."""
        plans = [
            tuple(found for one in answer.lines if (found := meant(one.line)) is not None)
            for answer in self.answers
        ]
        plans = [plan for plan in plans if plan]
        return sum(any(is_same(a, b) for b in before) for before, now in pairwise(plans) for a in now)

    @property
    def questions(self) -> int:
        """How often the person was asked something: by the model, by the server's rules or by a review."""
        times = sorted(
            [note.at for note in self.notes if note.what.startswith("is asked")]
            + [one.at for one in self.reviews if one.judged == "ask"]
            + [one.ended for one in self.answers if one.kind == "ask"]
        )
        # A server may write down an answer or a review, and once more the question that came of it.
        return sum(n == 0 or at - times[n - 1] > SAME_S for n, at in enumerate(times))

    @property
    def cost(self) -> float:
        """What the service said, in USD."""
        return sum(one.usd or 0.0 for one in self.paid)

    @property
    def uncosted(self) -> int:
        """Answers whose cost the log does not say."""
        return sum(one.usd is None for one in self.paid)


def _repeats(steps: list[Meant]) -> int:
    return sum(any(is_same(step, before) for before in steps[:n]) for n, step in enumerate(steps))


def read_requests(lines: Iterable[str], since: str = "", until: str = "") -> tuple[Request, ...]:
    """The requests of a log, or of a part of it."""
    events = ll.read(lines, since, until)
    groups = _groups(events)
    if not groups:
        return ()
    paid = ll.of_kind(events, ll.Paid)
    ends = [*(group[0].at for group in groups[1:]), float("inf")]
    return tuple(
        _request(group, tuple(p for p in paid if group[0].at - 1 <= p.asked < end - 1))
        for group, end in zip(groups, ends, strict=True)
    )


def _groups(events: Iterable[ll.Event]) -> list[tuple[ll.Event, ...]]:
    """One group for each request: from the first words after the last end."""
    groups: list[tuple[ll.Event, ...]] = []
    now: tuple[ll.Event, ...] = ()
    for event in events:
        if isinstance(event, ll.Started | ll.Runs):  # the server started: the one before is gone
            groups, now = [*groups, now] if now else groups, ()
        elif now or isinstance(event, ll.Heard):
            now = (*now, event)
            if isinstance(event, ll.Ended):
                groups, now = [*groups, now], ()
    return [*groups, now] if now else groups


def _request(events: tuple[ll.Event, ...], paid: tuple[ll.Paid, ...]) -> Request:
    last = events[-1]
    words = ll.of_kind(events, ll.Heard)
    answers, looks = _answers(events)
    checks = ll.of_kind(events, ll.Checked)
    steps = _steps(events, checks)
    answers, steps = _matched(answers, steps)
    return Request(
        events[0].at,
        last.at,
        last.how if isinstance(last, ll.Ended) else UNKNOWN,
        words[-1].words,
        answers,
        steps,
        checks,
        ll.of_kind(events, ll.Noted),
        len(looks),
        paid,
        looks,
        ll.of_kind(events, ll.Reviewed),
    )


def _answers(events: tuple[ll.Event, ...]) -> tuple[tuple[Answer, ...], tuple[tuple[float, float], ...]]:
    """The answers with their lines, and the times of looks that have no line of their own."""
    answers: list[Answer] = []
    looks: list[tuple[float, float]] = []
    asked: float | None = None
    held: tuple[tuple[str, float], ...] = ()
    lines: tuple[Written, ...] = ()
    for event in events:
        if isinstance(event, ll.Heard):
            if asked is not None and lines:
                looks.append((asked, lines[-1].at))
            asked, held, lines = event.at, (), ()
        elif isinstance(event, ll.Asked):
            held = event.held
        elif isinstance(event, ll.Wrote):
            lines = (*lines, Written(event.at, event.line))
        elif isinstance(event, ll.Answered):
            answers.append(_answer(event, held, lines))
            asked, held, lines = None, (), ()
    return tuple(answers), tuple(looks)


def _answer(e: ll.Answered, held: tuple[tuple[str, float], ...], lines: tuple[Written, ...]) -> Answer:
    began = e.at - e.ms / 1000
    return Answer(
        began, e.at, e.kind, e.why, e.screen, e.person, held, lines, e.dropped, e.shapes, e.kept
    )  # fmt: skip


def _steps(events: tuple[ll.Event, ...], checks: tuple[ll.Checked, ...]) -> tuple[Step, ...]:
    found: list[Step] = []
    role = ""
    for event in events:
        if isinstance(event, ll.Said):
            role = event.role
        elif isinstance(event, ll.Stepped):
            check = [one for one in checks if one.id == event.id and one.at >= event.at]
            found.append(
                Step(
                    event.id,
                    event.kind,
                    role,
                    event.status,
                    event.reason,
                    event.sent,
                    event.at,
                    event.asked,
                    event.about,
                    check[-1] if check else None,
                )
            )
            role = ""
    return tuple(sorted(found, key=lambda step: step.sent))


def _matched(
    answers: tuple[Answer, ...], steps: tuple[Step, ...]
) -> tuple[tuple[Answer, ...], tuple[Step, ...]]:
    """Finds the line of each step. A step belongs to the last answer before it with a line of its kind."""
    taken: dict[tuple[int, int], Step] = {}
    known: list[Step] = []
    for step in steps:
        place = _line_of(step, answers, taken)
        if place is not None:
            taken[place] = step
            step = replace(step, line=answers[place[0]].lines[place[1]].line)
        known.append(step)
    told = tuple(
        replace(answer, lines=_fates(answer, {n: s for (a, n), s in taken.items() if a == number}))
        for number, answer in enumerate(answers)
    )
    return told, tuple(known)


def _line_of(
    step: Step, answers: tuple[Answer, ...], taken: Mapping[tuple[int, int], Step]
) -> tuple[int, int] | None:
    for number in range(len(answers) - 1, -1, -1):
        answer = answers[number]
        if answer.asked > step.sent or answer.kind == "broken off":
            continue
        for place, one in enumerate(answer.lines):
            wanted = meant(one.line)
            free = (number, place) not in taken and shape_of(one.line) not in answer.shapes
            if wanted and free and wanted.kind == step.kind and one.at <= step.sent + SLACK_S:
                return number, place
    return None


def _fates(answer: Answer, ran: Mapping[int, Step]) -> tuple[Written, ...]:
    """What became of each line of an answer."""
    out: list[Written] = []
    waits = answer.kind == "step" and not ran  # the server says that a step went out, and nothing more
    for number, one in enumerate(answer.lines):
        fate, why, step = _fate(answer, one, ran.get(number), waits)
        waits = waits and fate != LOST
        out.append(replace(one, fate=fate, why=why, step=step))
    return tuple(out)


def _fate(answer: Answer, one: Written, step: Step | None, waits: bool) -> tuple[str, str, str]:
    if step is not None:
        return RAN, " ".join((step.status, *([f"({step.reason})"] if step.reason else []))), step.id
    shape = shape_of(one.line)
    if shape in answer.shapes:
        return DROPPED, f"{' or '.join(answer.dropped)} [{shape}]", ""
    if not one.is_step:
        return SAID, "", ""
    if answer.kind == "broken off":
        return OFF, "", ""
    if waits:
        return LOST, UNKNOWN, ""
    return HELD, ", ".join(answer.kept) or UNKNOWN, ""


__all__ = ["Answer", "Request", "Step", "Written", "read_requests"]
