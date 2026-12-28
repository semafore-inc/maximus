"""What the server can tell of a step without asking a model: it worked, it did nothing, or nobody can tell.

Only facts from the device count: the lists of controls before and after, which control was hit, which one had
the keyboard, and what the device read right before and after the step. A picture is never read here.
"""

from dataclasses import replace

import pytest

from maximus_server.controls import Control
from maximus_server.device_facts import Reading, parse_reading
from maximus_server.effects import DOUBLES, expected
from maximus_server.judge import Facts, Local, is_consequential, judge
from maximus_server.lines import parse_line
from maximus_server.messages import Target, parse_result
from maximus_server.tasks import Step

YES, NOTHING, CANNOT_TELL = Local.CONFIRMED, Local.NOTHING, Local.CANNOT_TELL


def c(label, role, x, y):
    return Control(label, role, x, y)


MENU_BAR = (
    c("Apple", "menu bar item", 10, 12),
    c("Notes", "menu bar item", 40, 12),
    c("File", "menu bar item", 80, 12),
)
MAIL_BAR = (
    c("Apple", "menu bar item", 10, 12),
    c("Mail", "menu bar item", 40, 12),
    c("File", "menu bar item", 80, 12),
)
WINDOW = (*MENU_BAR, c("Bold", "button", 300, 100), c("Search", "search field", 800, 100))


def step(line, *, hit=None, **more):
    """A step that ran. ``hit`` is the real control, by default the one that was meant."""
    action = parse_line(line).action
    assert action is not None, line
    found = action.target and Target(action.target.label, action.target.role.replace("_", " "))
    return Step(
        "t-a1",
        "a1",
        "t",
        1,
        action,
        1,
        status="done",
        found=hit or found,
        serious=more.pop("serious", False),
        **more,
    )


def facts(before=WINDOW, after=WINDOW, **more):
    return Facts(before=before, after=after, **{"alone": True, "calm": True, "still": False, **more})


# ---- type ------------------------------------------------------------------------------------------

TYPED = 'type field "Name" "Ada"'


def test_a_text_that_the_field_holds_now_is_there():
    assert judge(step(TYPED), facts(reading=Reading(text=(0, 1)))) is YES


@pytest.mark.parametrize("times", [(1, 1), (2, 2), (1, 0)])
def test_a_field_that_already_held_the_text_proves_nothing(times):
    assert judge(step(TYPED), facts(reading=Reading(text=times))) is CANNOT_TELL


def test_the_same_text_once_more_is_there_once_it_is_there_once_more():
    assert judge(step(TYPED), facts(reading=Reading(text=(1, 2)))) is YES


def test_a_text_that_is_not_there_yet_may_still_come():
    assert judge(step(TYPED), facts(reading=Reading(text=(0, 0)), still=True)) is CANNOT_TELL


def test_a_text_in_another_field_than_was_meant_is_no_proof():
    into = step(TYPED, hit=Target("Search", "search field"))
    assert judge(into, facts(reading=Reading(text=(0, 1)))) is CANNOT_TELL


@pytest.mark.parametrize("odd", [{"astray": True}, {"missed": True}])
def test_a_text_that_may_have_gone_elsewhere_is_no_proof(odd):
    assert judge(step(TYPED, **odd), facts(reading=Reading(text=(0, 1)))) is CANNOT_TELL


def test_without_the_reading_nobody_knows_what_a_field_holds():
    assert judge(step(TYPED), facts()) is CANNOT_TELL


# ---- a checkbox, a switch, a radio button, a tab, a row --------------------------------------------


@pytest.mark.parametrize(
    ("line", "state"),
    [
        ('click 100 200 checkbox "Milk"', ("off", "on")),
        ('click 100 200 checkbox "Milk"', ("on", "off")),
        ('click 100 200 switch "Dark"', ("off", "on")),
        ('click 100 200 radio_button "Large"', ("off", "on")),
        ('click 100 200 tab "Sent"', ("off", "on")),
        ('click 100 200 row "Invoice"', ("off", "on")),
    ],
)
def test_a_control_that_shows_the_other_state_took_the_click(line, state):
    assert judge(step(line), facts(reading=Reading(state=state))) is YES


