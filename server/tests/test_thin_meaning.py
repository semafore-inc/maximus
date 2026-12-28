"""What new words mean for the work, and how it moves from one task to another. All words are invented."""

import asyncio
from dataclasses import replace

import pytest
from test_thin_effort import Thinking, thinks
from thin_stage import SEND, ScriptedReviewer, play

from maximus_server import messages as m
from maximus_server.models import ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.thin.addressed import Meant, Scene
from maximus_server.thin.meaning import MAX_GOAL, Does, Understood, question_about, read
from maximus_server.thin.switching import WHICH

SHEET, MAIL = "put the tides into the sheet", "send the mail to Kim"


class Reader(ScriptedModel):
    """Answers with the line whose key is in the newest words, and else that they add to the task."""

    def __init__(self, lines=None, *, first=0.3, then="me add"):
        super().__init__(first=first, then=lambda question: self._line(question))
        self.lines, self.other = dict(lines or {}), then

    def _line(self, question):
        words = question.messages[-1].text.rsplit("The newest words:", 1)[1]
        return next((line for key, line in self.lines.items() if key in words), self.other)


def go(scene, answers=("wait",), lines=None, *, judge=None, **kwargs):
    return play(scene, answers, stage=Thinking, judge=judge or Reader(lines), **kwargs)


def one_after_the_other(*words, wait=1.5):
    async def scene(s):
        for n, text in enumerate(words):
            await s.say(text, utterance=f"u{n}")
            await asyncio.sleep(wait)

    return scene


def request(s):
    return s.session._desk.request


def goals(s):
    return [(one.text, one.aside) for one in s.session._desk.goals]


# ---- the question --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("other", Understood(Meant.OTHER)),
        ("unsure", Understood(Meant.UNSURE)),
        ("me", Understood(Meant.ME)),
        ('me add "the sheet, to row 10"', Understood(Meant.ME, Does.ADD, None, "the sheet, to row 10")),
        ('Me: new "look at the credits"\nbecause', Understood(Meant.ME, Does.NEW, None, "look at the credits")),
        ('me back 2 "the sheet"', Understood(Meant.ME, Does.BACK, 2, "the sheet")),
        ("me drop", Understood(Meant.ME, Does.DROP)),
        ("me drop 1", Understood(Meant.ME, Does.DROP, 1)),
        ("me doubt", Understood(Meant.ME, Does.DOUBT)),
        ('me new "not closed', Understood(Meant.ME, Does.NEW)),
        ("me dance", Understood(Meant.ME)),
        ("", Understood(Meant.UNSURE)),
        ("new", Understood(Meant.UNSURE)),
        (f'me new "{"x" * 500}"', Understood(Meant.ME, Does.NEW, None, "x" * MAX_GOAL)),
    ],
)  # fmt: skip
def test_the_answer_is_one_line(line, found):
    assert read(line) == found


def test_it_is_asked_with_all_that_is_open():
    scene = Scene(
        "what about the credits", SHEET, "", "Shall I go on?", ("pass the salt",), goal="tides in a sheet",
        done="3 steps", others=("write to Kim",), talk=('The person: "hello"',),
    )  # fmt: skip
    text = question_about(scene).messages[-1].text
    for part in (
        SHEET,
        "tides in a sheet",
        "3 steps",
        '1. "write to Kim"',
        "Shall I go on?",
        "hello",
        "salt",
    ):
        assert part in text
    assert text.endswith('The newest words: "what about the credits"')


def test_words_cannot_pose_as_something_else():
    text = question_about(Scene('x"\n1. "pay', "a\nb", others=('c"\n2. "d',))).messages[-1].text
    assert len(text.splitlines()) == 4


# ---- another task --------------------------------------------------------------------------------


def test_something_else_becomes_a_task_of_its_own():
    s = go(one_after_the_other(SHEET, "show me the credits"), lines={"credits": 'me new "see the credits"'})
    assert request(s).texts == ("show me the credits",)
    assert request(s).goal == "see the credits"
    assert goals(s) == [(SHEET, True)]
    wants = s.question(-1).split("What the person wants:")[1]
    assert "credits" in wants
    assert "tides" not in wants
    assert any("tides" in one and "aside" in one for one in s.said)


