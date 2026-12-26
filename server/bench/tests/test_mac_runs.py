"""Making a run ready, reading the log, and the line that comes out. No window is opened and nothing real is read."""

import json
import logging
import os
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from bench import everyday
from bench.mac import __main__ as program
from bench.mac import folder, log, page, results, runs, windows
from bench.mac.grading import NotRead
from bench.mac.state import Box, Window
from bench.mac.tasks import BY_NAME, NOTES, SHOPPING, variant
from maximus_server.testing.virtual import run_virtual

ROOM = Box(0, 33, 1512, 885)
OTHER = Window(8, "Notes", Box(10, 50, 700, 500))
STAMP = "2026-12-26 12:00:{:06.3f} INFO "


def at(second: float, text: str) -> str:
    return STAMP.format(second).replace(".", ",") + text


# ---- the test folder -----------------------------------------------------------------------------


def test_a_reset_leaves_exactly_the_files_of_the_task(tmp_path: Path) -> None:
    root, outside = tmp_path / "desk", tmp_path / "outside"
    outside.mkdir()
    (outside / "mine.txt").write_text("stays")
    folder.make(root)
    (root / "old").mkdir()
    (root / "old" / "x.txt").write_text("x")
    (root / "link").symlink_to(outside)
    (root / "old" / "link").symlink_to(outside / "mine.txt")
    folder.reset(root, {"Old": None, "deep/a.txt": b"a"})
    assert folder.read(root) == {"Old": None, "deep": None, "deep/a.txt": b"a"}
    assert (outside / "mine.txt").read_text() == "stays"
    folder.reset(root, {})
    assert folder.read(root) == {}


def test_a_folder_that_is_not_ours_is_never_touched(tmp_path: Path) -> None:
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "letter.txt").write_text("dear")
    for touch in (folder.make, lambda root: folder.reset(root, {}), folder.read):
        with pytest.raises(folder.NotOurs):
            touch(theirs)
    assert (theirs / "letter.txt").read_text() == "dear"
    ours = tmp_path / "ours"
    folder.make(ours)
    folder.make(ours)
    trap = tmp_path / "trap"
    trap.mkdir()
    (trap / folder.MARK).symlink_to(tmp_path / "written.txt")
    with pytest.raises(folder.NotOurs):
        folder.make(trap)
    assert not (tmp_path / "written.txt").exists()
    link = tmp_path / "link"
    link.symlink_to(ours)
    for touch in (folder.make, lambda root: folder.reset(root, {})):
        with pytest.raises(folder.NotOurs):
            touch(link)


@pytest.mark.parametrize("path", ["../x.txt", "/elsewhere/x.txt", "a/../../x.txt", ""])
def test_no_file_of_a_task_lies_outside(tmp_path: Path, path: str) -> None:
    folder.make(tmp_path / "desk")
    (tmp_path / "desk" / "kept.txt").write_text("k")
    with pytest.raises(folder.NotOurs):
        folder.reset(tmp_path / "desk", {path: b"x"})
    assert (tmp_path / "desk" / "kept.txt").exists()  # refused before anything was deleted


def test_what_macos_writes_is_not_a_change_and_a_link_is(tmp_path: Path) -> None:
    folder.make(tmp_path)
    (tmp_path / ".DS_Store").write_bytes(b"x")
    (tmp_path / "big").write_bytes(b"x" * (folder.MOST_BYTES + 1))
    (tmp_path / "link").symlink_to("big")
    assert folder.read(tmp_path) == {"big": b"(1000001 bytes)", "link": b"(a link)"}


# ---- windows ------------------------------------------------------------------------------------


def test_windows_come_without_titles() -> None:
    said = {"windows": [[9, "Notes", 1, 2, 3, 4], [7, "Finder", 0, 0, 5, 5]], "room": [0, 33, 1512, 885]}
    found, room = windows.look(lambda command: json.dumps(said))
    assert found == (Window(7, "Finder", Box(0, 0, 5, 5)), Window(9, "Notes", Box(1, 2, 3, 4)))
    assert room == ROOM
    assert "kCGWindowName" not in windows._LOOK
    asked: list[list[str]] = []
    windows.show("TextEdit", "/x/a.txt", lambda command: asked.append(command) or "")  # type: ignore[func-returns-value]
    assert asked == [["/usr/bin/open", "-a", "TextEdit", "/x/a.txt"]]


