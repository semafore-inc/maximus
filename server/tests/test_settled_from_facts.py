"""In a session: what facts settle is not asked of the checking model, and nothing goes out twice for it."""

import asyncio
import logging
from dataclasses import replace

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.controls import Control
from maximus_server.device_facts import Reading
from maximus_server.prompt import CHECK_PROMPT

BAR = (Control("Apple", "menu bar item", 10, 12), Control("Notes", "menu bar item", 40, 12))
ADD = 'click 100 900 button "Add row"\n'
CROSS_THE_SCREEN = (0, 100, 1000, 800)
CLOCK = (960, 0, 30, 10)
ROW_2, ROWS = (300, 230, 200, 40), (300, 180, 200, 400)
BUTTON = (60, 880, 80, 40)


def table(*names):
    rows = (Control(name, "row", 400, 200 + 50 * n) for n, name in enumerate(names))
    return (*BAR, Control("Add row", "button", 100, 900), Control("File", "menu bar item", 80, 12), *rows)


class Listed(Stage):
    """A device that lists the controls of a picture, and says what each step hit and what it read."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.obey = False

    def look(self, controls, *, changed=None):
        """A picture and its list. The first one is of a screen that was not there before."""
        self.show(changed=changed or (ROWS if self.shown else CROSS_THE_SCREEN))
        self.list(controls)

    def list(self, controls, frame=None):
        self.session.controls(m.Names(self.session.epoch, frame or self.shown, controls))

    def did(self, number=-1, *, status="done", serious=False, read=None, hit=None):
        """The step ran, and hit what it was meant for."""
        action = self.actions[number]
        named = action.get("target")
        target = hit or (m.Target(named["label"], named["role"].replace("_", " ")) if named else None)
        self.out.pop(action["id"], None)
        self.session.result(
            m.Result(
                self.session.epoch,
                action["id"],
                status,
                self.shown,
                target=target,
                serious=serious,
                read=read,
            )
        )

    async def until(self, count):
        for _ in range(200):
            if len(self.actions) >= count:
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"only {len(self.actions)} steps")

    @property
    def step_checks(self):
        """The steps that the checking model was asked about, once for each question."""
        asked = [q.messages[-1].text for q in self.check_model.asked if q.messages[0].text == CHECK_PROMPT]
        return [line for text in asked for line in text.splitlines() if line.startswith("[a")]


def run(scene, answers, checks=(), *, seconds=6, then="wait", then_check="unsure goal", **more):
    given = {"then": then, "then_check": then_check, "sees": False, "seconds": seconds}
    return play(scene, answers, checks, stage=Listed, **given, **more)


def verdicts(s):
    return [step.verdict for step in s.session.steps.values()]


# ---- a fact settles it -----------------------------------------------------------------------------


def test_a_row_that_came_settles_the_step_before_anybody_asks():
    async def scene(s):
        s.look(table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.did()
        s.look(table("Row 1", "Row 2"))
        await asyncio.sleep(0.01)
        assert verdicts(s) == ["yes"]

    s = run(scene, [ADD], then="done", then_check="yes goal")
    assert s.states[-1][0] == "done"
    assert s.step_checks == []  # the whole request is still checked, and only that
    assert len(s.check_model.asked) == 1
    assert s.session.counters["settled_worked"] == 1


def test_the_list_may_come_after_its_picture():
    async def scene(s):
        s.look(table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.did()
        s.show(changed=ROW_2)
        await asyncio.sleep(0.2)
        assert verdicts(s) == [None]
        s.list(table("Row 1", "Row 2"))
        assert verdicts(s) == ["yes"]

    run(scene, [ADD])


FIELD = m.Target("Name", "text field")
FORM = (*BAR, Control("Name", "text field", 300, 300), Control("Milk", "checkbox", 100, 200))
AT_FIELD, AT_BOX, ELSEWHERE = (200, 280, 200, 40), (90, 190, 60, 20), (600, 600, 200, 40)
#: A step, what had the keyboard, what the device read, and where the change shows.
READ = [
    ('type field "Name" "Ada"\n', FIELD, Reading(text=(0, 1)), AT_FIELD),
    ('click 100 200 checkbox "Milk"\n', None, Reading(state=("off", "on")), AT_BOX),
    ("key cmd+v\n", FIELD, Reading(changed=True), AT_FIELD),
    ("key tab\n", FIELD, Reading(focus_moved=True), AT_FIELD),
    ('open "Mail"\n', None, Reading(front=True), ROWS),
    ("scroll 500 500 0 300\n", None, Reading(scrolled=True), (200, 100, 600, 800)),
]


@pytest.mark.parametrize(("line", "hit", "read", "where"), READ)
def test_what_the_device_read_settles_a_step_once_a_picture_shows_it(line, hit, read, where):
    async def scene(s):
        s.look(FORM)
        s.type("do it")
        await s.until(1)
        s.did(read=read, hit=hit)
        assert verdicts(s) == [None]
        s.show(changed=CLOCK)  # it had not moved before, so nobody could know that it is one
        assert verdicts(s) == [None]
        s.show(changed=where)
        assert verdicts(s) == ["yes"]

    run(scene, [line])


def test_the_same_step_goes_out_again_only_from_a_picture_that_shows_the_first():
    """Two rows are wanted. The model sees the first one before it asks for the second."""

    async def scene(s):
        s.look(table())
        s.type("add two rows")
        await s.until(1)
        s.did()
        s.look(table("Row 1"))
        await s.until(2)
        s.did()
        s.look(table("Row 1", "Row 2"))

    s = run(scene, [ADD, ADD], then="done", then_check="yes goal")
    assert s.labels == ["Add row", "Add row"]
    assert s.step_checks == []
    assert verdicts(s) == ["yes", "yes"]


# ---- facts that settle nothing ---------------------------------------------------------------------


def beside(after, *, check, serious=False, line=ADD, status="done", before=None, seconds=8, **more):
    """The step runs, and from then on the lists show ``after``, but in the pictures only a clock moves.

    So nobody can see what the step did, and the model keeps on writing it.
    """

    async def scene(s):
        s.look(before or table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.did(status=status, serious=serious, **more)
        for _ in range(12):
            s.look(after, changed=CLOCK)
            await asyncio.sleep(0.5)

    return run(scene, [line], [], then=line, then_check=check, seconds=seconds)


@pytest.mark.parametrize(
    "after",
    [
        table("Row 1", "Priya: lunch?"),
        table("Row 1", "Row 2", "Row 3"),
        table("Row 2"),
        (*table("Row 1", "Row 2"), Control("Cancel", "button", 500, 700)),
    ],
)
def test_a_row_that_came_for_another_reason_leaves_it_to_the_model(after):
    async def scene(s):
        s.look(table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.did()
        s.look(after)
        assert verdicts(s) == [None]

    s = run(scene, [ADD], then="done", then_check="yes a1\nyes goal")
    assert s.session.counters["settled_worked"] == 0
    assert any(line.startswith("[a1]") for line in s.step_checks)


def test_a_row_that_came_before_the_step_ran_is_not_its_own():
    async def scene(s):
        s.look(table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.show(changed=ROW_2)  # a row comes by itself, and only then the step runs
        s.did()
        s.look(table("Row 1", "Row 2"), changed=CLOCK)
        assert verdicts(s) == [None]

    run(scene, [ADD])


def test_what_a_later_step_proves_says_nothing_about_the_rows_before_an_earlier_one():
    """A row came by itself before "Add row" was written. That stays so when a step after it has worked."""

    async def scene(s):
        s.look(table("Row 1"))
        s.look(table("Row 1", "Row 2"))
        s.type("add a row and refresh")
        await s.until(1)
        s.did()
        first = next(iter(s.session.steps.values()))
        before = s.session.frames.names(first.frame)
        assert not s.session._was_calm(first, before)
        later = replace(first, id="later", sent=first.sent + 1)
        s.session.steps = {**s.session.steps, "later": later}
        s.session._note_proof(later, s.shown + 5)
        assert not s.session._was_calm(first, before)

    run(scene, [ADD])


def test_rows_that_come_by_themselves_prove_nothing():
    async def scene(s):
        s.look(table("Row 1"))
        s.look(table("Row 1", "Row 2"))
        s.type("add a row")
        await s.until(1)
        s.did()
        s.look(table("Row 1", "Row 2", "Row 3"))
        assert verdicts(s) == [None]

    run(scene, [ADD])


def test_a_late_effect_of_an_earlier_step_is_not_the_one_of_this():
    async def scene(s):
        s.look(table("Row 1"))
        s.type("make it bigger and add a row")
        await s.until(2)
        s.did(0)
        s.did(1)
        s.look(table("Row 1", "Row 2"))
        assert verdicts(s) == [None, None]

    run(scene, ['click 300 100 button "Refresh"\n' + ADD])


@pytest.mark.parametrize("name", ["Send", "Delete", "Submit", "OK"])
@pytest.mark.parametrize("serious", [True, False])
def test_a_consequential_step_is_asked_about_whatever_the_lists_show(name, serious):
    """The button is gone, which would settle any other click."""
    before = (*table("Row 1"), Control(name, "button", 500, 500))

    async def scene(s):
        s.look(before)
        s.type("go on")
        await s.until(1)
        s.did(serious=serious)
        s.look(table("Row 1"))

    s = run(scene, [f'click 500 500 button "{name}"\n'], then="done", then_check="yes a1\nyes goal")
    assert s.session.counters["settled_worked"] == 0
    assert any(line.startswith("[a1]") for line in s.step_checks)


def test_a_step_that_may_have_run_is_looked_at_as_before():
    s = beside(table("Row 1", "Row 2"), check="yes a1\nyes goal", status="unknown", seconds=1)
    assert s.session.counters["settled_worked"] == 0
    assert any(line.startswith("[a1]") for line in s.step_checks)


def test_without_any_list_all_is_as_before():
    async def scene(s):
        s.show(changed=CROSS_THE_SCREEN)
        s.type("add a row")
        await s.until(1)
        s.did()
        s.show(changed=CROSS_THE_SCREEN)

    s = run(scene, [ADD], then="done", then_check="yes a1\nyes goal")
    assert s.session.counters["settled_worked"] == 0
    assert any(line.startswith("[a1]") for line in s.step_checks)


# ---- never twice -----------------------------------------------------------------------------------


def test_an_add_whose_row_never_shows_is_not_sent_again():
    """Every list says that nothing came. A slow program would add two, so the person decides, as before."""
    s = beside(table("Row 1"), check="unsure a1\nunsure goal", seconds=12)
    assert s.labels == ["Add row"]
    assert s.session.counters["settled_nothing"] == 0
    assert s.states[-1][0] == "asking"


def test_a_text_that_was_there_before_is_not_typed_again():
    line = 'type field "Name" "Ada"\n'
    s = beside(
        table(),
        line=line,
        check="unsure a1\nunsure goal",
        read=Reading(text=(1, 1)),
        before=table(),
        seconds=12,
    )
    assert s.labels == ["Name"]
    assert s.session.counters["settled_worked"] == s.session.counters["settled_nothing"] == 0


@pytest.mark.parametrize(("line", "hit", "read", "where"), READ[:3])
@pytest.mark.parametrize("moves", [CLOCK, ELSEWHERE])
def test_a_reading_is_no_reason_to_do_it_again_before_a_picture_shows_it(line, hit, read, where, moves):
    """The device knows at once that it worked. The program shows it late, so the model writes it again."""

    async def scene(s):
        s.look(FORM)
        s.type("do it")
        await s.until(1)
        s.did(read=read, hit=hit)
        for _ in range(5):
            s.show(changed=moves)
            await asyncio.sleep(0.4)
        assert len(s.actions) == 1

    run(scene, [line], then=line, then_check="unsure a1\nunsure goal")


def test_one_change_does_not_show_two_steps():
    """Both keys ran, and the picture shows the first one only. The model asks for the other one again."""
    line = "key cmd+z\n"

    async def scene(s):
        s.look(FORM)
        s.type("undo twice")
        await s.until(2)
        s.did(0, read=Reading(changed=True), hit=FIELD)
        s.did(1, read=Reading(changed=True), hit=FIELD)
        s.show(changed=AT_FIELD)
        assert verdicts(s) == [None, None]
        await asyncio.sleep(1.5)
        assert len(s.actions) == 2

    run(scene, [line * 2], then=line, then_check="unsure a1\nunsure a2\nunsure goal")


@pytest.mark.parametrize("moves", [CLOCK, BUTTON, ELSEWHERE])
def test_a_list_may_know_more_than_its_picture(moves):
    """It is read after the picture was taken. The row is there, and only the pressed button shows."""

    async def scene(s):
        s.look(table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.did()
        s.look(table("Row 1", "Row 2"), changed=moves)
        assert verdicts(s) == [None]
        s.look(table("Row 1", "Row 2"), changed=ROW_2)
        assert verdicts(s) == ["yes"]

    run(scene, [ADD])


# ---- it did nothing --------------------------------------------------------------------------------

MENU = 'click 80 12 menu_bar_item "File"\n'


def test_a_menu_that_did_not_open_did_nothing_once_it_had_its_time():
    """Only the clock moves, and no list ever shows a menu. So the model may click there once more."""
    s = beside(table("Row 1"), line=MENU, check="unsure a1\nunsure goal")
    assert s.session.counters["settled_nothing"] >= 1
    assert verdicts(s)[0] == "no"
    assert s.labels[:2] == ["File", "File"]


# ---- a question that is under way ------------------------------------------------------------------


def test_a_question_that_a_list_answers_is_broken_off():
    async def scene(s):
        s.check_model._first = 3.0
        s.look(table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.did()
        s.show(changed=CLOCK)
        for _ in range(100):
            await asyncio.sleep(0 if s.check_model.asked else 0.05)
        assert verdicts(s) == [None]
        s.look(table("Row 1", "Row 2"))
        await asyncio.sleep(0.01)
        assert verdicts(s) == ["yes"]
        assert s.session.counters["checks_put_off"] == 1

    s = run(scene, [ADD, ADD], seconds=1)
    assert s.session.counters["checks"] == 0


@pytest.mark.parametrize("listed", [True, False])
def test_nobody_is_asked_while_only_a_clock_moves(listed):
    """The program has its time still, and the picture cannot say more than before. Then the row comes."""

    async def scene(s):
        s.look(table("Row 1"))
        s.look(table("Row 1"), changed=CLOCK)
        s.type("add a row")
        await s.until(1)
        s.did()
        for _ in range(5):
            s.show(changed=CLOCK)
            await asyncio.sleep(0.4)
        assert s.step_checks == []
        s.show(changed=ROW_2)
        await asyncio.sleep(0.35)
        assert s.step_checks == []  # the list comes a moment after its picture
        if listed:
            s.list(table("Row 1", "Row 2"))
        await asyncio.sleep(1)
        assert bool(s.step_checks) is not listed

    run(scene, [ADD], then=ADD, then_check="yes a1\nno goal", seconds=5)


def test_new_steps_do_not_put_the_wait_for_a_list_off_again():
    """The list of the first one is late. Those of later steps are no reason to wait longer for it."""

    async def scene(s):
        s.look(table("Row 1"))
        s.type("add a row")
        await s.until(1)
        s.did()
        s.show(changed=ELSEWHERE)
        await asyncio.sleep(0)
        first = next(iter(s.session.steps.values()))
        later = replace(first, id="later", short="a9", ended=first.ended + 0.7, sent=first.sent + 0.7)
        s.session._first_shown = {}
        s.session._may_be_listed = lambda step: True
        assert s.session._until_listed([first, later]) == s.session._until_listed([first])

    run(scene, [ADD])


# ---- the log ---------------------------------------------------------------------------------------


def test_one_line_says_who_settled_how_many_and_nothing_of_the_screen(caplog):
    caplog.set_level(logging.INFO, logger="maximus")

    async def scene(s):
        s.look(table("Row 1"))
        s.type("add a row and make it bigger")
        await s.until(1)
        s.did()
        s.look(table("Row 1", "Row 2"))
        await s.until(2)
        s.did()
        s.show(changed=CROSS_THE_SCREEN)

    run(scene, [ADD, 'click 300 100 button "Larger"\n'], then="done", then_check="yes a2\nyes goal")
    lines = [r.getMessage() for r in caplog.records if r.name == "maximus.checks"]
    assert lines == [
        "a request (done) had its steps checked: 1 settled from facts (1 worked, 0 did nothing), "
        "1 by the model (1 yes, 0 no, 0 unsure), 1 questions to it"
    ]
    for word in ("Row", "Larger", "Add"):
        assert not any(word in r.getMessage() for r in caplog.records if r.name.startswith("maximus"))
