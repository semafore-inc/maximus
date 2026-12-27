"""From a sentence that is still open, only steps start that change nothing. No list of words decides which."""

import asyncio

import pytest
from stage import play

from maximus_server.harmless import only_moves_around
from maximus_server.lines import parse_line

HARMLESS = [
    "scroll 500 500 0 -300",
    'open "Notes"',
    'click 100 200 row "Downloads"',
    'click 100 200 tab "Sent"',
    'click 100 200 cell "B4"',
    'click 100 200 text_field "Search"',
    'click 100 200 search_field "Find"',
    'click 100 200 menu_bar_item "File"',
    'click 100 200 pop_up_button "Font"',
    'point 100 100 "Here"',
]
WAITS = [
    'click 100 200 button "Transfer"',
    'click 100 200 button "Confirm"',
    'click 100 200 button "Book now"',
    'click 100 200 button "Überweisen"',
    'click 100 200 button "Kaldır"',
    'click 100 200 button "送信"',
    'click 100 200 button "Bar"',
    'click 100 200 link "Abmelden"',
    'click 100 200 menu_item "Move to Bin"',
    'click 100 200 checkbox "Wi-Fi"',
    'click 100 200 image "Photo"',
    'click 100 200 thing "Whatever"',
    'double 100 200 row "Installer"',
    'right 100 200 row "Invoice"',
    'drag 100 200 300 400 row "Invoice"',
    'type field "Name" "Ada"',
    'click 100 200 text "Buy now"',
    'click 100 200 label "Wi-Fi"',
    "key down",  # it may be on a slider
    "key tab",
    "key pagedown",
    "key enter",
    "key space",
    "key delete",
    "key cmd+down",
    "key ctrl+right",
    "key cmd+s",
    "key a",
]


def action(line):
    found = parse_line(line).action
    assert found is not None, line
    return found


@pytest.mark.parametrize("line", HARMLESS)
def test_what_only_moves_around_may_start_early(line):
    assert only_moves_around(action(line))


@pytest.mark.parametrize("line", WAITS)
def test_everything_else_waits(line):
    assert not only_moves_around(action(line))


def steps_before_the_end(line):
    async def scene(s):
        await s.say("please do this", gap=0.3, final=False)
        await asyncio.sleep(1)
        s.early = len(s.actions)
        await s.say("please do this now", gap=0.1)

    return play(scene, then=lambda talk: line if len(s_wrote(talk)) == 0 else "done", first=0.1, seconds=6)


def s_wrote(talk):
    return [one for one in talk.messages if one.role == "assistant" and one.text not in ("wait", "done")]


@pytest.mark.parametrize("line", ['open "Notes"', 'click 100 200 row "Downloads"'])
def test_a_harmless_step_runs_while_the_person_still_speaks(line):
    s = steps_before_the_end(line)
    assert (s.early, len(s.actions)) == (1, 1)
    assert s.actions[0]["from_partial"] is True


@pytest.mark.parametrize("line", ['click 100 200 button "Transfer"', 'click 100 200 button "送信"'])
def test_a_button_waits_for_the_end_of_the_sentence_whatever_it_is_called(line):
    assert steps_before_the_end(line).early == 0


def test_a_button_that_waited_goes_out_once_the_sentence_is_over():
    async def scene(s):
        await s.say("turn it on", gap=0.3, final=False)
        await asyncio.sleep(1)
        s.early = len(s.actions)
        await s.say("turn it on", gap=0)

    s = play(scene, ['click 100 200 button "Ein"', "done"], first=0.1, seconds=4)
    assert (s.early, s.labels) == (0, ["Ein"])
    assert s.actions[0]["from_partial"] is False
