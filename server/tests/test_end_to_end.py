"""The whole server on the published semafore runtime, over a real WebSocket, in real time."""

import asyncio
import json
import logging
import time
from contextlib import asynccontextmanager

import pytest
from semafore.client import connect_agent
from semafore.testing import serve_in_thread

from maximus_server import messages as m
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.models.scripted import ScriptedModel
from maximus_server.runtime import Options
from maximus_server.testing.speech import speak

NEEDS = ("text.control", "app.events", "video.input")
BAR = 'click 500 300 button "Bar"\n'
PIE = 'click 700 300 button "Pie"\n'
YES = "yes a1\nyes a2\nyes a3\nyes goal"


class Device:
    """A scripted app: sends words and pictures, carries out actions, and answers with results."""

    def __init__(self, conn, obey=True):
        self.conn, self.obey = conn, obey
        self.camera = conn.open_camera("screen", codec="png")
        self.events, self.pictures = [], 0
        self.epoch, self.sent, self.queued = 1, None, False
        self.ask = 0
        self.later = None
        self.start = time.monotonic()
        self.reader = asyncio.create_task(self.read())

    def now(self):
        return int((time.monotonic() - self.start) * 1000)

    async def read(self):
        async for frame in self.conn:
            if frame["type"] == "app.event":
                topic, data = frame["payload"]["topic"], frame["payload"]["data"]
                self.events.append((self.now(), topic, data))
                if topic not in (m.SAY, m.READY, m.VOICE, m.KEEP) and data.get("ask") is None:
                    raise AssertionError(f"{topic} without the number of its request")
                if topic == m.ACTION and self.obey and data["kind"] in m.INPUT_KINDS:
                    self.finish(data["id"])

    def show(self):
        """Sends the newest picture, but not faster than semafore 0.1.1 takes them: one a second."""
        wait = 0 if self.sent is None else max(0, self.sent + 800 - self.now())
        if not self.queued:
            self.queued = True
            self.later = asyncio.get_running_loop().call_later(wait / 1000, self.show_now)

    def close(self):
        """Ends the connection. A picture that is still to be sent would fail, and asyncio logs that."""
        if self.later is not None:
            self.later.cancel()
        self.conn.close()
        self.reader.cancel()

    def show_now(self):
        self.queued, self.sent = False, self.now()
        self.pictures += 1
        self.camera.send_image(b"\x89PNG\r\n\x1a\n picture %d" % self.pictures, captured_at_ms=self.now())

    def send(self, track, **fields):
        self.conn.send_json({"v": 1, "epoch": self.epoch, **fields}, track=track)

    def type(self, text):
        self.ask += 1
        self.send(m.TYPED_TRACK, text=text, ask=self.ask)

    def finish(self, name, status="done"):
        self.show()
        self.send(m.RESULT_TRACK, id=name, status=status, frame=self.pictures)

    async def say(self, text, **options):
        """Speaks in real time, and returns when the sentence ended."""
        begin = self.now()
        self.ask += 1
        self.send(m.CONTROL_TRACK, event="asked", ask=self.ask)
        for timed in speak(text, start=begin, **options):
            await asyncio.sleep(max(0, timed.at - self.now()) / 1000)
            u = timed.update
            words = [{"w": w.text, "at": w.at} for w in u.words]
            self.send(m.WORDS_TRACK, utterance=u.utterance, text=u.text, final=u.final, words=words)
        return self.now()

    def of(self, topic):
        return [d for _, t, d in self.events if t == topic]

    async def until(self, topic, count=1, seconds=6.0):
        async with asyncio.timeout(seconds):
            while len(self.of(topic)) < count:  # noqa: ASYNC110
                await asyncio.sleep(0.005)
        return self.of(topic)


@asynccontextmanager
async def device(url, *, greet=True, make=None, needs=(), **options):
    conn = await connect_agent(url, required=(*NEEDS, *needs))
    d = (make or Device)(conn, **options)
    if greet:
        d.send(m.HELLO_TRACK)
    try:
        yield d
    finally:
        d.close()


def follow(talk):
    """A model that does what the newest words ask for, once."""
    text = " ".join(msg.text for msg in talk.messages if msg.role == "user")
    did = " ".join(msg.text for msg in talk.messages if msg.role == "assistant")
    if "bar" in text:
        return 'done "It is a bar chart now."' if "Bar" in did else BAR
    if "pie" in text:
        return "wait" if "Pie" in did else PIE
    return "wait"


def serve(answers=(), *, then=follow, checks=(), first=0.03, piece_chars=8, speech=None):
    model = ScriptedModel(answers, then=then, first=first, per_piece=0.002, piece_chars=piece_chars)
    checker = ScriptedModel(checks, then=YES, first=0.02)
    agent = build_agent(model, check_model=checker, options=Options(), speech=speech)
    return serve_in_thread(agent), model