@pytest.mark.parametrize(
    ("line", "state"),
    [
        ('click 100 200 checkbox "Milk"', ("on", "on")),
        ('click 100 200 checkbox "Milk"', ("off", "off")),
        ('click 100 200 checkbox "Milk"', ("mixed", "mixed")),
        ('click 100 200 radio_button "Large"', ("on", "on")),
        ('click 100 200 radio_button "Large"', ("on", "off")),
        ('click 100 200 row "Invoice"', ("on", "on")),
        ('click 100 200 row "Invoice"', ("on", "off")),
    ],
)
def test_a_state_that_is_as_before_or_not_as_expected_proves_nothing(line, state):
    assert judge(step(line), facts(reading=Reading(state=state), still=True)) is CANNOT_TELL


def test_the_state_of_another_control_than_was_meant_proves_nothing():
    milk = step('click 100 200 checkbox "Milk"', hit=Target("Bread", "check box"))
    assert judge(milk, facts(reading=Reading(state=("off", "on")))) is CANNOT_TELL


def test_a_device_that_does_not_say_what_was_hit_settles_no_click():
    unknown = replace(step('click 100 200 checkbox "Milk"'), found=None)
    assert judge(unknown, facts(reading=Reading(state=("off", "on")))) is CANNOT_TELL


# ---- a menu, a dialog, a window --------------------------------------------------------------------

FILE = 'click 80 12 menu_bar_item "File"'
OPEN_MENU = (*WINDOW, c("New", "menu item", 80, 40), c("Open…", "menu item", 80, 60))


@pytest.mark.parametrize("line", [FILE, 'click 80 12 pop_up_button "Font"', 'right 100 200 row "Invoice"'])
def test_new_menu_items_show_that_a_menu_opened(line):
    assert judge(step(line), facts(after=OPEN_MENU)) is YES


def test_a_menu_that_was_open_before_proves_nothing():
    assert judge(step(FILE), facts(before=OPEN_MENU, after=OPEN_MENU)) is CANNOT_TELL


def test_a_menu_that_never_came_did_nothing_once_it_had_its_time_and_nothing_moved():
    assert judge(step(FILE), facts()) is CANNOT_TELL
    assert judge(step(FILE), facts(still=True)) is NOTHING


def test_a_menu_is_not_missed_while_anything_else_is_new():
    after = (*WINDOW, c("Recent", "button", 80, 40))
    assert judge(step(FILE), facts(after=after, still=True)) is CANNOT_TELL


DIALOG = (c("Name", "text field", 500, 400), c("Cancel", "button", 450, 500), c("OK", "button", 550, 500))


def test_a_dialog_that_came_up_shows_that_the_button_worked():
    export = step('click 300 100 button "Export…"')
    before = (*WINDOW, c("Export…", "button", 300, 100))
    assert judge(export, facts(before, (*before, *DIALOG))) is YES
    assert judge(export, facts(before, (*before, c("", "close button", 20, 40)))) is YES
    assert judge(export, facts(before, (*before, c("Tip", "button", 20, 40)))) is CANNOT_TELL


def test_a_button_that_is_gone_worked():
    hint = c("Got it", "button", 500, 500)
    click = step('click 500 500 button "Got it"')
    assert judge(click, facts((*WINDOW, hint), WINDOW)) is YES
    assert judge(click, facts((*WINDOW, hint), (*WINDOW, replace(hint, y=520)))) is CANNOT_TELL


def test_a_button_is_not_gone_because_another_app_came_in_front():
    hint = c("Got it", "button", 500, 500)
    after = (*MAIL_BAR, c("Bold", "button", 300, 100))
    assert judge(step('click 500 500 button "Got it"'), facts((*WINDOW, hint), after)) is CANNOT_TELL


def test_a_button_that_was_in_no_list_before_cannot_be_gone():
    assert judge(step('click 500 500 button "Got it"'), facts()) is CANNOT_TELL


def test_a_menu_that_closed_does_not_show_what_its_item_did():
    item = step('click 80 40 menu_item "New"')
    assert judge(item, facts(OPEN_MENU, WINDOW)) is CANNOT_TELL


# ---- open an app -----------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["Mail", "mail"])
def test_an_app_that_is_in_front_is_open(name):
    assert judge(step(f'open "{name}"'), facts(after=MAIL_BAR)) is YES


@pytest.mark.parametrize(
    ("asked", "front"),
    [("Google Chrome", "Chrome"), ("Microsoft Word", "Word"), ("Visual Studio Code", "Code")],
)
def test_some_apps_have_a_shorter_name_in_the_menu_bar(asked, front):
    bar = (MENU_BAR[0], c(front, "menu bar item", 40, 12))
    assert judge(step(f'open "{asked}"'), facts(after=bar)) is YES


