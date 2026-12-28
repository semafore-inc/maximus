"""The comparison on the person's own recordings, with made-up sound and made-up recognisers."""

import asyncio
import json
import stat
import sys
from pathlib import Path

import pytest

from bench.hearing import __main__ as command
from bench.hearing import engines, folder, play, record
from bench.hearing.score import Tally, judge
from bench.hearing.sentences import LINES
from bench.hearing.table import report
from bench.speech import sound
from maximus_server.recognisers import RecogniserError


def test_there_are_about_twenty_sentences_with_what_matters():
    assert 18 <= len(LINES) <= 24
    assert len({line.name for line in LINES}) == len(LINES)
    perfect = [judge(line.text, line.text, line.names) for line in LINES]
    assert all(one.wrong == 0 and one.names_wrong == 0 and one.numbers_wrong == 0 for one in perfect)
    assert sum(one.names for one in perfect) >= 15
    assert sum(one.numbers for one in perfect) >= 12
    assert sum(one.refusals for one in perfect) >= 6


@pytest.mark.parametrize(
    ("said", "heard", "names", "wanted"),
    [
        ("Open Claude Code", "open cloud code", ["Claude Code"], {"wrong": 1, "names_wrong": 1}),
        ("Open GitHub", "open git hub", ["GitHub"], {"names_wrong": 0}),
        (
            "Pull request 1482",
            "pull request fourteen eighty two",
            [],
            {"wrong": 0, "numbers_wrong": 0, "in_digits": 0},
        ),
        ("Pull request 1482", "Pull request 1,482.", [], {"numbers_wrong": 0, "in_digits": 1}),
        ("In Q3 2026", "in Q three twenty twent", [], {"numbers": 2, "numbers_wrong": 1}),
        ("Don't send it", "send it", [], {"refusals": 1, "refusals_lost": 1}),
        ("Don't send it", "do not send it", [], {"wrong": 0, "refusals_lost": 0}),
        ("Stop", "", [], {"wrong": 1, "refusals_lost": 1}),
    ],
)
def test_what_counts_as_a_mistake(said, heard, names, wanted):
    found = judge(said, heard, names)
    assert {name: getattr(found, name) for name in wanted} == wanted


# ---- the folder


def test_recordings_stay_out_of_the_repository(tmp_path):
    with pytest.raises(ValueError, match="repository"):
        folder.outside(folder.HERE / "recordings")
    (tmp_path / "other" / ".git").mkdir(parents=True)
    with pytest.raises(ValueError, match="repository"):
        folder.outside(tmp_path / "other" / "deep" / "recordings")
    assert folder.outside(tmp_path / "mine") == tmp_path / "mine"


def test_only_the_person_can_read_them(tmp_path):
    clip = folder.save(tmp_path / "mine", "a", "Hello there", sound.silence(100))
    assert stat.S_IMODE((tmp_path / "mine").stat().st_mode) == 0o700
    assert stat.S_IMODE(clip.path.stat().st_mode) == 0o600
    assert [(one.name, one.text) for one in folder.load(tmp_path / "mine")] == [("a", "Hello there")]


def test_a_sentence_of_the_list_has_only_the_names_that_it_names(tmp_path):
    line = next(line for line in LINES if "B12" in line.text)
    assert folder.save(tmp_path, line.name, line.text, sound.silence(100)).names == ()


def test_a_file_of_ones_own_needs_its_text(tmp_path):
    sound.write(tmp_path / "own.wav", sound.silence(300))
    with pytest.raises(ValueError, match=r"own\.txt"):
        folder.load(tmp_path)
    (tmp_path / "own.txt").write_text("Ask Priya about Notion\n")
    (clip,) = folder.load(tmp_path)
    assert clip.names == ("Priya", "Notion")
    with pytest.raises(ValueError, match="no recordings"):
        folder.load(tmp_path / "empty")


# ---- the microphone, with a made-up ffmpeg

FFMPEG = """#!{python}
import shutil, sys
open("{told}", "w").write(repr(sys.argv[1:]))
sys.stdin.read(1)
{then}
"""


def ffmpeg(tmp_path, then):
    program = tmp_path / "ffmpeg"
    program.write_text(FFMPEG.format(python=sys.executable, told=tmp_path / "told", then=then))
    program.chmod(0o755)
    return str(program)


def test_a_sentence_is_recorded_and_kept(tmp_path):
    sound.write(tmp_path / "said.wav", sound.hiss(900, 0.1, 1))
    program = ffmpeg(tmp_path, f'shutil.copy("{tmp_path}/said.wav", sys.argv[-1])')
    told: list[str] = []
    answers = iter(["", "", "s", "q"])
    kept = record.all_lines(
        LINES[:3], tmp_path / "mine", ask=lambda _: next(answers), tell=told.append, program=program
    )
    assert kept == 1
    assert [clip.name for clip in folder.load(tmp_path / "mine")] == [LINES[0].name]
    assert "avfoundation" in (tmp_path / "told").read_text()
    assert LINES[0].text in "\n".join(told)


@pytest.mark.parametrize(
    ("then", "why"),
    [("sys.exit(1)", "ffmpeg"), ('shutil.copy("{tmp}/silent.wav", sys.argv[-1])', "silent")],
)
def test_a_recording_that_failed_is_told_and_not_kept(tmp_path, then, why):
    sound.write(tmp_path / "silent.wav", sound.silence(900))
    program = ffmpeg(tmp_path, then.format(tmp=tmp_path))
    told: list[str] = []
    answers = iter(["", "", "q"])
    record.all_lines(
        LINES[:1], tmp_path / "mine", ask=lambda _: next(answers), tell=told.append, program=program
    )
    assert why in "\n".join(told)
    assert not list((tmp_path / "mine").glob("*.wav"))


