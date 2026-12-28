"""A sharp view of a part of the screen: help for the model, in memory only, and never taken for the screen."""

import base64
import logging

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.conversation import Conversation, Picture
from maximus_server.detail import MAX_BYTES, MAX_PARTS, Details, Sharp
from maximus_server.models.places import _size
from maximus_server.pieces import Piece, whole_in
from maximus_server.taken import Taken
from maximus_server.trimming import pictures_in, without

JPEG = b"\xff\xd8\xff" + bytes(range(256)) * 80  # 20 KiB, in three parts


def messages(data=JPEG, *, number=1, frame=1, display=1, look=None, epoch=1, piece=9000, **about):
    """What the device sends for one view."""
    pieces = [data[at : at + piece] for at in range(0, len(data), piece)]
    first = {
        "frame": frame,
        "display": display,
        "x": 400,
        "y": 300,
        "w": 200,
        "h": 150,
        "width": 640,
        "height": 480,
    }
    first = {**first, **about, **({} if look is None else {"look": look})}
    return [
        {
            "v": 1, "epoch": epoch, "detail": number, "part": at, "of": len(pieces),
            "data": base64.b64encode(part).decode(), **(first if at == 0 else {}),
        }
        for at, part in enumerate(pieces)
    ]  # fmt: skip


def send(s, *sent):
    for one in sent:
        s.session.detail(m.parse_detail(one))


def sharp(talk: Conversation) -> list[Sharp]:
    return [p for x in talk.messages for p in x.parts if isinstance(p, Sharp)]


# ---- What the device may send --------------------------------------------------------------------


def test_the_example_of_the_contract_is_read():
    first = m.parse_detail(
        {
            "v": 1, "epoch": 3, "detail": 12, "part": 0, "of": 2, "frame": 482, "display": 1, "x": 400, "y": 300,
            "w": 200, "h": 150, "width": 691, "height": 335, "look": "k7", "data": "/9j/4AAQ",
        }
    )  # fmt: skip
    assert (first.epoch, first.detail, first.part, first.of, first.data) == (
        3,
        12,
        0,
        2,
        b"\xff\xd8\xff\xe0\x00\x10",
    )
    assert first.about == m.DetailAbout(482, 1, 400, 300, 200, 150, "k7")
    later = m.parse_detail({"v": 1, "epoch": 3, "detail": 12, "part": 1, "of": 2, "data": "SkZJRg=="})
    assert later.about is None
    assert later.data == b"JFIF"


@pytest.mark.parametrize(
    "bad",
    [
        {"part": 3}, {"of": 0}, {"of": MAX_PARTS + 1}, {"data": "not base64!"}, {"data": ""}, {"data": 7},
        {"data": "A" * 16_004}, {"w": 0}, {"h": 501}, {"x": 1001}, {"y": -1}, {"display": 0}, {"frame": "one"},
        {"look": "k" * 65}, {"look": 7}, {"detail": -1}, {"v": 2}, {"x": None},
    ],
)  # fmt: skip
def test_a_part_that_makes_no_sense_is_refused(bad):
    with pytest.raises(m.BadMessage):
        m.parse_detail({**messages()[0], **bad})


def test_the_parts_of_a_view_are_put_together_in_their_order():
    details = Details()
    first, second, third = (m.parse_detail(x) for x in messages(look="k7"))
    assert details.take(first) is None
    assert details.take(second) is None
    whole = details.take(third)
    assert whole is not None
    assert whole.data == JPEG
    assert whole.look == "k7"
    assert (whole.frame, whole.display, whole.x, whole.y, whole.w, whole.h) == (1, 1, 400, 300, 200, 150)
    assert details.newest is whole


@pytest.mark.parametrize("order", [(0, 2), (1, 2), (0, 2, 1), (0, 1, 1, 2), (2, 1, 0)])
def test_a_view_that_lacks_a_part_or_has_them_out_of_order_is_dropped(order):
    details, parts = Details(), [m.parse_detail(x) for x in messages()]
    assert all(details.take(parts[at]) is None for at in order)
    assert details.newest is None