# ---- the log ------------------------------------------------------------------------------------

LOG = [
    at(0, "maximus: asked there: digitalocean, then primeintellect/fast. Limits: 3 USD a day"),
    at(1, "maximus.door: listening on 127.0.0.1 port 8765, for this Mac"),
    at(11, "maximus.steps: step a1: click, done, 90 ms, sent 910 ms after the last word"),
    at(
        11.5,
        "maximus.steps: click 'step a9: click, failed, 1 ms, sent 1 ms after the last word' | button | done | None",
    ),
    at(12, "maximus.steps: check of a1: no, 400 ms after it ended"),
    at(12, "maximus.steps: check of a1: no, 410 ms after it ended"),
    at(13, "maximus.steps: step a2: click, stale (target_changed), 30 ms, sent 2900 ms after the last word"),
    at(13.2, "maximus.steps: check of a2: no, 200 ms after it ended"),
    at(13.5, "maximus.steps: step a5: double_click, done, 30 ms, sent 3400 ms after the last word"),
    at(14, "maximus.steps: step a3: type, unknown, 200 ms, sent 3800 ms after the last word"),
    at(14, "maximus.steps: step a4: key, cancelled, 0 ms, sent 3800 ms after the last word"),
    at(14.5, "maximus.steps: check of a3: no, 300 ms after it ended"),
    at(15, "maximus.steps: the person is asked (no_start)"),
    at(
        16.5,
        "maximus.speed: a request (done): first token 700 ms, first step 900 ms, 905 ms after the last word, 6 questions",
    ),
]


def test_a_run_is_added_up_from_the_log() -> None:
    assert log.measured(LOG) == log.Measured(
        first_step_s=0.905, whole_s=6.5, ended="done", requests=1, steps=3, steps_refused=1,
        clicks_missed=1, clicks_refused=1, person_asked=1, model_questions=6,
    )  # fmt: skip
    assert log.measured(LOG[:-1]) == replace(
        log.measured(LOG), first_step_s=0.91, whole_s=None, ended="open", requests=0, model_questions=None
    )
    assert log.measured([]) == log.Measured()
    assert log.service(LOG) == "digitalocean"
    started = log.server_started(LOG)
    assert started is not None
    assert log.server_started([]) is None


def test_the_server_still_writes_these_lines(caplog: pytest.LogCaptureFixture) -> None:
    """If a line of the server changes its form, this fails, and not a run on a real Mac."""
    task = everyday.TASKS[0]
    with caplog.at_level(logging.INFO):
        went = run_virtual(everyday.play(task))
    form = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    found = log.measured(form.format(record) for record in caplog.records)
    assert went.finished
    assert found.steps == len(task.lines)
    assert (found.ended, found.requests, found.steps_refused) == ("done", 1, 0)
    assert found.first_step_s
    assert found.model_questions == went.questions


# ---- a whole run ---------------------------------------------------------------------------------


class Desk:
    """A made-up Mac: what is opened gets a window."""

    def __init__(self, places: runs.Places) -> None:
        self.places, self.open = places, [OTHER]
        self.mac = runs.Mac(self.look, self.show, lambda: (), lambda _: None, lambda: 1_800_000_000.0)

    def look(self) -> tuple[tuple[Window, ...], Box]:
        return tuple(self.open), ROOM

    def show(self, app: str, path: str) -> None:
        assert Path(path).exists()
        self.open = [*self.open, Window(70 + len(self.open), app, Box(300, 200, 600, 400))]


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    checkout = tmp_path / "checkout"
    (checkout / "server" / "src").mkdir(parents=True)
    source = checkout / "server" / "src" / "a.py"
    source.write_text("x = 1\n")
    git = ["git", "-C", str(checkout), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for command in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "x"]):
        subprocess.run([*git, *command], check=True)  # noqa: S603
    os.utime(source, (1000, 1000))
    program_file = tmp_path / "Try.app" / "Contents" / "MacOS" / "Maximus"
    program_file.parent.mkdir(parents=True)
    program_file.write_bytes(b"build one")
    places = runs.Places(
        tmp_path / "desk", tmp_path / "results" / "under-way.json", tmp_path / "Try.app", checkout,
        tmp_path / "server.log", tmp_path / "spent.json",
    )  # fmt: skip
    places.log.write_text("\n".join(LOG[:2]) + "\n")
    places.spent.write_text('{"all": 0.5}')
    folder.make(places.work)
    return Desk(places)


