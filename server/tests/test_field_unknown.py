"""A text was typed, and the device cannot tell whether that was the field that was meant."""

import asyncio

import pytest
from stage import m, play
from test_end_to_end import device, serve

TYPE = 'type field "Message" "see you at six"\n'
ENTER = "key enter\n"


async def types_into(s, *, no_field=False, unknown=True):
    """The device carries out every step. Its picture of the text comes after 0.3 seconds."""
    for step in s.actions[len(getattr(s, "done", [])) :]:
        s.done = [*getattr(s, "done", []), step["id"]]
        text = step["kind"] == "type"
        target = m.Target("", "group") if text else None
        shown = (s.shown, None, target, no_field and text, unknown and text)
        s.session.result(m.Result(s.session.epoch, step["id"], "done", *shown))
        asyncio.get_running_loop().call_later(0.3, s.show)


def test_the_field_is_read_from_the_result():
    body = {"v": 1, "epoch": 1, "id": "a", "status": "done", "field_unknown": True}
    assert m.parse_result(body).field_unknown
    assert not m.parse_result({**body, "field_unknown": "yes"}).field_unknown
    assert not m.parse_result({"v": 1, "epoch": 1, "id": "a", "status": "done"}).field_unknown


@pytest.mark.parametrize("no_field", [False, True])
def test_the_model_hears_it_and_the_check_looks_where_the_text_is(no_field):
    async def scene(s):
        await s.say("write see you at six")
        for _ in range(60):
            await types_into(s, no_field=no_field)
            await asyncio.sleep(0.05)

    s = play(scene, [TYPE], then="done", then_check="yes a1\nyes goal", obey=False)
    told = "\n".join(call.messages[-1].text for call in s.model.asked)
    assert "nobody knows whether that was the right field" in told
    assert "no text field had the keyboard" not in told
    assert any("a1" in call.messages[-1].text for call in s.check_model.asked)
    assert s.states[-1][0] == "done"


def test_return_waits_until_the_model_has_seen_where_the_text_is():
    """The result comes while the model still writes. Return would send what is in that field."""

    async def scene(s):
        await s.say("send see you at six")
        for _ in range(100):
            await types_into(s)
            await asyncio.sleep(0.05)

    s = play(scene, [TYPE + ENTER + "done"], then=ENTER + "done", per_piece=0.06, obey=False, seconds=3)
    shown = [at for at, kind, _ in s.events if kind == m.ACTION]
    assert [a["kind"] for a in s.actions] == ["type", "key"]
    assert shown[1] - shown[0] >= 0.3
    assert s.actions[1]["frame"] > s.actions[0]["frame"]


def test_without_a_picture_it_does_not_wait_for_ever():
    async def scene(s):
        await s.say("send see you at six")
        for _ in range(200):
            for name in list(s.out):
                s.out.pop(name)
                unknown = s.actions[-1]["kind"] == "type"
                s.session.result(m.Result(s.session.epoch, name, "done", s.shown, field_unknown=unknown))
            await asyncio.sleep(0.05)

    s = play(scene, [TYPE], then=ENTER + "done", obey=False, seconds=1)
    assert s.states[-1][0] in ("done", "failed", "asking")
    assert len(s.model.asked) < 12


async def with_the_new_core(s, seconds, *, picture=True):
    """A key from before the text was visible does not run, as in the contract. After 3 seconds it does."""
    loop, seen, text = asyncio.get_running_loop(), 0, None
    for _ in range(int(seconds / 0.05)):
        for step in s.actions[seen:]:
            seen += 1
            s.out.pop(step["id"], None)
            early = text is not None and step["frame"] <= text[0] and loop.time() < text[1] + 3
            if step["kind"] == "key" and early:
                turned = (s.shown, "field_unknown", m.Target("", "group"))
                s.session.result(m.Result(s.session.epoch, step["id"], "stale", *turned))
                continue
            typed = step["kind"] == "type"
            s.session.result(
                m.Result(s.session.epoch, step["id"], "done", s.shown, None, None, field_unknown=typed)
            )
            text = (s.shown, loop.time()) if typed else text
            if picture:
                loop.call_later(0.3, s.show)
        await asyncio.sleep(0.05)


@pytest.mark.parametrize("picture", [True, False])
@pytest.mark.parametrize("line", [ENTER, "key tab\n", "key cmd+s\n"])
def test_a_key_that_the_device_puts_off_is_no_failed_try(line, picture):
    """Text and key leave together. The device holds the key, and the model writes it again after a look."""

    async def scene(s):
        await s.say("send see you at six")
        await with_the_new_core(s, 10, picture=picture)

    s = play(scene, [TYPE + line + "done"], then=line + "done", obey=False, seconds=1)
    told = "\n".join(call.messages[-1].text for call in s.model.asked)
    assert "a2 stale: nothing was done, because nobody knows yet whether the text before it" in told
    assert "the screen had changed" not in told
    assert [a["kind"] for a in s.actions] == ["type", "key", "key"]
    assert "asking" not in [state for state, _ in s.states]
    assert s.states[-1][0] == "done"
    assert not any(name.startswith("stuck_") for name in s.session.counters)


def test_a_device_that_puts_it_off_again_and_again_does_not_keep_the_request_open():
    async def scene(s):
        await s.say("send see you at six")
        for _ in range(800):
            for name in list(s.out):
                s.out.pop(name)
                if next(a for a in s.actions if a["id"] == name)["kind"] == "type":
                    s.session.result(m.Result(s.session.epoch, name, "done", s.shown, field_unknown=True))
                else:
                    s.session.result(m.Result(s.session.epoch, name, "stale", s.shown, "field_unknown"))
                s.show()
            await asyncio.sleep(0.05)

    s = play(scene, [TYPE + ENTER], then=ENTER, obey=False, seconds=1)
    assert s.states[-1][0] in ("asking", "failed")
    assert len(s.model.asked) < 15


def test_every_connection_is_told_that_the_server_knows_it():
    """The core sends it only then. An older server could type the text once more."""
    server, _ = serve()

    async def scene(url):
        async with device(url) as d:
            first = (await d.until(m.READY))[0]
        async with device(url, greet=False) as again:
            again.send(m.HELLO_TRACK, resume=first["resume"])
            return first, (await again.until(m.READY))[0]

    with server as url:
        first, second = asyncio.run(scene(url))
    assert second["resumed"] is True
    assert first["field_unknown"] is second["field_unknown"] is True
