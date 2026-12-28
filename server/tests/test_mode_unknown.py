"""A request whose mode nobody has given: nothing is clicked, typed or pressed before it is known."""

import asyncio

import pytest
from stage import play

from bench.everyday import TASKS
from bench.everyday import play as everyday
from maximus_server import messages as m
from maximus_server.guiding import MODE_MISSING, Said, changes_little, settled
from maximus_server.lines import parse_line
from maximus_server.testing.virtual import run_virtual

HINDI = "डार्क मोड चालू करो"
GERMAN = "Schalte den dunklen Modus ein"
SWITCH = 'click 500 300 checkbox "Dunkel"'
SEND = 'click 500 300 button "Senden"'


def _action(line):
    action = parse_line(line).action
    assert isinstance(action, m.Action)
    return action


def _said(*texts):
    return [Said(text) for text in texts]


def _unknown(s):
    return s.session.counters["blocked_mode_unknown"]


# ---- whether the words settle it ------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "turn on dark mode", "Please open the settings", "can you make this a bar chart?", "okay, change it",
    "undo until the title is back", "remove these three items", "could you please add three rows",
    "and then close the window", "I want you to rename this file", "I'd like you to sort the list",
    "the title is too small, make it larger", "just do it for me", "show the ruler",
    "do what I need", "tidy up everything in the list", "tell her I will be late", "stop the music", "stop sharing my screen", "actually no wait send it",
    "I don't need the old draft delete it", "you don't need to ask me just send it", "write नमस्ते in the chat",
    "show me where the font size is", "tell me when it is finished", "help me turn on dark mode",
])  # fmt: skip
def test_english_words_that_ask_for_it_settle_the_mode(text):
    assert settled(_said(text))


@pytest.mark.parametrize("text", [
    HINDI, GERMAN, "चार्ट का प्रकार कहाँ बदलता है?", "Wo ist die Einstellung für den Diagrammtyp?",
    "Où est le bouton pour exporter ?", "設定を開いてください", "افتح الإعدادات", "enciende el modo oscuro",
    "which of these exports it", "what does this button do", "tell me what this is", "dark mode", "",
    "check where the setting is", "share kahan hai", "print kaise karte hain", "share बटन कहाँ है",
    "do you see the button", "export wo ist das", "send button kahan hai", "find out why it is grey",
])  # fmt: skip
def test_other_words_leave_it_open(text):
    assert not settled(_said(text))


def test_the_newest_sentence_that_asks_settles_it_or_opens_it_again():
    assert settled(_said("open the downloads folder", "sorry I mean the documents"))
    assert settled(_said("make it a pie chart", "no, a bar chart"))
    assert settled(_said("make it a bar chart", "now a pie chart"))
    assert settled(_said("turn on dark mode", "thanks"))
    # A breath in the middle: the second part is the rest of the first one.
    assert settled(_said("make this a", "bar chart"))
    assert settled(_said("open the settings and then", "dark mode"))
    assert not settled(_said("open the settings and", "wo ist die Schriftgröße?"))
    assert not settled(_said("open the settings", GERMAN))
    assert not settled(_said("turn on dark mode", "ok aur font kahan hai"))
    assert not settled(_said("turn on dark mode", "und wo ist die Schriftgröße?"))
    assert not settled(_said("turn on dark mode", "which one of these is the font size"))
    assert settled(_said(HINDI, "okay, do it"))


def test_a_yes_settles_it_only_after_our_own_question():
    assert settled([Said(HINDI), Said("yes", yes=True, agreed=True)])
    assert not settled([Said(HINDI), Said("yes", yes=True)])
    assert not settled([Said(HINDI), Said("yes", yes=True, agreed=True), Said(GERMAN)])


# ---- which steps are not consequential ------------------------------------------------------------------


@pytest.mark.parametrize("line", [
    SWITCH, 'click 5 5 row "Bericht"', 'click 5 5 field "Name"', 'type field "Name" "Kim"', 'open "Notes"',
    "key tab", "key down", 'right 5 5 row "Bericht"', "scroll 5 5 0 100", 'point 5 5 "x"',
    'click 5 5 button "Larger"',
])  # fmt: skip
def test_what_changes_little(line):
    assert changes_little(_action(line), None)


