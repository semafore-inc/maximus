"""What the person says once they have finished is read before any other step goes out, in every language."""

import asyncio

import pytest
from stage import play

BLUE = 'click 100 100 button "Blue"\n'
RED = 'click 200 100 button "Red"\n'


@pytest.mark.parametrize(
    "more",
    ["doch lieber rot", "non, en rouge", "mejor en rojo", "やっぱり赤にして", "nie, na czerwono", "red instead", "빨간색으로"],
)  # fmt: skip
def test_the_model_reads_them_first(more):
    async def scene(s):
        await s.say("mach es blau", gap=0.1)
        await s.say(more, utterance="u2", gap=2)

    s = play(scene, [BLUE + "done"], then=RED + "done", first=0.3)
    assert set(s.labels) == {"Red"}


@pytest.mark.parametrize(
    ("more", "steps"),
    [("and the title too please", 1), ("und den Titel auch bitte", 1), ("but not the title", 0), ("wait", 0)],
)
def test_the_work_goes_on_while_they_speak_unless_the_words_may_limit_it(more, steps):
    async def scene(s):
        await s.say("make it blue", final=False, gap=0.5)  # so the model has been asked by now
        assert len(s.model.asked) == 1
        for n in range(1, len(more) + 1, 4):
            await s.say(f"make it blue {more[:n]}", final=False, gap=0.05)
        await s.say(f"make it blue {more}", final=False)
        await asyncio.sleep(0.5)
        assert len(s.actions) == steps

    play(scene, [BLUE], then="wait", first=1.0)


def test_what_waits_for_the_end_of_the_sentence_too():
    async def scene(s):
        await s.say("schick es ab", final=False, gap=1)
        assert s.session._gate.queue
        await s.say("schick es ab aber erst morgen")

    s = play(scene, ['click 7 7 button "Send"\n'], then='ask "Morgen?"')
    assert s.actions == []


@pytest.mark.parametrize("noise", ["um", "Thank you.", "[Music]", "hmm", "and"])
def test_a_noise_voids_nothing(noise):
    async def scene(s):
        await s.say("make it blue", gap=0.1)
        await s.say(f"make it blue {noise}", gap=0.1)

    s = play(scene, [BLUE + "done"], then="done", first=0.3)
    assert s.labels == ["Blue"]


def test_a_finished_sentence_is_read_first_although_the_next_one_has_begun():
    async def scene(s):
        await s.say("open the report", gap=0.2)
        await s.say("the one from march", utterance="u2", gap=0.05)
        await s.say("so anyway", utterance="u3", gap=4, final=False)

    s = play(scene, ['click 500 300 button "Report"'], then='click 500 400 button "March"', first=1.0)
    assert s.labels[0] == "March"


@pytest.mark.parametrize("x", [505, 540])
def test_a_waiting_step_keeps_its_turn_although_its_control_has_moved(x):
    """Otherwise what comes after it would go out alone, and a text into the wrong field."""

    async def scene(s):
        await s.say("send the mail", gap=0.3, final=False)
        for more in ("to", "to bob", "to bob please"):
            await asyncio.sleep(1.2)
            await s.say(f"send the mail {more}", gap=0.2, final=more.endswith("please"))

    lines = 'click {} 300 button "Send"\nkey tab\nwait'
    s = play(scene, [lines.format(500)], then=lines.format(x), seconds=8)
    assert s.labels[:2] == ["Send", "key"]
