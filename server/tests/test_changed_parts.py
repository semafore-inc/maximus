"""Only the part of the screen that changed goes with a question, if that is switched on."""

import asyncio
import struct

import pytest
from stage import play

from maximus_server.conversation import Conversation, Picture
from maximus_server.models.places import in_pixels
from maximus_server.pieces import Piece, in_pieces, whole_in
from maximus_server.prompt import ACTION_PROMPT
from maximus_server.runtime import Options
from maximus_server.seeing import Area, Frame


def png(width, height, mark=b""):
    """As much of a PNG picture as says how large it is."""
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + mark


SCREEN = png(1000, 500)


def area(number, x=100, y=200, width=100, height=100, data=None):
    return Area(x, y, width, height, number, png(100, 100, b"%d" % number) if data is None else data)


def frame(number, *areas, since=1, display=1):
    return Frame(number, 0, display, "image/png", SCREEN + b"%d" % number, areas, since)


def shown(new, before=None, most=0.1):
    parts = ("a1 done", f"picture {new.number}:", Picture(new.number, new.media_type, new.data), "x")
    return parts, in_pieces(parts, new, before, most)


def test_a_small_change_is_shown_alone_with_its_place():
    _, now = shown(frame(3, area(2, data=b"old"), area(3)), frame(2))
    assert now == (
        "a1 done",
        "picture 3:",
        "It is as picture 2, but for this part from 100 200 to 200 300:",
        Piece(3, "image/png", png(100, 100, b"3"), 2),
        "x",
    )


def test_a_place_that_changed_twice_is_shown_as_it_is_now():
    _, now = shown(frame(4, area(3), area(4)), frame(2))
    assert [p.data for p in now if isinstance(p, Piece)] == [png(100, 100, b"4")]


def test_the_newest_part_comes_last():
    twice = (area(3), area(4, x=150), area(5))
    _, now = shown(frame(5, *twice), frame(2))
    assert [p.data for p in now if isinstance(p, Piece)] == [png(100, 100, b"4"), png(100, 100, b"5")]


@pytest.mark.parametrize(("new", "before", "most"), [
    (frame(3, area(3)), frame(2), 0.0),  # switched off
    (frame(3, area(3)), None, 0.1),  # no whole picture to compare with
    (frame(3, area(3), since=3), frame(2), 0.1),  # nobody knows what changed since then
    (Frame(3, 0, 1, "image/png", SCREEN), frame(2), 0.1),
    (frame(3, area(3), display=2), frame(2), 0.1),
    (frame(3), frame(2), 0.1),
    (frame(3, area(3, width=900, height=900)), frame(2), 0.1),  # too much changed
    (frame(3, area(3, data=png(10, 100))), frame(2), 0.1),  # too small for some models
    (frame(3, area(3, data=b"?")), frame(2), 0.1),
    (frame(3, area(3, data=b"")), frame(2), 0.1),
    (frame(3, *(area(3, x=n * 100, width=20, height=20) for n in range(4))), frame(2), 0.1),
])  # fmt: skip
def test_otherwise_the_whole_picture_goes(new, before, most):
    before_parts, now = shown(new, before, most)
    assert now == before_parts


def test_the_whole_picture_is_the_newest_that_is_no_piece():
    talk = Conversation().add("user", Picture(1, "a", b""), Picture(2, "a", b""), Piece(3, "a", b"", 2))
    assert whole_in(talk) == 2
    assert whole_in(Conversation()) is None


def test_a_model_that_counts_in_pixels_goes_by_the_whole_picture():
    from maximus_server.models.places import _size

    _, now = shown(frame(3, area(3)), frame(2))
    talk = Conversation().add("system", ACTION_PROMPT).add("user", Picture(2, "image/png", SCREEN), *now)
    assert _size(talk) == (1000, 500)
    assert "for this part from 100 100 to 200 150:" in in_pixels(talk, 1000, 500).messages[1].text


def run(share):
    """Eight steps, each of which changes a small part."""
    left = iter(range(8))

    def model(_talk):
        n = next(left, None)
        return "done" if n is None else f'click {n * 60 + 10} {n * 60 + 10} button "B{n}"\n'

    async def scene(s):
        def show(data=None, *, changed=None):
            s.shown += 1
            s.changes.append(area(s.shown, x=s.shown * 40))
            at = int(asyncio.get_running_loop().time() * 1000)
            s.session.picture(
                Frame(s.shown, at, 1, "image/png", SCREEN + b"%d" % s.shown, tuple(s.changes), 0)
            )

        s.show = show
        show()
        await s.say("tidy up everything in the list please")
        await asyncio.sleep(30)

    s = play(scene, then=model, options=Options(changed_part=share))
    assert len(s.actions) == 8
    return s.model.asked


def held(talk):
    return [p for one in talk.messages for p in one.parts if isinstance(p, Picture)]


def test_a_session_never_shows_a_part_without_its_whole():
    asked = run(0.2)
    kinds = [[type(p) for p in held(talk)] for talk in asked]
    assert sum(Piece in one for one in kinds) >= 4
    for talk in asked:
        numbers = {p.number for p in held(talk) if not isinstance(p, Piece)}
        assert all(p.of in numbers for p in held(talk) if isinstance(p, Piece))


def test_it_is_off_unless_somebody_switches_it_on():
    assert not any(isinstance(p, Piece) for talk in run(Options().changed_part) for p in held(talk))
