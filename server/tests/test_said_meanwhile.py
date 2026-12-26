"""A sound or a sentence just after a step takes nothing back. The step does not run a second time for it."""

import asyncio

import pytest
from stage import play

SEND, VIEW = 'click 500 900 button "Send"', 'click 100 100 tab "View"'
LINES = [SEND, 'click 500 900 button "Add row"', "key enter"]
CLOCK, CLOSE = (960, 0, 30, 10), (450, 850, 100, 100)
COVER = (300, 600, 500, 380)  # what "View" changes, with the place of "Send" in it


def seen(call):
    """How many times each of the two steps shows in the newest picture that the model has."""
    pictures = [part.data for one in call.messages for part in one.parts if hasattr(part, "data")]
    return [int(n) for n in pictures[-1].split()[:2]] if pictures else [0, 0]


def judge(call):
    """An honest check that never commits itself."""
    labels = [line[4:] for line in call.messages[-1].text.splitlines() if line.startswith("___ ")]
    return "\n".join("no goal" if label == "goal" else f"unsure {label}" for label in labels)


def run(answer, *, first, shows, words=None, after=0.05, areas=True):
    """``shows`` are the seconds until "View" and until any other step can be seen. A clock moves meanwhile."""

    async def scene(s):
        s.obey, loop, counts, done = False, asyncio.get_running_loop(), [0, 0], 0

        def show(place):
            s.show(b"%d %d %d" % (*counts, s.shown), changed=place if areas else None)

        def effect(which):
            counts[which] += 1
            show(CLOSE if which else COVER)

        async def clock():
            while True:
                await asyncio.sleep(0.4)
                show(CLOCK)

        show(None)
        moves = asyncio.create_task(clock())
        await s.say("do what I need", gap=0.1)
        for _ in range(int((first * 4 + 10) / 0.02)):
            for step in s.actions[done:]:
                done += 1
                s.finish(step["id"], picture=False)
                which = int(step.get("target", {}).get("label") != "View")
                loop.call_later(shows[which], effect, which)
                if words and done == 1:
                    say = s.say(words, utterance="u2", gap=0)
                    loop.call_later(after, asyncio.ensure_future, say)
            await asyncio.sleep(0.02)
        moves.cancel()

    return play(scene, then=answer, first=first, then_check=judge, seconds=1)


@pytest.mark.parametrize("line", LINES)
@pytest.mark.parametrize("words", ["um", "quickly", "and then look at the weather"])
@pytest.mark.parametrize("first", [0.1, 0.4, 0.8, 1.6])
@pytest.mark.parametrize("shows", [0.3, 0.9, 1.5])
@pytest.mark.parametrize("areas", [True, False])
def test_what_is_said_just_after_a_step_does_not_repeat_it(line, words, first, shows, areas):
    for after in (0.05, 0.4):
        s = run(
            lambda call: "done" if seen(call)[1] else line,
            first=first, shows=(0, shows), words=words, after=after, areas=areas,
        )  # fmt: skip
        assert len(s.actions) == 1


@pytest.mark.parametrize("line", LINES)
@pytest.mark.parametrize("first", [0.1, 0.4, 1.6])
def test_one_more_is_still_one_more(line, first):
    """The words come when the first one can be seen."""

    def answer(call):
        wanted = 1 + ("one of those more" in call.messages[-1].text or seen(call)[1] > 1 or bool(more))
        more.extend([1] * (wanted == 2))
        return "done" if seen(call)[1] >= wanted else line

    more = []
    s = run(answer, first=first, shows=(0, 0.3), words="one of those more", after=1.2)
    assert len(s.actions) == 2


@pytest.mark.parametrize("words", [None, "um"])
@pytest.mark.parametrize("first", [0.1, 0.4, 0.8, 1.6])
@pytest.mark.parametrize("shows", [(0.2, 0.5), (0.2, 1.5), (0.4, 2.5), (1.5, 0.2), (2.5, 0.4)])
@pytest.mark.parametrize("line", [SEND, "key enter"])
def test_what_one_step_changed_does_not_count_for_the_other_one_of_the_answer(words, first, shows, line):
    """Whichever of the two shows first, and even if it covers the place of the other one."""

    def answer(call):
        view, other = seen(call)
        return "\n".join([VIEW] * (not view) + [line] * (not other)) or "done"

    s = run(answer, first=first, shows=shows, words=words)
    assert len(s.actions) == 2


FAR = (100, 100, 200, 60)


def again(line, *, first, after, ticks, watched=5.0, areas=True):
    """The step shows after 0.3 s, far from its own place, and they ask for one more ``after`` it ran.

    Returns the seconds from their words to the second step.
    """

    def answer(call):
        said = "\n".join(part for one in call.messages for part in one.parts if isinstance(part, str))
        return line if seen(call)[1] < 1 + ("one more" in said) else "done"

    async def scene(s):
        s.obey, loop, count, s.at = False, asyncio.get_running_loop(), 0, []

        def show(place):
            s.show(b"0 %d %d" % (count, s.shown), changed=place if areas else None)

        def effect():
            nonlocal count
            count += 1
            show(FAR)

        async def clock():
            while True:
                await asyncio.sleep(ticks)
                show(CLOCK)

        show(None)
        moves = asyncio.create_task(clock()) if ticks else None
        await asyncio.sleep(watched)
        await s.say("do what I need", gap=0.1)
        for _ in range(800):
            for step in s.actions[len(s.at) :]:
                s.at = [*s.at, loop.time()]
                s.finish(step["id"], picture=False)
                loop.call_later(0.3, effect)
                if len(s.at) == 1:
                    say = s.say("one more", utterance="u2", gap=0)
                    loop.call_later(after, asyncio.ensure_future, say)
            await asyncio.sleep(0.01)
        if moves is not None:
            moves.cancel()

    s = play(scene, then=answer, first=first, then_check=judge, seconds=1)
    assert len(s.at) == 2
    return s.at[1] - s.at[0] - after


@pytest.mark.parametrize("line", LINES)
@pytest.mark.parametrize("first", [0.1, 0.4, 0.8])
@pytest.mark.parametrize("after", [0.4, 0.8, 1.5])
@pytest.mark.parametrize("ticks", [0, 0.4, 1])
def test_one_more_does_not_wait_until_the_first_has_had_its_time(line, first, after, ticks):
    """The model saw what the first one did, and has read the new words. A key has no place, but it shows."""
    assert again(line, first=first, after=after, ticks=ticks) <= 2 * first + 0.2


def test_the_first_tick_of_a_clock_does_not_count_as_the_effect():
    """Without having watched the screen before, nobody can tell the two apart."""
    assert again("key enter", first=0.4, after=0.8, ticks=1, watched=0.0) > 1
