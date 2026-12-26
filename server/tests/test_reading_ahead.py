"""The model server reads the newest picture before words come, and never while it is asked something."""

import asyncio
import json

import pytest
from stage import Stage, play
from test_live_view import BAR, feed, looks
from test_pictures_are_deleted import kept

from maximus_server import messages as m
from maximus_server.conversation import Picture
from maximus_server.models import ModelError, as_openai
from maximus_server.runtime import Options
from maximus_server.settings import BadSettings, Settings

ON, OFF = Options(read_ahead=True), Options(read_ahead=False)


class Reading(Stage):
    """Notes when the model server reads, is asked and checks. Reading takes ``slow`` seconds."""

    def __init__(self, *args, slow=0.3, fails=False, options=ON, **kwargs):
        super().__init__(*args, options=options, **kwargs)
        self.slow, self.fails, self.spans, self.open = slow, fails, [], {}
        warm, ask, check = self.model.warm, self.model.stream, self.check_model.stream

        async def reads(talk):
            with self.during("read"):
                await warm(talk)
                await asyncio.sleep(self.slow)
                if self.fails:
                    raise ModelError("gone")

        self.model.warm = reads
        self.model.stream = self.watched("ask", ask)
        self.check_model.stream = self.watched("check", check)

    def during(self, what):
        return Span(self, what)

    def watched(self, what, stream):
        async def watched(talk, **how):
            with self.during(what):
                async for piece in stream(talk, **how):
                    yield piece

        return watched

    def times(self, what):
        return [round(at, 2) for name, at, _ in self.spans if name == what]


class Span:
    def __init__(self, stage, what):
        self.stage, self.what = stage, what

    def __enter__(self):
        self.at = asyncio.get_running_loop().time()

    def __exit__(self, *_):
        self.stage.spans.append((self.what, self.at, asyncio.get_running_loop().time()))


def overlaps(s, one, other):
    spans = [(name, a, b) for name, a, b in s.spans if b > a]
    return [
        (x, y)
        for x in spans
        for y in spans
        if x[0] == one and y[0] == other and x[1] < y[2] - 1e-6 and y[1] < x[2] - 1e-6
    ]


async def begins_to_speak(s, wait):
    s.ask += 1
    s.numbered.add(f"u{s.ask}")
    s.session.control(m.Control(s.session.epoch, "asked", s.ask, "speech"))
    await asyncio.sleep(wait)


def shown(message):
    return [p.number if isinstance(p, Picture) else p for p in message.parts]


def script(talk):
    return "done" if any("is click" in x.text for x in talk.messages[-1:]) else BAR + "done"


# ---- Before the words ----------------------------------------------------------------------------


def test_the_picture_is_read_when_somebody_begins_to_speak():
    async def scene(s):
        await looks(s, "live", 5)
        assert s.model.warmed == []  # nobody has asked for anything yet
        await begins_to_speak(s, 1)
        await s.say("make it a bar chart")

    s = play(scene, stage=Reading, then=script, seconds=4)
    read, asked = s.model.warmed[0], s.model.asked[0]
    assert s.times("read")[0] == 5.0
    assert read.messages[:-1] == asked.messages[:-1]
    assert shown(read.messages[-1]) == ["picture 1:", 1]
    # The model server can only reuse an equal beginning.
    sent, later = (json.loads(b"".join(as_openai(talk))) for talk in (read, asked))
    assert later[:-1] == sent[:-1]
    assert later[-1]["content"][:2] == sent[-1]["content"]
    assert shown(asked.messages[-1]) == ["picture 1:", 1, 'heard (finished): "make it a bar chart"']
    assert (s.labels, s.states[-1][0]) == (["Bar"], "done")


def test_only_the_newest_picture_is_read_and_not_each_one():
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 0)
        await feed(s, 10)

    s = play(scene, stage=Reading, seconds=0)
    numbers = [shown(talk.messages[-1])[-1] for talk in s.model.warmed]
    assert 8 <= len(numbers) <= 11  # one a second, of four
    assert numbers == sorted(set(numbers))
    assert overlaps(s, "read", "read") == [] or len(s.spans) == len(numbers)
    assert all(b[1] >= a[2] - 1e-6 for a, b in zip(s.spans, s.spans[1:], strict=False))


