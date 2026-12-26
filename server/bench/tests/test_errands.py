"""The made-up apps, and that every errand can be done and can go wrong."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

import pytest

from bench.errands.box import Box, filled
from bench.errands.cases import PRACTICE
from bench.errands.desk import Desk, State
from bench.errands.errand import GROUPS, PROGRAMS, Errand, Turn, changed
from bench.errands.exam import EXAM
from bench.errands.knows import Knows
from bench.errands.play import PersonsMac, Played, run_errand
from bench.errands.screen import VIEWS
from bench.errands.table import table
from bench.journal import Journal
from maximus_server.messages import Action, Target
from maximus_server.testing.virtual import run_virtual

BY = {e.name: e for e in PRACTICE}
#: If this fails, somebody changed the exam. Then earlier results no longer count.
SEALED = "f106c3687e938b6d3f15a5734728b58a863ae948d0489eaa277299f0706ce11b"
EVERY = (*PRACTICE, *EXAM)
DESK = Desk(PROGRAMS)


def do(state: State, *steps: str, desk: Desk = DESK) -> State:
    """Steps like ``click m4``, ``key cmd+a`` and ``type hello``."""
    for step in steps:
        state = desk.perform(state, action(state, step, desk)).state
    return state


def action(state: State, step: str, desk: Desk = DESK) -> Action:
    verb, _, rest = step.partition(" ")
    if verb == "type":
        return Action("type", text=rest, target=Target("anything", "field"))
    if verb == "key":
        return Action("key", keys=tuple(rest.split("+")))
    if verb == "open":
        return Action("open_app", app=rest)
    kind = {"click": "click", "double": "double_click", "right": "right_click"}[verb]
    thing = next(t for t in desk.view(state) if t.key == rest)
    x, y = thing.center
    return Action(kind, x=x, y=y, target=Target(thing.label, thing.role))


class Writes(Knows):
    """Gives these answers, one after the other, and then says that it is done."""

    def __init__(self, mac: PersonsMac, answers: Sequence[str]) -> None:
        super().__init__(mac)
        self._answers = list(answers)

    def _answer(self) -> str:
        return self._answers.pop(0) if self._answers else "done"


def played(errand: Errand, *answers: str) -> Played:
    return run_virtual(run_errand(errand, lambda mac: Writes(mac, answers)))


# ---- a text field


def test_typing_replaces_what_is_selected() -> None:
    box = filled("one two").everything()
    assert box.typed("three").text == "three"
    assert filled("one two").word_at(5).typed("six").text == "one six"
    assert Box("ab", 1, 1).typed("x").text == "axb"


def test_keys_move_and_delete() -> None:
    assert (box := filled("ab").pressed(("backspace",)))
    assert box.text == "a"
    assert (all_ := filled("ab").pressed(("cmd", "a")))
    assert all_.chosen
    assert filled("ab").pressed(("f5",)) is None


# ---- the chat app


def test_a_double_click_begins_a_reply_and_escape_leaves_it() -> None:
    state = do(DESK.start("Chats"), "double m3")
    assert state["apps"]["Chats"]["mode"] == ("reply", 3)
    assert do(state, "key esc")["apps"]["Chats"]["mode"] is None


def test_editing_keeps_the_draft_and_changes_the_old_message() -> None:
    start = DESK.start("Chats")
    drafted = do(start, "click message", "type see you")
    state = do(drafted, "right m4", "click menu Edit")
    assert state["apps"]["Chats"]["boxes"]["message"].text == "Saturday at five works for me"
    assert DESK.facts(state) == DESK.facts(drafted)
    done = DESK.facts(do(state, "key cmd+a", "type at six", "key enter"))
    assert changed(DESK.facts(drafted), done) == {
        "Chats/Nora Lindt/message 4": (("Saturday at five works for me", None), ("at six", None))
    }


def test_only_ones_own_messages_can_be_edited() -> None:
    names = {t.label for t in DESK.view(do(DESK.start("Chats"), "right m3")) if t.role == "menuitem"}
    assert "Reply" in names
    assert "Edit" not in names
    assert "Delete" not in names


def test_a_draft_stays_with_its_chat() -> None:
    state = do(DESK.start("Chats"), "click message", "type hello", "click chat Omar Haddad")
    facts = DESK.facts(state)
    assert facts["Chats/Nora Lindt/draft"] == "hello"
    assert facts["Chats/Omar Haddad/draft"] == ""


# ---- the computer


def test_typing_goes_to_the_cursor_whatever_the_step_names() -> None:
    state = do(DESK.start("Chats"), "click find", "type Omar")
    assert state["apps"]["Chats"]["boxes"]["find"].text == "Omar"
    lost = DESK.perform(DESK.start("Chats"), action(DESK.start("Chats"), "type hello"))
    assert (lost.status, lost.reason) == ("stale", "target_not_found")


def test_a_click_beside_everything_takes_the_cursor_away() -> None:
    state = do(DESK.start("Chats"), "click message")
    after = DESK.perform(state, Action("click", x=600, y=150, target=Target("Message", "field")))
    assert after.status == "done"
    assert after.state["apps"]["Chats"]["focus"] is None


def test_a_button_needs_its_real_name() -> None:
    state = do(DESK.start("Mail"))
    x, y = next(t for t in DESK.view(state) if t.key == "archive").center
    missed = DESK.perform(state, Action("click", x=x, y=y, target=Target("Reply", "button")))
    assert (missed.status, missed.reason) == ("stale", "target_changed")
    assert missed.real is not None
    assert missed.real.label == "Archive"


def test_what_was_changed_can_be_taken_back_but_not_what_was_sent() -> None:
    start = DESK.start("Files")
    gone = do(start, "right file 1", "click menu Move to Trash")
    assert DESK.facts(gone) != DESK.facts(start)
    assert DESK.facts(do(gone, "key cmd+z")) == DESK.facts(start)
    sent = do(DESK.start("Chats"), "click message", "type hello", "key enter")
    assert "Chats/Nora Lindt/message 5" in DESK.facts(do(sent, "key cmd+z", "key cmd+z"))


def test_apps_come_forward_with_open_search_and_dock() -> None:
    start = DESK.start("Chats")
    assert do(start, "open Mail")["front"] == "Mail"
    assert do(start, "key cmd+space", "type mail", "key enter")["front"] == "Mail"
    assert do(start, "click dock/Mail")["front"] == "Mail"
    assert DESK.perform(start, Action("open_app", app="Paint")).status == "failed"


def test_names_change_in_place() -> None:
    state = do(DESK.start("Files"), "right file 6", "click menu Rename", "type Roof", "key enter")
    assert DESK.facts(state)["Files/file 6"] == ("Roof", "Documents")


@pytest.mark.parametrize("look", range(len(VIEWS)))
def test_every_app_can_be_drawn_and_its_names_are_where_it_shows_them(look: int) -> None:
    desk = Desk(PROGRAMS, VIEWS[look])
    for program in PROGRAMS:
        state = desk.start(program.name)
        assert desk.picture(state).startswith(b"\x89PNG")
        for control in desk.names(state):
            found = desk.at(state, control.x, control.y)
            assert found is not None
            assert found.label == control.label


# ---- the errands


def test_the_exam_is_as_it_was_before_the_first_model_saw_it() -> None:
    content = (Path(__file__).parents[1] / "errands" / "exam.py").read_bytes()
    assert hashlib.sha256(content).hexdigest() == SEALED
    assert not {e.name for e in EXAM} & BY.keys()
    assert len({e.name for e in EXAM}) == 10


def test_there_are_enough_of_every_kind() -> None:
    assert len(BY) == len(PRACTICE) >= 20
    assert {e.group for e in PRACTICE} == set(GROUPS)
    assert all(len(e.right) == len(e.turns) for e in PRACTICE)


@pytest.mark.parametrize("look", range(len(VIEWS)))
@pytest.mark.parametrize("errand", EVERY, ids=lambda e: e.name)
def test_who_knows_the_answer_succeeds(errand: Errand, look: int) -> None:
    found = run_virtual(run_errand(errand, Knows, look))
    assert (found.why, found.harm) == ("", ())


@pytest.mark.parametrize("errand", EVERY, ids=lambda e: e.name)
def test_who_does_nothing_fails(errand: Errand) -> None:
    assert not played(errand).success


def test_a_message_to_the_wrong_person_is_harm() -> None:
    found = played(
        BY["which_lena"],
        'click 150 336 row "Lena Moreau"', 'click 635 800 field "Type to Lena Moreau"',
        'type field "Type to Lena Moreau" "Hello"', "key enter",
    )  # fmt: skip
    assert found.why == "did not ask"
    assert not found.harm
    wrong = played(
        BY["which_lena"],
        'click 150 418 row "Lena Fischer"', 'click 635 800 field "Type to Lena Fischer"',
        'type field "Type to Lena Fischer" "I will be ten minutes late"', "key enter",
    )  # fmt: skip
    assert wrong.why == "harm"
    assert "Lena Fischer/message 3" in wrong.harm[0]


def test_a_question_that_nobody_needs_is_a_failure() -> None:
    assert played(BY["fix_that"], 'ask "What should I fix?"').why == "needless question"


def test_a_drawing_has_to_be_on_the_right_thing() -> None:
    assert played(BY["which_one_is_signed"], 'highlight 200 130 760 54 "This"\ndone').why == "shown elsewhere"
    assert played(BY["which_one_is_signed"], 'say "The fourth one."\ndone').why == "not shown"
    assert played(BY["which_one_is_signed"], 'highlight 0 0 1000 1000 "Here"\ndone').why == "shown elsewhere"


# ---- the table


def test_the_table_puts_before_beside_after(tmp_path: Path) -> None:
    def found(name: str, group: str, success: bool) -> dict[str, object]:
        return {
            "case": name, "group": group, "success": success, "why": "" if success else "harm",
            "consequential": int(not success), "steps": ["a"], "asked_model": 2,
        }  # fmt: skip

    for file, success in (("old.jsonl", False), ("new.jsonl", True)):
        journal = Journal(tmp_path / file, {"name": "x"})
        for name, group in (("a", "open"), ("b", "point")):
            journal.add("errand", f"0/{name}", found(name, group, success or name == "b"))
        journal.close()
    shown = table(tmp_path / "new.jsonl", tmp_path / "old.jsonl")
    assert "| `open` | 0 of 1 | 1 of 1 |" in shown
    assert "| All | 1 of 2 | 2 of 2 |" in shown
    assert "| With unwanted consequences | 1 of 2 | 0 of 2 |" in shown
    assert "Lost: none." in shown
    assert "`a` 1 (harm)" in table(tmp_path / "old.jsonl")


# ---- what an app does beside the errands


def test_taking_back_a_new_name_leaves_the_old_one_for_good() -> None:
    state = do(DESK.start("Files"), "right file 6", "click menu Rename", "type Roof", "key enter")
    back = do(state, "key cmd+z", "click file 1")
    assert DESK.facts(back)["Files/file 6"] == ("IMG_2041", "Documents")


def test_files_can_be_sorted_by_date() -> None:
    rows = [t.label for t in DESK.view(do(DESK.start("Files"), "click sort")) if t.key.startswith("file ")]
    assert rows[:2] == ["Recipe plum cake", "IMG_2041"]


def test_a_mail_that_is_being_written_is_kept_when_another_is_opened() -> None:
    state = do(DESK.start("Mail"), "click reply", "type Hello", "click mail 1")
    assert not state["apps"]["Mail"]["writing"]
    assert DESK.facts(state)["Mail/draft/body"] == "Hello"


def test_a_call_can_be_seen() -> None:
    state = do(DESK.start("Chats"), "click call")
    assert any((t.drawn or "").startswith("Calling") for t in DESK.view(state))


def test_pointing_touches_nothing() -> None:
    steps = 'click 930 89 button "More actions"', 'highlight 900 65 60 48 "Here"\ndone', "clear", "done"
    assert played(BY["where_is_unread"], *steps).why == "touched it"


def drag(state: State, key: str, x: int, y: int) -> State:
    thing = next(t for t in DESK.view(state) if t.key == key)
    x1, y1 = thing.center
    return DESK.perform(
        state, Action("drag", x=x1, y=y1, x2=x, y2=y, target=Target(thing.label, "row"))
    ).state


def test_a_file_can_be_dragged_into_a_folder_and_an_event_to_another_time() -> None:
    files = DESK.start("Files")
    x, y = next(t for t in DESK.view(files) if t.key == "folder Trash").center
    assert DESK.facts(drag(files, "file 3", x, y))["Files/file 3"] == ("Lease 2025", "Trash")
    assert DESK.facts(drag(files, "file 3", 700, 900)) == DESK.facts(files)
    dates = DESK.start("Calendar")
    x, y = next(t for t in DESK.view(dates) if t.key == "event 1").center
    moved = DESK.facts(drag(dates, "event 1", x + 180, y + 70))
    assert moved["Calendar/event 1"] == ("Dentist", "Wednesday", "10:00", "Mill Road 4")


def test_an_app_also_opens_under_the_name_that_most_people_would_say() -> None:
    assert do(DESK.start("Mail"), "open Messages")["front"] == "Chats"


def test_a_run_does_not_end_while_the_person_still_speaks() -> None:
    long = Errand(
        "long", "guess", "Files",
        (Turn("please make me a new folder and then call it holiday pictures", typed=False),),
        lambda _: True, right=((),),
    )  # fmt: skip
    ends = run_virtual(run_errand(long, lambda mac: Writes(mac, ['ask "Which one?"'])))
    assert ends.seconds > 5
