"""Pictures of which the device sends only the areas that changed.

The first part uses a stand-in for semafore's picture, so it runs with every version. The second part runs on the
real runtime, and is skipped with a semafore that takes no such pictures.
"""

import asyncio
import logging
import struct
import zlib
from types import SimpleNamespace

import pytest
from semafore.testing import serve_in_thread
from stage import Stage, play
from test_end_to_end import YES, Device, device

from maximus_server import messages as m
from maximus_server import newer
from maximus_server.app import Connections, _Connection, build_agent
from maximus_server.conversation import Picture
from maximus_server.guests import Guests
from maximus_server.models.scripted import ScriptedModel
from maximus_server.pictures import MOST_SECONDS, Assembler
from maximus_server.seeing import Frame, Frames
from maximus_server.testing.virtual import run_virtual

needs_areas = pytest.mark.skipif(not newer.HAS_AREAS, reason="needs a semafore that takes changed areas")
BAR = 'click 800 300 button "Bar"\n'


class InParts:
    """Stands in for ``semafore.Picture``. It is ready ``after`` seconds."""

    def __init__(self, seq, after=0.0, broken=False):
        self.seq, self.after, self.broken, self.asked = seq, after, broken, 0

    async def image(self):
        self.asked += 1
        await asyncio.sleep(self.after)
        if self.broken:
            raise RuntimeError("cannot be decoded")
        return SimpleNamespace(
            seq=self.seq, captured_at_ms=self.seq * 10, media_type="image/jpeg", data=b"whole %d" % self.seq
        )


def frame(number):
    return Frame(number, number * 10, 1, "image/png", b"%d" % number)


def with_pictures(scene):
    async def main():
        stage, assembler = Stage(), Assembler()
        await scene(stage.session, assembler)
        await asyncio.sleep(5)
        stage.runtime.close()
        return stage.session

    return run_virtual(main())


def test_a_picture_keeps_its_number_time_and_display():
    async def scene(live, assembler):
        live.screen_info(m.ScreenInfo(1, 7, 2))
        assembler.take(InParts(7, 0.1), live)

    latest = with_pictures(scene).frames.latest
    assert latest == Frame(7, 70, 2, "image/jpeg", b"whole 7")


def test_only_the_newest_waiting_picture_is_put_together():
    pictures = [InParts(n, 0.1) for n in range(1, 6)]

    async def scene(live, assembler):
        for picture in pictures:
            assembler.take(picture, live)
            await asyncio.sleep(0.01)

    live = with_pictures(scene)
    assert [p.asked for p in pictures] == [1, 0, 0, 0, 1]
    assert live.frames.latest.number == 5


def test_a_picture_that_cannot_be_put_together_was_not_seen(caplog):
    async def scene(live, assembler):
        live.picture(frame(1))
        assembler.take(InParts(2, broken=True), live)

    with caplog.at_level(logging.WARNING):
        frames = with_pictures(scene).frames
    assert (frames.latest.number, frames.seen, frames.arrivals) == (1, 1, 2)
    assert "could not be put together" in caplog.text


def test_the_next_picture_after_a_broken_one_is_seen():
    async def scene(live, assembler):
        assembler.take(InParts(1, 0.1, broken=True), live)
        await asyncio.sleep(0.01)
        assembler.take(InParts(2), live)

    assert with_pictures(scene).frames.latest.number == 2


def test_a_whole_picture_that_was_faster_is_not_replaced_by_an_older_one():
    async def scene(live, assembler):
        assembler.take(InParts(1, 0.5), live)
        await asyncio.sleep(0)
        live.picture(frame(2))

    assert with_pictures(scene).frames.latest.number == 2


def test_what_was_forgotten_does_not_come_back():
    async def scene(live, assembler):
        assembler.take(InParts(1, 0.5), live)
        await asyncio.sleep(0.1)
        live.control(m.Control(1, "clear_memory"))

    assert with_pictures(scene).frames.latest is None


def test_after_the_connection_nothing_more_is_put_together():
    waiting = InParts(2)

    async def scene(live, assembler):
        assembler.take(InParts(1, 0.5), live)
        await asyncio.sleep(0.1)
        assembler.take(waiting, live)
        assembler.close()

    assert with_pictures(scene).frames.latest is None
    assert waiting.asked == 0


def test_a_picture_that_was_held_until_after_the_connection_is_not_put_together():
    held = InParts(1)

    async def scene(live, assembler):
        assembler.close()
        assembler.take(held, live)

    assert with_pictures(scene).frames.arrivals == held.asked == 0