@pytest.mark.parametrize("line", [
    SEND, 'click 5 5 button "भेजें"', 'click 5 5 link "Weiter"', "key enter", "key space", "key cmd+s",
    'drag 5 5 9 9 row "Bericht"', 'double 5 5 row "Bericht"', r'type field "Name" "Kim\n"', "key cmd+tab",
])  # fmt: skip
def test_what_may_be_consequential(line):
    assert not changes_little(_action(line), None)


# ---- in a session ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("line", [
    SWITCH, 'drag 5 5 9 9 slider "Ton"', 'type field "Name" "Kim"', "key tab", 'open "Notes"',
])  # fmt: skip
def test_no_step_goes_out_before_the_mode_is_known(line):
    async def scene(s):
        s.type(HINDI)
        await asyncio.sleep(2)
        assert s.actions == []

    s = play(scene, [f"{line}\ndone", "wait"], seconds=0)
    assert _unknown(s) == 1
    assert MODE_MISSING in s.heard_by_model(1)


@pytest.mark.parametrize(
    "line", ['click 200 12 menu_bar_item "Einfügen"', 'click 500 200 row "Texte"', "click A1"]
)
def test_no_step_gets_ahead_of_it_while_the_person_speaks(line):
    """Such a step may start in the middle of a sentence, once anybody has said that it is to be done."""

    def scene(sent):
        async def spoken(s):
            row = {"label": "Texte", "role": "row", "x": 500, "y": 200}
            s.session.controls(
                m.parse_names({"v": 1, "epoch": s.session.epoch, "frame": 1, "controls": [row]})
            )
            await s.say("öffne die Texte", "öffne die Texte und mach dann", final=False, gap=0.4)
            sent.extend(s.actions)

        return spoken

    early, held = [], []
    play(scene(early), [f"mode do\n{line}"], then="wait", seconds=1)
    s = play(scene(held), [line, "wait"], then="wait", seconds=1)
    assert [a["kind"] for a in early] == ["click"]
    assert held == []
    assert _unknown(s) == 1


def test_the_model_is_asked_again_and_its_line_lets_the_step_go():
    async def scene(s):
        s.type(HINDI)

    s = play(scene, [f"{SWITCH}\ndone", f"mode do\n{SWITCH}\ndone"])
    assert [a["kind"] for a in s.actions] == ["click"]
    assert len(s.model.asked) == 2
    assert _unknown(s) == 1
    assert s.states[-1][0] == "done"


def test_the_line_may_also_say_that_nothing_is_to_be_done():
    async def scene(s):
        s.type("चार्ट का प्रकार कहाँ बदलता है?")

    s = play(scene, [f"{SWITCH}\ndone", f'mode show\n{SWITCH}\ndone "Hier."', 'done "Hier."'])
    assert [a["kind"] for a in s.actions] == ["point"]


def test_all_steps_of_the_first_answer_are_held():
    async def scene(s):
        s.type(HINDI)

    s = play(scene, [f'{SWITCH}\nclick 500 400 checkbox "Ton"\ndone', "wait"])
    assert s.actions == []
    assert _unknown(s) == 2


def test_drawing_and_scrolling_need_no_mode():
    async def scene(s):
        s.type(HINDI)

    s = play(scene, ['scroll 500 500 0 200\npoint 500 300 "Hier"\ndone'])
    assert sorted(a["kind"] for a in s.actions) == ["point", "scroll"]
    assert _unknown(s) == 0


def test_a_step_that_changes_little_goes_if_the_model_never_says():
    async def scene(s):
        s.type(HINDI)

    s = play(scene, [f"{SWITCH}\ndone", f"{SWITCH}\ndone"])
    assert [a["kind"] for a in s.actions] == ["click"]
    assert _unknown(s) == 1  # told once, not again and again


def test_the_person_is_asked_about_any_other_step_if_the_model_never_says():
    async def scene(s):
        s.type(HINDI)
        await asyncio.sleep(3)
        assert s.actions == []
        assert s.states[-1][0] == "asking"
        assert "Senden" in s.said[-1]
        await s.say("yes", utterance="u2")

    s = play(scene, [SEND, SEND, f"{SEND}\ndone"])
    assert [a["kind"] for a in s.actions] == ["click"]
    assert s.session.counters["blocked_mode_unsaid"] == 1