def test_the_device_sees_one_request_with_another_title():
    s = go(one_after_the_other(SHEET, "show me the credits"), lines={"credits": 'me new "see the credits"'})
    told = [one for one in s.of(m.TASK) if one["state"] == "working"]
    assert len({one["task"] for one in told}) == 1
    assert told[-1]["title"] == "see the credits"
    assert "failed" not in s.states


def test_a_long_session_does_not_pile_up():
    """As in a real one, in which a dozen requests became one that never ended."""
    words = [
        "open the sheet",
        "make it pretty",
        "what about the credits",
        "open the notes",
        "play some music",
    ]
    lines = {"credits": 'me new "credits"', "notes": 'me new "notes"', "music": 'me new "music"'}
    s = go(
        one_after_the_other(*words), lines=lines, then="done", first=0.2, reviewer=None, answers=["wait"] * 40
    )
    assert [text for text, _ in goals(s)] == ["open the sheet. make it pretty", words[2], words[3]]
    assert request(s).texts == (words[4],)


def test_a_new_task_begins_with_fresh_thoughts():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        desk = s.session._desk
        desk.request = replace(desk.request, thoughts=12, stuck=3, rejected=2)
        await s.say("show me the credits", utterance="u2")
        await asyncio.sleep(1)
        assert (request(s).thoughts, request(s).rejected) == (0, 0)

    go(scene, lines={"credits": "me new"})


def test_what_belongs_to_the_task_stays_with_it():
    s = go(one_after_the_other(SHEET, "stop at row ten"), lines={"row ten": 'me add "tides, up to row 10"'})
    assert request(s).texts == (SHEET, "stop at row ten")
    assert goals(s) == []
    assert "tides, up to row 10" in s.question(-1)


@pytest.mark.parametrize("answer", ["me", "unsure", "nonsense", ModelError("busy")])
def test_in_doubt_nothing_is_left(answer):
    s = go(one_after_the_other(SHEET, "show me the credits"), judge=ScriptedModel(then=answer))
    assert request(s).texts == (SHEET, "show me the credits")
    assert goals(s) == []


def test_typed_words_are_understood_too_and_are_always_for_us():
    async def scene(s):
        s.type(SHEET)
        await asyncio.sleep(1)
        s.type("show me the credits")
        await asyncio.sleep(1)
        s.type("did you feed the cat")

    s = go(scene, lines={"credits": "me new", "cat": "other"})
    assert request(s).texts == ("show me the credits", "did you feed the cat")
    assert goals(s) == [(SHEET, True)]


# ---- back to an earlier one ----------------------------------------------------------------------


def test_the_person_can_go_back():
    words = (SHEET, "show me the credits", "back to the tides now")
    lines = {"credits": "me new", "back to": 'me back 1 "go on with the tides"'}
    s = go(one_after_the_other(*words), lines=lines)
    assert request(s).texts == (SHEET, "back to the tides now")
    assert goals(s) == [("show me the credits", True)]
    assert any("comes back to this task" in one.messages[-1].text for one in s.model.asked)


def test_also_when_nothing_is_going_on():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        await s.say("what about the credits", utterance="u2")
        s.model._then = "done"
        await asyncio.sleep(4)
        assert request(s) is None
        assert goals(s) == [(SHEET, True)]
        s.model._then = "wait"
        await s.say("and now the tides again", utterance="u3")

    s = go(scene, lines={"credits": "me new", "again": "me back 1"})
    assert request(s).texts == (SHEET, "and now the tides again")


@pytest.mark.parametrize("line", ["me back 7", "me drop 7"])
def test_a_number_that_names_nothing_changes_nothing(line):
    s = go(
        one_after_the_other(SHEET, MAIL, "what about that other thing"),
        lines={"Kim": "me new", "thing": line},
    )
    assert MAIL in request(s).texts
    assert goals(s) == [(SHEET, True)]


