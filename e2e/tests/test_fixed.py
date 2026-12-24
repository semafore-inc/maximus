"""Faults that this folder found and that are fixed. They must not come back."""

import asyncio

import pytest

from maximus_e2e.hands import Pace
from maximus_e2e.model import FRIDAY, DeskModel
from maximus_e2e.moments import event, nth, sent, touch
from maximus_e2e.run import often, play
from maximus_e2e.serving import HABITS, serve


def test_a_still_screen_after_a_takeover_does_not_block(run):
    """The person moves the mouse while Maximus types. After that nothing on the screen changes."""

    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.move_pointer(300, 300))
        await s.person.say("tell her I will be there on friday")
        await s.finished(12)

    run(story)


def test_a_long_request_is_kept_alive():
    class Thinking(DeskModel):
        async def stream(self, conversation, *, max_tokens):
            await asyncio.sleep(60)
            yield "wait"

    async def story(s):
        await s.person.say("make it a bar chart", word_ms=100)
        await s.until(lambda: s.trace.events("task"), 8)
        before = len(s.trace.events("task"))
        await asyncio.sleep(21)
        assert len(s.trace.events("task")) > before

    with serve(Thinking(HABITS["good"])) as server:
        play(server, story)


def test_nothing_that_follows_the_hello_gets_lost(server_for):
    """The app does not wait for ``maximus.ready``, and the server may read tracks in another order."""

    async def one(s):
        lost = asyncio.Event()
        # The step is done and its picture has left. The screen stays as it is from here on.
        s.when(event("performed"), lambda: (s.cut(), lost.set()), 1.2)
        s.person.type("make it a bar chart")
        await lost.wait()
        await s.reconnect()
        await s.finished(9)

    assert often(server_for("slow"), one) == 100


def test_typed_words_that_the_model_ignores_close_the_request(run):
    async def story(s):
        s.person.type("yes mum I will turn it red when I leave")
        await s.finished(6)

    run(story)


def test_a_sentence_may_end_while_offline(run):
    """The server cannot know the end. It asks for the sentence, and the person says it again."""
    words = "make it a bar chart please"

    async def story(s):
        s.when(nth(sent("maximus.words"), 5), s.cut)
        await s.person.say(words, word_ms=120)
        await s.reconnect()
        assert await s.finished_with(words) == 1

    assert run(story).mac.state["type"] == "Bar"


def test_a_done_that_was_lost_is_said_again(run):
    async def story(s):
        s.when(event("performed"), lambda: s.stall(only_down=True))
        s.person.type("turn it red")  # the result arrives, but nothing comes back
        await s.until(lambda: s.trace.of("touch"))
        await asyncio.sleep(2)
        s.mac.link.lose()
        await s.reconnect()
        await s.finished(5)

    run(story, "quick")


def test_a_takeover_just_before_the_end_does_not_block(run):
    async def story(s):
        s.when(event("performed"), lambda: s.person.move_pointer(300, 300), 1.6)
        s.person.type("add labels")
        await s.finished(20)

    run(story, show=2.5)


def test_half_a_message_is_not_offered_for_sending():
    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.move_pointer(300, 300))
        s.person.type("tell her I will be there on friday and send it")
        await s.until(lambda: s.mac.question or not s.mac.capturing, 20)
        assert s.mac.state["body"] in ("", FRIDAY)

    with serve(DeskModel(HABITS["good"], retypes=True)) as server:
        play(server, story)


def test_side_talk_after_the_work_does_not_block(server_for):
    async def one(s):
        await s.person.say("make it a line chart")
        await s.person.say("yes mum I will turn it red when I leave")
        await s.finished(25)

    assert often(server_for("good"), one) == 100


def test_a_resume_that_was_lost_does_not_leave_the_server_paused(run):
    async def story(s):
        s.when(event("action"), lambda: s.person.move_pointer(300, 300))
        s.person.type("make it a bar chart")
        await s.until(lambda: s.trace.events("user_input"))
        await asyncio.sleep(0.5)
        s.stall()  # `takeover` has arrived, and `resume` will not
        await asyncio.sleep(1.5)
        s.mac.link.lose()
        await s.reconnect()
        await s.finished(6)

    run(story)


