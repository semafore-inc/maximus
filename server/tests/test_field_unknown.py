"""A text was typed, and the device cannot tell whether that was the field that was meant."""

import asyncio

import pytest
from stage import m, play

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