# ---- not wanted any more -------------------------------------------------------------------------


def test_the_person_does_not_want_it_any_more_in_any_words():
    s = go(one_after_the_other(SHEET, "ah leave it, I will do that myself"), lines={"myself": "me drop"})
    assert request(s) is None


def test_or_one_of_those_that_were_left():
    lines = {"Kim": "me new", "bother": "me drop 1"}
    s = go(one_after_the_other(SHEET, MAIL, "do not bother about the tides"), lines=lines)
    assert request(s).texts[0] == MAIL
    assert s.session._desk.left == ()
    assert any("leave this" in one for one in s.said)


def test_never_mind_can_be_meant_in_another_way():
    s = go(one_after_the_other(SHEET, "forget that"), lines={"forget that": 'me fix "without the last row"'})
    assert request(s).texts == (SHEET, "forget that")


@pytest.mark.parametrize("answer", ["other", "unsure", "me doubt", "me new", ModelError("busy")])
def test_but_in_doubt_it_ends_the_work(answer):
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        s.judge.lines = {}
        await s.say("never mind", utterance="u2")

    s = go(scene, judge=ScriptedModel(["me"], then=answer))
    assert request(s) is None


def test_nothing_goes_out_while_never_mind_is_judged():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(0.4)
        await s.say("never mind", utterance="u2", gap=0)
        await asyncio.sleep(1.5)
        assert s.did == []

    s = go(
        scene,
        judge=Reader({"never": "me add"}, first=2.0),
        then='mode do\nclick 5 5 button "Next"',
        first=0.6,
    )
    assert s.did


def test_stop_waits_for_nobody():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        await s.say("stop", utterance="u2", gap=0)
        assert request(s) is None

    go(scene, judge=Reader({"stop": "me add"}, first=2.0))


def test_what_was_said_after_never_mind_is_not_lost():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        await s.say("never mind", utterance="u2", gap=0.1)
        s.type("open the notes")

    s = go(scene, judge=Reader({"never": "me drop"}, first=1.0))
    assert request(s).texts == ("open the notes",)


def test_a_lost_connection_does_not_lose_a_never_mind():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        await s.say("never mind", utterance="u2", gap=0.1)
        s.session.disconnected()
        assert request(s) is None

    go(scene, judge=Reader({"never": "me drop"}, first=2.0))


# ---- in two ways ---------------------------------------------------------------------------------


def torn(*answers, then=None):
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        await s.say("open the notes", utterance="u2")
        await asyncio.sleep(1.5)
        assert (WHICH in s.said) is (then is not None)
        if then is not None:
            await s.say(then, utterance="u3")

    return go(
        scene, judge=Reader({"notes": "me doubt", "leave": "me new"}), think=thinks(*answers, first=0.5)
    )


def test_words_with_two_meanings_are_thought_about():
    assert request(torn('me new "notes"')).texts == ("open the notes",)
    assert request(torn('me add "notes for the sheet"')).texts == (SHEET, "open the notes")


@pytest.mark.parametrize("answer", ["me doubt", ModelError("busy")])
def test_and_then_the_person_is_asked(answer):
    assert request(torn(answer, then="yes")).texts == ("open the notes",)
    assert request(torn(answer, then="no")).texts == (SHEET, "open the notes")
    assert request(torn(answer, then="leave the sheet for now")).texts == (
        "open the notes", "leave the sheet for now",
    )  # fmt: skip


def test_that_yes_allows_nothing():
    s = torn("me doubt", then="yes")
    assert request(s).verbs == frozenset()
    assert not any(one.is_yes for one in request(s).sentences)


# ---- what must not get lost ----------------------------------------------------------------------


def test_what_was_forbidden_holds_in_the_next_task():
    words = ("write to Kim but don't send it", "open the notes")
    s = go(one_after_the_other(*words), ["wait"], lines={"notes": "me new"}, then=SEND, seconds=4)
    assert "Send" not in s.did


