"""After words whose end was lost, only words that ask for something let the work go on, in any language."""

import asyncio
import random
import unicodedata

import pytest
from stage import listens, play
from test_lost_ends import CLICK, CUT, break_off, fall_silent, lose_connection, lose_the_words, until_asked
from test_noise_after_a_cut import held_after

from maximus_server import messages as m
from maximus_server.asking import adds_nothing, asks_for_something
from maximus_server.joining import Part
from maximus_server.rules import may_limit, plain

CUTS = [lose_connection, lose_the_words, fall_silent]


def made_up_words(count, seed=7):
    """Words that nobody can have listed."""
    rng = random.Random(seed)
    sounds = ["bl", "k", "zr", "tr", "m", "sh", "v", "gn", "д", "ж", "ß", "ł"]
    vowels = ["a", "o", "u", "ä", "ø", "и", "ee"]
    return [
        "".join(rng.choice(sounds) + rng.choice(vowels) for _ in range(rng.randint(1, 4))) + rng.choice(["", ".", "!"])
        for _ in range(count)
    ]  # fmt: skip


NOTHING = [
    "Ähm.", "Euh.", "えーと", "嗯。", "Ha.", "Shh.", "Wow.", "Gracias.", "S.", "<noise>", "BLANK_AUDIO",
    "Thanks, everyone.", "Yes.", "Sure.", "Right.", "Good.", "K.", "Thank you so much for joining us.",
    "Yes, sure.", "Right, good.", "Euh, ben...", "Ähm, öh.", "네 감사합니다", "ありがとうございます", "谢谢大家",
    "哈哈哈哈哈", "そうですね", "ขอบคุณครับ", "<background noise>", "[SPEAKER_01]", "Wow, great!", "Go ahead.",
    "Yes, go on.", "Carry on.", "Continue.", "Да.", "Спасибо.", "Oh my god.", "All right then.", "you know",
    "Don't press anything.", "Do not send it.", "No, don't delete!", "Please don't touch anything.", "Never open that file.",
    "Don't change anything.", "Wait, don't close!", "Stop clicking the button!", "Quit doing that.", "Nobody press save",
    "Thank you all for coming today.", "ha ha ha", "blorp blorp blorp", "Blorp. Zrak. Mop.", "S. K. T.", "2", "uh-huh", "(laughs) yes",
    "You can't send that.", "Don‘t press anything.", "Donʼt press anything.", "Don´t press anything.", "Don`t press anything.",
    "I didn't ask you to open that.", "You cannot send that.",
]  # fmt: skip
ASKS = [
    "click general", "open the settings", "close", "Undo.", "save", "Yes, open the settings.",
    "thanks, now open the settings", "Einstellungen öffnen", "abre la configuración", "打开设置", "設定を開いて",
    "เปิดการตั้งค่า", "설정을 열어 줘", "открой настройки", "go ahead and click general now", "make it blue",
    "Go back.", "Go home.", "Please go to Safari.", "Go to youtube.com.", "Zoom in.", "Quit Safari.", "Thanks now show my inbox",
    "Don't save it, just close it.", "make it blue but don't send it", "Click the stop button.",
    "मेनू खोलो", "सेटिंग खोलो", "เปิดเมนู", "افتح القائمة", "फ़ाइल सहेजें", "the blue button", "Ähm, Einstellungen öffnen bitte.",
]  # fmt: skip


@pytest.mark.parametrize("text", ["मेनू खोलो", "เปิดเมนู", "ปิดหน้าต่างนี้", "مُدَرِّس", "חָתוּל", "é ö ñ", "한국어", "が"])
def test_marks_of_a_letter_stay_with_it(text):
    assert plain(f"  {text}!") == plain(text)
    assert len(plain(text).split()) == len(text.split())
    assert plain(text) == unicodedata.normalize("NFC", text)
    assert plain(unicodedata.normalize("NFD", text)) == plain(text)


def test_every_apostrophe_is_the_same():
    assert {plain(f"Don{mark}t") for mark in "'’‘ʼ´`′＇"} == {"don't"}


@pytest.mark.parametrize("text", [*NOTHING, *made_up_words(60)])
def test_these_ask_for_nothing(text):
    assert not asks_for_something(text)
    if may_limit(text):
        return  # such words are passed on
    assert adds_nothing("", text, final=True)
    assert adds_nothing(CUT, f"{CUT} {text}", final=True)


@pytest.mark.parametrize("text", ASKS)
def test_these_ask_for_something(text):
    assert asks_for_something(text)
    assert not adds_nothing("", text, final=True)
    assert not adds_nothing(CUT, f"{CUT} {text}", final=True)


@pytest.mark.parametrize(
    "text", ["stop", "no", "wait", "Hold on.", "don't", "but do not", "cancel", "never mind"]
)
def test_words_that_stop_are_passed_on_but_release_nothing(text):
    assert may_limit(text)
    assert not asks_for_something(text)
    assert not adds_nothing("", text, final=False)
    assert not adds_nothing(CUT, f"{CUT} {text}", final=False)


