"""New words of the person void what was planned and not sent yet, in every language, without a list of phrases."""

import pytest
from stage import play

BLUE = 'click 100 100 button "Blue"\n'
RED = 'click 200 100 button "Red"\n'


@pytest.mark.parametrize(
    "more",
    ["doch lieber rot", "non, en rouge", "mejor en rojo", "やっぱり赤にして", "nie, na czerwono", "red instead", "빨간색으로"],
)  # fmt: skip
@pytest.mark.parametrize("final", [False, True])
def test_the_model_reads_them_first(more, final):
    async def scene(s):
        await s.say("mach es blau", gap=0.1)
        await s.say(more, utterance="u2", final=final, gap=2)
        await s.say(more, utterance="u2")

    s = play(scene, [BLUE + "done"], then=RED + "done", first=0.3)
    assert set(s.labels) == {"Red"}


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
