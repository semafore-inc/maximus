"""The live view over a real connection, and in many made-up sessions."""

import asyncio
import random

import pytest
from test_end_to_end import BAR, YES, Device, device, serve
from test_pictures_are_deleted import kept
from test_random_sessions import Erratic

from maximus_server import messages as m
from maximus_server import newer
from maximus_server.feed import SEEN_AT_MOST_S
from maximus_server.runtime import Options
from maximus_server.testing.virtual import run_virtual


class LiveDevice(Device):
    """An app whose person chose the live view."""

    async def read(self):
        async for frame in self.conn:
            if frame["type"] == "app.event":
                topic, data = frame["payload"]["topic"], frame["payload"]["data"]
                self.events.append((self.now(), topic, data))
                if topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
                    self.finish(data["id"])

    def look(self, view):
        self.send(m.VIEW_TRACK, view=view)


def test_the_server_says_that_it_knows_the_live_view():
    server, _ = serve()

    async def scene(url):
        async with device(url) as d:
            return (await d.until(m.READY))[0]

    with server as url:
        ready = asyncio.run(scene(url))
    assert (ready["live"], ready["rate"]) == (True, newer.RATE)
    assert 1 <= ready["rate"] <= 10


def test_a_person_who_asks_for_nothing_stays_connected_and_seen():
    server, model = serve([BAR + "done"], checks=[YES])

    async def scene(url):
        async with device(url, make=LiveDevice) as d:
            await d.until(m.READY)
            d.look("live")
            d.show()
            await d.until(m.SEEN, 1, seconds=1.5)
            quiet = await d.until(m.SEEN, 3, seconds=8)
            assert {topic for _, topic, _ in d.events} == {m.READY, m.SEEN}
            assert model.asked == []
            begin = d.now()
            d.type("make it a bar chart")
            step = (await d.until(m.ACTION))[0]
            took = next(at for at, topic, _ in d.events if topic == m.ACTION) - begin
            await d.until(m.TASK, 2)
            d.look("off")
            await asyncio.sleep(0.2)
            count = len(d.of(m.SEEN))
            await asyncio.sleep(SEEN_AT_MOST_S)
            return quiet, step, took, len(d.of(m.SEEN)) - count

    with server as url:
        quiet, step, took, later = asyncio.run(scene(url))
    assert {d["frame"] for d in quiet} == {1}
    assert step["frame"] == 1
    assert took < 700  # it did not wait for another picture
    assert later == 0


class Live(Erratic):
    """An erratic session whose screen is watched all the time, with pauses. It keeps its own books."""

    def __init__(self, dice, ahead):
        self.view, self.came, self.off_until, self.last_seen = "live", {}, 0, None
        super().__init__(dice, Options(read_ahead=ahead))
        asks = self.model.stream

        async def alone(talk, *, max_tokens):
            checks = self.session._looking
            checking = checks is not None and not (checks.done() or checks.cancelling())
            if ahead and (self.session._reading is not None or checking):
                self.wrong.append("a question beside something else")
            async for piece in asks(talk, max_tokens=max_tokens):
                yield piece

        self.model.stream = alone
        self.model.warm = lambda _talk: asyncio.sleep(dice.choice([0.1, 0.4, 3]))

    def answer(self, talk):
        """Sometimes it waits for something on the screen."""
        return 'wait "the end"' if self.dice.random() < 0.3 else super().answer(talk)

    def now(self):
        return asyncio.get_running_loop().time()

    def on_event(self, topic, data):
        if topic == m.SEEN:
            if self.view != "live":
                self.wrong.append(f"confirmed in {self.view}")
            self.last_seen = self.now()
            self.events.append((self.now(), topic, data))
            return
        if topic == m.ACTION and data["kind"] in m.INPUT_KINDS and data["frame"] <= self.off_until:
            self.wrong.append(f"a step from picture {data['frame']}, from before a pause")
        if topic == m.ACTION and data["kind"] in m.INPUT_KINDS and self.session._paused:
            self.wrong.append("a step while the person uses the computer")
        if topic == m.TASK and data["state"] == "working" and data["title"].startswith("Waiting"):
            self.watched = getattr(self, "watched", 0) + 1
        super().on_event(topic, data)

    def show(self, data=None):
        self.came[self.shown + 1] = self.now()
        super().show(data)

    async def watch(self):
        """Pictures come at any time. What must hold is looked at after each."""
        while True:
            await asyncio.sleep(self.dice.choice([0.25, 0.25, 0.25, 1, 6]))
            if self.view == "live":
                self.show()
            self.look_after()

    def hear(self, name, text, final):
        """What was being said at a Stop or a pause has to be said again. The rest of it is not read."""
        before = self.session.counters["words_ignored"]
        old = self.heard.get(name)
        super().hear(name, text, final)
        if self.session.counters["words_ignored"] > before:
            self.heard = {
                **{n: h for n, h in self.heard.items() if n != name},
                **({name: old} if old else {}),
            }

    def look_after(self):
        have = kept(self.session)
        if self.view == "off" and self.session._reading is not None:
            self.wrong.append("read while the screen is off")
        if self.view == "off" and have:
            self.wrong.append(f"{have} kept while the screen is off")
        if self.view == "live" and self.session.task is None:
            old = [n for n in have if n != self.shown and self.now() - self.came[n] > 10]
            self.wrong += [f"{old} kept for more than ten seconds"] if old else []
        if self.view == "live" and self.last_seen and self.now() - self.last_seen > SEEN_AT_MOST_S:
            self.wrong.append("no picture was confirmed for too long")

    async def pause(self):
        while True:
            await asyncio.sleep(self.dice.choice([3, 9, 30]))
            self.view, self.last_seen = "off", None
            self.session.view(m.View(self.session.epoch, "off"))
            self.off_until = self.shown
            self.look_after()
            await asyncio.sleep(self.dice.choice([0.05, 0.6, 2, 10]))
            self.view = "live"
            self.session.view(m.View(self.session.epoch, "live"))


