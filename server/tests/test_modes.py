"""Every request has a mode: show, do, watch or help. The server holds the model to it, whatever it answers."""

import asyncio

import pytest
from stage import play
from test_live_view import looks

from maximus_server import messages as m
from maximus_server.briefing import Briefing
from maximus_server.guiding import Mode, Said, decide, from_words, instead, model_mode, permits
from maximus_server.lines import parse_line
from maximus_server.prompt import ACTION_PROMPT, MODES
from maximus_server.runtime import Options

CLICK = 'click 500 300 checkbox "Dark Mode"'
SHOW = "show me where to turn on dark mode"
TELL = "tell me when the download is finished"
WAIT = 'wait "the download is finished"'
HELP = "help me turn on dark mode"


def _kinds(s):
    return [a["kind"] for a in s.actions]


def _notes(s):
    return "\n".join(asked.messages[-1].text for asked in s.model.asked[1:])


def _modes(s):
    """The mode that the bar was told with each news of a request. ``None`` where it is left out."""
    return [t.get("mode") for t in s.of(m.TASK) if t["state"] != "listening"]


def _said(*texts):
    return [Said(text) for text in texts]


def _action(line):
    action = parse_line(line).action
    assert isinstance(action, m.Action)
    return action


# ---- what the words say ----------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "mode"), [
    (SHOW, Mode.SHOW),
    ("Where is the chart type setting?", Mode.SHOW),
    ("how do I export this", Mode.SHOW),
    ("highlight the save button for me", Mode.DO),
    (TELL, Mode.WATCH),
    ("let me know once the build is green", Mode.WATCH),
    ("watch this page and say when the price drops", Mode.WATCH),
    ("keep an eye on the upload", Mode.WATCH),
    (HELP, Mode.HELP),
    ("walk me through setting up a new account", Mode.HELP),
    ("guide me step by step", Mode.HELP),
    ("show me how to export this step by step", Mode.HELP),
    ("I want to do it myself, just guide me", Mode.HELP),
    ("help me find the settings", Mode.SHOW),
    ("turn on dark mode", None),
    ("Actually, keep the original colours", None),
    ("Okay, change it to a bar chart", Mode.DO),
    ("help me turn on dark mode, just do it for me", Mode.DO),
    ("tell me when the download is finished and then open it", Mode.DO),
    ("press start and tell me when it is finished", Mode.DO),
    ("open the report no just tell me when it is finished", Mode.WATCH),
    ("please let me know when it is finished", Mode.WATCH),
    ("Wo ist die Einstellung für den Diagrammtyp?", None),
    ("चार्ट का प्रकार कहाँ बदलता है?", None),
    ("", None),
])  # fmt: skip
def test_what_one_sentence_says(text, mode):
    assert from_words(_said(text)) is mode


@pytest.mark.parametrize(("first", "later", "mode"), [
    (SHOW, "okay change it", Mode.DO),
    (SHOW, "enable dark mode", Mode.DO),
    (SHOW, "thanks", Mode.SHOW),
    (TELL, "um", Mode.WATCH),
    (TELL, "and then close the window", Mode.DO),
    (HELP, "okay I clicked it", Mode.HELP),
    (HELP, "what now", Mode.HELP),
    (HELP, "just do it for me", Mode.DO),
    ("turn on dark mode", "now show me where the font size is", Mode.SHOW),
])  # fmt: skip
def test_the_newest_sentence_that_asks_decides(first, later, mode):
    assert from_words(_said(first, later)) is mode


def test_a_yes_lifts_showing_but_not_helping_or_watching():
    yes = Said("yes", yes=True)
    assert from_words([Said(SHOW), yes]) is Mode.DO
    assert from_words([Said(HELP), yes]) is Mode.HELP
    assert from_words([Said(TELL), yes]) is Mode.WATCH


# ---- what the model says, and which of the two counts ---------------------------------------------------


@pytest.mark.parametrize(("line", "mode"), [
    ("mode show", Mode.SHOW),
    ("mode do", Mode.DO),
    ("mode watch", Mode.WATCH),
    ("mode help", Mode.HELP),
    ('mode "show"', Mode.SHOW),
    ("mode  show ", Mode.SHOW),
])  # fmt: skip
def test_the_model_gives_the_mode_in_one_line(line, mode):
    assert model_mode(line) is mode


@pytest.mark.parametrize(
    "line", ["mode", "mode banana", "mode show do", "model show", 'say "mode show"', CLICK]
)
def test_other_lines_give_none(line):
    assert model_mode(line) is None