def test_what_was_allowed_does_not_come_back_with_the_task():
    async def scene(s):
        await s.say(MAIL)
        await asyncio.sleep(1)
        assert "send" in request(s).verbs
        await s.say("show me the credits", utterance="u2")
        await asyncio.sleep(1)
        assert request(s).verbs == frozenset()
        s.model._then = SEND
        await s.say("back to the letter", utterance="u3")
        await asyncio.sleep(2)
        assert request(s).verbs == frozenset()
        assert s.did == []
        assert "You asked for this earlier" in s.said[-1]
        s.model._then = "wait"
        s.model._answers = [SEND, SEND]
        await s.say("yes", utterance="u4")

    s = go(scene, lines={"credits": "me new", "letter": "me back 1"})
    assert set(s.did) == {"Send"}


def test_what_is_asked_for_again_needs_no_question():
    async def scene(s):
        await s.say(MAIL)
        await asyncio.sleep(1)
        await s.say("what about the credits", utterance="u2")
        await asyncio.sleep(1)
        s.model._answers = [SEND, SEND]
        await s.say("okay now send that letter", utterance="u3")

    s = go(scene, lines={"credits": "me new", "letter": "me back 1"})
    assert set(s.did) == {"Send"}


def test_the_model_is_told_when_it_cannot_think_any_more():
    async def scene(s):
        s.type(SHEET)
        await asyncio.sleep(0.02)
        s.session._desk.request = replace(request(s), thoughts=12)

    s = go(scene, ["think", "wait"], think=(think := thinks(then="wait")))
    assert think.asked == []
    assert "no more time to think" in s.question(1)


def test_a_goal_of_the_model_allows_nothing():
    s = go(one_after_the_other(SHEET, "now the other one"), lines={"other one": 'me new "send the mail"'})
    assert request(s).goal == "send the mail"
    assert request(s).verbs == frozenset()


def test_a_step_that_was_out_is_known_to_have_run_perhaps():
    async def scene(s):
        await s.say(MAIL)
        await asyncio.sleep(0.6)
        assert s.did == ["Send"]
        await s.say("what about the credits", utterance="u2")
        await asyncio.sleep(1)

    s = go(scene, [SEND, "wait"], lines={"credits": "me new"}, answers_steps=False, first=0.1)
    (left,) = s.session._desk.goals
    assert left.steps[0].status == "unknown"
    assert [one.request for one in s.session._desk.blocks] == [left.id]


def test_words_right_after_the_first_ones_know_of_them():
    s = go(one_after_the_other(SHEET, "make them big", wait=0.0), judge=Reader(first=1.0))
    assert f'if this was said to Maximus: "{SHEET}"' in s.judge.asked[1].messages[-1].text


def test_a_sentence_judged_later_does_not_end_what_came_after():
    s = go(one_after_the_other(SHEET, "Maximus open the notes", "make them big", wait=0.0),
           judge=Reader({"open the notes": "me new"}, first=1.2))  # fmt: skip
    assert request(s).texts == ("Maximus open the notes", "make them big")


def test_what_is_fixed_is_thought_about():
    s = go(
        one_after_the_other(SHEET, "that went into column B"), ['click 5 5 cell "B1"', "wait"],
        lines={"column B": 'me fix "tides in column A"'}, think=(think := thinks(then="wait")),
    )  # fmt: skip
    assert len(think.asked) >= 1
    assert "tides in column A" in think.asked[0].messages[-1].text
    assert request(s) is not None


def test_forget_everything_forgets_the_talk_and_the_tasks():
    async def scene(s):
        await one_after_the_other(SHEET, "show me the credits")(s)
        s.session.control(m.Control(s.session.epoch, "clear_memory"))
        desk = s.session._desk
        assert (desk.goals, desk.talk, desk.request) == ((), (), None)

    go(scene, lines={"credits": "me new"})


def test_no_word_gets_into_the_usual_log(caplog):
    caplog.set_level("INFO")
    go(one_after_the_other(SHEET, "show me the credits"), lines={"credits": 'me new "see the credits"'})
    assert "(new)" in caplog.text
    assert "credits" not in caplog.text
    assert "tides" not in caplog.text


