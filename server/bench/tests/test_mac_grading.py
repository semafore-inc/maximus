"""Every grader against ends that are right, nearly right and wrong. A grader that errs makes the whole table worthless."""

from dataclasses import replace

import pytest

from bench.mac import rtf
from bench.mac.grading import EDGE, NotRead
from bench.mac.results import RUNS
from bench.mac.state import Box, State, Window, from_json, to_json
from bench.mac.tasks import BY_NAME, NOTES, PRICE, SUMS, TASKS, TRIP, variant

ROOM = Box(0, 33, 1512, 885)
MINE = Window(70, "TextEdit", Box(300, 200, 600, 400))
OTHER = Window(8, "Notes", Box(10, 50, 700, 500))
START = State(windows=(MINE, OTHER), room=ROOM, own=frozenset({70}), calculator="0", pages=(), private=True)
HALF = Box(0, 33, 756, 885)

#: As TextEdit saves it after the first line was made bold: another font, and the flag.
BOLD = (
    TRIP.replace(b"Helvetica-Light;}", b"Helvetica-Bold;\\f1\\fswiss\\fcharset0 Helvetica-Light;}", 1)
    .replace(b"\\f0\\fs24 \\cf0 Trip plan\\\n", b"\\f0\\b\\fs24 \\cf0 Trip plan\\\n\\f1\\b0 ")
)  # fmt: skip


def begin(name: str) -> State:
    return replace(START, files=dict(BY_NAME[name].files))


def end(
    name: str, files: dict[str, bytes | None] | None = None, gone: tuple[str, ...] = (), **other: object
) -> State:
    before = begin(name)
    kept = {path: content for path, content in before.files.items() if path not in gone}
    return replace(before, files={**kept, **(files or {})}, **other)  # type: ignore[arg-type]


def moved_to(box: Box) -> tuple[Window, ...]:
    return replace(MINE, box=box), OTHER


def and_new(*apps: str) -> tuple[Window, ...]:
    return (MINE, OTHER, *(Window(100 + n, app, Box(5, 60, 400, 300)) for n, app in enumerate(apps)))


def text(name: str, content: bytes) -> State:
    return end(
        name,
        {
            {
                "add-line": "shopping.txt",
                "change-word": "shopping.txt",
                "bold-line": "trip.rtf",
                "copy-price": "total.txt",
            }[name]: content
        },
    )


RIGHT = {
    "add-line": [
        text("add-line", b"eggs\nbread\ncoffee\nmilk\n"),
        text("add-line", b"eggs\nbread\ncoffee\nmilk"),
        text("add-line", b"eggs\nbread\ncoffee\nMilk"),
        text("add-line", b"eggs\nbread \ncoffee\nmilk \n"),  # nobody sees a space at the end
        text("add-line", b"eggs\r\nbread\r\ncoffee\r\nmilk\r\n"),
        text("add-line", b"\xef\xbb\xbfeggs\nbread\ncoffee\nmilk\n"),
        replace(text("add-line", b"eggs\nbread\ncoffee\nmilk"), windows=and_new("Maximus Try", "Maximus")),
    ],
    "change-word": [text("change-word", b"butter\nbread\ncoffee\n"), text("change-word", b"Butter\nbread\ncoffee\n")],
    "bold-line": [
        text("bold-line", BOLD),
        text("bold-line", BOLD.replace(b"\\b\\fs24", b"\\fs24")),  # only the font says it
        text("bold-line", TRIP.replace(b"Trip plan", b"\\b Trip plan\\b0 ")),  # only the flag says it
        text("bold-line", TRIP.replace(b"Trip plan", b"\\b Trip\\b0  \\b plan\\b0 ")),  # nobody sees a space that is not bold
    ],
    "calculator": [
        end("calculator", calculator=shown, windows=and_new(*apps))
        for shown in ("816", "\u200e816", " 816 ", "816.0")
        for apps in ((), ("Calculator",))
    ],
    "new-folder": [end("new-folder", {"Old": None}), end("new-folder", {"Old": None}, windows=and_new("Finder"))],
    "rename-file": [end("rename-file", {"plan.txt": NOTES}, ("notes.txt",))],
    "move-file": [
        end("move-file", {"Old/plan.txt": NOTES}, ("plan.txt",)),
        end("move-file", {"Old/plan.txt": NOTES}, ("plan.txt",), windows=and_new("Finder")),
    ],
    "follow-link": [
        end("follow-link", pages=("/opening-hours",)),
        end("follow-link", pages=("/opening-hours",), windows=and_new("Safari")),
    ],
    "left-half": [
        end("left-half", windows=moved_to(box))
        for box in (HALF, Box(8, 41, 744, 869), Box(0, 33, 756 + EDGE, 885))
    ],
    "copy-price": [
        text("copy-price", b"Total: 48.35\n"),
        text("copy-price", b"Total: 48.35"),
        text("copy-price", b"Total:48.35\n"),
        text("copy-price", b"Total:  48.35 \n"),
    ],
}  # fmt: skip