def test_a_new_view_takes_the_place_of_one_that_never_ended():
    details = Details()
    old, new = [m.parse_detail(x) for x in messages()], [m.parse_detail(x) for x in messages(number=2, x=10)]
    for part in (old[0], old[1], *new):
        details.take(part)
    assert details.newest is not None
    assert details.newest.x == 10
    assert details.take(old[2]) is None
    assert details.newest.x == 10


def test_a_view_is_no_larger_than_the_server_said_and_has_to_be_a_jpeg():
    details = Details()
    for part in (m.parse_detail(x) for x in messages(b"\xff\xd8\xff" + bytes(MAX_BYTES))):
        assert details.take(part) is None
    for part in (m.parse_detail(x) for x in messages(b"<html>" + bytes(1000), number=2)):
        assert details.take(part) is None
    assert details.newest is None


def test_the_server_says_how_large_a_view_may_be():
    assert m.ready_message(1, "r", False, voice=True, rate=4)["detail"] == {"bytes": MAX_BYTES}


# ---- What the model is shown ---------------------------------------------------------------------


def test_the_model_sees_the_view_with_the_picture_and_is_told_where_it_is():
    async def scene(s):
        send(s, *messages())
        await s.say("press the small button")

    s = play(scene)
    parts = s.model.asked[0].messages[-1].parts
    at = next(i for i, p in enumerate(parts) if isinstance(p, Sharp))
    assert parts[at].data == JPEG
    assert parts[at].media_type == "image/jpeg"
    words = parts[at - 1]
    assert "picture 1" in words
    assert "400 300" in words
    assert "600 450" in words
    assert len(sharp(s.model.asked[-1])) == 1, "only once"


def test_places_are_still_those_of_the_whole_picture():
    """A model that works in pixels is told the size of the screen, not of the part."""
    screen = b"\x89PNG\r\n\x1a\n" + bytes(8) + (1600).to_bytes(4, "big") + (1000).to_bytes(4, "big")
    part = b"\x89PNG\r\n\x1a\n" + bytes(8) + (640).to_bytes(4, "big") + (480).to_bytes(4, "big")
    talk = Conversation().add(
        "user", "picture 1:", Picture(1, "image/png", screen), "sharper:", Sharp(1, "image/png", part)
    )
    assert _size(talk) == (1600, 1000)


def test_a_view_is_not_taken_for_the_picture_of_its_number():
    """Shorter questions keep count of the pictures that a conversation holds, and of the whole ones."""
    piece = Piece(2, "image/png", b"part", of=1)
    view = Sharp(2, "image/jpeg", JPEG)
    talk = Conversation().add(
        "user", "picture 1:", Picture(1, "image/png", b"whole"), "part:", piece, "sharper:", view
    )
    assert whole_in(talk) == 1, "picture 2 was never shown whole"
    assert pictures_in(talk) == {1: Picture(1, "image/png", b"whole"), 2: piece}


def test_a_view_goes_with_the_picture_of_its_number_and_leaves_one_account_of_it():
    view = Sharp(1, "image/jpeg", JPEG)
    talk = Conversation().add("user", "picture 1:", Picture(1, "image/png", b"whole"), "sharper:", view)
    assert sharp(without(talk, {1})) == [view]
    parts = without(talk, set()).messages[-1].parts
    assert sharp(without(talk, set())) == []
    assert sum(isinstance(part, Taken) for part in parts) == 1
    assert all(isinstance(part, str | Taken) for part in parts)


def test_a_view_of_a_part_that_changed_since_is_not_shown():
    async def scene(s):
        send(s, *messages())
        s.show(changed=(450, 320, 50, 50))
        await s.say("press the small button")

    s = play(scene)
    assert sharp(s.model.asked[0]) == []