def test_another_app_with_a_part_of_the_name_is_not_the_one():
    bar = (MENU_BAR[0], c("Music", "menu bar item", 40, 12))
    assert judge(step('open "YouTube Music"'), facts(after=bar, still=True)) is CANNOT_TELL


def test_an_app_that_is_not_in_front_may_still_be_starting():
    assert judge(step('open "Mail"'), facts(still=True)) is CANNOT_TELL
    assert judge(step('open "Mail"'), facts(after=None)) is CANNOT_TELL


def test_a_button_with_the_name_of_the_app_is_not_its_menu():
    after = (*WINDOW, c("Mail", "button", 40, 12), c("Mail", "menu bar item", 900, 12))
    assert judge(step('open "Mail"'), facts(after=after)) is CANNOT_TELL


def test_the_device_may_say_itself_that_the_app_is_in_front():
    assert judge(step('open "Mail"'), facts(after=None, reading=Reading(front=True))) is YES
    assert judge(step('open "Mail"'), facts(after=None, reading=Reading(front=False))) is CANNOT_TELL


# ---- keys ------------------------------------------------------------------------------------------


def test_tab_worked_if_the_next_key_went_to_another_field():
    tab = step("key tab", hit=Target("Adults", "text field"))
    assert judge(tab, facts(next_focus=Target("Children", "text field"))) is YES
    assert judge(tab, facts(next_focus=Target("Adults", "text field"))) is CANNOT_TELL
    assert judge(tab, facts()) is CANNOT_TELL


def test_two_fields_without_a_name_cannot_be_told_apart():
    tab = step("key tab", hit=Target("", "text field"))
    assert judge(tab, facts(next_focus=Target("", "text field"))) is CANNOT_TELL


@pytest.mark.parametrize("line", ["key tab", "key shift+tab", "key down", "key enter"])
def test_a_key_that_moved_the_keyboard_worked(line):
    assert judge(step(line, hit=Target("A", "cell")), facts(reading=Reading(focus_moved=True))) is YES
    assert (
        judge(step(line, hit=Target("A", "cell")), facts(reading=Reading(focus_moved=False), still=True))
        is CANNOT_TELL
    )


@pytest.mark.parametrize("line", ["key cmd+v", "key delete", "key a", "key down"])
def test_a_key_that_changed_what_the_control_holds_worked(line):
    assert judge(step(line, hit=Target("A", "cell")), facts(reading=Reading(changed=True))) is YES
    assert (
        judge(step(line, hit=Target("A", "cell")), facts(reading=Reading(changed=False), still=True))
        is CANNOT_TELL
    )


def test_a_moved_keyboard_says_nothing_about_a_paste():
    assert judge(step("key cmd+v"), facts(reading=Reading(focus_moved=True))) is CANNOT_TELL


def test_a_click_into_a_field_worked_if_the_next_text_went_there():
    into = step('click 500 200 text_field "Adults"')
    assert judge(into, facts(next_focus=Target("Adults", "text field"))) is YES
    assert judge(into, facts(next_focus=Target("Children", "text field"))) is CANNOT_TELL
    assert judge(into, facts(reading=Reading(focus_moved=True))) is YES


# ---- scroll ----------------------------------------------------------------------------------------

LINKS = tuple(c(f"Part {n}", "link", 500, 200 + 100 * n) for n in range(6))


def moved(by):
    return tuple(replace(one, y=one.y + by) for one in LINKS if 0 <= one.y + by <= 1000)


@pytest.mark.parametrize(("line", "by"), [("scroll 500 500 0 300", -250), ("scroll 500 500 0 -300", 250)])
def test_controls_that_all_moved_the_same_way_show_a_scroll(line, by):
    assert judge(step(line), facts((*MENU_BAR, *LINKS), (*MENU_BAR, *moved(by)))) is YES


def test_a_page_that_a_banner_pushed_down_was_not_scrolled():
    banner = c("Accept cookies", "link", 500, 150)
    before, after = (*MENU_BAR, *LINKS), (*MENU_BAR, banner, *moved(100))
    assert judge(step("scroll 500 500 0 300"), facts(before, after)) is CANNOT_TELL
    assert judge(step("scroll 500 500 0 -300"), facts(before, after)) is CANNOT_TELL