def test_a_picture_that_never_gets_ready_does_not_keep_the_next_one_waiting(caplog):
    async def scene(live, assembler):
        assembler.take(InParts(1, 1_000_000), live)
        await asyncio.sleep(0.1)
        assembler.take(InParts(2), live)
        await asyncio.sleep(MOST_SECONDS)

    assert with_pictures(scene).frames.latest.number == 2
    assert "TimeoutError" in caplog.text


def test_a_new_connection_leaves_the_pictures_of_the_old_one_behind():
    """It is faster than the news that the old one is gone, while a picture is still being put together."""

    async def main():
        connections = Connections(ScriptedModel(()), None, None, Guests(), voice=False)
        stage = Stage()
        old = connections._open["old"] = _Connection(stage.session, token="t" * 30)
        old.assembler.take(InParts(1, 0.5), stage.session)
        await asyncio.sleep(0.1)
        moved = connections._take("t" * 30)
        await asyncio.sleep(1)
        assert moved is stage.session
        assert moved.frames.latest is None
        old.assembler.take(InParts(2), old.live)
        await asyncio.sleep(1)
        assert old.live.frames.latest.number == 2
        stage.runtime.close()

    run_virtual(main())


def test_an_older_arrival_changes_nothing():
    frames = Frames()
    first = frames.arrive()
    assert frames.add(frame(2))
    assert not frames.add(frame(1), first)
    assert (frames.latest.number, frames.seen, frames.arrivals) == (2, 2, 2)


@pytest.mark.parametrize("named", [True, False])
def test_a_picture_from_before_the_step_ended_is_no_proof_when_it_is_ready_after_it(named):
    """It arrived before the result, and was put together only after it."""
    assembler = Assembler()

    async def scene(s):
        s.obey = False
        s.session.typed(m.Typed(1, "make it a bar chart", 1))
        await asyncio.sleep(0.5)
        step = s.actions[0]["id"]
        assembler.take(InParts(2, 0.3), s.session)
        await asyncio.sleep(0.1)
        s.session.result(m.Result(1, step, "done", 2 if named else None))
        await asyncio.sleep(1)
        assert s.session.frames.latest.number == 2
        assert s.states[-1][0] == "working"
        assembler.take(InParts(3, 0.3), s.session)

    s = play(scene, then=BAR + "done", seconds=10)
    assert s.states[-1][0] == "done"


# ---- on the real runtime

SIZE = (320, 200)


def png(width, height, color):
    """An image of one colour."""

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = zlib.compress((b"\0" + bytes(color) * width) * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", rows) + chunk(b"IEND", b"")


class Thrifty(Device):
    """Sends its screen once, and after that only a corner of it."""

    broken = False

    def show_now(self):
        self.queued, self.sent = False, self.now()
        self.pictures += 1
        corner = b"\x89PNG\r\n\x1a\n nonsense" if self.broken else png(20, 10, (self.pictures * 20, 0, 0))
        if self.camera.needs_full or not self.camera.send_areas([(5, 5, 20, 10, corner)]):
            self.camera.send_picture(png(*SIZE, (0, 0, 200)), *SIZE)


def looking(scene):
    model = ScriptedModel([BAR, "done"], then="wait", first=0.03, per_piece=0.002)
    checker = ScriptedModel((), then=YES, first=0.02)

    async def main(url):
        async with device(url, make=Thrifty, needs=("video.areas",)) as d:
            await scene(d)
            return d

    with serve_in_thread(build_agent(model, check_model=checker)) as url:
        return asyncio.run(main(url)), model, checker


@needs_areas
def test_the_models_see_the_whole_screen_although_only_a_corner_was_sent():
    async def scene(d):
        assert "video.areas" in d.conn.features
        d.show()
        await asyncio.sleep(1)
        d.type("make it a bar chart")
        async with asyncio.timeout(10):
            while not (d.of(m.TASK) and d.of(m.TASK)[-1]["state"] == "done"):  # noqa: ASYNC110
                await asyncio.sleep(0.05)

    _d, model, checker = looking(scene)
    parts = [p for talk in (*model.asked, *checker.asked) for x in talk.messages for p in x.parts]
    seen = [p for p in parts if isinstance(p, Picture)]
    assert {struct.unpack(">II", p.data[16:24]) for p in seen} == {SIZE}
    assert len({p.data for p in seen}) > 1


@needs_areas
def test_a_corner_that_cannot_be_read_proves_nothing(caplog):
    async def scene(d):
        d.show()
        await asyncio.sleep(1)
        d.broken = True
        d.type("make it a bar chart")
        await d.until(m.ACTION)
        await asyncio.sleep(2.5)

    with caplog.at_level(logging.WARNING):
        d, _model, _checker = looking(scene)
    assert "done" not in [t["state"] for t in d.of(m.TASK)]