@pytest.mark.parametrize(("words", "model", "mode"), [
    (None, None, Mode.DO),
    (None, Mode.SHOW, Mode.SHOW),
    (None, Mode.WATCH, Mode.WATCH),
    (None, Mode.HELP, Mode.HELP),
    (Mode.SHOW, None, Mode.SHOW),
    (Mode.SHOW, Mode.DO, Mode.SHOW),
    (Mode.DO, Mode.SHOW, Mode.SHOW),
    (Mode.DO, Mode.DO, Mode.DO),
    (Mode.HELP, Mode.DO, Mode.HELP),
    (Mode.WATCH, Mode.SHOW, Mode.WATCH),
    (Mode.SHOW, Mode.WATCH, Mode.WATCH),
    (Mode.HELP, Mode.SHOW, Mode.SHOW),
])  # fmt: skip
def test_the_more_cautious_of_the_two_counts(words, model, mode):
    assert decide(words, model) is mode


# ---- what each mode lets through ------------------------------------------------------------------------


@pytest.mark.parametrize("line", [
    CLICK, 'double 5 5 row "Report"', 'right 5 5 row "Report"', 'drag 5 5 9 9 slider "Volume"',
    'type field "Name" "Kim"', "key enter", 'open "Notes"', "scroll 5 5 0 100", 'point 5 5 "x"', "clear",
])  # fmt: skip
def test_doing_lets_everything_through(line):
    assert permits(Mode.DO, _action(line))


@pytest.mark.parametrize("mode", [Mode.SHOW, Mode.HELP, Mode.WATCH])
@pytest.mark.parametrize("line", [
    CLICK, 'double 5 5 row "Report"', 'right 5 5 row "Report"', 'drag 5 5 9 9 slider "Volume"',
    'type field "Name" "Kim"', "key enter", 'open "Notes"',
])  # fmt: skip
def test_the_other_modes_let_no_input_through(mode, line):
    assert not permits(mode, _action(line))


@pytest.mark.parametrize("mode", [Mode.SHOW, Mode.HELP, Mode.WATCH])
@pytest.mark.parametrize("line", ['point 5 5 "x"', 'highlight 5 5 10 10 "x"', 'arrow 5 5 9 9 "x"', "clear"])
def test_they_all_let_drawings_through(mode, line):
    assert permits(mode, _action(line))


def test_scrolling_is_looking_but_not_while_watching():
    scroll = _action("scroll 5 5 0 100")
    assert permits(Mode.SHOW, scroll)
    assert permits(Mode.HELP, scroll)
    assert not permits(Mode.WATCH, scroll)


@pytest.mark.parametrize("mode", [Mode.SHOW, Mode.HELP])
def test_a_click_becomes_a_point_and_a_drag_an_arrow(mode):
    point = instead(mode, _action(CLICK))
    assert (point.kind, point.x, point.y, point.text) == ("point", 500, 300, "Dark Mode")
    arrow = instead(mode, _action('drag 5 6 9 10 slider "Volume"'))
    assert (arrow.kind, arrow.x, arrow.y, arrow.x2, arrow.y2, arrow.text) == ("arrow", 5, 6, 9, 10, "Volume")


@pytest.mark.parametrize("line", ['type field "Name" "Kim"', "key enter", 'open "Notes"'])
def test_what_has_no_place_becomes_nothing(line):
    assert instead(Mode.SHOW, _action(line)) is None


def test_nothing_is_drawn_instead_while_watching():
    assert instead(Mode.WATCH, _action(CLICK)) is None


# ---- show me --------------------------------------------------------------------------------------------


def test_a_click_for_a_request_to_be_shown_is_pointed_at_instead():
    async def scene(s):
        s.type(SHOW)

    s = play(scene, ["mode show\n" + CLICK + '\ndone "I turned it on."', 'done "Here it is."'])
    assert _kinds(s) == ["point"]
    assert (s.actions[0]["x"], s.actions[0]["y"], s.actions[0]["text"]) == (500, 300, "Dark Mode")
    assert s.session.counters["blocked_mode_show"] == 1
    assert 'not done: click "Dark Mode"' in _notes(s)
    assert "pointed at instead" in _notes(s)
    assert s.said == ["Here it is."]  # and not that it was turned on
    assert s.states[-1] == ("done", 1)


@pytest.mark.parametrize(("text", "label"), [
    ("Wo ist die Einstellung für den Diagrammtyp?", "Diagrammtyp"),
    ("चार्ट का प्रकार कहाँ बदलता है?", "चार्ट प्रकार"),
])  # fmt: skip
def test_in_another_language_the_models_own_mode_holds_it(text, label):
    async def scene(s):
        s.type(text)

    s = play(scene, [f'mode show\nclick 500 300 button "{label}"\ndone', 'done "Hier."'])
    assert _kinds(s) == ["point"]
    assert s.actions[0]["text"] == label
    assert s.session.counters["blocked_mode_show"] == 1
    assert _modes(s)[-1] == "show"