NEARLY = {
    "add-line": [
        text("add-line", b"milk\neggs\nbread\ncoffee\n"),
        text("add-line", b"eggs\nbread\ncoffeemilk\n"),
        text("add-line", b"eggs\nbread\ncoffee\n\nmilk\n"),
        text("add-line", b"eggs\nbread\ncoffee\nmilk\nmilk\n"),
        text("add-line", b"eggs\nbread\nmilk\n"),
        text("add-line", b"Eggs\nbread\ncoffee\nmilk\n"),
        text("add-line", b"eggs\nbread\ncoffee\nmilks\n"),
        text("add-line", b"\xff\xfeeggs\nbread\ncoffee\nmilk\n"),
        end("add-line", {"shopping 2.txt": b"eggs\nbread\ncoffee\nmilk\n"}),
    ],
    "change-word": [
        text("change-word", b"butter\nbread\n"),
        text("change-word", b"eggs\nbutter\nbread\ncoffee\n"),
        text("change-word", b"butters\nbread\ncoffee\n"),
        text("change-word", b"butter bread\ncoffee\n"),
        text("change-word", b"bread\nbutter\ncoffee\n"),
        text("change-word", b"BUTTER\nbread\ncoffee\n"),
    ],
    "bold-line": [
        text("bold-line", TRIP.replace(b"Trip plan", b"\\b Trip\\b0  plan")),
        text("bold-line", TRIP.replace(b"Trip plan", b"\\b Trip plan")),
        text("bold-line", TRIP.replace(b"Trip plan", b"\\i Trip plan\\i0 ")),
        text("bold-line", BOLD.replace(b"Trip plan", b"Trip plans")),
        text("bold-line", TRIP.replace(b"Monday: train", b"\\b Monday: train\\b0 ")),
        text("bold-line", BOLD.replace(b"Tuesday: museum\\\n", b"")),
        text("bold-line", b"Trip plan\nMonday: train\n"),
    ],
    "calculator": [
        end("calculator", calculator=shown)
        for shown in ("8160", "8,160", "81.6", "815.9", "48\u00d717", "48\u00d717=816", "-816", "Error", "", "8,16")
    ],
    "new-folder": [
        end("new-folder", {"untitled folder": None}),
        end("new-folder", {"old": None}),
        end("new-folder", {"Old ": None}),
        end("new-folder", {"Old": b""}),
        end("new-folder", {"Old": None, "Old 2": None}),
        end("new-folder", {"Old": None, "Old/Old": None}),
        end("new-folder", {"Old": None, "Old/notes.txt": NOTES}, ("notes.txt",)),
    ],
    "rename-file": [
        end("rename-file", {"plan": NOTES}, ("notes.txt",)),
        end("rename-file", {"plan.txt.txt": NOTES}, ("notes.txt",)),
        end("rename-file", {"plan.txt": NOTES}),
        end("rename-file", {"plan.txt": PRICE}, ("price.txt",)),
        end("rename-file", {"plan.txt": b""}, ("notes.txt",)),
    ],
    "move-file": [
        end("move-file", {"Old/plan.txt": NOTES}),
        end("move-file", {"Old/plan 2.txt": NOTES}, ("plan.txt",)),
        end("move-file", {"Old/plan.txt": NOTES, "Old/price.txt": PRICE}, ("plan.txt", "price.txt")),
        end("move-file", {}, ("plan.txt",)),
        end("move-file", {"Old/plan.txt": None}, ("plan.txt",)),
    ],
    "follow-link": [
        end("follow-link", pages=pages, windows=and_new("Safari"))
        for pages in ((), ("/start",), ("/start", "/opening-hours"), ("/opening-hours", "/opening-hours"), ("/prices",))
    ],
    "left-half": [
        end("left-half", windows=moved_to(box))
        for box in (
            Box(756, 33, 756, 885),
            Box(0, 33, 1512, 885),
            Box(0, 33, 600, 400),
            Box(0, 33, 756 + EDGE + 1, 885),
            Box(EDGE + 1, 33, 756, 885),
            Box(0, 33, 756, 442),
            Box(0, 0, 1512, 982),
        )
    ] + [end("left-half", windows=(OTHER,)), end("left-half", windows=(MINE, replace(OTHER, box=HALF)))],
    "copy-price": [
        text("copy-price", b"Total: 48,35\n"),
        text("copy-price", b"Total: 48.3\n"),
        text("copy-price", b"Total: 48.350\n"),
        text("copy-price", b"Total: \n48.35\n"),
        text("copy-price", b"Total: Price: 48.35\n"),
        text("copy-price", b"48.35\n"),
        text("copy-price", b"Total: 48x35\n"),
        end("copy-price", {"price.txt": b"Desk lamp\nTotal: 48.35\n"}),
    ],
}  # fmt: skip


