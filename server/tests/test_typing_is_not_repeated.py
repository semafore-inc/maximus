"""New words while the pictures do not show yet what was typed. The model would type the rest a second time."""

import asyncio

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.seeing import Frame

TEXT = "I will be there on friday"
HALF, WHOLE, SENT = b"I will be", TEXT.encode(), b""


def by_the_picture(turn):
    """A model that goes only by the newest picture, as the worst real one would."""
    said = " ".join(m.text for m in turn.messages if m.role == "user")
    pictures = [p.data for m in turn.messages for p in m.parts if hasattr(p, "data")]
    seen = pictures[-1].decode() if pictures else ""
    if seen != TEXT:
        return f'type field "Message" "{TEXT[len(seen) :]}"'
    return 'click 9 9 button "Send"\ndone' if "send it" in said else "done"


def show(s, data):
    s.shown += 1
    at = int(asyncio.get_running_loop().time() * 1000)
    s.session.picture(Frame(s.shown, at, 1, "image/png", data))


def typed_by(s):
    return [d["text"] for d in s.of(m.ACTION) if d["kind"] == "type"]


async def typing(s, *, words_after, words="and send it", next_picture=0.5):
    """The step takes 1 s, and a picture in the middle of it shows a part of the text."""
    show(s, b"")
    s.type("tell her I will be there on friday")
    await asyncio.sleep(0.4)
    (step,) = s.of(m.ACTION)
    show(s, HALF)
    if words_after < 0:
        s.type(words)
    await asyncio.sleep(0.6)
    s.finish(step["id"], picture=False)
    if words_after >= 0:
        await asyncio.sleep(words_after)
        s.type(words)
    if next_picture is not None:
        await asyncio.sleep(next_picture)
        show(s, WHOLE)


@pytest.mark.parametrize("next_picture", [0.05, 0.5, 0.9, 1.5, 2.5])
@pytest.mark.parametrize("words_after", [-0.6, 0.0, 0.01, 0.3])
def test_new_words_do_not_make_the_model_type_the_end_again(words_after, next_picture):
    async def scene(s):
        await typing(s, words_after=words_after, next_picture=next_picture)

    s = play(scene, [], then=by_the_picture, first=0.05, seconds=12, obey=False)
    assert typed_by(s) == [TEXT]
    assert "Send" in s.labels


def test_words_do_not_wait_long_for_a_picture_that_never_comes():
    async def scene(s):
        await typing(s, words_after=0.0, next_picture=None)
        s.words_at = asyncio.get_running_loop().time()
        await asyncio.sleep(0.5)
        s.asked_early = len(s.model.asked)
        await asyncio.sleep(0.3)
        s.asked_then = len(s.model.asked)

    s = play(scene, [], then=by_the_picture, first=0.05, seconds=8, obey=False)
    assert (s.asked_early, s.asked_then) == (1, 2)


@pytest.mark.parametrize(("picture", "asked"), [(0.1, 0.15), (None, 0.65)])
def test_words_after_a_click_are_read_as_soon_as_a_picture_shows_it(picture, asked):
    """Without one, a real model took the click for failed and undid it. So they wait for it, but not for long."""

    async def scene(s):
        show(s, b"x")
        s.type("open it")
        await asyncio.sleep(0.4)
        (step,) = s.of(m.ACTION)
        s.finish(step["id"], picture=False)
        s.type("and make it blue")
        await asyncio.sleep(0.05)
        s.early = len(s.model.asked)
        if picture is not None:
            await asyncio.sleep(picture - 0.05)
            show(s, b"open")
        await asyncio.sleep(asked - (picture or 0.05))
        s.asked = len(s.model.asked)

    s = play(scene, ['click 5 5 button "Open"'], first=0.05, seconds=6, obey=False)
    assert (s.early, s.asked) == (1, 2)


def test_another_field_can_be_filled_in_meanwhile():
    async def scene(s):
        show(s, b"x")
        s.type("write hello in the title")
        await asyncio.sleep(0.4)
        s.type("and bye in the note")
        await asyncio.sleep(0.4)
        for step in s.of(m.ACTION):
            s.finish(step["id"])

    answers = ['type field "Title" "hello"', 'click 9 9 field "Note"\ntype field "Note" "bye"']
    s = play(scene, answers, then="done", first=0.05, seconds=6, obey=False)
    assert typed_by(s) == ["hello", "bye"]


class SlowDevice(Stage):
    """Each step takes a second, as real typing does."""

    def on_event(self, topic, data):
        self.events.append((asyncio.get_running_loop().time(), topic, data))
        if topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            asyncio.get_running_loop().call_later(1.0, self.finish, data["id"])


@pytest.mark.parametrize(
    "steps",
    [
        ['type field "M" "Draft"', "key cmd+a", 'type field "M" "Final"'],
        ['type field "M" "one "', 'type field "M" "two"'],
    ],
)
def test_one_answer_may_type_into_a_field_twice(steps):
    async def scene(s):
        s.type("write both and send them")

    s = play(scene, ["\n".join([*steps, "done"])], then="done", first=0.05, seconds=20, stage=SlowDevice)
    assert len(s.actions) == len(steps)


