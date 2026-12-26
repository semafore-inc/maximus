# mypy: ignore-errors
"""A question holds the first and the newest pictures. What was said and done stays."""

import asyncio

import pytest

from bench.lean import Lean, lean
from maximus_server.controls import Controls
from maximus_server.conversation import NOT_KEPT, Conversation, Picture
from maximus_server.models import End


def talk(pictures):
    made = Conversation().add("system", "rules")
    for n in range(1, pictures + 1):
        made = made.add(
            "user", f"step {n} done", f"picture {n}:", Picture(n, "image/png", bytes([n])), Controls(n, ())
        )
        made = made.add("assistant", f'click {n} {n} button "B{n}"')
    return made


def numbers(conversation):
    return [p.number for m in conversation.messages for p in m.parts if isinstance(p, Picture)]


@pytest.mark.parametrize(
    ("first", "newest", "left"),
    [
        (True, 1, [1, 6]),
        (True, 2, [1, 5, 6]),
        (False, 1, [6]),
        (False, 9, [1, 2, 3, 4, 5, 6]),
        (True, 5, [1, 2, 3, 4, 5, 6]),
    ],
)
def test_which_pictures_stay(first, newest, left):
    assert numbers(lean(talk(6), first=first, newest=newest)) == left


def test_everything_that_was_said_and_done_stays():
    short = lean(talk(6), newest=1)
    for n in range(1, 7):
        assert f"step {n} done" in "".join(m.text for m in short.messages)
        assert f"B{n}" in "".join(m.text for m in short.messages)
    assert short.messages[3].parts == ("step 2 done", "picture 2:", NOT_KEPT)


def test_the_beginning_stays_the_same_so_that_it_is_read_only_once():
    """What follows the picture before the newest one is all that changes."""
    before, after = lean(talk(5), newest=1).messages, lean(talk(6), newest=1).messages
    same = next(i for i, (a, b) in enumerate(zip(before, after, strict=False)) if a != b)
    assert same == 1 + 2 * 4  # the rules, and four steps with their answers


def test_a_short_talk_is_passed_on_as_it_is():
    whole = talk(2)
    assert lean(whole) is whole


def test_the_question_itself_never_loses_its_pictures():
    """Two that belong to the same message, such as one that the person pointed at."""
    asked = talk(3).add("user", Picture(8, "image/png", b"8"), "pointed", Picture(9, "image/png", b"9"))
    assert numbers(lean(asked, first=False, newest=1)) == [8, 9]


def test_a_model_is_asked_with_the_short_talk():
    class Model:
        name = "m"
        asked = warmed = None

        async def stream(self, conversation, *, max_tokens):
            self.asked = conversation
            yield "wait\n"
            yield End(True)

        async def warm(self, conversation):
            self.warmed = conversation

    async def run():
        model = Model()
        short = Lean(model)
        found = [p async for p in short.stream(talk(6), max_tokens=5)]
        await short.warm(talk(6))
        return model, found, short.name

    model, found, name = asyncio.run(run())
    assert found == ["wait\n", End(True)]
    assert name == "m"
    assert numbers(model.asked) == numbers(model.warmed) == [1, 6]


def test_old_pictures_go_in_blocks_so_that_most_questions_only_add_to_the_last_one():
    left = [numbers(lean(talk(n), newest=2, most=5)) for n in range(1, 12)]
    assert left[:6] == [[*range(1, n + 1)] for n in range(1, 7)]
    assert left[6:] == [[1, 6, 7], [1, 6, 7, 8], [1, 6, 7, 8, 9], [1, 6, 7, 8, 9, 10], [1, 10, 11]]


def test_at_most_cannot_be_less_than_the_newest():
    with pytest.raises(ValueError, match="most"):
        lean(talk(6), newest=3, most=2)
