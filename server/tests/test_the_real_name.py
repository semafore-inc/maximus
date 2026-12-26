"""A click stopped because the control is called something else. The model reads the real name, and may use it."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m

#: As the device shortens a name: 80 characters at most, with "…" after the last whole word.
LONG = "Planning notes for the garden team, with every bed and every path in it, and…"


def run(real, words=None, *, before=False):
    async def scene(s):
        s.obey, done = False, 0
        s.show(b"0")
        await s.say("open the notes", gap=0)
        for tick in range(120):
            if words and tick == (9 if before else 13):
                await s.say(words, utterance="u2", gap=0)
            for step in s.actions[done:] if tick >= 12 else []:
                done += 1
                right = step["target"]["label"] == real
                found = m.Target(label=real, role="button")
                ended = ("done", s.shown) if right else ("stale", s.shown, "target_changed", found)
                s.session.result(m.Result(s.session.epoch, step["id"], *ended))
                s.show(b"1" if right else b"0")
            await asyncio.sleep(0.05)

    def then(call):
        read = "\n".join(message.text for message in call.messages)
        name = real if "with exactly this name" in read else "Notes"
        return f'click 500 500 button "{name}"'

    return play(scene, then=then, sees=False)


@pytest.mark.parametrize("real", ["New Note", LONG])
@pytest.mark.parametrize(
    ("words", "before"), [(None, False), ("and quickly", False), ("and quickly", True), ("no wait", True)]
)
def test_the_real_name_reaches_the_model_and_goes_out_unchanged(real, words, before):
    s = run(real, words, before=before)
    labels = [a["target"]["label"] for a in s.actions]
    stopped = labels.index(real)
    assert set(labels[:stopped]) == {"Notes"}
    assert stopped <= (2 if before else 1)  # with new words, the next question may be out before the result
