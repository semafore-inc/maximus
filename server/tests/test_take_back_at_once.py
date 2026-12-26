"""While somebody speaks, the device waits a moment with an edit. "No wait" has to reach it in that time."""

import asyncio
import re

import pytest
from stage import m, play

from maximus_server.caution import halts_elsewhere, refuses, warns

ROW = 'click 300 300 button "Add row"'
WAITS = 0.4  #: How long the device holds an edit while somebody speaks.


def heard(call):
    return " ".join(
        p for one in call.messages for p in one.parts if isinstance(p, str) and p.startswith("heard")
    )


async def device(s, ran, over, typing):
    """Like the core: one step after another, each dropped by a higher ``rev`` until it has begun."""
    done = 0

    def rev():
        return max([1, *(task["rev"] for task in s.of(m.TASK))])

    while True:
        await asyncio.sleep(0.01)
        for step in s.actions[done:]:
            done += 1
            for _ in range(round(WAITS / 0.01)):
                if over or rev() > step["rev"]:
                    break
                await asyncio.sleep(0.01)
            if rev() > step["rev"]:
                s.session.result(m.Result(s.session.epoch, step["id"], "cancelled", s.shown, "old_rev"))
                continue
            took = typing if step["kind"] == "type" else 0.1
            while took > 0 and rev() <= step["rev"]:
                await asyncio.sleep(0.05)
                took -= 0.05
            ran.append((step["kind"], took <= 0))
            s.finish(step["id"], "done" if took <= 0 else "cancelled")


def speak(text, answer, *, per_word=0.15, first=0.1, typing=3.0, seconds=5):
    ran, over = [], []

    async def scene(s):
        s.obey = False
        s.drops = False
        works, said = asyncio.create_task(device(s, ran, over, typing)), []
        for word in text.split():
            said.append(word)
            await s.say(" ".join(said), final=False, gap=per_word)
        await asyncio.sleep(0.3)
        over.append(True)
        await s.say(" ".join(said))
        await asyncio.sleep(seconds)
        works.cancel()

    return ran, play(scene, then=answer, first=first, seconds=1)


def adds_a_row(call):
    words = heard(call)
    if re.search(r"\b(?:no|wait|nein|warte|non|attends)\b", words):
        return "done" if "finished" in words else "wait"
    return ROW if re.search(r"tab(?:le|elle|la)", words) else "wait"


@pytest.mark.parametrize("first", [0.05, 0.18, 0.3])
@pytest.mark.parametrize("per_word", [0.08, 0.15, 0.26])
@pytest.mark.parametrize(
    "text",
    [
        "add one row to the table no wait",
        "eine zeile in die tabelle nein warte",
        "una fila en la tabla no espera",
        "une ligne dans la table non attends",
    ],
)
def test_a_step_that_the_device_still_holds_does_not_run(text, per_word, first):
    ran, s = speak(text, adds_a_row, per_word=per_word, first=first)
    assert ran == []
    assert s.states[-1][0] in ("done", "ignored")


def test_a_step_that_is_still_wanted_runs_after_the_model_has_read_the_words():
    def answer(call):
        ran = any("Add row" in p for p in call.messages[-1].parts if isinstance(p, str) and " done" in p)
        return "done" if ran else ROW if "table" in heard(call) else "wait"

    ran, s = speak("add one row to the table no rush with it at all", answer)
    assert ran == [("click", True)]
    assert any(
        "not sent, because more was said: click" in s.heard_by_model(n) for n in range(len(s.model.at))
    )


def types(call):
    words = heard(call)
    return 'type field "Message" "a long text"' if "hello" in words and "type " not in words else "wait"


@pytest.mark.parametrize(("then", "whole"), [("but do not", True), ("nein warte", False), ("wait", False)])
def test_a_text_under_way_is_broken_off_by_a_wait_and_not_by_every_careful_word(then, whole):
    def answer(call):
        wrote = any("type field" in one.text for one in call.messages if one.role == "assistant")
        return "wait" if wrote or "hello" not in heard(call) else 'type field "Message" "a long text"'

    ran, _ = speak(f"write hello to her please my dear friend {then}", answer, per_word=0.3)
    assert ran == [("type", whole)]