def test_what_was_typed_counts_unless_it_is_only_a_yes():
    assert asks_for_something("carry on with that", typed=True)
    assert asks_for_something("blorp", typed=True)
    assert not asks_for_something("yes", typed=True)
    assert not asks_for_something("ok thanks", typed=True)
    assert asks_for_something("undo", typed=True)


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("text", ["wait", "no", "Hold on.", "don't press anything", "not yet", "yes"])
def test_typed_words_that_only_stop_release_nothing(text, cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        s.before = len(s.actions)
        s.ask += 1
        s.session.typed(m.Typed(s.session.epoch, text, s.ask))

    s = play(scene, [], then=CLICK, first=0.2, seconds=60)
    assert len(s.actions) == s.before


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("name", ["u1", "u2"])
@pytest.mark.parametrize("track", ["words", "mic"])
@pytest.mark.parametrize(
    ("said", "more"),
    [(CUT, "No, stop!"), (CUT, "Never mind."), (CUT, "Stop!"), ("stop the timer and click save", "Stop!")],
)
def test_a_stop_at_the_end_of_the_cut_sentence_ends_the_work(said, more, name, track, cut):
    if track == "mic" and cut is not lose_connection:
        pytest.skip("the microphone reports these as a gap")

    async def scene(s):
        whole = f"{said}. {more}" if name == "u1" else more
        if track == "mic":
            s.session.control(m.Control(1, "asked", 1))
            s.session.spoken(Part("mic", 1, said, "gap"))
            await asyncio.sleep(1)
            s.before = len(s.actions)
            s.session.spoken(Part("mic", int(name[1]), whole, "final"))
        else:
            await s.say(said, final=False, gap=0.05)
            await cut(s, "u1")
            await asyncio.sleep(1)
            s.before = len(s.actions)
            await s.say(whole, utterance=name)
        await asyncio.sleep(1)
        s.task = s.session.task

    s = play(scene, [], then=listens(CLICK), first=0.2, seconds=30)
    assert s.task is None
    assert len(s.actions) == s.before


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("final", [False, True])
@pytest.mark.parametrize("name", ["u1", "u2"])
@pytest.mark.parametrize("text", [*NOTHING, *made_up_words(8, seed=3), "no", "Hold on."])
def test_they_release_nothing(text, name, final, cut):
    held_after(lambda s: s.say(text, utterance=name, final=final), cut)


@pytest.mark.parametrize("cut", ["gap", "lost"])
@pytest.mark.parametrize("state", ["live", "final", "gap", "lost"])
@pytest.mark.parametrize("text", ["Ähm.", "えーと", "Yes.", "Gracias.", *made_up_words(4, seed=5)])
def test_nor_from_the_microphone(text, state, cut):
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, CUT, cut))
        await asyncio.sleep(0.5)
        s.session.control(m.Control(1, "asked", 2))
        s.session.spoken(Part("mic", 2, text, state))

    s = play(scene, [], then=CLICK, first=0.1, seconds=60)
    assert s.actions == []


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize(
    "texts", [("Ähm.",), ("Yes.",), ("Blorp.",), ("嗯。",), ("Bl", "Blorp."), ("um", "Ähm.")]
)
def test_what_is_no_listed_noise_is_asked_about_under_its_own_number(texts, cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        s.before = len(s.events)
        await s.say(*texts, utterance="u2")
        await asyncio.sleep(1)
        s.asked = [d for _, topic, d in s.events[s.before :] if topic == m.TASK and d["ask"] == 2]
        s.told = [d for _, topic, d in s.events[s.before :] if topic == m.SAY]
        await until_asked(s)
        await s.say("open the settings please", utterance="u3")

    s = play(scene, [], then=CLICK, first=0.2, seconds=5)
    assert s.asked[-1]["state"] == "asking"
    assert "say it again" in s.told[-1]["text"]
    assert s.actions[-1]["ask"] == 3


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("text", ["close the window", "Einstellungen öffnen", "打开设置", "save"])
def test_a_request_lets_the_work_go_on(text, cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await until_asked(s)
        s.before = len(s.actions)
        await s.say(text, utterance="u2")

    s = play(scene, [], then=CLICK, first=0.2, seconds=4)
    assert len(s.actions) > s.before


def test_a_number_after_a_noise_that_ended_blank_gets_its_own_answer():
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await break_off(s)
        await s.say("um", utterance="u4", final=False, gap=0.02)
        s.session.heard(m.WordUpdate("u4", "", True))
        await asyncio.sleep(12.5)
        s.before = len(s.events)
        await s.say("go ahead and click general now", utterance="z9")

    s = play(scene, [], then=CLICK, first=0.2, seconds=6)
    late = [d for _, topic, d in s.events[s.before :] if topic == m.TASK and d["ask"] == 3]
    assert {d["state"] for d in late} - {"listening"}


# ---- Once the question has run out, the model does not know the cut sentence any more


@pytest.mark.parametrize("cut", CUTS)
def test_the_model_forgets_a_sentence_that_nobody_finished(cut):
    async def scene(s):
        await s.say("open the settings and click the purple general", final=False, gap=1)
        await cut(s, "u1")
        await asyncio.sleep(60)
        s.before = len(s.model.asked)
        await s.say("sort the list", utterance="u2")

    s = play(scene, ['say "The purple one?"\nwait'], then="wait", first=0.2, seconds=3)
    assert len(s.model.asked) > s.before
    known = " ".join(message.text for message in s.model.asked[-1].messages)
    assert "sort the list" in known
    assert "purple" not in known


@pytest.mark.parametrize("cut", CUTS)
def test_the_model_forgets_it_too_when_the_person_gives_up(cut):
    async def scene(s):
        await s.say("open the settings and click the purple general", final=False, gap=1)
        await cut(s, "u1")
        await asyncio.sleep(1)
        await s.say("never mind", utterance="u2")
        await asyncio.sleep(20)
        await s.say("sort the list", utterance="u3")

    s = play(scene, [], then="wait", first=0.2, seconds=3)
    known = " ".join(message.text for message in s.model.asked[-1].messages)
    assert "sort the list" in known
    assert "purple" not in known


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("texts", [("Never mind.",), ("cancel",), ("stop", "Stop."), ("no wait stop",)])
def test_giving_up_still_ends_the_work(texts, cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        s.before = len(s.actions)
        await s.say(*texts, utterance="u2")
        await asyncio.sleep(1)
        assert s.session.task is None

    s = play(scene, [], then=listens(CLICK), first=0.2, seconds=30)
    assert len(s.actions) == s.before


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("whole", [True, False])
@pytest.mark.parametrize("text", ["stop it", "Never mind.", "no wait stop"])
def test_a_stop_is_not_the_end_that_was_missing(text, whole, cut):
    """Nobody reads the half sentence as a request, not even a model that does not understand the stop."""

    def then(talk):
        return CLICK if any("general" in one.text for one in talk.messages) else "wait"

    async def scene(s):
        if whole:
            await s.say("sort the list by name", utterance="u0", gap=0.05)
            await asyncio.sleep(1)
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        s.before, s.asked = len(s.actions), len(s.model.asked)
        await s.say(text, utterance="u2")

    s = play(scene, [], then=then, first=0.2, seconds=30)
    assert len(s.actions) == s.before
    assert len(s.model.asked) > s.asked
    read = " ".join(one.text for one in s.model.asked[-1].messages)
    assert "general" not in read
    assert ("sort the list" in read) is whole


@pytest.mark.parametrize("track", ["mic", "words"])
@pytest.mark.parametrize("texts", [("Hold on.",), ("hold", "Hold on."), ("but do not",), ("Bl", "Blorp.")])
def test_words_that_ask_for_nothing_do_not_keep_the_cut_sentence_alive(texts, track):
    async def scene(s):
        hear = {
            "mic": lambda n, text, state: s.session.spoken(Part("mic", n, text, state)),
            "words": lambda n, text, state: s.session.heard(m.WordUpdate(f"u{n}", text, state == "final")),
        }[track]
        s.session.control(m.Control(1, "asked", 1))
        hear(1, "open the settings and click the purple general", "live")
        await asyncio.sleep(1)
        await break_off(s)
        s.session.control(m.Control(1, "asked", 2))
        s.before = len(s.events)
        for number, text in enumerate(texts, start=1):
            hear(2, text, "final" if number == len(texts) else "live")
            await asyncio.sleep(0.3)
        s.asked = [d for _, topic, d in s.events[s.before :] if topic == m.TASK]
        assert s.session._way_out.held
        await asyncio.sleep(60)
        assert s.session.task is None
        s.session.control(m.Control(1, "asked", 3))
        hear(3, "sort the list", "final")

    s = play(scene, [], then="wait", first=0.2, seconds=3)
    assert (s.asked[-1]["ask"], s.asked[-1]["state"]) == (2, "asking")
    known = " ".join(message.text for message in s.model.asked[-1].messages)
    assert "sort the list" in known
    assert "purple" not in known


@pytest.mark.parametrize("cut", CUTS)
def test_earlier_work_is_still_known_then(cut):
    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(1)
        await s.say("and then click the purple one", utterance="u2", final=False, gap=1)
        await cut(s, "u2")
        await asyncio.sleep(60)
        await s.say("make the title blue", utterance="u3")

    s = play(scene, ['click 5 5 button "Sort"\nwait'], then="wait", first=0.2, seconds=3)
    known = " ".join(message.text for message in s.model.asked[-1].messages)
    assert "purple" not in known
    assert all(words in known for words in ("sort the list", "make the title blue", "Sort"))


@pytest.mark.parametrize("text", ["\u2764\ufe0f", "\U0001f44d\U0001f3fd", "\u0301", " \u0e31 "])
def test_a_mark_without_a_letter_is_no_word(text):
    assert plain(text) == ""
    assert plain(f"ok {text} 1\ufe0f\u20e3") == "ok 1"