def test_a_no_keeps_it_back():
    async def scene(s):
        s.type(HINDI)
        await asyncio.sleep(3)
        await s.say("no", utterance="u2")

    s = play(scene, [SEND, SEND, f"{SEND}\ndone", f"{SEND}\ndone"], seconds=20)
    assert s.actions == []


def test_a_new_sentence_needs_a_new_mode():
    async def scene(s):
        await s.say(HINDI)
        await asyncio.sleep(1)
        await s.say("और फ़ॉन्ट कहाँ है, यह बताओ", utterance="u2")

    s = play(scene, ['mode do\nask "Welchen?"', SWITCH, "wait"])
    assert s.actions == []
    assert _unknown(s) == 1


def test_a_thanks_does_not_open_it_again():
    async def scene(s):
        await s.say(HINDI)
        await asyncio.sleep(1)
        await s.say("um", utterance="u2")

    s = play(scene, [f"mode do\n{SWITCH}", 'click 500 400 checkbox "Schrift"\ndone', "done"])
    assert s.labels == ["Dunkel", "Schrift"]
    assert _unknown(s) == 0


def test_an_english_request_is_not_asked_for_it():
    async def scene(s):
        s.type("turn on dark mode")

    s = play(scene, [f"{SWITCH}\ndone"])
    assert len(s.model.asked) == 1
    assert _unknown(s) == 0


@pytest.mark.parametrize(("first", "answer", "later", "known"), [
    ("turn on dark mode", f"{SWITCH}\ndone", "no, not that one, the other one", True),
    (HINDI, f"mode do\n{SWITCH}\ndone", "and the one below it", True),
    ("turn on dark mode", f"{SWITCH}\ndone", "und wo ist die Schrift?", False),
    ("where is the dark mode", 'point 5 5 "Here"\ndone', "and the one below it", False),
])  # fmt: skip
def test_a_correction_after_the_end_goes_by_the_request_before_it(first, answer, later, known):
    async def scene(s):
        await s.say(first)
        await asyncio.sleep(3)
        assert s.states[-1][0] == "done"
        await s.say(later, utterance="u2")

    s = play(scene, [answer, 'click 500 400 checkbox "Andere"\ndone', "wait"])
    assert ("Andere" in s.labels) is known
    assert _unknown(s) == (not known)


def test_a_mode_for_older_words_still_binds_the_answer_it_stands_in():
    """New words came while it wrote. They do not turn showing into doing."""

    async def scene(s):
        await s.say("कहाँ है वह बटन", final=False, gap=0.03)
        s.session.heard(m.WordUpdate("u1", "कहाँ है वह बटन जो निर्यात करता है", False))
        await asyncio.sleep(3)

    s = play(scene, [f"mode show\n{SWITCH}"], first=0.3, seconds=1)
    assert "click" not in [a["kind"] for a in s.actions]


# ---- what it costs --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "task", [t for t in TASKS if settled([Said(t.words, typed=True)])], ids=lambda t: t.kind
)
@pytest.mark.parametrize("clock", [False, True])
def test_words_that_settle_it_cost_no_question(task, clock):
    says, forgets = (run_virtual(everyday(task, clock=clock, modes=modes)) for modes in (True, False))
    assert forgets.questions == says.questions
    assert says.finished
    assert forgets.finished


@pytest.mark.parametrize(("kind", "opened"), [
    ("menu in another language", 1),  # a menu opens, which changes nothing. What stands in it is asked about.
    ("pages in another language", 0),
])  # fmt: skip
def test_other_words_cost_one_question_and_then_the_person_decides(kind, opened):
    task = next(t for t in TASKS if t.kind == kind)
    says, forgets = (run_virtual(everyday(task, modes=modes)) for modes in (True, False))
    assert says.finished
    assert (forgets.questions, forgets.right, forgets.wrong, forgets.ended) == (
        2 + opened,
        opened,
        0,
        "asking",
    )
