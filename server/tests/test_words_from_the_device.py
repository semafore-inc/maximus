"""The device recognises speech itself. It sends words and no sound."""

import asyncio

import pytest
from stage import m, play
from test_end_to_end import device, serve

from maximus_server.speech import FinishedSpeech

CLICK = 'click 300 300 button "Bar"\n'


async def transcribe(_utterance):
    return ""


def failed():
    """A recogniser that was set up and did not start."""
    source = FinishedSpeech(transcribe)
    source.works = False
    return source


@pytest.mark.parametrize(
    "speech", [None, failed(), FinishedSpeech(transcribe)], ids=["none", "failed", "works"]
)
def test_the_server_says_that_it_takes_words_whatever_its_own_recogniser_does(speech):
    """And it takes them: the device recognises speech itself, so it does not need that one."""
    server, _ = serve([CLICK + "done"], speech=speech)

    async def scene(url):
        async with device(url) as d:
            told = (await d.until(m.READY))[0]
            d.show()
            await d.say("open the bar")
            return told, (await d.until(m.ACTION))[0]

    with server as url:
        told, action = asyncio.run(scene(url))
    assert told["words"] is True
    assert told["voice"] is (speech is not None and speech.works)
    assert action["target"]["label"] == "Bar"


def test_a_noise_that_was_taken_for_speech_is_answered_and_nothing_starts():
    """The device said that speech began, and then that there was none."""

    async def scene(s):
        await s.say("")

    s = play(scene, [CLICK + "done"], seconds=5)
    assert s.actions == []
    assert s.model.asked == []
    assert s.states[-1] == ("ignored", 1)


@pytest.mark.parametrize("before", [["delete", "delete the"], ["delete the"], []])
def test_speech_that_broke_off_starts_nothing(before):
    """Muted, or the microphone was lost. The last words are the ones that had left already."""

    async def scene(s):
        await s.say(*before, "delete the", final=False)
        s.session.heard(m.WordUpdate("u1", "delete the", True, epoch=1, cut=True))

    s = play(scene, [CLICK + "done"], then=CLICK + "done", seconds=8)
    assert s.actions == []
    assert s.states[-1][0] == "asking"