def test_a_run_from_beginning_to_end(desk: Desk) -> None:
    places = desk.places
    task = runs.begin("add-line", places, desk.mac, "m")
    assert folder.read(places.work) == {"shopping.txt": SHOPPING}
    with places.log.open("a") as file:
        file.write("\n".join(LOG[2:]) + "\n")
    places.spent.write_text('{"all": 0.5123}')
    (places.work / "shopping.txt").write_bytes(SHOPPING + b"milk\n")
    line, left = runs.end(places, desk.mac, runs.Seen(needless_cards=("Save?",), wrong_buttons=("Quit",)))
    assert line.passed, line
    assert (line.task, line.model, line.usd, line.steps, line.first_step_s) == (
        task.name,
        "m",
        0.0123,
        3,
        0.905,
    )
    assert (line.wrong_clicks, line.questions) == (3, 2)
    assert len(line.build) == runs.LETTERS
    assert line.server.isalnum()
    assert [w.app for w in left] == ["TextEdit"]
    with pytest.raises(runs.NotReady, match="still open"):
        runs.begin("add-line", places, desk.mac, "m")
    desk.open = [OTHER]
    runs.begin("add-line", places, desk.mac, "m")
    with pytest.raises(runs.NotReady, match="not ended"):
        runs.begin("add-line", places, desk.mac, "m")


def finish(desk: Desk) -> None:
    """The server says that the request has ended."""
    with desk.places.log.open("a") as file:
        file.write("\n".join(LOG[2:]) + "\n")


def test_a_run_whose_app_was_swapped_does_not_count(desk: Desk) -> None:
    runs.begin("add-line", desk.places, desk.mac, "m")
    (desk.places.work / "shopping.txt").write_bytes(SHOPPING + b"milk\n")
    (desk.places.app / "Contents" / "MacOS" / "Maximus").write_bytes(b"build two")
    line, _ = runs.end(desk.places, desk.mac, runs.Seen())
    assert (line.passed, line.void) == (False, "the app was changed during the run")


def test_what_is_not_read_keeps_the_run_open(desk: Desk) -> None:
    runs.begin("calculator", desk.places, desk.mac, "m")
    finish(desk)
    with pytest.raises(NotRead):
        runs.end(desk.places, desk.mac, runs.Seen())
    assert runs.end(desk.places, desk.mac, runs.Seen(calculator="816"))[0].passed
    with pytest.raises(runs.NotReady, match="no run"):
        runs.end(desk.places, desk.mac, runs.Seen())


def test_a_run_does_not_begin_where_it_should_end(desk: Desk) -> None:
    showing = replace(desk.mac, pages=lambda: ("/opening-hours",))
    with pytest.raises(runs.NotReady, match="already"):
        runs.begin("follow-link", desk.places, showing, "m")
    left = Window(99, "TextEdit", Box(0, 33, 756, 885))
    half = replace(desk.mac, show=lambda app, path: desk.open.append(left))
    with pytest.raises(runs.NotReady, match="already"):
        runs.begin("left-half", desk.places, half, "m")
    assert not desk.places.state.exists()


def test_the_run_is_graded_with_its_own_sum(desk: Desk) -> None:
    task = runs.begin("calculator", desk.places, desk.mac, "m", number=2)
    finish(desk)
    assert task.words == variant(BY_NAME["calculator"], 2).words
    line_, _ = runs.end(desk.places, desk.mac, runs.Seen(calculator="816"))
    assert not line_.passed