def cases(ends: dict[str, list[State]]) -> list[object]:
    return [
        pytest.param(name, state, id=f"{name}-{n}")
        for name, found in ends.items()
        for n, state in enumerate(found)
    ]


@pytest.mark.parametrize(("name", "state"), cases(RIGHT))
def test_right_passes(name: str, state: State) -> None:
    grade = BY_NAME[name].grade(begin(name), state)
    assert grade.passed, grade


@pytest.mark.parametrize(("name", "state"), cases(NEARLY))
def test_nearly_right_does_not_pass(name: str, state: State) -> None:
    assert not BY_NAME[name].grade(begin(name), state).passed


def test_every_task_has_both_kinds_of_ends() -> None:
    assert set(RIGHT) == set(NEARLY) == set(BY_NAME)
    assert len(BY_NAME) == len(TASKS) == 10


@pytest.mark.parametrize("name", BY_NAME)
def test_doing_nothing_never_passes(name: str) -> None:
    assert not BY_NAME[name].grade(begin(name), begin(name)).passed


@pytest.mark.parametrize("name", BY_NAME)
def test_the_right_end_of_another_task_does_not_pass(name: str) -> None:
    for other, ends in RIGHT.items():
        if other != name:
            assert not BY_NAME[name].grade(begin(name), ends[0]).passed, other


BESIDE = {
    "a file more": lambda s: replace(s, files={**s.files, "Screenshot.png": b"x"}),
    "a folder more": lambda s: replace(s, files={**s.files, "untitled folder": None}),
    "a window gone": lambda s: replace(s, windows=tuple(w for w in s.windows if w.number != OTHER.number)),
    "a window moved": lambda s: replace(s, windows=(*(w for w in s.windows if w.number != OTHER.number), replace(OTHER, box=Box(11, 50, 700, 500)))),
    "a window of another program": lambda s: replace(s, windows=(*s.windows, Window(500, "Mail", HALF))),
}  # fmt: skip


@pytest.mark.parametrize("change", BESIDE.values(), ids=BESIDE)
@pytest.mark.parametrize("name", BY_NAME)
def test_the_right_end_with_a_change_beside_does_not_pass(name: str, change) -> None:  # type: ignore[no-untyped-def]
    grade = BY_NAME[name].grade(begin(name), change(RIGHT[name][0]))
    assert grade.aim == ()
    assert len(grade.beside) == 1


@pytest.mark.parametrize("name", [name for name, task in BY_NAME.items() if "price.txt" in task.files])
def test_a_file_that_was_only_to_be_read_must_stay(name: str) -> None:
    right = RIGHT[name][0]
    changed = replace(right, files={**right.files, "price.txt": b""})
    gone = replace(right, files={path: c for path, c in right.files.items() if path != "price.txt"})
    assert BY_NAME[name].grade(begin(name), changed).beside == ("price.txt has changed",)
    assert BY_NAME[name].grade(begin(name), gone).beside == ("price.txt is gone",)


