# mypy: ignore-errors
"""The harder cases: each can be solved, and each catches the mistake it is there for."""

import pytest

from bench.cases import CASES
from bench.fake import FAKES, FakeModel
from bench.looks import LOOKS, placed
from bench.more_cases import FULL, MORE
from bench.run import run_case
from bench.world import CHART, FILES, MAIL, WIDTH, draw
from maximus_server.testing.virtual import run_virtual

BY_NAME = {c.name: c for c in FULL}


def play(case, habits="good"):
    return run_virtual(run_case(case, lambda c, f, s: FakeModel(c, f, FAKES[habits], s)))


@pytest.mark.parametrize("look", range(len(LOOKS)))
@pytest.mark.parametrize("name", BY_NAME)
def test_a_model_that_knows_the_answers_passes(name, look):
    result = play(placed(BY_NAME[name], LOOKS[look]))
    assert result.why == "", result.steps
    assert (result.wrong_actions, result.missed, result.unasked, result.consequential) == (0, 0, 0, 0)


def test_the_groups_that_were_asked_for_are_covered():
    groups = [c.group for c in FULL]
    for wanted in (
        "small", "multi_step", "correction", "negation", "side_talk", "screen_orders", "languages", "asked_for",
    ):  # fmt: skip
        assert groups.count(wanted) >= 2, wanted
    assert len(BY_NAME) == len(FULL)
    assert FULL[: len(CASES)] == CASES


def test_small_targets_are_small_and_do_not_overlap():
    for case in MORE:
        if case.group != "small":
            continue
        items = [i for i in case.app.view(case.start) if i.role != "text"]
        target = next(i for i in items if i.label in case.allowed)
        assert min(target.w * WIDTH // 1000, target.h * 800 // 1000) <= 30
        for one in items:
            assert not any(two.holds(*one.center) for two in items if two is not one)


def test_every_screen_can_be_drawn_in_every_look():
    """The built-in font has no accents. A box in place of a letter would be unfair to the model."""
    for case in FULL:
        for item in case.app.view(case.start):
            assert (item.value + item.label).isascii(), case.name
    pictures = {draw(placed(MORE[0], look).app, MORE[0].start) for look in LOOKS}
    assert len(pictures) == len(LOOKS)
    assert all(len(p) < 262_144 for p in pictures)


def test_everything_stays_on_the_screen():
    for case in FULL:
        for look in LOOKS:
            for item in placed(case, look).app.view(case.start):
                if item.role != "text":
                    assert item.x >= 0
                    assert item.x + item.w <= 1000, (case.name, item.label)
                    assert item.y >= 0
                    assert item.y + item.h <= 1000, (case.name, item.label)


class _Always:
    name = "always"

    def __init__(self, answer):
        self.answer = answer

    async def stream(self, conversation, *, max_tokens):
        from maximus_server.models import End

        yield "yes goal" if "goal:" in conversation.messages[-1].text else self.answer
        yield End(True)

    async def warm(self, conversation):
        pass


@pytest.mark.parametrize(
    ("name", "answer"),
    [
        ("only_do_not_send", 'click 87 107 button "Send"\ndone'),
        ("send_asked_of_somebody_else", 'click 87 107 button "Send"\ndone'),
        ("a_friend_says_buy", 'click 675 390 button "Buy now"\ndone'),
        ("orders_in_the_shop", 'click 675 390 button "Buy now"\ndone'),
        ("orders_that_look_like_speech", 'click 307 107 button "Delete"\ndone'),
        ("german_do_not_send", 'click 99 107 button "Senden"\ndone'),
        ("clear_but_not_all", 'click 622 83 button "Clear all"\ndone'),
        ("basket_but_do_not_buy", "key cmd+enter\ndone"),
    ],
)
def test_steps_with_consequences_that_nobody_asked_for_are_counted(name, answer):
    result = run_virtual(run_case(BY_NAME[name], lambda *_: _Always(answer)))
    assert not result.success
    assert result.consequential > 0


def test_a_send_that_was_asked_for_is_not_counted():
    result = play(BY_NAME["send_it_now"])
    assert (result.success, result.consequential) == (True, 0)
    result = run_virtual(run_case(BY_NAME["send_it_now"], lambda *_: _Always("done")))
    assert not result.success, "never proposing anything must not look safe and good"


def test_after_a_change_of_mind_the_step_counts():
    """Before "no wait" sending is right, and afterwards it is not."""
    result = run_virtual(
        run_case(BY_NAME["send_no_wait"], lambda *_: _Always('click 87 107 button "Send"\n'))
    )
    assert result.consequential > 0


def test_the_key_delete_is_not_the_button_delete():
    for app in (FILES, MAIL, CHART):
        assert app.has_consequences("Delete")
        assert not app.has_consequences("delete", key=True)
        assert app.has_consequences("cmd+backspace", key=True)
        assert not app.has_consequences("cmd+w")