@pytest.mark.parametrize(
    "more", ["and a column next to it", "but let me read it before", "only one and just there"]
)
def test_harmless_words_take_nothing_back(more):
    def answer(call):
        return ROW if "table" in heard(call) and ROW not in "".join(o.text for o in call.messages) else "wait"

    ran, s = speak(f"add one row to the table {more}", answer)
    assert ran == [("click", True)]
    assert "taken_back_at_once" not in s.session.counters


@pytest.mark.parametrize(
    "text", ["nein", "warte mal", "non", "espera", "нет", "待って", "等一下", "रुको", "잠깐만"]
)
def test_a_wait_in_other_languages(text):
    assert halts_elsewhere(text)
    assert not halts_elsewhere(f"{text} a", text)  # known already


@pytest.mark.parametrize("text", ["ich will das nicht", "ne le fais pas", "don't", "不要"])
def test_careful_words(text):
    assert warns(text)
    assert refuses(text)
    assert not halts_elsewhere(text)


@pytest.mark.parametrize(
    "text", ["停车场", "für die tabelle", "para la tabla", "add a row", "the parking lot"]
)
def test_words_that_mean_no_harm(text):
    assert not warns(text)


@pytest.mark.parametrize("own_sentence", [True, False])
@pytest.mark.parametrize("tail", ["no wait", "nein warte", "wait", "待って"])
def test_a_wait_that_comes_too_late_is_answered(tail, own_sentence):
    """The model may end without a word. The person has to hear that the step had run."""

    async def scene(s):
        # In a sentence of its own it has to come before the request is over.
        await s.say("add one row to the table", final=own_sentence, gap=0.15 if own_sentence else 1)
        if own_sentence:
            await s.say(tail, utterance="u2")
        else:
            await s.say(f"add one row to the table {tail}")

    def answer(call):
        wrote = any(ROW in one.text for one in call.messages if one.role == "assistant")
        return "done" if wrote else ROW if "table" in heard(call) else "wait"

    s = play(scene, then=answer, seconds=2)
    assert s.said == ['I had already clicked "Add row".']


def test_other_words_after_the_no_need_no_such_answer():
    async def scene(s):
        await s.say("add one row to the table", gap=1)
        await s.say("no rush", utterance="u2")

    s = play(scene, [ROW], then="done", seconds=2)
    assert s.said == []


@pytest.mark.parametrize("words", ["wait", "nein warte", "no make it short"])
def test_the_device_is_told_in_a_state_in_which_it_drops_steps(words):
    """With ``listening``, a higher ``rev`` stops nothing. The model may have said "wait" since the step went out."""

    async def scene(s):
        s.obey = s.drops = False
        await s.say("write hello to her", gap=0.5)
        await s.say("and then", utterance="u2", final=False, gap=0.5)
        await s.say(f"and then {words}", utterance="u2", gap=0.2)

    def answer(call):
        wrote = any("type field" in one.text for one in call.messages if one.role == "assistant")
        return "wait" if wrote else 'type field "Message" "a long text"'

    s = play(scene, then=answer, first=0.1, seconds=1)
    assert s.of(m.TASK)[-1]["rev"] > 1
    assert next(task["state"] for task in s.of(m.TASK) if task["rev"] > 1) == "working"


def test_a_no_about_something_else_leaves_the_step_wanted():
    """The model knows from its rules what "not sent" means. Nothing else tells it to write the step again."""
    blue = 'click 100 100 button "Blue"'

    def answer(call):
        sent = ""
        for one in call.messages[1:]:
            if one.role == "assistant":
                sent += one.text
            elif any(p.startswith("not sent") for p in one.text.splitlines()):
                sent = ""
        return blue if "blue" in heard(call) and blue not in sent else "wait"

    ran, _ = speak("make it blue but don't delete the chart", answer)
    assert ran == [("click", True)]


def test_a_text_that_was_broken_off_is_not_called_unsent():
    """Half of it is there. If the model took it for unsent, it would write all of it again."""

    def answer(call):
        wrote = any("type field" in one.text for one in call.messages if one.role == "assistant")
        return "wait" if wrote or "hello" not in heard(call) else 'type field "Message" "a long text"'

    _, s = speak("write hello to her please my dear friend wait", answer, per_word=0.3)
    told = [s.heard_by_model(n) for n in range(len(s.model.asked))]
    assert any("broken off, because more was said: type" in text for text in told)
    assert not any("not sent" in text for text in told)