def test_an_action_starts_before_the_sentence_ends_and_a_correction_changes_course():
    server, _model = serve()

    async def scene(url):
        async with device(url) as d:
            d.show()
            ended = await d.say("make this a pie chart please | no a bar chart instead of that")
            await d.until(m.SAY)
            await asyncio.sleep(0.1)
            return d, ended

    with server as url:
        d, ended = asyncio.run(scene(url))
    actions = [(at, a) for at, topic, a in d.events if topic == m.ACTION]
    assert [a["target"]["label"] for _, a in actions] == ["Pie", "Bar"]
    assert actions[0][0] < ended - 1000
    assert actions[1][0] < ended
    assert [a["rev"] for _, a in actions] == [1, 2]
    assert all(a["from_partial"] for _, a in actions)
    raised = next(i for i, (_, t, x) in enumerate(d.events) if t == m.TASK and x["rev"] == 2)
    second = next(i for i, (_, t, x) in enumerate(d.events) if t == m.ACTION and x["rev"] == 2)
    assert raised < second
    assert d.of(m.TASK)[-1]["state"] == "done"
    assert d.of(m.SAY)[-1]["text"] == "It is a bar chart now."


def test_detail_keeps_the_same_rev_and_work():
    server, _model = serve()

    async def scene(url):
        async with device(url) as d:
            d.show()
            await d.say("turn this into a bar chart with the legend on the right")
            async with asyncio.timeout(8):
                while d.of(m.TASK)[-1]["state"] != "done":  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
            return d

    with server as url:
        d = asyncio.run(scene(url))
    assert {t["rev"] for t in d.of(m.TASK)} == {1}
    assert len(d.of(m.ACTION)) == 1


def test_stop_cancels_the_answer_and_later_words_of_the_same_sentence():
    server, _model = serve(first=0.4)

    async def scene(url):
        async with device(url) as d:
            d.show()
            talk = asyncio.create_task(d.say("make this a pie chart for me"))
            await asyncio.sleep(1.3)
            d.epoch = 2
            d.send(m.CONTROL_TRACK, event="stop")
            await talk
            await asyncio.sleep(0.8)
            return d

    with server as url:
        d = asyncio.run(scene(url))
    assert d.of(m.ACTION) == []


def test_a_burst_of_results_is_all_counted():
    server, _model = serve(["\n".join(f'click {i * 100} 5 button "{i}"' for i in range(1, 9)) + "\ndone"],
                          checks=["yes goal"])  # fmt: skip

    async def scene(url):
        async with device(url, obey=False) as d:
            d.show()
            d.type("press them all")
            for a in await d.until(m.ACTION, 8):
                d.finish(a["id"])
            async with asyncio.timeout(8):
                while d.of(m.TASK)[-1]["state"] != "done":  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
            return d

    with server as url:
        d = asyncio.run(scene(url))
    assert len({a["id"] for a in d.of(m.ACTION)}) == 8


def count_on(camera, last):
    """Numbers go on after ``last``. semafore 0.1.1 has no public way to say that."""
    if hasattr(camera, "_numbers"):
        camera._numbers.last = last
    else:
        camera._seq = last


def test_a_lost_connection_is_continued_without_repeating_anything():
    server, model = serve(['click 5 5 button "Add row"\n', 'click 5 5 button "Add row"\ndone', "done"],
                          checks=["yes a1"])  # fmt: skip

    async def scene(url):
        async with device(url, obey=False, greet=False) as d:
            d.send(m.HELLO_TRACK)
            ready = (await d.until(m.READY))[0]
            assert ready["resumed"] is False
            d.show()
            d.type("add one row")
            first = (await d.until(m.ACTION))[0]
        await asyncio.sleep(0.3)
        async with device(url, obey=False, greet=False) as again:
            again.pictures = 10
            again.queued = False
            count_on(again.camera, 10)
            again.send(m.HELLO_TRACK, resume=ready["resume"], waiting=[first["id"]])
            back = (await again.until(m.READY))[0]
            assert back["resumed"] is True
            assert back["resume"] != ready["resume"]
            await asyncio.sleep(0.3)
            asked = len(model.asked)
            again.show()
            await asyncio.sleep(1.5)
            return first, again, asked

    with server as url:
        first, again, asked = asyncio.run(scene(url))
    assert asked == 1  # nothing was asked before a new picture came
    assert "check: a1 ran" in model.asked[1].messages[-1].text
    assert all(a["id"] != first["id"] for a in again.of(m.ACTION))
    assert again.of(m.TASK)[0]["task"] == first["task"]


def test_a_wrong_resume_token_starts_afresh():
    server, _ = serve([])

    async def scene(url):
        async with device(url, greet=False) as d:
            d.epoch = 7
            d.send(m.HELLO_TRACK, resume="guess")
            return (await d.until(m.READY))[0]

    with server as url:
        ready = asyncio.run(scene(url))
    assert ready["resumed"] is False
    assert ready["epoch"] == 7


def test_clearing_the_memory_voids_the_resume_value():
    server, _ = serve([])

    async def scene(url):
        async with device(url, greet=False) as d:
            d.send(m.HELLO_TRACK)
            first = (await d.until(m.READY))[0]
            d.send(m.CONTROL_TRACK, event="clear_memory")
            await asyncio.sleep(0.1)
        async with device(url, greet=False) as again:
            again.send(m.HELLO_TRACK, resume=first["resume"])
            return (await again.until(m.READY))[0]

    with server as url:
        assert asyncio.run(scene(url))["resumed"] is False


