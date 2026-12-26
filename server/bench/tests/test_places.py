# mypy: ignore-errors
import asyncio
import json
import re

import pytest

from bench import points
from bench.places import RULE, InPixels, in_pixels
from bench.points import TARGETS
from maximus_server.conversation import Conversation
from maximus_server.models import End
from maximus_server.prompt import ACTION_PROMPT, CHECK_PROMPT


class Sees:
    """Knows where everything is, and answers in pixels or in thousandths."""

    name = "sees"

    def __init__(self, pixels, piece=3):
        self.pixels, self.piece, self.asked = pixels, piece, []

    async def stream(self, conversation, *, max_tokens):
        self.asked.append(conversation)
        x, y = self.where(conversation)
        text = f'click {x} {y} button "x"\ndone'
        for at in range(0, len(text), self.piece):
            yield text[at : at + self.piece]
        yield End(True)

    def where(self, conversation):
        label = json.loads(re.search(r"typed: (.*)", conversation.messages[-1].text)[1]).removeprefix(
            "click "
        )
        item = next(t.item for t in self.targets if t.item.label == label)
        x, y = item.center
        return (round(x * 1.28), round(y * 0.8)) if self.pixels else (x, y)

    async def warm(self, conversation):
        self.asked.append(conversation)


def ask_all(model, targets, wrapped):
    model.targets = targets
    found = []
    asyncio.run(points.ask_all(InPixels(model) if wrapped else model, found.append, run="t", targets=targets))
    return points.summary(found)


SOME = [t for t in TARGETS if t.name.startswith("0/")]
PLAN = [t for t in SOME if t.name.startswith("0/6/")]


@pytest.mark.parametrize("piece", [1, 3, 100])
def test_a_model_that_answers_in_pixels_hits_everything_once_it_is_asked_for_pixels(piece):
    found = ask_all(Sees(pixels=True, piece=piece), PLAN, wrapped=True)
    assert found["hits"] == found["targets"] == len(PLAN)
    assert found["small_hits"] == found["small"] > 5


def test_without_that_it_misses_nearly_everything_and_the_other_way_round():
    assert ask_all(Sees(pixels=True), PLAN, wrapped=False)["hits"] < 0.2 * len(PLAN)
    assert ask_all(Sees(pixels=False), PLAN, wrapped=True)["hits"] < 0.2 * len(PLAN)
    assert ask_all(Sees(pixels=False), PLAN, wrapped=False)["hits"] == len(PLAN)


def test_there_are_enough_targets_and_every_one_is_named_once():
    assert len(TARGETS) >= 120
    assert len({t.name for t in TARGETS}) == len(TARGETS)
    for t in TARGETS:  # two controls with one name on one screen could not be told apart
        labels = [i.label for i in t.app.view(t.state) if i.role != "text"]
        assert labels.count(t.item.label) == 1


def test_what_the_model_wrote_comes_back_to_it_within_a_pixel():
    """1280 pixels do not fit into 1000 steps. The model server reads the last answer again if one moved."""
    from bench.places import _line, _to_pixels, _to_thousandths

    there, back = _to_thousandths(1280, 800), _to_pixels(1280, 800)
    for x, y in [(0, 0), (3, 7), (640, 399), (1279, 799), (1280, 800), (501, 333)]:
        given = _line(f'click {x} {y} button "Bar 5 5"', there)
        _, x2, y2, rest = _line(given, back).split(" ", 3)
        assert abs(int(x2) - x) <= 1
        assert int(y2) == y
        assert rest == 'button "Bar 5 5"'


def test_the_words_about_the_pointer_are_in_pixels_too_and_speech_is_left_alone():
    said = '"this" was said while the person pointed at 500 500 in picture 3'
    talk = Conversation().add("system", ACTION_PROMPT).add("user", 'heard (finished): "click 500 500"', said)
    seen = in_pixels(talk, 1280, 800)
    assert "pointed at 640 400 in picture 3" in seen.messages[1].text
    assert 'heard (finished): "click 500 500"' in seen.messages[1].text
    assert RULE not in seen.messages[0].text
    assert "1280 wide and 800 high" in seen.messages[0].text


def test_distances_and_checks():
    from bench.places import _line, _to_thousandths

    turn = _to_thousandths(1280, 800)
    assert _line("scroll 640 400 0 400", turn) == "scroll 500 500 0 500"
    assert _line("highlight 128 80 256 160", turn) == "highlight 100 100 200 200"
    assert _line('arrow 128 80 256 160 "a 5 5"', turn) == 'arrow 100 100 200 200 "a 5 5"'
    assert _line('type field "A" "12 13"', turn) == 'type field "A" "12 13"'
    check = Conversation().add("system", CHECK_PROMPT).add("user", "x")
    assert in_pixels(check, 1280, 800) == check


def test_no_answer_is_a_miss_with_a_reason():
    class Talks:
        name = "talks"

        async def stream(self, conversation, *, max_tokens):
            yield "Sure, I will click it.\n"
            yield End(True)

    found = []
    asyncio.run(points.ask_all(Talks(), found.append, run="t", targets=SOME[:3]))
    assert points.summary(found) == {"targets": 3, "hits": 0, "small": 0, "small_hits": 0, "no_line": 3}


def test_a_target_that_was_asked_before_is_left_out():
    found = []
    model = Sees(pixels=False)
    model.targets = SOME
    skip = SOME[0].name
    asyncio.run(points.ask_all(model, found.append, run="t", targets=SOME[:3], skip=lambda n: n == skip))
    assert [f.target for f in found] == [t.name for t in SOME[1:3]]
