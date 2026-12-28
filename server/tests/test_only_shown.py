"""A request that only asks to be shown something changes nothing, whatever the model answers.

``test_modes.py`` has the other modes, and what the model itself says about the mode.
"""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.guiding import Mode, only_shows, permits
from maximus_server.lines import parse_line

CLICK = 'click 500 300 checkbox "Dark Mode"'
POINT = 'point 500 300 "Dark Mode is here"\ndone "Here it is."'
HERE = 'done "Here it is."'
SHOW = "show me where to turn on dark mode"


def _kinds(s):
    return [a["kind"] for a in s.actions]


def _notes(s):
    return "\n".join(asked.messages[-1].text for asked in s.model.asked[1:])


def test_a_click_is_not_sent_for_a_typed_request_to_be_shown():
    async def scene(s):
        s.type(SHOW)

    s = play(scene, [CLICK + "\ndone", HERE])
    assert _kinds(s) == ["point"]  # at the place of the click
    assert s.session.counters["blocked_mode_show"] == 1
    assert 'not done: click "Dark Mode"' in _notes(s)
    assert "only asked to be shown" in _notes(s)
    assert s.said == ["Here it is."]
    assert s.states[-1] == ("done", 1)


def test_the_models_own_point_at_that_place_replaces_ours():
    async def scene(s):
        s.type(SHOW)

    s = play(scene, [CLICK + "\n" + POINT])
    assert _kinds(s) == ["point", "clear", "point"]
    ours, clear, theirs = s.actions
    assert clear["ids"] == [ours["id"]]
    assert (ours["text"], theirs["text"]) == ("Dark Mode", "Dark Mode is here")


def test_the_same_holds_for_speech():
    async def scene(s):
        await s.say("where is the dark mode switch")

    s = play(scene, [CLICK, HERE])
    assert _kinds(s) == ["point"]


@pytest.mark.parametrize("line", ["key cmd+comma", 'type field "Search" "dark"', 'open "System Settings"'])
def test_keys_text_and_apps_wait_too(line):
    async def scene(s):
        s.type(SHOW)

    s = play(scene, [line, POINT])
    assert _kinds(s) == ["point"]


def test_drawing_and_scrolling_go_out():
    async def scene(s):
        s.type(SHOW)

    s = play(scene, ["scroll 500 500 0 300", 'highlight 480 280 60 40 "Here"\ndone'])
    assert _kinds(s) == ["scroll", "highlight"]
    assert s.session.counters["blocked_mode_show"] == 0


def test_a_later_sentence_that_asks_to_do_it_lifts_the_limit():
    async def scene(s):
        await s.say(SHOW)
        await asyncio.sleep(1)
        assert _kinds(s) == ["point"]
        await s.say("okay change it", utterance="u2")

    s = play(scene, [CLICK + '\nask "Shall I turn it on?"', CLICK + "\ndone"])
    assert _kinds(s) == ["point", "click"]
    assert s.session.counters["blocked_mode_show"] == 1
    assert len({a["task"] for a in s.actions}) == 1  # one request


def test_a_yes_to_the_question_lifts_it_too():
    async def scene(s):
        await s.say(SHOW)
        await asyncio.sleep(1)
        await s.say("yes", utterance="u2")

    s = play(scene, [CLICK + '\nask "Shall I turn it on?"', CLICK + "\ndone"])
    assert _kinds(s) == ["point", "click"]


def test_a_model_that_keeps_clicking_is_given_up_on():
    async def scene(s):
        s.type(SHOW)

    s = play(scene, then=CLICK, seconds=60)
    assert _kinds(s) == ["point"]  # once
    assert s.said == ["I could not work out the next step."]  # after the point, which is all it got
    assert len(s.model.asked) == s.session.options.max_model_errors


def test_showing_and_doing_in_one_sentence_is_done():
    async def scene(s):
        s.type("show me where dark mode is and turn it on for me")

    s = play(scene, ['point 500 300 "Here"\n' + CLICK + "\ndone"])
    assert _kinds(s) == ["point", "click"]


def test_a_plain_request_to_do_something_is_unchanged():
    async def scene(s):
        s.type("turn on dark mode")

    s = play(scene, [CLICK + "\ndone"])
    assert _kinds(s) == ["click"]
    assert s.session.counters["blocked_mode_show"] == 0
    assert s.states[-1] == ("done", 1)


@pytest.mark.parametrize("text", [
    SHOW,
    "Show me where I can share a file.",
    "where is the legend",
    "where's the save button",
    "where do I change my password",
    "How do I turn on dark mode?",
    "how can i export this",
    "point at the send button",
    "help me find the settings",
    "can you tell me where the trash is",
    "turn on dark mode no just show me where it is",
])  # fmt: skip
def test_words_that_only_ask_to_be_shown(text):
    assert only_shows([(text, False)])


@pytest.mark.parametrize("text", [
    "turn on dark mode",
    "show the prices as a chart",
    "show the ruler",
    "thanks now show my inbox",
    "show me the download when it is finished",
    "open the folder where my report is",
    "show me where dark mode is okay change it",
    "show me where dark mode is and then do it for me",
    "where is dark mode go ahead and turn it on",
    "how do i turn on dark mode just do that",
    "",
])  # fmt: skip
def test_words_that_ask_for_more(text):
    assert not only_shows([(text, False)])


@pytest.mark.parametrize(("later", "shows"), [
    ("okay change it", False),
    ("do it for me", False),
    ("enable dark mode", False),
    ("go ahead", False),
    ("um", True),
    ("okay", True),
    ("thanks", True),
    ("and where is the font size", True),
])  # fmt: skip
def test_the_newest_sentence_that_asks_decides(later, shows):
    assert only_shows([(SHOW, True), (later, False)]) is shows


def test_showing_again_after_doing_limits_again():
    said = [("turn on dark mode", True), ("now show me where the font size is", True)]
    assert only_shows(said)


@pytest.mark.parametrize(("line", "goes"), [
    ('point 5 5 "x"', True),
    ('highlight 5 5 10 10 "x"', True),
    ('circle 5 5 10 10 "x"', True),
    ('arrow 5 5 10 10 "x"', True),
    ('note 5 5 "x"', True),
    ("clear", True),
    ("scroll 5 5 0 100", True),
    (CLICK, False),
    ('double 5 5 row "Report"', False),
    ('right 5 5 row "Report"', False),
    ('drag 5 5 9 9 slider "Volume"', False),
    ('type field "Name" "Kim"', False),
    ("key enter", False),
    ('open "Notes"', False),
])  # fmt: skip
def test_which_steps_only_show(line, goes):
    action = parse_line(line).action
    assert isinstance(action, m.Action)
    assert permits(Mode.SHOW, action) is goes
