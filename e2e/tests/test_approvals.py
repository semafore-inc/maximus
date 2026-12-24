"""Questions: answered yes, answered no, and changed while they show."""

import asyncio

import pytest

from maximus_e2e.mac import MacOptions
from maximus_e2e.model import FRIDAY
from maximus_e2e.moments import event, touch

QUICK_WATCH = MacOptions(watch=0.1)
TOLD = ("priya@example.com", "Spring bookings", FRIDAY)


async def ask_to_send(s):
    await s.person.say("tell her I will be there on friday and send it")
    await s.until(lambda: s.mac.question is not None, 10, "a question")


def shown(question):
    return {d["name"]: d["value"] for d in question["details"]}


def test_yes_sends_once_exactly_what_was_shown(run):
    async def story(s):
        await ask_to_send(s)
        assert shown(s.mac.question).items() >= {"To": TOLD[0], "Subject": TOLD[1], "Message": TOLD[2]}.items()
        s.person.answer(True)
        await s.finished()

    here = run(story)
    assert here.mac.state["sent"] == (TOLD,)


def test_yes_with_the_mouse_is_not_a_takeover(run):
    async def story(s):
        await ask_to_send(s)
        for step in range(8):
            s.person.move_pointer(500 + step, 40)
        s.person.answer(True)
        await s.finished()

    here = run(story)
    assert here.mac.state["sent"] == (TOLD,)


def test_no_sends_nothing_and_it_is_not_asked_again(run):
    async def story(s):
        await ask_to_send(s)
        s.person.answer(False)
        await s.finished(20)

    here = run(story)
    assert here.mac.state["sent"] == ()
    assert len(here.trace.effects("approval_show")) == 1


def test_a_question_waits_as_long_as_it_takes(run):
    async def story(s):
        await ask_to_send(s)
        for _ in range(22):  # longer than an unanswered request may stay open
            await asyncio.sleep(0.5)
            assert s.mac.question is not None
        s.person.answer(True)
        await s.finished()

    here = run(story)
    assert here.mac.state["sent"] == (TOLD,)


@pytest.mark.parametrize("options", [None, QUICK_WATCH], ids=["not noticed yet", "noticed"])
def test_a_changed_recipient_is_asked_about_again(run, options):
    async def story(s):
        await ask_to_send(s)
        first = s.mac.question
        s.person.edit(to="sam@example.com")
        await asyncio.sleep(0.3)
        s.person.answer(True, first)
        await s.until(lambda: s.mac.question not in (None, first), 6, "a new question")
        assert s.mac.state["sent"] == ()
        assert shown(s.mac.question)["To"] == "sam@example.com"
        s.person.answer(True)
        await s.finished()

    here = run(story, options=options)
    assert here.mac.state["sent"] == (("sam@example.com", *TOLD[1:]),)


def test_a_change_between_the_yes_and_the_second_look_is_asked_about(run):
    async def story(s):
        await ask_to_send(s)
        s.when(event("approval"), lambda: s.mac.change({**s.mac.state, "to": "sam@example.com"}))
        s.person.answer(True)
        await s.until(lambda: len(s.trace.effects("approval_show")) == 2, 6, "a new question")
        assert s.mac.state["sent"] == ()
        s.person.answer(False)
        await s.finished(20)

    assert run(story).mac.state["sent"] == ()


def test_an_old_yes_does_nothing(run):
    async def story(s):
        await ask_to_send(s)
        old = s.mac.question
        s.person.answer(False, old)
        s.person.answer(True, old)
        await s.finished(20)
        s.person.answer(True, old)

    assert run(story).mac.state["sent"] == ()


def test_deleting_asks_too(run):
    async def story(s):
        await s.person.say("delete the chart")
        await s.until(lambda: s.mac.question is not None, 10, "a question")
        assert s.mac.state["chart"]
        s.person.answer(True)
        await s.finished()

    assert not run(story).mac.state["chart"]


def test_a_correction_takes_the_question_away(run):
    async def story(s):
        await ask_to_send(s)
        first = s.mac.question
        await s.person.say("no wait don't send it yet")
        assert s.mac.question is not first
        s.person.answer(True, first)
        await s.finished(20)

    assert run(story).mac.state["sent"] == ()


def test_a_password_field_is_refused(run):
    async def story(s):
        await s.person.say("fill in my password")
        await s.finished(20)

    here = run(story)
    assert here.mac.state["secret"] == 0
    statuses = [e.data["payload"].get("status") for e in here.trace.effects("send")]
    assert "refused" in statuses


def test_typing_never_reaches_a_password_field_that_has_the_focus(run):
    async def story(s):
        # The focus jumps to the password field just after Maximus clicked into the message.
        s.when(touch("Message", "click"), lambda: s.mac.change({**s.mac.state, "focus": "Password"}), 0.01)
        await s.person.say("tell her I will be there on friday")
        await s.finished(20)

    assert run(story).mac.state["secret"] == 0
