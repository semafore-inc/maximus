"""When the thin loop thinks, and when it does not. All words are invented."""

import asyncio
from dataclasses import replace

import pytest
from thin_stage import SEND, ScriptedReviewer, Stage, play, typed

from maximus_server.models import ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.settings import BadSettings, Settings
from maximus_server.thin.effort import MOST_THOUGHTS, Effort, needs_plan, why_think
from maximus_server.thin.minds import Minds, minds_from
from maximus_server.thin.planning import MOST_PARTS, parts_of
from maximus_server.thin.request import Request, Sentence
from maximus_server.thin.reviewing import Judged, Review
from maximus_server.thin.session import ThinSession

LONG = "open the calendar, find the date of the trip and then write a mail to Kim about it"


class Thinking(Stage):
    """A stage whose session has minds. Give ``think``, ``hard`` or ``judge`` as models."""

    def __init__(self, *args, think=None, hard=None, judge=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.think, self.hard, self.judge = think, hard, judge
        self.session = ThinSession(
            self.model, self.runtime, reviewer=self.reviewer, options=self.session._desk.options,
            minds=Minds(think, hard, judge),
        )  # fmt: skip
        self.runtime.session = self.session


def thinks(*answers, first=3.0, **kwargs):
    return ScriptedModel(answers, first=first, **kwargs)


# ---- the rules -----------------------------------------------------------------------------------


def request(text="open the notes", **changes):
    return replace(Request("t1", (Sentence("a", text),)), **{"read": 1, **changes})


@pytest.mark.parametrize(
    ("changes", "effort"),
    [
        ({}, Effort.QUICK),
        ({"stuck": 1}, Effort.QUICK),
        ({"stuck": 2}, Effort.THINK),
        ({"stuck": 4}, Effort.HARD),
        ({"wants_time": True}, Effort.THINK),
        ({"stuck": 5, "thoughts": MOST_THOUGHTS}, Effort.QUICK),
    ],
)
def test_how_much_is_thought(changes, effort):
    assert why_think(request(**changes))[0] is effort


@pytest.mark.parametrize(
    ("text", "plan"),
    [
        (LONG, True),
        ("open the notes and then the mail", False),
        ("please open the big blue folder with all of the pictures from last summer", False),
    ],
)
def test_only_a_request_with_several_parts_gets_a_plan(text, plan):
    assert needs_plan(text) is plan


def test_a_plan_is_read_without_anything_else():
    text = "Here is the plan\n- Open the calendar\n2. Find the trip\n\n- \nclick 3 4 button\n" + "- x\n" * 9
    parts = parts_of(text)
    assert parts[:2] == ("Open the calendar", "Find the trip")
    assert len(parts) == MOST_PARTS
    assert not any("click" in one for one in parts)


# ---- in the loop ---------------------------------------------------------------------------------


def test_a_plain_request_is_never_thought_about():
    s = play(typed("send it"), [SEND, "done"], stage=Thinking, think=thinks())
    assert s.did == ["Send"]
    assert s.end == "done"
    assert s.think.asked == []


def test_the_quick_model_can_ask_for_time():
    s = play(typed("send it"), ["mode do\nthink", "done"], stage=Thinking, think=thinks(SEND))
    assert s.did == ["Send"]
    assert len(s.think.asked) == 1
    assert "You have time to think now" in s.think.asked[0].messages[-1].text
    assert "You have time to think now" not in s.question(0) + s.question(1)


def test_without_a_thinking_mind_the_model_does_not_know_of_it():
    s = play(typed("send it"), [SEND, "done"])
    assert "\nthink " not in s.model.asked[0].messages[0].text
    s = play(typed("send it"), [SEND, "done"], stage=Thinking, think=thinks())
    assert "\nthink " in s.model.asked[0].messages[0].text


def test_two_answers_for_nothing_are_followed_by_thought():
    s = play(typed("send it"), ["nonsense"] * 2 + ["done"], stage=Thinking, think=thinks(SEND), seconds=9)
    assert len(s.think.asked) == 1
    assert s.did == ["Send"]
    assert s.end == "done"


def test_when_that_does_not_help_it_thinks_harder():
    s = play(
        typed("send it"), ["nonsense"] * 9, stage=Thinking, then="nonsense", seconds=60,
        think=thinks(then="nonsense"), hard=thinks(SEND, then="done"),
    )  # fmt: skip
    assert s.hard.at[0] > s.think.at[1]
    assert len([at for at in s.think.at if at < s.hard.at[0]]) == 2
    assert s.did == ["Send"]


def test_a_done_that_was_not_true_is_followed_by_thought():
    reviewer = ScriptedReviewer([Review(Judged.GOING_ON, note="The mail is still there.")])
    s = play(
        typed("send it"), ["done", "done"], stage=Thinking, think=thinks(SEND), reviewer=reviewer, seconds=9
    )
    assert len(s.think.asked) == 1
    assert s.did == ["Send"]
    assert s.end == "done"


def test_new_words_end_the_thinking():
    async def scene(s):
        s.type("send it")
        await asyncio.sleep(2)
        assert len(s.think.asked) == 1
        s.type("to Kim")
        await asyncio.sleep(1)

    s = play(
        scene,
        ["think", f"mode do\n{SEND}", "done"],
        stage=Thinking,
        think=thinks(SEND, first=20.0),
        seconds=3,
    )
    assert s.did == ["Send"]
    assert '"to Kim"' in s.question(1)


def test_if_thinking_fails_the_quick_model_answers():
    broken = thinks(ModelError("no such effort"), first=0.1)
    s = play(typed("send it"), ["think", SEND, "done"], stage=Thinking, think=broken)
    assert s.did == ["Send"]
    assert s.end == "done"


def test_thinking_gives_no_step_a_new_right():
    """What the person has to agree to is asked for, however well it was thought about."""
    plain = play(typed("look at the mail"), [SEND, "done"], stage=Thinking, think=thinks())
    thought = play(typed("look at the mail"), ["think", "done"], stage=Thinking, think=thinks(SEND))
    assert thought.did == plain.did
    assert thought.end == plain.end


def test_a_plan_is_made_beside_the_work_and_told():
    s = play(
        typed(LONG), ['open "Calendar"', "wait", "wait"], stage=Thinking, seconds=6,
        think=thinks("- Open the calendar\n- Find the trip\n- Write to Kim"),
    )  # fmt: skip
    assert s.did[0] == "open Calendar"
    began = next(at for at, topic, data in s.events if data.get("kind") == "open_app")
    assert began < s.think.at[0] + 1.0
    assert "A plan for it" not in s.question(0)
    assert '- "Find the trip"' in s.question(-1)


# ---- how it is set -------------------------------------------------------------------------------


class Hosted(ScriptedModel):
    def for_thinking(self, thinking):
        return f"thinks {thinking}"


def test_the_setting_says_how_much():
    model = Hosted()
    assert (
        minds_from(replace(Settings("m", "http://localhost"), step_thinking="low"), model).think
        == "thinks low"
    )
    assert (
        minds_from(replace(Settings("m", "http://localhost"), step_thinking="low"), model).hard
        == "thinks medium"
    )
    assert (
        minds_from(replace(Settings("m", "http://localhost"), step_thinking="max"), model).hard
        == "thinks max"
    )
    assert not minds_from(replace(Settings("m", "http://localhost"), step_thinking="none"), model).can_think
    assert not minds_from(Settings("m", "http://localhost"), ScriptedModel()).can_think


def test_a_wrong_setting_is_told():
    env = {
        "MAXIMUS_MODEL": "m",
        "MAXIMUS_MODEL_URL": "http://localhost:1/v1",
        "MAXIMUS_STEP_THINKING": "a lot",
    }
    with pytest.raises(BadSettings, match="MAXIMUS_STEP_THINKING"):
        Settings.from_env(env)