def test_what_is_there_is_not_recorded_again(tmp_path):
    folder.save(tmp_path, LINES[0].name, LINES[0].text, sound.silence(100))
    told: list[str] = []
    record.all_lines(LINES[:1], tmp_path, ask=lambda _: pytest.fail("asked"), tell=told.append, program="/no")
    assert "--again" in "\n".join(told)


# ---- the recognisers


class MadeUp:
    """Hears what it is told to, and a fault if that is one."""

    name, sample_rate = "made up", 16_000

    def __init__(self, texts):
        self.texts, self.sizes = iter(texts), []

    async def hear(self, pieces):
        self.sizes.append(sum([len(piece) async for piece in pieces]))
        text = next(self.texts)
        if text is None:
            raise RecogniserError("gone")
        yield text


def clips(tmp_path, *texts):
    return [folder.save(tmp_path, f"{n}", text, sound.hiss(200, 0.1, n)) for n, text in enumerate(texts)]


def test_each_recording_is_heard_and_timed(tmp_path):
    some = clips(tmp_path, "Open Figma", "Stop")
    found = asyncio.run(play.play(MadeUp(["", "Open Figma.", None]), some, fast=False))
    assert [one.text for one in found] == ["Open Figma.", ""]
    assert found[0].after_ms is not None
    assert 0 <= found[0].after_ms < 500
    assert found[1].fault == "gone"
    assert [one.after_ms for one in asyncio.run(play.play(MadeUp(["", "a", "b"]), some, fast=True))] == [
        None,
        None,
    ]


def test_a_sound_of_another_rate_is_changed(tmp_path):
    (clip,) = clips(tmp_path, "Stop")
    heard = MadeUp(["", "Stop"])
    asyncio.run(play.play(heard, [clip], fast=True))
    assert heard.sizes[-1] == 2 * sound.samples(200 + play.TAIL_MS)


def test_only_what_is_installed_is_compared(monkeypatch, tmp_path):
    monkeypatch.setenv("MAXIMUS_VOICE_FOLDER", str(tmp_path))
    assert engines.installed() == []
    program, model = engines.names("program", "model")
    for name in (program, model):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    assert engines.installed() == ["nemotron", "nemotron-twice"]
    assert engines.settings("nemotron").second is None
    second = engines.settings("nemotron-twice").second
    assert second is not None
    assert second.kind == "same"


# ---- the table


def test_the_table_puts_them_side_by_side(tmp_path):
    some = clips(tmp_path, "Open pull request 1482", "Don't send it")
    good = asyncio.run(play.play(MadeUp(["", "Open pull request 1482.", "Don't send it."]), some, fast=False))
    bad = asyncio.run(
        play.play(MadeUp(["", "open pull request fourteen eighty", "send it"]), some, fast=False)
    )
    text = report(some, {"one": good, "two": bad}, synthetic=False)
    rows = {line.split("  ")[0].strip(): line.split()[-2:] for line in text.partition("\n\n")[0].splitlines()}
    assert rows["Wrong numbers"] == ["0/1", "1/1"]
    assert rows["Lost refusals"] == ["0/1", "1/1"]
    assert "send it" in text
    assert "made-up voice" not in text
    assert "made-up voice" in report(some, {"one": good}, synthetic=True)


def test_nothing_to_count_is_not_a_perfect_score():
    assert Tally.of([]).words_wrong == "–"


# ---- the commands


def test_the_commands_go_together(tmp_path, monkeypatch, capsys):
    where = ["--folder", str(tmp_path / "voices")]

    def say(command, check):
        assert check
        target = Path(command[-1])
        for job in json.loads((target / "jobs.json").read_text()):
            sound.write(target / job["file"], sound.hiss(300, 0.1, 1))

    monkeypatch.setattr("bench.hearing.made_up.subprocess.run", say)
    monkeypatch.setattr("bench.hearing.made_up.shutil.which", lambda _: "/bin/uv")
    assert command.main(["made-up", *where]) == 0
    assert folder.is_synthetic(tmp_path / "voices")

    async def run(name, some, fast):
        return await play.play(MadeUp(["", *[clip.text for clip in some]]), some, fast=True)

    monkeypatch.setattr(engines, "installed", lambda: ["nemotron"])
    monkeypatch.setattr(command, "hear_with", run)
    assert command.main(["compare", *where, "--fast"]) == 0
    told = capsys.readouterr().out
    assert "nemotron" in told
    assert "made-up voice" in told
    assert command.main(["sentences"]) == 0
    assert LINES[0].text in capsys.readouterr().out


def test_mistakes_are_told_in_one_line(tmp_path, capsys, monkeypatch):
    assert command.main(["compare", "--folder", str(tmp_path / "none")]) == 2
    assert "record" in capsys.readouterr().err
    clips(tmp_path / "mine", "Stop")
    monkeypatch.setattr(engines, "installed", lambda: ["nemotron"])
    assert command.main(["compare", "--folder", str(tmp_path / "mine"), "--only", "nano"]) == 2
    assert "get.sh nano" in capsys.readouterr().err