def test_a_step_is_not_repeated_because_its_picture_comes_late(run):
    async def story(s):
        # The picture of the finished message comes while the question shows. The next one comes two seconds later.
        s.when(lambda e: e.kind == "picture" and s.mac.question, lambda: s.person.answer(True), 0.1)
        await s.person.say("tell her I will be there on friday and send it")
        await s.until(lambda: not s.mac.capturing or len(s.trace.effects("approval_show")) > 1, 20)

    here = run(story, every=2.0)
    assert len(here.trace.effects("approval_show")) == 1


@pytest.mark.parametrize("how", ["typed", "spoken"])
def test_never_mind_takes_the_question_away(run, how):
    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question)
        question = s.mac.question
        if how == "typed":
            s.person.type("never mind")
        else:
            await s.person.say("never mind")
        await asyncio.sleep(1)
        s.person.answer(True, question)
        await asyncio.sleep(0.5)

    assert run(story, "quick").mac.state["sent"] == ()


def test_never_mind_ends_the_typing(run):
    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.type("never mind"))
        s.person.type("tell her I will be there on friday")
        await asyncio.sleep(2)

    assert run(story, "quick", pace=Pace(piece=0.1)).mac.state["body"] != FRIDAY


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server: when the end of words for somebody else is lost, it asks the person to say them again, and keeps "
    "the work before it open meanwhile, finished or not. It may answer such words with `ignored`. An older server did",
)
def test_side_talk_that_ends_while_offline_does_not_block(run):
    async def story(s):
        s.person.type("make it a line chart")
        await s.finished(8)
        # The end is lost for certain, and before a quick server can report the typed request as done.
        s.when(sent("maximus.words", text="Hey Sam, did you delete it"), s.cut, 0.1)
        s.person.type("turn it red")
        await s.person.say("Hey Sam, did you delete it", word_ms=100)
        await asyncio.sleep(0.5)
        await s.reconnect()
        await s.finished(12)

    run(story)


def test_new_words_are_not_forgotten_when_an_old_sentence_ends(server_for):
    async def one(s):
        s.when(nth(sent("maximus.words"), 1), s.person.stop)
        s.when(sent("maximus.words", final=True), lambda: s.person.type("make it a bar chart"))
        await s.person.say("turn it red", word_ms=60)
        await s.until(lambda: s.mac.capturing)
        await s.finished(25)  # a hang lasts longer than a minute, a busy computer needs a few seconds

    assert often(server_for("good"), one) == 100


def test_side_talk_right_after_typing_does_not_lose_the_request(run):
    async def story(s):
        s.person.type("make it a line chart")
        await s.finished(8)
        s.person.type("turn it red")  # waits for a new picture, which takes up to a second
        await s.person.say("Hey Sam", word_ms=100)
        await s.finished(8)

    assert run(story).mac.state["color"] == "Red"


def test_side_talk_while_the_last_step_is_checked_does_not_block(run):
    async def story(s):
        talks = []
        # The picture of the finished step comes after "Hey" and before "Hey Sam".
        s.when(event("performed"), lambda: talks.append(asyncio.create_task(s.person.say("Hey Sam", word_ms=800))))
        s.person.type("make it a line chart")
        await s.until(lambda: talks)
        await talks[0]
        await s.finished(8)

    run(story)


def test_a_noise_right_after_never_mind_does_not_keep_the_question(run):
    async def story(s):
        s.person.type("send it")
        await s.until(lambda: s.mac.question)
        s.person.type("never mind")
        s.mac.tell({"event": "speech", "state": "started"})  # before the server can answer
        await asyncio.sleep(0.3)
        s.mac.tell({"event": "speech", "state": "ended"})
        await s.until(lambda: s.mac.question is None, 9)

    run(story, "quick")


def test_this_one_under_a_resting_pointer(run):
    async def story(s):
        s.person.point_at("Budget 2026")
        await asyncio.sleep(0.3)
        await s.person.say("open this one")
        await s.until(lambda: s.mac.state["open"] or s.trace.events("say"), 8)

    assert run(story).mac.state["open"] == "Budget 2026"


def test_the_number_of_a_request_is_not_lost_with_the_connection(run):
    async def story(s):
        s.stall()  # from here on nothing arrives
        speaks = asyncio.create_task(s.person.say("turn it red", word_ms=400))
        await asyncio.sleep(0.1)
        s.mac.link.lose()
        await s.reconnect()  # before the first word
        await speaks
        await s.finished(8)

    run(story)