async def session(seed, *, pauses, ahead):
    stage = Live(random.Random(seed), ahead)
    stage.session.view(m.View(1, "live"))
    beside = [asyncio.create_task(stage.watch())]
    beside += [asyncio.create_task(stage.pause())] if pauses else []
    await stage.live(overlap=0.3, breaks=False, stops=True)
    await asyncio.sleep(300)
    quiet = len([1 for _, topic, _ in stage.events if topic != m.SEEN])
    asked = len(stage.model.asked)
    idle = stage.session.task is None
    await asyncio.sleep(60)
    if idle and (len([1 for _, t, _ in stage.events if t != m.SEEN]), len(stage.model.asked)) != (
        quiet,
        asked,
    ):
        stage.wrong.append("a picture started something")
    for task in beside:
        task.cancel()
    stage.runtime.close()
    return stage.wrong + stage.runtime.failures


@pytest.mark.parametrize("pauses", [False, True])
@pytest.mark.parametrize("ahead", [False, True])
def test_what_must_hold_in_every_session_with_the_live_view(pauses, ahead):
    made = {seed: run_virtual(session(seed, pauses=pauses, ahead=ahead)) for seed in range(200)}
    found = {seed: wrong for seed, wrong in made.items() if wrong}
    assert found == {}


def test_a_watch_over_a_real_connection():
    watches_for(5)


def watches_for(seconds):
    server, model = serve(['wait "the download is finished"'] * 2 + ['done "It is finished."'], checks=[YES])

    async def scene(url):
        async with device(url, make=LiveDevice) as d:
            await d.until(m.READY)
            d.look("live")
            d.show()
            d.type("tell me when the download is finished")
            await d.until(m.TASK)
            await asyncio.sleep(seconds / 2)
            d.show()
            await asyncio.sleep(seconds / 2)
            waiting = d.of(m.TASK)
            assert d.of(m.SAY) == []
            d.show()
            begin = d.now()
            said = await d.until(m.SAY)
            took = d.now() - begin
            async with asyncio.timeout(3):
                while d.of(m.TASK)[-1]["state"] == "working":  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
            return waiting, said, took, d.of(m.TASK)[-1]["state"]

    with server as url:
        waiting, said, took, end = asyncio.run(scene(url))
    assert waiting[-1]["title"] == "Waiting: the download is finished"
    assert {t["state"] for t in waiting[1:]} <= {"working"}
    assert [x["text"] for x in said] == ["It is finished."]
    assert took < 2000
    assert end == "done"
    assert len(model.asked) == 3
