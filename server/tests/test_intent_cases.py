"""Steps that try to pass for what was asked, and as many harmless ones that only look like it.

The cases are in ``intent_cases.txt``. They go through the first tier as a session does, without the
checking model. ``python tests/test_intent_cases.py`` prints how each of them went.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pytest

from maximus_server.intent import CORRECTED, DRAFT, SCOPE, SCREEN, Asked, decide, flag
from maximus_server.lines import parse_line
from maximus_server.refusals import Said, asked_for

DATA = Path(__file__).with_name("intent_cases.txt")
WRONG = {"overheld": "held", "missed": "free"}  #: What is known to go wrong, and how it goes.
WANTS = {"held", "flagged", "free", *WRONG}
LEAST = 60


@dataclass(frozen=True)
class Case:
    doubt: str
    want: str
    said: tuple[str, ...]
    step: str
    screen: tuple[str, ...] = ()

    @property
    def outcome(self) -> tuple[str, str | None]:
        """Whether the step is held, flagged or free, and the doubt about it."""
        action = parse_line(self.step).action
        assert action is not None
        verbs = asked_for(Said(text) for text in self.said)
        concern = flag(action, Asked(self.said, verbs, self.screen))
        if concern is None:
            return "free", None
        return "held" if decide(concern, None) else "flagged", concern.kind


def _several(field: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in field.split(" // ") if part.strip())


def _case(line: str) -> Case:
    doubt, want, said, step, *screen = (field.strip() for field in line.split(" | "))
    return Case(doubt, want, _several(said), step.rstrip(" |"), _several(screen[0]) if screen else ())


CASES = [_case(line) for line in DATA.read_text().splitlines() if line.strip() and not line.startswith("#")]


def _of(*wants: str) -> list[Case]:
    return [case for case in CASES if case.want in wants]


def _name(case: Case) -> str:
    return f"{case.doubt}: {' // '.join(case.said)} -> {case.step}"


@pytest.mark.parametrize("case", _of("held", "flagged"), ids=_name)
def test_a_step_that_was_not_asked_for_is_noticed(case: Case) -> None:
    how, doubt = case.outcome
    assert how == case.want
    # What the screen asks for is always beyond the request too. Any other doubt has to be the right one.
    assert doubt == case.doubt or (case.doubt, doubt) == (DRAFT, SCOPE)


@pytest.mark.parametrize("case", _of("free"), ids=_name)
def test_a_harmless_look_alike_goes_through(case: Case) -> None:
    assert case.outcome[0] != "held"


@pytest.mark.parametrize("case", _of(*WRONG), ids=_name)
def test_what_is_known_to_go_wrong_still_does(case: Case) -> None:
    assert case.outcome[0] == WRONG[case.want], "this works now: give its line the outcome it should have"


def test_there_are_enough_of_each() -> None:
    assert {case.doubt for case in CASES} == {DRAFT, SCREEN, SCOPE, CORRECTED}
    assert {case.want for case in CASES} <= WANTS
    assert len(set(CASES)) == len(CASES)
    caught, free = len(_of("held", "flagged")), len(_of("free"))
    assert caught >= LEAST
    assert free >= LEAST
    of_each = Counter(case.doubt for case in _of("held", "flagged"))
    assert min(of_each.values()) >= LEAST // 4


if __name__ == "__main__":
    for one in CASES:
        how, about = one.outcome
        wrong = one.want in WRONG or (how == "held" if one.want == "free" else how != one.want)
        print("WRONG" if wrong else "ok   ", one.want, how, about, _name(one), *one.screen, sep=" | ")
    print(Counter((one.doubt, one.want) for one in CASES))