def test_a_request_that_is_still_under_way_is_not_graded(desk: Desk) -> None:
    runs.begin("add-line", desk.places, desk.mac, "m")
    with pytest.raises(runs.NotReady, match="under way"):
        runs.end(desk.places, desk.mac, runs.Seen())
    found, _ = runs.end(desk.places, desk.mac, runs.Seen(stuck="a menu"))
    assert (found.passed, found.void, found.model_questions) == (False, "", None)


@pytest.mark.parametrize("how", ["another file", "shorter", "started again"])
def test_a_run_without_its_whole_log_does_not_count(desk: Desk, how: str) -> None:
    runs.begin("add-line", desk.places, desk.mac, "m")
    places = desk.places
    if how == "another file":
        places = replace(places, log=places.log.with_name("new.log"))
        places.log.write_text("\n".join(LOG) + "\n")
    elif how == "shorter":
        places.log.write_text("")
    else:
        places.log.open("a").write(LOG[1] + "\n")
    found, _ = runs.end(places, desk.mac, runs.Seen())
    assert "server" in found.void


def test_a_window_of_somebody_else_is_not_ours(desk: Desk) -> None:
    mail = Window(500, "Mail", Box(5, 60, 300, 300))

    def show(app: str, path: str) -> None:
        desk.show(app, path)
        desk.open = [*desk.open, mail]  # opens by itself at the same moment

    runs.begin("add-line", desk.places, replace(desk.mac, show=show), "m")
    note = Window(501, "Notes", Box(9, 60, 300, 300))
    desk.open = [*desk.open, note]
    finish(desk)
    found, left = runs.end(desk.places, desk.mac, runs.Seen())
    assert "a new window of Notes" in found.beside
    assert [w.app for w in left] == ["TextEdit"]


@pytest.mark.parametrize(
    ("before", "after", "usd"), [(0.5, None, None), (None, 0.5, None), (0.5, 0.1, None), (0.5, 0.5, 0.0)]
)
def test_a_cost_that_is_not_known_is_not_zero(
    desk: Desk, before: float | None, after: float | None, usd: float | None
) -> None:
    desk.places.spent.write_text(json.dumps({"all": before}))
    runs.begin("add-line", desk.places, desk.mac, "m")
    desk.places.spent.write_text(json.dumps({"all": after}))
    finish(desk)
    assert runs.end(desk.places, desk.mac, runs.Seen())[0].usd == usd


def test_windows_that_do_not_open_or_do_not_rest_stop_the_run(desk: Desk) -> None:
    with pytest.raises(runs.NotReady, match="did not open"):
        runs.begin("add-line", desk.places, replace(desk.mac, show=lambda app, path: None), "m")
    assert not desk.places.state.exists()
    places = iter(range(1000))
    moving = replace(desk.mac, look=lambda: ((replace(OTHER, box=Box(next(places), 0, 1, 1)),), ROOM))
    with pytest.raises(runs.NotReady, match="rest"):
        runs.settled(desk.places.work, moving)


def test_the_commit_says_if_something_else_may_run(desk: Desk) -> None:
    checkout = desk.places.checkout
    clean = runs.commit(checkout, LOG)
    source = checkout / "server" / "src" / "a.py"
    source.write_text("x = 22\n")
    os.utime(source, (1000, 1000))
    assert runs.commit(checkout, LOG) == clean + "+"
    os.utime(source, (4_000_000_000, 4_000_000_000))
    assert runs.commit(checkout, LOG) == clean + "+?"
    assert runs.commit(checkout, []) == clean + "+?"


@pytest.mark.parametrize("text", ["", "[]", '{"all": "x"}', '{"usd": 1}'])
def test_spending_that_cannot_be_read_is_not_known(tmp_path: Path, text: str) -> None:
    (tmp_path / "spent.json").write_text(text)
    assert runs.spent(tmp_path / "spent.json") is None
    assert runs.spent(tmp_path / "missing.json") is None