def test_a_screen_that_stands_still_is_read_once():
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 60)

    assert len(play(scene, stage=Reading, seconds=1).model.warmed) == 1


def test_the_same_picture_with_a_new_number_is_not_read_again():
    async def scene(s):
        await looks(s, "live")
        s.show(b"same")
        await begins_to_speak(s, 0.5)
        for _ in range(8):
            s.show(b"same")
            await asyncio.sleep(0.25)
        await s.say("make it a bar chart")

    s = play(scene, stage=Reading, then=script, seconds=4)
    assert shown(s.model.asked[0].messages[-1])[:2] == ["picture 2:", 2]
    assert s.actions[0]["frame"] == 10  # the step still names the newest one
    assert len([t for t in s.times("read") if t < 2.5]) == 1


def test_after_a_request_the_next_one_is_read_ahead_for_a_while():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        await feed(s, 300, gap=2)

    s = play(scene, stage=Reading, then=script, seconds=0)
    times = s.times("read")
    assert times
    assert 100 <= times[-1] <= 125  # nobody speaks any more, and others need the model server too


def test_a_picture_that_was_not_read_comes_last_as_always():
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 0.9)
        s.show()
        await s.say("make it a bar chart", gap=0)

    s = play(scene, stage=Reading, then=script, seconds=4)
    assert shown(s.model.asked[0].messages[-1]) == [
        'heard (finished): "make it a bar chart"',
        "picture 2:",
        2,
    ]


# ---- Never beside a question ---------------------------------------------------------------------


def test_nothing_is_read_or_checked_while_a_question_is_open():
    async def scene(s):
        await looks(s, "live")
        for number, words in enumerate(("make it a bar chart", "make it blue", "sort it"), start=1):
            await begins_to_speak(s, 0.2)
            await s.say(words, utterance=f"u{number}")
            await feed(s, 6)

    steps = iter([BAR, 'click 1 1 button "B"\n', 'click 2 2 button "C"\n' * 1, "done"] * 9)
    s = play(scene, stage=Reading, then=lambda t: next(steps) + "", first=0.4, seconds=6)
    assert len(s.actions) >= 3
    assert s.times("check")
    assert s.times("read")
    assert overlaps(s, "read", "ask") == []
    assert overlaps(s, "check", "ask") == []
    assert overlaps(s, "read", "check") == []


def test_words_during_a_check_end_it_and_it_is_made_again():
    async def scene(s):
        await looks(s, "live")
        await s.say("make it a bar chart")
        while not s.check_model.asked:  # noqa: ASYNC110
            await asyncio.sleep(0.02)
        await s.say("and thank you", utterance="u2")

    s = play(scene, stage=Reading, then=script, seconds=10)
    assert overlaps(s, "check", "ask") == []
    assert s.states[-1][0] == "done"
    assert s.session.counters["check_timeouts"] == 0


def test_a_question_waits_for_its_own_picture_to_be_read():
    """Asking at once would have it read twice."""

    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 0.1)
        await s.say("make it a bar chart", gap=0)

    s = play(scene, stage=Reading, then=script, seconds=4)
    assert s.times("ask")[0] == 0.3
    assert shown(s.model.asked[0].messages[-1])[:2] == ["picture 1:", 1]


@pytest.mark.parametrize("newer", [False, True])
def test_a_question_does_not_wait_long_nor_for_an_old_picture(newer):
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 0.1)
        if newer:
            s.show()
        await s.say("make it a bar chart", gap=0)

    s = play(scene, stage=Reading, slow=30, then=script, seconds=4)
    assert s.times("ask")[0] == (0.1 if newer else 0.6)
    assert shown(s.model.asked[0].messages[-1])[0].startswith("heard")
    assert overlaps(s, "read", "ask") == []