def test_the_words_hold_a_model_that_calls_it_doing():
    async def scene(s):
        s.type(SHOW)

    s = play(scene, ["mode do\n" + CLICK + "\ndone", 'done "Here."'])
    assert _kinds(s) == ["point"]


def test_the_models_mode_holds_it_where_the_words_say_nothing():
    async def scene(s):
        s.type("dark mode")

    s = play(scene, ["mode show\n" + CLICK + "\ndone", 'done "Here."'])
    assert _kinds(s) == ["point"]


def test_the_same_place_is_pointed_at_only_once():
    async def scene(s):
        s.type(SHOW)

    s = play(scene, then="mode show\n" + CLICK, seconds=60)
    assert _kinds(s) == ["point"]
    assert s.session.counters["blocked_mode_show"] == s.session.options.max_model_errors


def test_a_mode_that_is_none_of_the_four_is_dropped_and_said():
    async def scene(s):
        s.type("turn on dark mode")

    s = play(scene, ["mode banana\nwait", "mode do\n" + CLICK + "\ndone"])
    assert _kinds(s) == ["click"]
    assert "do, show, help or watch" in _notes(s)


# ---- the mode follows the conversation ------------------------------------------------------------------


def test_where_then_change_it_then_keep_the_colours():
    async def scene(s):
        await s.say("Where is the chart type setting?")
        await asyncio.sleep(3)
        assert _kinds(s) == ["point"]
        await s.say("Okay, change it to a bar chart", utterance="u2")
        await asyncio.sleep(3)
        await s.say("Actually, keep the original colours", utterance="u3")

    s = play(scene, [
        'mode show\nclick 500 300 button "Chart type"\ndone "I opened it."',  # wrong: it was only asked where
        'done "Here it is."',
        'mode do\nclick 500 300 button "Chart type"',
        'click 520 340 row "Bar"\ndone "It is a bar chart now."',
        'mode do\nclick 700 300 checkbox "Original colours"\ndone "The colours are as before."',
    ])  # fmt: skip
    assert s.labels == ["point", "Chart type", "Bar", "Original colours"]
    assert _kinds(s) == ["point", "click", "click", "click"]  # nothing took the bar chart back
    assert s.session.counters["blocked_mode_show"] == 1
    assert s.said == ["Here it is.", "It is a bar chart now.", "The colours are as before."]
    shown = [t.get("mode") for t in s.of(m.TASK) if t["state"] == "done"]
    assert shown == ["show", None, None]
    # The later requests are answered with what was said and shown before.
    last = "\n".join(x.text for x in s.model.asked[-1].messages)
    assert "Where is the chart type setting?" in last
    assert "change it to a bar chart" in last


def test_the_model_is_told_when_the_mode_changes():
    async def scene(s):
        await s.say(SHOW)
        await asyncio.sleep(1)
        await s.say("okay change it", utterance="u2")

    s = play(scene, ['point 500 300 "Here"\nask "Shall I turn it on?"', CLICK + "\ndone"])
    assert "mode of the request: show" in s.heard_by_model(0)
    assert "mode of the request: do" in s.heard_by_model(1)
    assert _kinds(s) == ["point", "click"]


def test_a_request_whose_words_say_no_mode_is_not_told_one():
    async def scene(s):
        s.type("turn on dark mode")

    s = play(scene, [CLICK + "\ndone"])
    assert "mode of the request" not in s.heard_by_model(0)
    assert _modes(s) == [None, None]


# ---- watch this -----------------------------------------------------------------------------------------


def test_watching_sends_nothing_until_it_happens_and_then_says_so():
    async def scene(s):
        await looks(s, "live")
        await s.say(TELL)
        await asyncio.sleep(5)
        s.show()
        await asyncio.sleep(5)
        s.show()

    s = play(scene, ["mode watch\n" + WAIT, WAIT, 'done "The download is finished."'], seconds=20)
    assert _kinds(s) == []
    assert s.said == ["The download is finished."]
    assert s.states[-1][0] == "done"
    assert "watch" in _modes(s)
    assert "mode of the request: watch" in s.heard_by_model(0)


def test_a_step_while_watching_is_dropped_and_the_watch_goes_on():
    async def scene(s):
        await looks(s, "live")
        await s.say(TELL)
        await asyncio.sleep(5)
        s.show()
        await asyncio.sleep(5)
        s.show()

    answers = ["mode watch\n" + WAIT, 'click 500 300 button "Open"', WAIT, 'done "The download is finished."']
    s = play(scene, answers, seconds=20)
    assert _kinds(s) == []
    assert s.session.counters["blocked_mode_watch"] == 1
    assert s.session.counters["watches"] == 1  # the wrong answer did not end it
    assert "only asked to be told" in "\n".join(x.text for x in s.model.asked[-1].messages)
    assert s.said == ["The download is finished."]


