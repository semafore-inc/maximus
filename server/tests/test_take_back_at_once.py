"""While somebody speaks, the device waits a moment with an edit. "No wait" has to reach it in that time.

The server itself sends no edit then, going by the role that the model names. The device knows the real one: what
was called a tab may be a button.
"""

import asyncio
import re

import pytest
from stage import m, play

ROW = 'click 300 300 tab "Add row"'
TEXT = 'type field "Message" "a long text"'
WAITS = 0.4  #: How long the device holds an edit while somebody speaks.


def heard(call):
    return " ".join(
        p for one in call.messages for p in one.parts if isinstance(p, str) and p.startswith("heard")
    )


def wrote(call):
    return "\n".join(one.text for one in call.messages if one.role == "assistant")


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


def speak(text, answer, *, per_word=0.15, first=0.1, typing=3.0, seconds=5, before=""):
    """``before`` is a whole sentence before that one."""
    ran, over = [], []

    async def scene(s):
        s.obey = False
        s.drops = False
        works, said = asyncio.create_task(device(s, ran, over, typing)), []
        if before:
            await s.say(before, utterance="u0", gap=1.0)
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
    if re.search(r"\b(?:no|wait|don't)\b", words):
        return "done" if "finished" in words else "wait"
    return ROW if re.search(r"table", words) else "wait"


@pytest.mark.parametrize("first", [0.05, 0.18, 0.3])
@pytest.mark.parametrize("per_word", [0.08, 0.15, 0.26])
@pytest.mark.parametrize(
    "text",
    [
        "add one row to the table no wait",
        "add one row to the table wait",
        "add one row to the table actually no",
        "add one row to the table don't",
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


def writes_once(call):
    """Types, and goes on with a step that the device holds, while the text is still being typed."""
    if "hello" not in heard(call):
        return "wait"
    if "type field" not in wrote(call):
        return TEXT
    return ROW if "table" in heard(call) and ROW not in wrote(call) else "wait"


@pytest.mark.parametrize("then", ["but do not", "no wait", "wait", "I really am sorry", "actually no"])
def test_a_text_that_is_being_typed_is_never_broken_off(then):
    """The rules may be wrong about a word. Half a text would be worse than a whole one."""
    ran, s = speak(
        f"then show the table {then}",
        writes_once,
        before="write hello to her please",
        per_word=0.3,
        typing=2.0,
    )
    assert ran[0] == ("type", True)
    assert any(step["from_partial"] for step in s.actions[1:])  # one that could be taken back
    assert "taken_back_at_once" not in s.session.counters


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
    "order",
    ["reply to Sam that the answer is no", "add a bus stop", "tell them to wait", "add one row no wait"],
)
@pytest.mark.parametrize("gap", [0.15, 1])
def test_no_word_alone_says_that_a_step_came_too_late(order, gap):
    async def scene(s):
        *_, last = order.split()
        await s.say(order.removesuffix(f" {last}"), final=False, gap=gap)
        await s.say(order)

    s = play(scene, then=lambda call: "done" if ROW in wrote(call) else ROW, seconds=3)
    assert [a["kind"] for a in s.actions] == ["click"]
    assert not any("already" in text for text in s.said)


def takes_back(status, answer):
    """A step from unfinished speech is taken back 0.2 s later. The device answers with ``status``."""

    async def scene(s):
        s.obey = s.drops = False
        await s.say("add one row to the table", final=False, gap=0.25)
        assert len(s.actions) == 1
        await s.say("add one row to the table no wait", final=False, gap=0.05)
        assert s.of(m.TASK)[-1]["rev"] == 2
        await asyncio.sleep(0.1)
        s.finish(s.actions[0]["id"], status)
        s.obey = True
        await asyncio.sleep(1)
        await s.say("add one row to the table no wait")

    return play(scene, then=answer, first=0.05, seconds=3)


def told(s):
    return [s.heard_by_model(n) for n in range(len(s.model.asked))]


def test_a_step_that_ran_all_the_same_is_not_called_unsent():
    """Otherwise the model clicks once more, and there are two rows."""

    def answer(call):
        text = "\n".join(one.text for one in call.messages[1:] if one.role != "assistant")
        return ROW if "table" in heard(call) and (ROW not in wrote(call) or "not sent" in text) else "wait"

    s = takes_back("done", answer)
    assert len(s.actions) == 1
    assert any("It may have run, so look first" in text for text in told(s))
    assert not any("not sent" in text for text in told(s))


def test_a_step_that_did_not_run_is_called_so_because_the_device_says_it():
    s = takes_back("cancelled", lambda call: "wait" if ROW in wrote(call) else ROW)
    assert any('not sent, because more was said: click "Add row"' in text for text in told(s))


@pytest.mark.parametrize(
    ("status", "said"), [("done", ['I had already clicked "Add row".']), ("cancelled", [])]
)
def test_the_person_hears_that_it_ran_only_if_it_did(status, said):
    def answer(call):
        return "done" if "finished" in heard(call) else "wait" if ROW in wrote(call) else ROW

    assert takes_back(status, answer).said == said


def test_steps_that_wait_in_the_server_are_not_lost_without_a_word():
    """The model wrote them, so it believes that they are on their way."""

    async def scene(s):
        s.obey = s.drops = False
        await s.say("add one row to the table", final=False, gap=0.25)
        assert s.session._gate.queue
        await s.say("add one row to the table no wait", final=False, gap=0.3)

    lines = f'{ROW}\nclick 500 900 button "Send"'
    s = play(scene, then=lambda call: "wait" if ROW in wrote(call) else lines, first=0.05, seconds=2)
    assert any('not sent, because more was said: click "Send"' in text for text in told(s))


@pytest.mark.parametrize("words", ["wait", "no wait", "no make it short"])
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
    blue = 'click 100 100 tab "Blue"'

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


@pytest.mark.parametrize("idle", [0, 30, 4000])
@pytest.mark.parametrize("first_ends", [0.1, 0.5, 3])
def test_a_step_that_is_still_running_is_waited_for(idle, first_ends):
    """The device needs a moment for its answer. Taking the other step back must not end the request."""

    async def scene(s):
        s.obey = s.drops = False
        await asyncio.sleep(idle)
        await s.say("open the view and add one row", final=False, gap=0.25)
        assert len(s.actions) == 2
        await s.say("open the view and add one row no wait", final=False, gap=0.05)
        s.finish(s.actions[1]["id"], "cancelled")
        await asyncio.sleep(first_ends)
        assert s.states[-1][0] == "working"
        s.finish(s.actions[0]["id"])
        s.obey = True
        await asyncio.sleep(1)
        await s.say("open the view and add one row no wait")

    def answer(call):
        view = 'click 100 100 tab "View"'
        return "done" if "finished" in heard(call) else "wait" if view in wrote(call) else f"{view}\n{ROW}"

    s = play(scene, then=answer, first=0.05, seconds=3)
    assert s.states[-1][0] == "done"
    assert not any("do not know" in text for text in s.said)