def test_a_view_of_a_part_that_did_not_change_is_still_good():
    async def scene(s):
        send(s, *messages())
        s.show(changed=(0, 0, 100, 100))
        await s.say("press the small button")

    s = play(scene)
    assert len(sharp(s.model.asked[0])) == 1


def test_if_nobody_knows_what_changed_a_newer_picture_ends_the_view():
    async def scene(s):
        send(s, *messages())
        s.show()
        await s.say("press the small button")

    s = play(scene)
    assert sharp(s.model.asked[0]) == []


def test_a_view_of_another_display_is_not_shown():
    async def scene(s):
        send(s, *messages(display=2))
        await s.say("press the small button")

    s = play(scene)
    assert sharp(s.model.asked[0]) == []


def test_a_view_from_before_stop_is_refused():
    async def scene(s):
        s.session.control(m.Control(2, "stop"))
        send(s, *messages(epoch=1))
        assert s.session._details.newest is None
        assert s.session.counters["details_refused"] == 3

    play(scene)


@pytest.mark.parametrize("how", ["off", "clear_memory", "gone"])
def test_a_view_goes_when_the_pictures_go(how):
    async def scene(s):
        send(s, *messages())
        assert s.session._details.newest is not None
        if how == "off":
            s.session.view(m.View(1, "off"))
        elif how == "clear_memory":
            s.session.control(m.Control(1, "clear_memory"))
        else:
            s.session.disconnected()
        assert s.session._details.newest is None
        if how == "off":
            send(s, *messages(number=2))
            assert s.session._details.newest is None, "nothing is seen while the screen is off"

    play(scene)


def test_nothing_of_a_view_is_written_to_the_log(caplog):
    async def scene(s):
        send(s, *messages(look="k7"))
        await s.say("press the small button")

    with caplog.at_level(logging.DEBUG):
        play(scene)
    assert base64.b64encode(JPEG[:30]).decode()[:20] not in caplog.text
    assert "\\xff\\xd8" not in caplog.text


# ---- What the server asks for --------------------------------------------------------------------


def test_when_somebody_begins_to_speak_the_server_asks_for_the_part_under_the_pointer():
    async def scene(s):
        s.session.pointer(m.Pointer(1, 10, 1, 950, 40))
        await s.say("what is this")

    s = play(scene)
    asked = s.of(m.LOOK)
    assert len(asked) == 1
    assert {k: asked[0][k] for k in ("v", "epoch", "display", "x", "y", "w", "h")} == {
        "v": 1, "epoch": 1, "display": 1, "x": 850, "y": 0, "w": 150, "h": 140,
    }  # fmt: skip
    assert isinstance(asked[0]["look"], str)
    assert 0 < len(asked[0]["look"]) <= 64


def test_without_a_pointer_or_with_one_on_another_display_nothing_is_asked():
    async def scene(s):
        await s.say("what is this")
        s.session.pointer(m.Pointer(1, 10, 2, 500, 500))
        await s.say("and this", utterance="u2")

    assert play(scene).of(m.LOOK) == []


def test_the_answer_to_a_question_carries_its_name():
    async def scene(s):
        s.session.pointer(m.Pointer(1, 10, 1, 500, 500))
        await s.say("what is this", final=False)
        name = s.of(m.LOOK)[0]["look"]
        send(s, *messages(look=name))
        assert s.session._details.newest.look == name

    play(scene)


def test_asking_for_a_view_does_not_let_a_held_step_go():
    """The time of the last wish must not be taken for anything else that the session keeps."""

    async def scene(s):
        s.session.pointer(m.Pointer(1, 10, 1, 500, 500))
        await s.say("make the list tidy", final=False, gap=1)
        assert s.of(m.LOOK)
        assert s.session._gate.queue
        s.show(b"a chat with Ana")
        assert not s.session._gate.queue  # it is checked against the new picture, and asked about
        await s.say("make the list tidy")

    s = play(scene, ["mode do\nkey enter\n"], then='ask "To Ana?"')
    assert s.actions == []
    assert s.states[-1][0] == "asking"
