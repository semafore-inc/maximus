"""Every question to a hosted model costs money. So none is asked for nothing, and none grows for good."""

import asyncio

import pytest
from stage import Stage, play
from test_live_view import feed, looks

from maximus_server import messages as m
from maximus_server.models.scripted import ScriptedModel
from maximus_server.runtime import Options

WAIT = 'wait "the download is finished"'


def happens(s, answer):
    """The model waits until ``s.happened``."""
    s.happened = False
    s.model._then = lambda t: answer if s.happened else WAIT


# ---- a watch that ends while the person uses the computer


@pytest.mark.parametrize("answer", [
    'highlight 5 5 10 10 "Here"\ndone "Finished."',
    'highlight 5 5 10 10 "Finished."',
    'point 5 5 "x"\nsay "Finished."',
])  # fmt: skip
def test_a_watch_that_ends_in_a_drawing_asks_no_more(answer):
    async def scene(s):
        happens(s, answer)
        await looks(s, "live")
        await s.say("show me the download when it is finished")
        await asyncio.sleep(10)
        s.session.control(m.Control(1, "takeover"))
        s.happened = True
        before = len(s.model.asked)
        s.show()
        await feed(s, 60)
        assert len(s.model.asked) - before <= 12
        s.told = list(s.said)

    s = play(scene, first=0.5)
    assert "Finished." in s.told
    assert s.states[-1][0] != "failed"


def test_a_step_waits_for_the_end_of_that_without_a_question():
    async def scene(s):
        happens(s, 'click 5 5 tab "Open"\ndone')
        await looks(s, "live")
        await s.say("open the download when it is finished")
        await asyncio.sleep(10)
        s.session.control(m.Control(1, "takeover"))
        s.happened = True
        before = len(s.model.asked)
        await feed(s, 60)
        assert len(s.model.asked) - before == 1
        assert s.actions == []

    play(scene, first=0.5)


# ---- reading ahead


def test_nothing_is_sent_to_the_model_while_nobody_asks():
    async def scene(s):
        await looks(s, "live")
        await feed(s, 30)
        await s.say("make it a bar chart")
        await feed(s, 180)
        s.ask += 1
        s.session.control(m.Control(1, "asked", s.ask, "speech"))
        await feed(s, 20)

    s = play(scene, then='done "ok"')
    assert s.model.warmed == []
    assert len(s.model.asked) == 1


# ---- how much one question holds


@pytest.mark.parametrize("first", [0.05, 0.5, 1.0])
@pytest.mark.parametrize("ahead", [True, False])
@pytest.mark.parametrize("view", ["live", "request"])
def test_a_long_request_does_not_grow_for_good(view, first, ahead):
    steps = iter(range(45))

    def model(talk):
        n = next(steps, None)
        return "done" if n is None else f'click {n * 20 + 10} {n * 20 + 10} button "{n}"\n'

    async def scene(s):
        await looks(s, view)
        await s.say("tidy up everything in the list please")
        await asyncio.sleep(200)

    s = play(scene, then=model, first=first, options=Options(read_ahead=ahead, max_alone=200))
    assert len(s.actions) == 45
    assert max(talk.pictures for talk in s.model.asked) <= Options().max_pictures
    assert "a40 is" in str(s.model.asked[-1].messages) or "39" in str(s.model.asked[-1].messages)


def test_a_look_after_a_long_time_shows_only_a_few_pictures():
    async def scene(s):
        await looks(s, "live")
        await s.say("tell me when the download is finished")
        await asyncio.sleep(3)
        s.model._first = 30
        await feed(s, 120)

    s = play(scene, then=WAIT)
    assert max(talk.pictures for talk in s.model.asked) <= 5


# ---- a model that does not answer


class Hangs(ScriptedModel):
    """Its first ``count`` questions get no answer for 30 seconds."""

    count = 1

    async def stream(self, conversation, *, max_tokens):
        self._first = 30.0 if len(self.asked) < self.count else 0.5
        self.at = [*getattr(self, "at", []), asyncio.get_running_loop().time()]
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            yield piece


class Hanging(Stage):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.model = self.session._model = Hangs(args[0], then=kwargs["then"])


@pytest.mark.parametrize("after", [0.5, 1.5, 5, 12])
@pytest.mark.parametrize("view", ["live", "request"])
def test_new_words_end_the_wait_for_a_model_that_hangs(view, after):
    async def scene(s):
        await looks(s, view)
        await s.say("open the settings", gap=0)
        await asyncio.sleep(after)
        await s.say("and make it blue", utterance="u2")
        s.at = asyncio.get_running_loop().time()

    s = play(scene, [], then='done "ok"', stage=Hanging, seconds=10)
    assert s.model.at[1] - s.at <= 2.1
    assert s.states[-1][0] == "done"


def test_words_do_not_end_an_answer_that_only_takes_a_second():
    async def scene(s):
        await s.say("open the settings", gap=0)
        await asyncio.sleep(0.5)
        await s.say("and make it blue", utterance="u2")

    s = play(scene, then="wait", first=1.1, seconds=1.5)
    assert len(s.model.asked) == 2
    assert s.session.counters["silent"] == 0


def test_somebody_who_keeps_talking_gets_an_answer_from_a_slow_model():
    async def scene(s):
        words = [
            "make",
            "it",
            "a",
            "bar",
            "chart",
            "and",
            "then",
            "make",
            "it",
            "blue",
            "and",
            "add",
            "a",
            "title",
            "above",
            "it",
            "in",
            "bold",
        ]
        for end in range(3, len(words)):
            await s.say(" ".join(words[:end]), final=False, gap=0.5)
        await s.say(" ".join(words))

    s = play(scene, then='done "ok"', first=3.0, seconds=10)
    assert s.said == ["ok"]


@pytest.mark.parametrize(("final", "how"), [(False, "still speaking"), (True, "finished")])
def test_a_shorter_conversation_says_whether_the_person_still_speaks(final, how):
    async def scene(s):
        await s.say("click all of them", final=final)
        for _ in range(8):
            s.show()
            await asyncio.sleep(0.3)

    steps = [f'click {n} {n} row "B{n}"\n' for n in range(1, 9)]
    s = play(scene, steps, seconds=4, options=Options(keep_answers=3))
    short = [talk for talk in s.model.asked if "earlier, in short" in talk.messages[1].text]
    assert f'The request now ({how}): "click all of them"' in short[0].messages[1].text