def test_controls_that_moved_every_way_show_no_scroll():
    after = tuple(replace(one, y=one.y - 30 * n) for n, one in enumerate(LINKS))
    assert judge(step("scroll 500 500 0 300"), facts(LINKS, after)) is CANNOT_TELL


def test_a_scroll_at_the_end_of_a_page_did_nothing():
    assert judge(step("scroll 500 500 0 300"), facts(LINKS, LINKS, still=True)) is NOTHING
    assert judge(step("scroll 500 500 0 300"), facts(LINKS, LINKS)) is CANNOT_TELL


def test_the_device_may_say_itself_that_the_view_moved():
    assert judge(step("scroll 500 500 0 300"), facts(None, None, reading=Reading(scrolled=True))) is YES


# ---- one more, and one less ------------------------------------------------------------------------

ADD = 'click 100 900 button "Add row"'
TABLE = (
    *MENU_BAR,
    c("Add row", "button", 100, 900),
    c("Row 1", "row", 400, 200),
    c("Row 2", "row", 400, 250),
)


@pytest.mark.parametrize("name", ["Row 3", "New row", "Untitled", ""])
def test_one_more_row_shows_that_it_was_added(name):
    assert judge(step(ADD), facts(TABLE, (*TABLE, c(name, "row", 400, 300)))) is YES


def test_the_parts_of_the_new_row_belong_to_it():
    new = (c("Row 3", "row", 400, 300), c("Remove", "button", 900, 300))
    assert judge(step(ADD), facts(TABLE, (*TABLE, *new))) is YES


ROW_3, ROW_4 = c("Row 3", "row", 400, 300), c("Row 4", "row", 400, 350)
OTHER_REASONS = {
    "it is named like something that came by itself": facts(
        TABLE, (*TABLE, c("Priya: lunch?", "row", 400, 300))
    ),
    "two came at once": facts(TABLE, (*TABLE, ROW_3, ROW_4)),
    "another one went": facts(TABLE, (*TABLE[:-1], ROW_3)),
    "something else came up too": facts(TABLE, (*TABLE, ROW_3, c("Cancel", "button", 500, 600))),
    "another app is in front": facts(TABLE, (*MAIL_BAR, *TABLE[3:], ROW_3)),
    "another step ran": facts(TABLE, (*TABLE, ROW_3), alone=False),
    "rows came before the step ran": facts(TABLE, (*TABLE, ROW_3), calm=False),
    "nobody knows what was there before": facts(None, (*TABLE, ROW_3)),
    "nobody knows what is there now": facts(TABLE, None),
    "no row had a name before": facts(
        (*TABLE[:4], c("", "row", 400, 200)), (*TABLE[:4], c("", "row", 400, 200), c("", "row", 400, 250))
    ),
}


@pytest.mark.parametrize("why", OTHER_REASONS)
def test_a_count_that_changed_for_another_reason_is_no_proof(why):
    assert judge(step(ADD), OTHER_REASONS[why]) is CANNOT_TELL


def test_a_row_that_came_in_at_the_top_pushes_the_others_down():
    before = (*TABLE[:4], c("Row 1", "row", 400, 200), c("Remove", "button", 900, 200))
    before = (*before, c("Row 2", "row", 400, 250), c("Remove", "button", 900, 250))
    after = (
        *TABLE[:4],
        c("New row", "row", 400, 200),
        c("Row 1", "row", 400, 250),
        c("Row 2", "row", 400, 300),
    )
    after = (*after, *(c("Remove", "button", 900, y) for y in (200, 250, 300)))
    assert judge(step(ADD), facts(before, after)) is YES


def test_an_add_that_shows_nothing_is_never_said_to_have_done_nothing():
    assert judge(step(ADD), facts(TABLE, TABLE, still=True)) is CANNOT_TELL


def test_a_cross_is_a_deletion_unless_the_core_says_that_it_does_no_harm():
    for serious, asked in ((None, True), (True, True), (False, False)):
        assert is_consequential(step('click 900 250 button "×"', serious=serious), TABLE) is asked


def test_a_row_that_went_with_its_own_cross_was_taken_out():
    cross = c("×", "button", 900, 250)
    click = step('click 900 250 button "×"')
    before = (*TABLE, c("×", "button", 900, 200), cross)
    assert judge(click, facts(before, tuple(one for one in before if one not in (cross, TABLE[-1])))) is YES
    up = (*TABLE[:4], replace(TABLE[-1], y=200), c("×", "button", 900, 200))
    assert judge(step('click 900 200 button "×"'), facts(before, up)) is YES  # the one below moved up
    # the row above it went instead, so something else did that
    assert judge(click, facts(before, tuple(one for one in before if one != TABLE[-2]))) is CANNOT_TELL