def test_a_numbered_request_is_closed_with_its_number():
    server, _ = serve([BAR + "done"])

    async def scene(url):
        async with device(url) as d:
            d.show()
            await d.say("make it a bar chart")
            async with asyncio.timeout(8):
                while d.of(m.TASK)[-1]["state"] != "done":  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
            return d.of(m.TASK)

    with server as url:
        assert asyncio.run(scene(url))[-1]["ask"] == 1


def test_lasting_wishes_reach_the_model_and_a_connection_that_is_continued():
    server, model = serve([BAR + "done", PIE + "done"])

    async def ask(d, text):
        d.show()
        d.type(text)
        await d.until(m.ACTION)

    async def scene(url):
        async with device(url, greet=False) as d:
            d.send(m.HELLO_TRACK)
            d.send(m.INSTRUCTIONS_TRACK, text="Use British spelling.")
            token = (await d.until(m.READY))[0]["resume"]
            await ask(d, "make it a bar chart")
        async with device(url, greet=False) as again:
            again.send(m.HELLO_TRACK, resume=token)
            assert (await again.until(m.READY))[0]["resumed"] is True
            await ask(again, "now a pie chart")

    with server as url:
        asyncio.run(scene(url))
    assert len(model.asked) >= 2
    assert all('"Use British spelling."' in talk.messages[0].text for talk in model.asked)


def test_what_the_person_wants_remembered_reaches_the_device_and_its_answer_comes_back():
    server, model = serve(["keep\ndone"], checks=['remember "Mom is Mama in WhatsApp"'])

    async def scene(url):
        async with device(url) as d:
            d.send(m.INSTRUCTIONS_TRACK, text="", facts=["Uses Apple Mail"])
            # Together, semafore 0.1.1 may handle the request before the facts.
            await d.until(m.READY)
            d.show()
            d.type("remember that Mom is Mama in WhatsApp")
            [line] = await d.until(m.KEEP)
            assert line["text"] == "Mom is Mama in WhatsApp"
            d.send(m.KEPT_TRACK, id=line["id"], status="saved")
            async with asyncio.timeout(8):
                while d.of(m.TASK)[-1]["state"] != "done":  # noqa: ASYNC110
                    await asyncio.sleep(0.01)

    with server as url:
        asyncio.run(scene(url))
    assert '["Uses Apple Mail"]' in model.asked[0].messages[0].text


def test_nothing_private_reaches_logs_or_disk(caplog, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    caplog.set_level(logging.DEBUG)
    server, _ = serve(["Sure! hunter2\n" + 'type field "Name" "hunter2"\n', "hunter2 hunter2"])

    async def scene(url):
        async with device(url) as d:
            d.show()
            d.type("type hunter2")
            await d.until(m.ACTION)
            d.send(m.TYPED_TRACK, text=["hunter2"])
            d.send(m.INSTRUCTIONS_TRACK, text="hunter2")
            d.send(m.INSTRUCTIONS_TRACK, text="hunter2" * 400)
            d.send(m.RESULT_TRACK, id="hunter2", status="hunter2")
            d.send("maximus.hunter", text="hunter2")
            await asyncio.sleep(0.4)
        await asyncio.sleep(0.2)

    with server as url:
        asyncio.run(scene(url))
    assert "refused obs.maximus.typed" in caplog.text
    assert "refused obs.maximus.instructions" in caplog.text
    assert "session ended" in caplog.text
    assert "hunter2" not in caplog.text
    assert "PNG" not in caplog.text
    assert list(tmp_path.rglob("*")) == []


def test_the_demo_shows_what_it_heard():
    async def scene(url):
        async with device(url) as d:
            d.show()
            d.type('say "hi"')
            return (await d.until(m.ACTION))[0]

    with serve_in_thread(build_agent(demo_model())) as url:
        action = asyncio.run(scene(url))
    assert (action["kind"], action["text"]) == ("point", 'say "hi"')


def test_events_fit_the_runtime():
    big = 'type field "Body" ' + json.dumps("é" * 1900)
    server, _ = serve([big + "\ndone"], piece_chars=500)  # in real time, small pieces take seconds

    async def scene(url):
        async with device(url) as d:
            d.show()
            d.type("write it")
            return (await d.until(m.ACTION))[0]

    with server as url:
        assert len(asyncio.run(scene(url))["text"]) == 1900


@pytest.mark.parametrize("repeat", range(3))
def test_the_reply_is_quick(repeat):
    server, _ = serve([BAR], first=0)

    async def scene(url):
        async with device(url, obey=False) as d:
            d.show()
            await asyncio.sleep(0.05)
            sent = time.monotonic()
            d.type("make it a bar chart")
            await d.until(m.ACTION)
            return time.monotonic() - sent

    with server as url:
        assert asyncio.run(scene(url)) < 0.25