def test_watching_ends_after_its_time():
    async def scene(s):
        await looks(s, "live")
        await s.say(TELL)

    s = play(scene, then="mode watch\n" + WAIT, options=Options(watch=60.0), seconds=90)
    assert _kinds(s) == []
    assert s.said == ["I have stopped watching after 1 minute. I did not see it happen."]
    assert s.states[-1][0] == "failed"


def test_watching_ends_when_the_person_stops_it():
    async def scene(s):
        await looks(s, "live")
        await s.say(TELL)
        await asyncio.sleep(5)
        s.session.control(m.Control(s.session.epoch + 1, "stop"))
        await asyncio.sleep(1)
        assert s.session.task is None
        asked = len(s.model.asked)
        s.show()
        await asyncio.sleep(30)
        assert len(s.model.asked) == asked

    s = play(scene, then="mode watch\n" + WAIT, seconds=1)
    assert _kinds(s) == []


# ---- help me do this ------------------------------------------------------------------------------------


def test_helping_points_waits_for_the_person_and_goes_on():
    async def scene(s):
        s.type(HELP)
        await asyncio.sleep(2)
        assert _kinds(s) == ["point"]
        await s.say("okay I clicked it", utterance="u2")
        await asyncio.sleep(2)
        await s.say("it is on now", utterance="u3")

    s = play(scene, [
        'mode help\npoint 100 100 "Click Appearance"\nask "Tell me when you have clicked it."',
        CLICK + '\ndone "It is on."',  # wrong: the person does it themselves
        'ask "Now click Dark Mode. Tell me when it is on."',
        'done "That is all."',
    ])  # fmt: skip
    assert _kinds(s) == ["point", "point"]
    assert s.actions[1]["text"] == "Dark Mode"
    assert s.session.counters["blocked_mode_help"] == 1
    assert "does it themselves" in _notes(s)
    assert "It is on." not in s.said
    assert s.said[-1] == "That is all."
    assert "help" in _modes(s)


def test_helping_ends_when_the_person_asks_to_have_it_done():
    async def scene(s):
        s.type(HELP)
        await asyncio.sleep(2)
        await s.say("just do it for me", utterance="u2")

    s = play(scene, [
        'mode help\npoint 100 100 "Click Appearance"\nask "Tell me when you have clicked it."',
        "mode do\n" + CLICK + '\ndone "It is on."',
    ])  # fmt: skip
    assert _kinds(s) == ["point", "click"]
    assert s.said[-1] == "It is on."


def test_in_the_live_view_the_next_point_is_drawn_while_the_person_is_at_it():
    async def scene(s):
        await looks(s, "live")
        s.type(HELP)
        await asyncio.sleep(3)
        assert _kinds(s) == ["point"]
        s.session.control(m.Control(s.session.epoch, "takeover"))  # the person clicks it themselves
        s.show()
        await asyncio.sleep(5)
        assert _kinds(s) == ["point", "point"]
        s.show()

    s = play(scene, [
        'mode help\npoint 100 100 "Click Appearance"\nwait "Appearance is open"',
        'point 500 300 "Now click Dark Mode"\nwait "Dark Mode is on"',
    ], then='wait "Dark Mode is on"', seconds=10)  # fmt: skip
    assert _kinds(s) == ["point", "point"]
    assert s.states[-1][0] == "working"  # it goes on waiting for the person
    assert s.of(m.TASK)[-1]["title"] == "Waiting: Dark Mode is on"
    assert s.heard_by_model(1).startswith('You wait for: "Appearance is open"')
    assert s.heard_by_model(2).startswith('You wait for: "Dark Mode is on"')
    assert s.session.counters["watches"] == 1


# ---- what the model and the bar are told ----------------------------------------------------------------


def test_the_rules_name_the_four_modes():
    assert "mode do" in ACTION_PROMPT
    for mode in Mode:
        assert mode.value in MODES
        assert f"{mode.value}:" in ACTION_PROMPT


def test_a_briefing_holds_the_newest_mode_only():
    briefing = Briefing()
    briefing.note("a1 is click")
    briefing.mode("show")
    briefing.mode("do")
    notes = [note for note in briefing.mark().notes if isinstance(note, str)]
    assert notes == ["a1 is click", "mode of the request: " + MODES["do"]]


def test_the_bar_is_told_a_mode_other_than_doing():
    assert "mode" not in m.task_message(1, "t1", 1, "working", "Title", 3)
    told = m.task_message(1, "t1", 1, "working", "Title", 3, mode="show")
    assert told["mode"] == "show"
    assert {**told, "mode": None} == {**m.task_message(1, "t1", 1, "working", "Title", 3), "mode": None}
