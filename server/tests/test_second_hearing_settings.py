"""Which recogniser hears each utterance once more is for the operator to say."""

import asyncio
import stat
from pathlib import Path

import pytest
from made_up_again import MadeUpAgain
from made_up_beside import MadeUpBeside
from made_up_nemo import MadeUpNemo

from maximus_server.recognisers import recogniser_from
from maximus_server.recognisers.nemo import NemoRecogniser
from maximus_server.recognisers.twice import PATIENCE_S, HearsTwice
from maximus_server.settings import BadSettings, SpeechSettings

NEMO = {"MAXIMUS_SPEECH_URL": "http://127.0.0.1:9/v1", "MAXIMUS_SPEECH_PROVIDER": "nemo"}


def read(**more):
    return SpeechSettings.from_env(
        {**NEMO, **{f"MAXIMUS_SPEECH_{name}": value for name, value in more.items()}}
    )


@pytest.fixture
def program(tmp_path):
    path = tmp_path / "second.sh"
    path.write_text("#!/bin/sh\nexec sleep 60\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def test_without_the_setting_all_is_as_before():
    assert read().second is None
    assert type(recogniser_from(read())) is NemoRecogniser


def test_the_same_program_can_hear_it_again():
    found = read(SECOND="same", SECOND_MS="400")
    assert (found.second.kind, found.second.program, found.second.patience) == ("same", None, 0.4)
    assert isinstance(recogniser_from(found), HearsTwice)


def test_another_program_with_words_that_are_likely(program, tmp_path):
    words = tmp_path / "words.txt"
    words.write_text("# names\nClaude Code\n\n  Figma \n", encoding="utf-8")
    second = read(SECOND="llama", SECOND_PROGRAM=program, WORDS_FILE=str(words)).second
    assert (second.kind, second.program, second.patience) == ("llama", Path(program), PATIENCE_S)
    assert second.words == ("Claude Code", "Figma")


@pytest.mark.parametrize(
    "wrong",
    [
        {"SECOND": "whisper"},
        {"SECOND": "llama"},  # which program?
        {"SECOND": "same", "SECOND_PROGRAM": "/bin/ls"},
        {"SECOND": "llama", "SECOND_PROGRAM": "/no/such/program"},
        {"SECOND": "same", "SECOND_MS": "fast"},
        {"SECOND": "same", "SECOND_MS": "0"},
        {"SECOND": "same", "SECOND_MS": "9000"},  # semafore does not wait that long
        {"SECOND_MS": "400"},
        {"SECOND_PROGRAM": "/bin/ls"},
        {"WORDS_FILE": "/etc/hosts"},
        {"SECOND": "same", "WORDS_FILE": "/no/such/file"},
    ],
)
def test_mistakes_are_told(wrong):
    with pytest.raises(BadSettings, match="MAXIMUS_SPEECH_"):
        read(**wrong)


@pytest.mark.parametrize("text", ["x" * 61, "\n".join(f"word{n}" for n in range(51)), "a\x00b"])
def test_a_list_of_words_stays_short(text, tmp_path):
    words = tmp_path / "words.txt"
    words.write_text(text)
    with pytest.raises(BadSettings, match="MAXIMUS_SPEECH_WORDS_FILE"):
        read(SECOND="same", WORDS_FILE=str(words))


def test_nothing_is_started_to_look_for_mistakes(program, monkeypatch):
    """``speech_from`` asks once for that, before the first program runs."""
    started = []
    monkeypatch.setattr("maximus_server.recognisers.second.Beside", started.append)
    env = {"MAXIMUS_SPEECH_PROGRAM": program, "MAXIMUS_SPEECH_PROVIDER": "nemo"}
    second = {"MAXIMUS_SPEECH_SECOND": "llama", "MAXIMUS_SPEECH_SECOND_PROGRAM": program}
    recogniser_from(SpeechSettings.from_env({**env, **second}))
    assert started == []


def test_not_every_program_can_hear_the_whole_again():
    with pytest.raises(BadSettings, match="MAXIMUS_SPEECH_SECOND"):
        recogniser_from(read(SECOND="same", PROVIDER="vllm", MODEL="m"))


def test_both_stages_together(program, monkeypatch):
    """From the settings to the last text, with a made-up quick model and a made-up exact one."""
    quick, exact = MadeUpNemo(last="open cloud code"), MadeUpAgain("Open Claude Code.", key="made up")

    async def sound():
        yield bytes(32_000)

    async def main():
        async with quick.running() as url:
            with exact.running() as again:
                monkeypatch.setattr(
                    "maximus_server.recognisers.second.Beside", lambda path: MadeUpBeside().at(again)
                )
                recogniser = recogniser_from(read(URL=url, SECOND="llama", SECOND_PROGRAM=program))
                return [getattr(text, "text", text) async for text in recogniser.hear(sound())]

    assert asyncio.run(main()) == ["open cloud code", "Open Claude Code."]