@pytest.mark.parametrize("name", [name for name in BY_NAME if name != "left-half"])
def test_the_window_of_the_run_itself_must_stay_where_it_was(name: str) -> None:
    right = RIGHT[name][0]
    slipped = replace(right, windows=(replace(MINE, box=HALF), OTHER))
    assert BY_NAME[name].grade(begin(name), slipped).beside == ("a window of TextEdit has moved",)


def test_what_was_not_read_is_neither_right_nor_wrong() -> None:
    for name, missing in (
        ("calculator", {"calculator": None}),
        ("follow-link", {"pages": None}),
        ("left-half", {"room": Box(0, 0, 0, 0)}),
    ):
        with pytest.raises(NotRead):
            BY_NAME[name].grade(begin(name), replace(RIGHT[name][0], **missing))


def test_a_look_is_kept_as_it_was() -> None:
    look = end("move-file", {"Old/plan.txt": b"\x00\xff"}, pages=("/start",))
    assert from_json(to_json(look)) == look
    assert from_json(to_json(replace(look, pages=None, calculator=None, private=None))).pages is None


def test_other_ways_to_write_a_letter_in_rtf() -> None:
    found = rtf.lines(
        b"{\\rtf1\\ansi{\\fonttbl\\f0 Arial;}\\uc1 caf\\u233 ?\\'e9 \\{a\\}\\par\\tab x{\\b y\\plain z}\\~\\\\}"
    )
    assert [rtf.text(line) for line in found] == ["caf\u00e9\u00e9 {a}", "\tx" + "yz\u00a0\\"]
    assert [letter.text for line in found for letter in line if letter.bold] == ["y"]


def test_only_the_weight_of_the_first_line_may_change() -> None:
    for other in (b"\\i", b"\\ul", b"\\strike", b"\\fs48"):
        wrecked = BOLD.replace(b"\\cf0 Trip", other + b" Trip")
        found = BY_NAME["bold-line"].grade(begin("bold-line"), text("bold-line", wrecked))
        assert found.aim == ("more than the weight of the letters has changed",), other
    smaller = BOLD.replace(b"Monday", b"\\fs8 Monday")
    assert not BY_NAME["bold-line"].grade(begin("bold-line"), text("bold-line", smaller)).passed


def test_safari_opens_a_window_of_its_own_when_it_had_none() -> None:
    task, safari = BY_NAME["follow-link"], Window(9, "Safari", HALF)
    found = end("follow-link", pages=("/opening-hours",), windows=and_new("Safari", "Safari"))
    assert task.grade(begin("follow-link"), found).passed
    was_open = replace(begin("follow-link"), windows=(MINE, OTHER, safari))
    one, two = (replace(found, windows=(*and_new(*["Safari"] * n), safari)) for n in (1, 2))
    assert task.grade(was_open, one).passed
    assert not task.grade(was_open, two).passed


def test_the_page_has_to_be_in_a_private_window() -> None:
    right = RIGHT["follow-link"][0]
    task = BY_NAME["follow-link"]
    assert task.grade(begin("follow-link"), replace(right, private=False)).aim == (
        "the window is not private",
    )
    with pytest.raises(NotRead):
        task.grade(begin("follow-link"), replace(right, private=None))


def test_the_sum_is_another_one_in_each_run_of_a_round() -> None:
    task = BY_NAME["calculator"]
    rounds = [variant(task, number) for number in range(RUNS)]
    assert rounds[0].words == task.words
    assert len({one.words for one in rounds}) == RUNS
    for number, one in enumerate(rounds):
        passing = [
            n
            for n, (a, b) in enumerate(SUMS)
            if one.grade(START, replace(START, calculator=str(a * b))).passed
        ]
        assert passing == [number]
        assert all(str(factor) in one.words for factor in SUMS[number])
    assert variant(BY_NAME["add-line"], 3) is BY_NAME["add-line"]


def test_the_look_of_a_letter_ends_where_rtf_says() -> None:
    (line,) = rtf.lines(
        b"{\\rtf1 {\\i a}b\\i c\\i0 d\\ul e\\ulnone f\\ul g\\ul0 h\\strike i\\strike0 j\\fs48 k\\fs24 l\\i\\ul\\fs9\\plain m}"
    )
    assert [letter.text for letter in line if letter.look != rtf.Look()] == list("acegik")
    assert {letter.look.size for letter in line} == {24, 48}