@pytest.mark.parametrize(
    ("first", "rest"),
    [
        (['type field "M" "hi"', "key enter", 'type field "M" "bye"'], ["key enter"]),
        (
            ['click 1 1 field "Name"', 'type field "Name" "Ann"'],
            ['click 1 300 field "Name"', 'type field "Name" "Bob"'],
        ),
    ],
)
def test_the_same_key_or_label_goes_out_again_once_the_first_one_was_seen(first, rest):
    async def scene(s):
        s.type("write both and send them")

    answers = ["\n".join([*first, *rest, "done"]), "\n".join([*rest, "done"])]
    s = play(scene, answers, then="done", first=0.05, seconds=20, stage=SlowDevice)
    assert len(s.actions) == 4
    assert len(s.model.asked) <= 3


def notes(s):
    return [
        line for turn in s.model.asked for line in turn.messages[-1].text.splitlines() if "not sent" in line
    ]


@pytest.mark.parametrize("running", [True, False])
def test_what_follows_a_text_that_has_to_wait_waits_too(running):
    """Else Return would send what is there."""

    async def scene(s):
        show(s, b"x")
        s.type("write a")
        await asyncio.sleep(0.3)
        (step,) = s.of(m.ACTION)
        if not running:
            s.finish(step["id"], picture=False)
        s.type("then b and send it")
        await asyncio.sleep(1.5)
        s.early = list(s.actions)
        if running:
            s.finish(step["id"], picture=False)
        await asyncio.sleep(0.5)
        show(s, b"y")

    rest = 'type field "M" "b"\nkey enter\ndone'
    s = play(scene, ['type field "M" "a"'], then=rest, first=0.05, seconds=12, obey=False)
    assert len(s.early) == 1
    assert typed_by(s)[:2] == ["a", "b"]
    assert s.labels[2] == "key"
    assert not any('"b" is done' in note or ("b" in note and "is done" in note) for note in notes(s))


@pytest.mark.parametrize("again", [0, 1, 2, 3])
def test_a_correction_waits_for_a_second_at_most(again):
    async def scene(s):
        s.type("write in the field")
        await asyncio.sleep(0.2)
        (step,) = s.of(m.ACTION)
        s.finish(step["id"], picture=False)
        await asyncio.sleep(1.5 if again else 0.0)
        before = len(s.model.asked)
        s.type("stop that, call it b")
        await asyncio.sleep(1.1)
        s.read_in_time = len(s.model.asked) > before

    answers = ['type field "M" "a"', "\n".join(['type field "M" "a"'] * again + ["wait"])]
    s = play(scene, answers, first=0.05, seconds=20, obey=False)
    assert s.read_in_time


def test_it_is_not_asked_over_and_over_while_no_picture_comes():
    async def scene(s):
        await typing(s, words_after=0.0, next_picture=None)

    s = play(scene, [], then=by_the_picture, first=0.05, seconds=2.5, obey=False)
    assert typed_by(s) == [TEXT]
    assert len(s.model.asked) <= 3


@pytest.mark.parametrize("second", ["b", "b\\n"])
@pytest.mark.parametrize("first", ["a", "a\\n"])
def test_the_next_text_goes_out_even_if_no_picture_ever_comes(first, second):
    async def scene(s):
        s.type("write a then b and send it")
        await asyncio.sleep(0.3)
        (step,) = s.of(m.ACTION)
        s.finish(step["id"], picture=False)

    s = play(
        scene,
        [f'type field "M" "{first}"'],
        then=f'type field "M" "{second}"',
        first=0.05,
        seconds=6,
        obey=False,
    )
    assert len(typed_by(s)) == 2
    assert len(s.model.asked) <= 4


def test_after_the_same_text_once_more_the_rest_of_the_answer_goes_out():
    """The model has seen none of the text. So it names the step again, and what follows still holds."""

    async def scene(s):
        show(s, b"x")
        s.type("write a")
        await asyncio.sleep(0.3)
        s.type("and add a picture")
        await asyncio.sleep(0.5)
        s.early = list(s.labels)

    answers = ['type field "M" "a"', 'type field "M" "a"\nclick 700 700 button "Picture"\ndone']
    s = play(scene, answers, then="done", first=0.05, seconds=6, obey=False)
    assert s.early == ["M", "Picture"]


def test_the_end_of_a_text_is_not_typed_again_if_its_picture_got_lost():
    """The newest picture shows half of the text for ever, although all of it was typed."""

    async def scene(s):
        await typing(s, words_after=0.0, words="I can't wait to see her", next_picture=None)

    s = play(scene, [], then=by_the_picture, first=0.05, seconds=60, obey=False)
    assert typed_by(s) == [TEXT]
    assert s.states[-1][0] in ("done", "failed")
    assert "please" in s.said[-1].lower()
