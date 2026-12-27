"""Something close to a click changes at once, and its real effect shows later. That is no proof that it worked."""

import asyncio

import pytest
from stage import play

#: What changes at once: the button itself, a bar as wide as the window, or the whole window.
EARLY = {"button": (440, 880, 120, 40), "bar": (0, 860, 1000, 80), "window": (0, 0, 1000, 1000)}
#: The rule goes by what is seen, so a name in another language must not matter.
STEPS = [
    'click 500 900 button "Send"',
    'click 500 900 button "Senden"',
    'click 500 900 button "Bezahlen"',
    'click 500 900 button "→"',
]


def run(line, early, shows, *, first=0.2, known=True, sees_early=0.1, seconds=20.0):
    """The model repeats the step until its picture shows the effect. The check sees it only then, too."""

    def seen(call):
        pictures = [part.data for one in call.messages for part in one.parts if hasattr(part, "data")]
        return bool(pictures) and pictures[-1].startswith(b"sent")

    def check(call):
        asked = [one[4:] for one in call.messages[-1].text.splitlines() if one.startswith("___ ")]
        return "\n".join(f"{'yes' if seen(call) else 'unsure'} {one}" for one in asked)

    async def scene(s):
        s.obey, done = False, 0
        loop = asyncio.get_running_loop()
        place = EARLY[early] if known else None
        s.show(b"0", changed=(0, 0, 1000, 1000) if known else None)
        s.type("do what I need")
        for _ in range(int(seconds / 0.02)):
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False)
                loop.call_later(sees_early, lambda n=done: s.show(b"early %d" % n, changed=place))
                loop.call_later(shows, lambda n=done: s.show(b"sent %d" % n, changed=place))
            await asyncio.sleep(0.02)

    return play(
        scene, then=lambda call: "done" if seen(call) else line, then_check=check, first=first, sees=False
    )


@pytest.mark.parametrize("line", STEPS)
@pytest.mark.parametrize("early", EARLY)
@pytest.mark.parametrize("shows", [1.5, 2.5])
@pytest.mark.parametrize("first", [0.02, 0.3, 1.0])
def test_an_early_change_does_not_send_the_step_again(line, early, shows, first):
    assert len(run(line, early, shows, first=first).actions) == 1


@pytest.mark.parametrize("early", EARLY)
@pytest.mark.parametrize("first", [0.02, 0.3, 1.0])
@pytest.mark.parametrize("known", [True, False])
def test_send_stays_out_however_late_its_effect_shows(early, first, known):
    s = run('click 500 900 button "Send"', early, 5, first=first, known=known)
    assert len(s.actions) == 1
