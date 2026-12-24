"""Known faults. Each is the shortest scenario that shows one, written as it should work.

They are expected to fail. When one is fixed, pytest reports it as a failure ("XPASS"), and the mark has to go.
The simulated Mac does here exactly what the contract asks and the Mac app does, and nothing more.
"""

import asyncio

import pytest

from maximus_e2e.mac import AS_THE_APP, MacOptions
from maximus_e2e.model import FRIDAY, DeskModel
from maximus_e2e.moments import event, nth, sent, touch
from maximus_e2e.run import often, play
from maximus_e2e.serving import HABITS, Options, serve

APP = MacOptions(**AS_THE_APP)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, work.py `_ignore`: when the model answers `ignore` to typed words, the server drops that "
    "answer and does nothing more. It neither asks again nor closes the request",
)
def test_typed_words_that_the_model_ignores_leave_the_request_open(run_as_is):
    async def story(s):
        s.person.type("yes mum I will turn it red when I leave")
        await s.finished(6)

    run_as_is(story)


@pytest.mark.xfail(
    raises=AssertionError,
    reason="contract: the pointer is only sent when it moves while the screen is on, so a pointer that already rested "
    "on the thing is unknown to the server",
)
def test_this_one_under_a_resting_pointer(run_as_is):
    async def story(s):
        s.person.point_at("Budget 2026")
        await asyncio.sleep(0.3)
        await s.person.say("open this one")
        await s.until(lambda: s.mac.state["open"] or s.trace.events("say"), 8)

    assert run_as_is(story).mac.state["open"] == "Budget 2026"


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, session.py `reconnected`: a sentence that ends while the connection is down never ends for the "
    "server. It goes on taking the person to be speaking, so it never finishes the request",
)
def test_a_sentence_that_ends_while_offline_blocks_the_server(run_as_is):
    async def story(s):
        s.when(nth(sent("maximus.words"), 5), s.cut)
        await s.person.say("make it a bar chart please", word_ms=120)
        await s.reconnect()
        await s.finished(6)  # the core gives up at 10 seconds, with the work half done

    run_as_is(story)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, session.py `reconnected`: if `done` is lost with the connection, the server does not send it again "
    "after `maximus.hello`, because the request is over for it. The device waits, with the screen on",
)
def test_a_done_that_was_lost_is_not_said_again(run_as_is):
    async def story(s):
        s.when(event("performed"), lambda: s.stall(only_down=True))
        s.person.type("turn it red")  # the result arrives, but nothing comes back
        await s.until(lambda: s.trace.of("touch"))
        await asyncio.sleep(2)
        s.mac.link.lose()
        await s.reconnect()
        await s.finished(5)

    run_as_is(story, "quick")


@pytest.mark.xfail(
    raises=AssertionError,
    strict=False,  # a race between two tracks
    reason="server, session.py `_respond`: the end of an older sentence that arrives together with new words takes "
    "back that the new words are ready, so the model is never asked about them",
)
def test_new_words_are_not_forgotten_when_an_old_sentence_ends(server_for):
    async def one(s):
        s.when(nth(sent("maximus.words"), 1), s.person.stop)
        s.when(sent("maximus.words", final=True), lambda: s.person.type("make it a bar chart"))
        await s.person.say("turn it red", word_ms=60)
        await s.until(lambda: s.mac.capturing)
        await s.finished(8)

    assert often(server_for("good", Options()), one, APP) == 100


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, session.py `reconnected`: a `resume` that is lost with the connection leaves the server paused for "
    "ever. The core has sent it and does not repeat it. A new connection should end the pause: the core tells the "
    "server again if the person is still busy",
)
def test_a_resume_that_was_lost_leaves_the_server_paused(run_as_is):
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

    run_as_is(story)


@pytest.mark.xfail(
    raises=AssertionError,
    reason="server, work.py `_unseen`: when no new picture has come one second after a step (`after_step`), the server "
    "asks the model with the old picture and lets it repeat the step. The person is asked to send again what was just "
    "sent. The runtime takes one picture per second, so the picture that shows the step can easily come later",
)
def test_a_step_is_not_repeated_because_its_picture_comes_late(run_as_is):
    async def story(s):
        # The picture of the finished message comes while the question shows. The next one comes two seconds later.
        s.when(lambda e: e.kind == "picture" and s.mac.question, lambda: s.person.answer(True), 0.1)
        await s.person.say("tell her I will be there on friday and send it")
        await s.until(lambda: not s.mac.capturing or len(s.trace.effects("approval_show")) > 1, 20)

    here = run_as_is(story, every=2.0)
    assert len(here.trace.effects("approval_show")) == 1


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server, work.py `_delay`: a takeover after the model has said `done`, and before the server has told the "
    "device, cancels the last check but keeps `_finishing`. If the screen does not change after that, nothing is asked "
    "or checked again. The sign of life then keeps the screen on",
)
def test_a_takeover_just_before_the_end_does_not_block(run_as_is):
    async def story(s):
        s.when(event("performed"), lambda: s.person.move_pointer(300, 300), 1.6)
        s.person.type("add labels")
        await s.finished(20)

    run_as_is(story, show=2.5)


@pytest.mark.xfail(
    raises=AssertionError,
    reason="server, work.py `_block`: when one step of an answer is blocked, the steps after it still go. After a "
    "takeover in the middle of typing, the new typing is blocked because it may have run, and `Send` follows with "
    "half a message",
)
def test_half_a_message_is_not_offered_for_sending():
    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.move_pointer(300, 300))
        s.person.type("tell her I will be there on friday and send it")
        await s.until(lambda: s.mac.question or not s.mac.capturing, 20)
        assert s.mac.state["body"] in ("", FRIDAY)

    with serve(DeskModel(HABITS["good"], retypes=True), options=Options()) as server:
        play(server, story, APP)


@pytest.mark.xfail(
    raises=AssertionError,
    reason="server, work.py: when the model answers `ignore` to words that came just after the last step, nothing "
    "makes it say whether the request before them is finished. This happens in some runs only, by timing",
)
def test_side_talk_after_the_work_does_not_block(server_for):
    async def one(s):
        await s.person.say("make it a line chart")
        await s.person.say("yes mum I will turn it red when I leave")
        await s.finished(8)

    assert often(server_for("good", Options()), one, APP) == 100