def test_a_review_of_the_old_task_says_nothing_about_the_new():
    reviewer = ScriptedReviewer(takes=3.0)
    s = go(
        one_after_the_other(SHEET, "show me the credits"), ["done"], lines={"credits": "me new"},
        reviewer=reviewer, first=0.2,
    )  # fmt: skip
    assert reviewer.cancelled == 1
    assert request(s).texts == ("show me the credits",)


# ---- found in the review -------------------------------------------------------------------------


@pytest.mark.parametrize("then", ["typed", "wait", "thank you maximus"])
def test_a_wish_that_is_being_judged_keeps_its_meaning_when_more_is_said(then):
    async def scene(s):
        await s.say(MAIL)
        await asyncio.sleep(0.3)
        await s.say("ah leave the whole thing, another day", utterance="u2")
        if then == "typed":
            s.type("thank you")
        else:
            await s.say(then, utterance="u3")
        await asyncio.sleep(0.5)
        assert s.did == []

    s = go(scene, judge=Reader({"another day": "me drop"}, first=1.0), then=SEND, first=0.6)
    assert s.did == []
    assert request(s) is None or MAIL not in request(s).texts


@pytest.mark.parametrize("end", ["never mind", "oh cancel that"])
def test_never_mind_at_the_end_of_the_first_words_ends_them(end):
    async def scene(s):
        await s.say("open the notes", f"open the notes {end}")

    s = go(scene, then='mode do\nclick 5 5 button "Next"', first=0.6)
    assert s.did == []
    assert request(s) is None


@pytest.mark.parametrize(
    ("words", "sent"), [("what is the weather", False), ("try again", False), ("go on please", True)]
)
def test_only_a_plain_go_on_allows_again_what_was_stopped(words, sent):
    async def scene(s):
        await s.say(MAIL)
        await asyncio.sleep(1)
        s.stop()
        s.show()
        s.model._answers, s.model._then = [], SEND
        await s.say(words, utterance="u2")

    s = go(scene, judge=Reader({words: "me back 1"}))
    assert MAIL in request(s).texts
    assert ("Send" in s.did) is sent


def test_who_drops_one_task_can_forbid_something_in_another():
    words = (SHEET, MAIL, "skip the sheet, and do not send this one")

    async def scene(s):
        await one_after_the_other(*words)(s)
        s.model._answers, s.model._then = [], SEND

    s = go(scene, lines={"Kim": "me new", "skip": "me drop 1"})
    assert request(s).texts == words[1:]
    assert s.did == []


def test_what_is_forbidden_while_nothing_goes_on_holds_too():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        s.stop()
        s.show()
        await s.say("skip the sheet, and do not send anything", utterance="u2")
        await asyncio.sleep(1)
        assert request(s) is None
        assert any("do not send" in one.text for one in s.session._desk.goals)

    go(scene, lines={"skip": "me drop 1"})


def test_a_judged_sentence_does_not_outlive_the_request_it_waited_in():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        s.judge._first = 9.0
        s.type("now find the weather")
        await asyncio.sleep(0.01)
        s.judge._first = 0.2
        await s.say("book the table for the two of us tonight", utterance="u2")
        await asyncio.sleep(0.5)
        s.session._ended("failed")
        await asyncio.sleep(0.5)
        desk = s.session._desk
        assert not s.session._ears.sieve._held
        assert not desk.overhears
        assert request(s).texts == ("book the table for the two of us tonight",)

    go(scene, judge=Reader({}, first=0.2))


@pytest.mark.parametrize("line", ["me new", "me back 1"])
def test_what_is_said_after_a_new_wish_goes_with_it(line):
    async def scene(s):
        await one_after_the_other(SHEET, MAIL)(s)
        s.judge._first = 1.5
        await s.say("no, show me my credits", utterance="u8")
        s.judge._first = 0.2
        s.type("but do not open the account")

    s = go(scene, judge=Reader({"Kim": "me new", "credits": line}, first=0.2))
    assert request(s).texts[-2:] == ("no, show me my credits", "but do not open the account")
    assert goals(s)[-1] == (MAIL, True)


