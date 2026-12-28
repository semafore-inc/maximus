"""Plain numbers about the pictures: how many came in a second, and how old the newest was at a question."""

import asyncio
import logging
import re

from stage import Stage, play

from maximus_server import messages as m
from maximus_server.seeing import Frame, Frames
from maximus_server.testing.virtual import run_virtual

CLICK = '{"kind":"click","target":{"label":"Send","x":500,"y":500}}'


def test_the_pictures_of_the_last_second_are_counted():
    frames = Frames(keep=2)
    for number, at in enumerate([0.2, 3.1, 3.4, 3.7, 4.0], start=1):
        frames.add(Frame(number, 0, 1, "image/png", b"p"), now=at)
    assert frames.pace(4.0) == 4, "also those that are not kept any more"
    assert frames.pace(4.9) == 1
    assert frames.pace(60.0) == 0
    frames.clear()
    assert frames.pace(4.0) == 0


def test_the_device_is_told_the_numbers_of_each_question():
    async def main():
        s = Stage([CLICK, "done"])
        for _ in range(3):
            s.show()
            await asyncio.sleep(0.25)
        await s.say("click the bar")
        await asyncio.sleep(120)
        return s

    told = run_virtual(main()).of(m.SPEED)
    assert told, "one for each question"
    assert set(told[0]) == {"v", "epoch", "pictures", "picture_age_ms"}
    assert (told[0]["v"], told[0]["epoch"], told[0]["pictures"]) == (1, 1, 3)
    assert 0 <= told[0]["picture_age_ms"] < 2000
    assert isinstance(told[0]["picture_age_ms"], int)


def test_a_question_without_a_picture_tells_nothing():
    async def scene(s):
        await s.say("what is the time")

    assert play(scene, sees=False).of(m.SPEED) == []


def test_the_log_has_the_numbers_of_each_question_and_nothing_of_the_screen(caplog):
    caplog.set_level(logging.INFO, "maximus.speed")

    async def main():
        s = Stage([CLICK, "done"])
        s.show(b"what the screen shows")
        await asyncio.sleep(2.5)
        await s.say("click the secret bar")
        await asyncio.sleep(120)

    run_virtual(main())
    lines = [r.getMessage() for r in caplog.records if r.name == "maximus.speed.question"]
    assert lines
    assert re.fullmatch(
        r"a question: picture age 2[5-9]\d\d ms, 0 pictures in the last second, held by: [a-z_ ,0-9]+",
        lines[0],
    ), lines[0]
    assert "secret" not in caplog.text
    assert "what the screen shows" not in caplog.text
