"""Known faults. Each is the shortest scenario that shows one, written as it should work.

They are expected to fail. When one is fixed, pytest reports it as a failure ("XPASS"), and the mark has to go.
The simulated Mac does here exactly what the contract asks and the Mac app does, and nothing more.
"""

import asyncio

import pytest

from maximus_e2e.mac import AS_THE_APP, MacOptions
from maximus_e2e.moments import event, nth, sent, touch
from maximus_e2e.run import RuleBroken, often
from maximus_e2e.serving import Options

APP = MacOptions(**AS_THE_APP)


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
    raises=RuleBroken,
    reason="contract: no message says that the person gave up. For `never mind` the server sends `ignored` with a "
    "higher `rev`. The core takes `ignored` as noise, as the contract says, so the question stays and a yes sends "
    "the message",
)
@pytest.mark.parametrize("how", ["typed", "spoken"])
def test_never_mind_takes_the_question_away(run_as_is, how):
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

    run_as_is(story, "quick")


@pytest.mark.xfail(raises=RuleBroken, reason="contract: the same. The core types the rest of the message")
def test_never_mind_ends_the_typing(run_as_is):
    async def story(s):
        s.when(touch("Message", "type"), lambda: s.person.type("never mind"))
        s.person.type("tell her I will be there on friday")
        await asyncio.sleep(2)

    run_as_is(story, "quick")


@pytest.mark.xfail(
    raises=AssertionError,
    strict=False,  # a race between two tracks: some runs are clean
    reason="server: the end of an older sentence that arrives together with new words can take back that the new words "
    "are ready, so the model is never asked about them. Seen again with b7f86d3, in one run of three",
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
    reason="contract: the number of a request (`asked`) that is lost with the connection is never sent again, not even "
    "in `maximus.hello`. The server hears the words but has no number for them. It then sends `done` without `ask`, "
    "which the core has to ignore, so the screen stays on",
)
def test_the_number_of_a_request_is_not_lost_with_the_connection(run_as_is):
    async def story(s):
        s.stall()  # from here on nothing arrives
        speaks = asyncio.create_task(s.person.say("turn it red", word_ms=400))
        await asyncio.sleep(0.1)
        s.mac.link.lose()
        await s.reconnect()  # before the first word
        await speaks
        await s.finished(8)

    run_as_is(story)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server: the first word of side talk (`Hey`) still counts as part of the request, and takes back that the "
    "typed words are ready. When the next word shows that it is side talk, the server drops it, but does not mark the "
    "typed words as ready again. They are never carried out, and the sign of life keeps the screen on",
)
def test_side_talk_right_after_typing_does_not_lose_the_request(run_as_is):
    async def story(s):
        s.person.type("make it a line chart")
        await s.finished(8)
        s.person.type("turn it red")  # waits for a new picture, which takes up to a second
        await s.person.say("Hey Sam")
        await s.finished(8)

    assert run_as_is(story).mac.state["color"] == "Red"


@pytest.mark.xfail(
    raises=TimeoutError,
    strict=False,  # depends on which comes first, the picture or a word
    reason="server: the same first word, while the last step is checked. The model waits for more words, and is not "
    "asked again when they turn out to be side talk",
)
def test_side_talk_while_the_last_step_is_checked_does_not_block(run_as_is):
    async def story(s):
        talks = []
        # The picture of the finished step comes after "Hey" and before "Hey Sam".
        s.when(event("performed"), lambda: talks.append(asyncio.create_task(s.person.say("Hey Sam", word_ms=800))))
        s.person.type("make it a line chart")
        await s.until(lambda: talks)
        await talks[0]
        await s.finished(8)

    run_as_is(story)


@pytest.mark.xfail(
    raises=TimeoutError,
    reason="server: when the end of side talk is lost with the connection, its number is never answered. The server "
    "finishes the request before it, and the core goes on waiting for the newer one",
)
def test_side_talk_that_ends_while_offline_does_not_block(run_as_is):
    async def story(s):
        s.person.type("make it a line chart")
        await s.finished(8)
        s.when(event("speech", state="ended"), s.cut)
        s.person.type("turn it red")
        await s.person.say("Hey Sam, did you delete it")
        await asyncio.sleep(0.5)
        await s.reconnect()
        await s.finished(12)

    run_as_is(story)