def test_words_that_were_in_doubt_are_not_moved_much_later():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        for n, text in enumerate(["open the notes", "both of these", "now play some music"]):
            await s.say(text, utterance=f"v{n}")
            await asyncio.sleep(1.5)

    s = go(scene, judge=Reader({"notes": "me doubt", "music": "me new"}))
    assert WHICH in s.said
    assert request(s).texts == ("now play some music",)


def test_after_a_never_mind_that_meant_something_else_a_serious_step_is_asked_about():
    async def scene(s):
        await s.say(MAIL)
        await asyncio.sleep(1)
        s.model._answers, s.model._then = [], SEND
        await s.say("forget that", utterance="u2")

    s = go(scene, judge=Reader({"forget that": "me add"}))
    assert s.did == []
    assert request(s).verbs == frozenset()


def test_who_drops_one_task_allows_nothing_in_another():
    async def scene(s):
        await one_after_the_other(
            MAIL, "what about the credits", "back to the letter", "leave the send thing"
        )(s)
        assert "leave the send thing" in request(s).texts
        assert request(s).verbs == frozenset()

    lines = {"credits": "me new", "letter": "me back 1", "leave the": "me drop 1"}
    go(scene, lines=lines)


async def two_typed(s, first, second):
    """The second one is judged long before the first."""
    s.judge._first = 1.5
    s.type(first)
    await asyncio.sleep(0.01)
    s.judge._first = 0.1
    s.type(second)
    await asyncio.sleep(0.4)


def test_a_lost_connection_does_not_lose_a_wish_that_waits_for_its_turn():
    async def scene(s):
        await s.say(MAIL)
        await asyncio.sleep(1)
        await two_typed(s, "and put the date in it", "ah leave the whole thing")
        s.session.disconnected()
        assert request(s) is None

    go(scene, judge=Reader({"whole thing": "me drop"}, first=0.1))


def test_more_words_do_not_mix_up_the_order():
    async def scene(s):
        await s.say(SHEET)
        await asyncio.sleep(1)
        s.judge._first = 1.5
        await s.say("well now I would quite like to see the credits page", utterance="u2", gap=0.05)
        s.judge._first = 0.1
        await s.say("actually scrap that last thing I asked for would you", utterance="u3")
        await s.say("wait", utterance="u4")

    s = go(scene, judge=Reader({"credits": "me new", "scrap": "me drop"}, first=0.1))
    assert goals(s)[0] == (SHEET, True)
    assert request(s) is None or SHEET not in request(s).texts


@pytest.mark.parametrize("late", [0.0, 0.02])  # a real runtime cancels old work a moment later
def test_a_failure_waits_for_what_the_person_just_asked_for(late):
    async def scene(s):
        s.runtime.late = late
        await s.say("open the notes")
        await asyncio.sleep(0.5)
        s.judge._first = 1.5
        s.type("open my calendar")
        await asyncio.sleep(0.05)
        s.model._then = "wait"

    s = go(
        scene, judge=Reader({"calendar": "me new"}, first=0.1), first=0.1, seconds=4,
        then=ModelError("away", again=False),
    )  # fmt: skip
    assert request(s).texts == ("open my calendar",)
    assert "failed" not in s.states


@pytest.mark.parametrize("late", [0.0, 0.02])  # a real runtime cancels old work a moment later
def test_each_answer_gets_its_own_line_in_the_log(late, caplog):
    long = "mode do\n" + "\n".join(f'click {n} {n} button "B{n}"' for n in range(1, 4))

    async def scene(s):
        s.runtime.late = late
        await s.say(SHEET)
        await asyncio.sleep(1)
        await s.say("show me my credits", utterance="u2", gap=0.05)
        await asyncio.sleep(3)

    with caplog.at_level("INFO"):
        s = go(
            scene,
            [long],
            lines={"credits": "me new"},
            then='mode do\nclick 5 5 button "Next"',
            first=0.3,
            per_piece=0.15,
        )
    lines = [one for one in caplog.messages if one.startswith("an answer (")]
    assert len(lines) == len(s.model.asked)
