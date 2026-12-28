"""The whole utterance is heard once more, and the more exact text takes the place of the first one."""

import asyncio
import io
import logging
import time
import wave

import pytest
from made_up_again import MadeUpAgain
from made_up_beside import MadeUpBeside

from maximus_server.recognisers import RecogniserError, Spoken
from maximus_server.recognisers.again import LLAMA, NEMO, Again
from maximus_server.recognisers.twice import HearsTwice

SECOND = bytes(32_000)


class Quick:
    """A first recogniser that has these texts at the end of the sound."""

    name, sample_rate = "quick", 16_000

    def __init__(self, *texts, fault=None):
        self.texts, self.fault = texts, fault

    async def hear(self, sound):
        async for _ in sound:
            pass
        for text in self.texts:
            yield text
        if self.fault:
            raise RecogniserError(self.fault)


class Exact:
    """A second one. ``text`` can also be what goes wrong."""

    name = "exact"

    def __init__(self, text, seconds=0.0):
        self.text, self.seconds, self.got, self.ended = text, seconds, [], False
        self.words, self.late = (), 0

    def was_late(self):
        self.late += 1

    async def hear(self, sound, expected=()):
        self.got.append(sound)
        self.words = tuple(expected)
        try:
            await asyncio.sleep(self.seconds)
        except asyncio.CancelledError:
            self.ended = True
            raise
        if isinstance(self.text, Exception):
            raise self.text
        return self.text


async def sound(seconds=2):
    for _ in range(seconds):
        yield SECOND


def hear(quick, exact, pieces=None, **options):
    async def main():
        async with asyncio.timeout(5):
            return [text async for text in HearsTwice(quick, exact, **options).hear(pieces or sound())]

    return asyncio.run(main())


def test_the_exact_text_is_the_last_one():
    exact = Exact("Open Claude Code.")
    assert hear(Quick("open", "open cloud code"), exact) == ["open", "open cloud code", "Open Claude Code."]
    assert exact.got == [SECOND * 2]


def test_the_same_text_is_not_told_twice():
    assert hear(Quick("Stop."), Exact("Stop.")) == ["Stop."]


@pytest.mark.parametrize("fault", [RecogniserError("gone"), TimeoutError(), ValueError("a secret word")])
def test_the_first_text_counts_if_the_second_hearing_fails(fault, caplog):
    with caplog.at_level(logging.INFO):
        assert hear(Quick("open the file"), Exact(fault)) == ["open the file"]
    assert "the first text of the speech was kept" in caplog.text
    assert "secret" not in caplog.text


def test_a_slow_second_hearing_is_not_waited_for(caplog):
    exact, began = Exact("Open the file.", seconds=3), time.monotonic()
    with caplog.at_level(logging.INFO):
        assert hear(Quick("open the file"), exact, patience=0.1) == ["open the file"]
    assert time.monotonic() - began < 1
    assert exact.ended
    assert exact.late == 1
    assert "it took longer than 100 ms" in caplog.text


def test_a_lost_refusal_stays_and_no_word_is_logged(caplog):
    with caplog.at_level(logging.INFO):
        assert hear(Quick("don't delete the draft"), Exact("Delete the draft.")) == ["don't delete the draft"]
    assert "it lost a word that stops or limits" in caplog.text
    assert "draft" not in caplog.text


def test_texts_that_refuse_different_things_are_no_text():
    with pytest.raises(RecogniserError):
        hear(Quick("don't send it save it"), Exact("Send it, don't save it."))


@pytest.mark.parametrize("texts", [(), ("",), ("  ",)])
def test_nothing_is_invented_where_the_first_one_heard_nothing(texts):
    exact = Exact("Thanks for watching.", seconds=1)
    assert hear(Quick(*texts), exact) == list(texts)
    assert exact.ended or not exact.got


def test_a_cut_speech_stays_cut():
    """Nobody knows its end, so a second text must not make it look whole."""
    exact = Exact("Open the file.", seconds=1)
    with pytest.raises(RecogniserError, match="gone"):
        hear(Quick("open the", fault="gone"), exact)
    assert exact.ended or not exact.got


def test_whoever_stops_listening_ends_the_second_hearing():
    exact = Exact("Open the file.", seconds=3)

    async def main():
        heard = HearsTwice(Quick("open the file"), exact, patience=3).hear(sound())
        assert await anext(heard) == "open the file"
        waiting = asyncio.create_task(anext(heard))
        await asyncio.sleep(0.05)
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
        await heard.aclose()

    asyncio.run(main())
    assert exact.ended


def test_speech_that_is_too_long_is_heard_once():
    exact = Exact("Something.")
    assert hear(Quick("a long text"), exact, sound(61)) == ["a long text"]
    assert exact.got == []