def test_stop_while_a_question_waits_ends_it():
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 0.1)
        await s.say("make it a bar chart", gap=0.05)
        s.session.control(m.Control(2, "stop"))

    s = play(scene, stage=Reading, then=script, seconds=4)
    assert s.model.asked == []
    assert s.actions == []


# ---- What else must hold -------------------------------------------------------------------------


@pytest.mark.parametrize("end", ["off", "clear", "lost", "request"])
def test_reading_ends_when_the_pictures_go(end):
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 0.1)
        if end == "clear":
            s.session.control(m.Control(1, "clear_memory"))
        elif end == "lost":
            s.session.disconnected()
        else:
            await looks(s, end)
        await asyncio.sleep(0)
        s.left = kept(s.session)

    s = play(scene, stage=Reading, slow=30, seconds=5)
    assert [round(b - a, 2) for what, a, b in s.spans if what == "read"] == [0.1]
    assert end == "request" or s.left == []


def test_reading_ahead_keeps_no_picture():
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 5)
        s.show()

    s = play(scene, stage=Reading, seconds=0.1)
    s.session.frames.clear()
    assert kept(s.session) == []
    assert b"p1" not in repr(vars(s.session)).encode()


def test_a_model_server_that_fails_is_left_alone_for_a_while(caplog):
    async def scene(s):
        await looks(s, "live")
        await begins_to_speak(s, 0)
        await feed(s, 60)

    s = play(scene, stage=Reading, fails=True, seconds=0)
    assert 2 <= len(s.model.warmed) <= 4
    assert len(caplog.records) == len(s.model.warmed)


@pytest.mark.parametrize(("view", "options"), [("live", OFF), ("request", None), (None, None)])
def test_without_it_everything_is_as_before(view, options):
    async def scene(s):
        if view:
            await looks(s, view)
        await begins_to_speak(s, 1)
        await s.say("make it a bar chart")
        await feed(s, 6)

    s = play(scene, stage=Reading, then=script, options=options, seconds=0)
    assert s.model.warmed == []
    assert shown(s.model.asked[0].messages[-1])[0].startswith("heard")
    assert s.states[-1][0] == "done"


def test_how_long_to_watch_can_be_set_from_outside():
    env = {"MAXIMUS_MODEL": "x", "MAXIMUS_MODEL_URL": "http://127.0.0.1:1/v1"}
    assert Settings.from_env(env).watch_minutes == 30
    assert Settings.from_env({**env, "MAXIMUS_WATCH_MINUTES": "0"}).watch_minutes == 0
    for wrong in ("-1", "1.5", "soon", "1441", "9" * 400, "²"):
        with pytest.raises(BadSettings):
            Settings.from_env({**env, "MAXIMUS_WATCH_MINUTES": wrong})


def test_how_many_pictures_are_kept_can_be_set_from_outside():
    env = {"MAXIMUS_MODEL": "x", "MAXIMUS_MODEL_URL": "http://127.0.0.1:1/v1"}
    assert Settings.from_env(env).keep_pictures == Options().keep_pictures == 3
    assert Settings.from_env({**env, "MAXIMUS_KEEP_PICTURES": "8"}).keep_pictures == 8
    for wrong in ("0", "-1", "9", "1.5", "many", "9" * 400, "²"):
        with pytest.raises(BadSettings, match="MAXIMUS_KEEP_PICTURES"):
            Settings.from_env({**env, "MAXIMUS_KEEP_PICTURES": wrong})


def test_it_has_to_be_switched_on_from_outside():
    env = {"MAXIMUS_MODEL": "x", "MAXIMUS_MODEL_URL": "http://127.0.0.1:1/v1"}
    assert Settings.from_env(env).read_ahead is False
    assert Settings.from_env({**env, "MAXIMUS_READ_AHEAD": "yes"}).read_ahead is True
    assert Settings.from_env({**env, "MAXIMUS_READ_AHEAD": " No "}).read_ahead is False
    with pytest.raises(BadSettings):
        Settings.from_env({**env, "MAXIMUS_READ_AHEAD": "maybe"})