# ---- what is always asked --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        *(
            f'click 1 1 button "{name}"'
            for name in ("Send", "Delete", "Pay now", "Submit", "Confirm", "OK", "Remove")
        ),
        *('click 1 1 checkbox "I agree"', "key cmd+enter", "key cmd+w", "key cmd+backspace"),
        'type field "Message" "Hi\\n"',
    ],
)
@pytest.mark.parametrize("serious", [None, False, True])
def test_a_consequential_step_is_always_asked_about(line, serious):
    assert is_consequential(step(line, serious=serious), None)


def test_the_word_of_the_core_and_the_real_name_count_too():
    larger = 'click 1 1 button "Larger"'
    assert is_consequential(step(larger, serious=True), None)
    assert is_consequential(step(larger, hit=Target("Buy", "button")), None)
    assert is_consequential(step(larger), (c("Delete all", "button", 1, 1),))
    assert not is_consequential(step(larger), WINDOW)


def test_return_is_harmless_only_if_the_core_says_so():
    assert is_consequential(step("key enter", serious=None), None)
    assert not is_consequential(step("key enter", serious=False), None)


# ---- what never happens ----------------------------------------------------------------------------

EVERY_KIND = [
    TYPED,
    FILE,
    ADD,
    "key tab",
    "key enter",
    "key cmd+v",
    "key a",
    "key down",
    "scroll 500 500 0 300",
]
EVERY_KIND += [
    f'click 100 200 {role} "X1"'
    for role in ("checkbox", "switch", "radio_button", "row", "tab", "link", "button")
]
EVERY_KIND += [
    'open "Mail"',
    'double 100 200 row "Report"',
    'right 100 200 row "Report"',
    'drag 1 1 5 5 slider "X1"',
]


@pytest.mark.parametrize("line", EVERY_KIND)
def test_a_step_that_doubles_is_never_said_to_have_done_nothing(line):
    """``nothing`` lets the same step go out once more, and the first one may only be slow."""
    one = step(line)
    if expected(one.action, serious=False) not in DOUBLES:
        return
    nothing = Reading(
        text=(0, 0), state=("off", "off"), focus_moved=False, changed=False, front=False, scrolled=False
    )
    for reading in (None, nothing):
        assert judge(one, facts(still=True, reading=reading)) is CANNOT_TELL


@pytest.mark.parametrize("line", EVERY_KIND)
def test_nothing_is_told_without_a_fact_or_beside_another_step(line):
    everything = Reading(text=(0, 1), state=("off", "on"), focus_moved=True, changed=True)
    assert judge(step(line), facts(None, None, still=True)) is CANNOT_TELL
    assert judge(step(line), facts(WINDOW, (*WINDOW, *DIALOG, *OPEN_MENU), alone=False)) is CANNOT_TELL
    for status in ("unknown", "sent", "failed", "stale", "cancelled"):
        assert judge(replace(step(line), status=status), facts(reading=everything)) is CANNOT_TELL


# ---- what the device may add to a result -----------------------------------------------------------


def test_a_result_may_say_what_the_device_read():
    given = {
        "text": [0, 1],
        "state": ["off", "on"],
        "focus_moved": True,
        "changed": False,
        "front": True,
        "scrolled": True,
    }
    message = {"v": 1, "epoch": 1, "id": "t-a1", "status": "done", "frame": 3, "now": given}
    assert parse_result(message).read == Reading((0, 1), ("off", "on"), True, False, True, True)
    assert parse_result({**message, "now": None}).read is None


@pytest.mark.parametrize(
    "odd",
    [
        {"text": [0]}, {"text": [-1, 1]}, {"text": [True, True]}, {"text": "Ada"}, {"text": [0, 1.5]},
        {"state": ["off", "Ada"]}, {"state": "on"}, {"state": [["on"], "off"]}, {"focus_moved": 1}, {"changed": "yes"},
        {"front": "Mail"}, {"else": 1}, [], "on", 3,
    ],
)  # fmt: skip
def test_what_is_odd_in_it_is_left_out(odd):
    assert parse_reading(odd) is None


def test_one_odd_part_does_not_take_the_rest_with_it():
    assert parse_reading({"text": "Ada", "front": True}) == Reading(front=True)