def test_words_keep_their_times():
    """ "This" still belongs to where the hand was then, also after "cloud" has become "Claude"."""
    words = (("open", 0.1, 0.3), ("cloud", 0.4, 0.6), ("this", 0.7, 0.9), ("one", 1.0, 1.2))
    last = hear(Quick(Spoken("open cloud this one", words)), Exact("Open Claude Code, this one."))[-1]
    assert last.text == "Open Claude Code, this one."
    assert [word for word, _, _ in last.words] == last.text.split()
    assert ("this", 0.7, 0.9) in last.words
    begins = [begin for _, begin, _ in last.words]
    assert begins == sorted(begins)
    assert all(begin <= end for _, begin, end in last.words)


def test_words_of_this_request_come_before_those_that_are_always_likely():
    exact = Exact("Open Figma.")

    async def main():
        twice = HearsTwice(Quick("open figma"), exact, expected=("Slack", "Figma"))
        return [text async for text in twice.hear(sound(), ["Figma", "Priya"])]

    assert asyncio.run(main())[-1] == "Open Figma."
    assert exact.words == ("Figma", "Priya", "Slack")


# ---- over HTTP


def ask(server, how, *, key=None, beside=None, expected=()):
    async def main():
        with server.running() as url:
            again = Again("m", url, how, key=key, beside=beside.at(url) if beside else None)
            async with asyncio.timeout(5):
                return await again.hear(SECOND, expected)

    return asyncio.run(main())


def test_the_whole_sound_goes_to_a_server_like_llama_cpp():
    server = MadeUpAgain(" Open Claude Code. ", key="k")
    assert ask(server, LLAMA, key="k", expected=("Claude Code", "Figma")) == "Open Claude Code."
    (asked,) = server.asked
    assert asked["path"] == "/v1/audio/transcriptions"
    assert (asked["prompt"], asked["language"], asked["temperature"]) == (b"Claude Code, Figma", b"en", b"0")
    with wave.open(io.BytesIO(asked["file"])) as file:
        assert (file.getframerate(), file.getnchannels(), file.readframes(16_000)) == (16_000, 1, SECOND)


def test_nemo_speech_gets_expected_words_in_its_own_way():
    server = MadeUpAgain("Hello.")
    assert ask(server, NEMO, expected=("Figma",)) == "Hello."
    assert server.asked[0]["speech_contexts"] == b'[{"phrases": ["Figma"], "boost": 2.5}]'
    assert "prompt" not in server.asked[0]


@pytest.mark.parametrize(
    "server",
    [
        MadeUpAgain(status=500, body=b"a secret word"),
        MadeUpAgain(body=b"a secret word"),
        MadeUpAgain(body=b'{"text": 5}'),
        MadeUpAgain(body=b"[]"),
        MadeUpAgain("x" * 30_000),
        MadeUpAgain("Hi.", key="another"),
    ],
)
def test_an_answer_that_cannot_be_used(server):
    with pytest.raises(RecogniserError) as told:
        ask(server, LLAMA)
    assert "secret" not in str(told.value)


def test_nobody_there():
    with pytest.raises(RecogniserError, match="cannot reach"):
        asyncio.run(Again("m", "http://127.0.0.1:9/v1", LLAMA).hear(SECOND))


def test_no_sound_goes_to_another_program_on_the_same_port():
    class Other(MadeUpBeside):
        def holds(self, door, ours):
            return False

    server = MadeUpAgain("Hello.")
    with pytest.raises(RecogniserError, match="another program"):
        ask(server, LLAMA, beside=Other())
    assert server.asked == []


def test_the_program_is_told_when_nobody_waits_any_more():
    """Otherwise it would still work on this one when the next sentence comes."""
    server = MadeUpAgain("Hello.", seconds=0.5)

    async def main():
        with server.running() as url:
            waiting = asyncio.create_task(Again("m", url, LLAMA).hear(SECOND))
            await asyncio.sleep(0.2)
            waiting.cancel()
            began = time.monotonic()
            await asyncio.gather(waiting, return_exceptions=True)
            assert time.monotonic() - began < 0.2
            assert await asyncio.to_thread(server.left.wait, 2)

    asyncio.run(main())


def test_a_program_that_is_always_late_is_started_anew():
    beside = MadeUpBeside()
    again = Again("m", "", LLAMA, beside=beside)
    shared = Again("m", "", NEMO, beside=beside, may_restart=False)
    for _ in range(4):
        again.was_late()
    assert beside.told == []
    again.was_late()
    assert beside.told == ["given up"]
    for _ in range(9):
        shared.was_late()
    assert beside.told == ["given up"]


def test_only_a_program_of_its_own_is_ended():
    class Closes(MadeUpBeside):
        def close(self):
            self.told.append("closed")

    own, shared = Closes(), Closes()
    HearsTwice(Quick(), Again("m", "", LLAMA, beside=own)).close()
    HearsTwice(Quick(), Again("m", "", NEMO, beside=shared, may_restart=False)).close()
    assert (own.told, shared.told) == (["closed"], [])
    asyncio.run(HearsTwice(Quick(), Again("m", "", LLAMA, beside=own)).ready())