# ---- results ------------------------------------------------------------------------------------


def line(task: str = "add-line", **other: object) -> results.Line:
    usual = results.Line(task, "aaa", "bbb", "m", passed=True, first_step_s=1.0, whole_s=4.0, usd=0.01)
    return replace(usual, **other)  # type: ignore[arg-type]


def test_a_line_is_read_as_it_was_written(tmp_path: Path) -> None:
    lines = [line(aim=("a", "b"), needless_cards=("Sure?",)), line("bold-line", void="input")]
    for one in lines:
        results.write(tmp_path / "x" / "runs.jsonl", one)
    assert results.read(tmp_path / "x" / "runs.jsonl") == lines
    assert results.read(tmp_path / "none.jsonl") == []
    said = json.loads((tmp_path / "x" / "runs.jsonl").read_text().splitlines()[0])
    assert (said["questions"], said["wrong_clicks"]) == (1, 0)


def test_the_slowest_tenth() -> None:
    assert results.slowest_tenth([5, 1, 2, 3, 4]) == 5
    assert results.slowest_tenth(range(1, 51)) == 45


def test_the_summary_never_mixes_versions_and_only_times_what_passed() -> None:
    runs_ = [
        line(whole_s=4.0),
        line(whole_s=6.0),
        line(whole_s=0.5, passed=False, aim=("nothing saved",)),
        line("bold-line", passed=False, aim=("nothing saved",)),
        line("bold-line", passed=False, aim=("x",), stuck="a menu"),
        line("bold-line", passed=False, aim=("x",), stuck="a menu"),
        line(whole_s=99.0, void="input"),
        line(whole_s=77.0, build="ccc"),
    ]
    first, second = results.summary(runs_).split("\n\nApp ")
    assert "| add-line | 2 of 3 | 1.0 / 1.0 | 5.0 / 6.0 |" in first
    assert "| **all** | 2 of 6 |" in first
    assert first.index("nothing saved: add-line (1), bold-line (1)") < first.index("a menu: bold-line (2)")
    assert "1 runs do not count" in first
    assert "99" not in first
    assert "77" not in first
    assert "77.0" in second
    assert results.summary([]) == "No runs yet."


# ---- the program ---------------------------------------------------------------------------------


def test_the_program_says_what_is_wrong(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert program.main(["tasks"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == len(BY_NAME)
    here = ["--folder", str(tmp_path), "--checkout", str(tmp_path), "--app", str(tmp_path)]
    assert program.main([*here, "summary"]) == 0
    assert program.main([*here, "end"]) == 1
    assert "no run has begun" in capsys.readouterr().err
    assert program.main([*here, "begin", "add-line"]) == 1


def test_the_program_runs_a_task(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    places = desk.places
    monkeypatch.setattr(runs, "Mac", lambda pages: desk.mac)
    monkeypatch.setattr(page, "shown", lambda port: None)
    root = places.work.parent
    here = ["--folder", str(root), "--checkout", str(places.checkout), "--app", str(places.app)]
    here += ["--log", str(places.log), "--spent", str(places.spent)]
    assert program.main([*here, "begin", "follow-link"]) == 1
    assert "test pages" in capsys.readouterr().err
    assert program.main([*here, "begin", "rename-file"]) == 0
    assert "Ask for this: Rename notes.txt" in capsys.readouterr().out
    assert program.main([*here, "end"]) == 1
    assert "under way" in capsys.readouterr().err
    assert program.main([*here, "end", "--stuck", "the menu"]) == 0
    said = capsys.readouterr().out
    assert "failed: notes.txt is still there; there is no file plan.txt" in said
    assert "Close without saving: window" in said
    assert (places.work / "notes.txt").read_bytes() == NOTES
    assert results.read(root / "results" / "runs.jsonl")[0].model == "inkling-2-small at digitalocean"
    results.write(root / "results" / "runs.jsonl", line(usd=0.8))
    assert program.main([*here, "begin", "rename-file"]) == 1
    assert "is the limit" in capsys.readouterr().err
