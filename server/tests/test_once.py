"""A step that sends, pays, publishes or deletes for good runs once. After that, only the person lets it out again.

Whether a step is one of these is what the core says of the real control, so its name must not matter. The model here
is a bad one: it writes the step again for as long as its picture does not show the effect, whatever was said.
"""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.messages import parse_result
from maximus_server.models import ModelError

SENDEN = 'click 500 900 button "Senden"'
MORE = 'click 500 900 button "Load more"'
#: What changes without being the effect: nothing, the button, the whole window, something else.
CHANGES = [None, (440, 880, 120, 40), (0, 0, 1000, 1000), (700, 100, 200, 200)]


def pictures(call):
    return [part.data for one in call.messages for part in one.parts if hasattr(part, "data")]


def shows(call):
    return bool(pictures(call)) and pictures(call)[-1].startswith(b"sent")


def run(
    lines, scene, *, serious=True, change=None, effect=None, wants=None, sure=False, clock=False, seconds=40.0,
    spy=lambda words: None,
):  # fmt: skip
    """``wants`` is what the check says to: does the person want it once more?"""

    def check(call):
        asked = [one[4:] for one in call.messages[-1].text.splitlines() if one.startswith("___ ")]
        if asked == ["again"]:
            spy(call.messages[-1].text)
        if asked == ["again"] and wants is None:
            raise ModelError("gone")
        if asked == ["again"]:
            return f"{wants} again"
        return "\n".join(f"{'yes' if sure or shows(call) else 'unsure'} {one}" for one in asked)

    async def main(s):
        s.obey, done = False, 0
        loop = asyncio.get_running_loop()
        s.show(b"0", changed=(0, 0, 1000, 1000))
        s.type("do what I need")
        talk = asyncio.create_task(scene(s))
        for tick in range(int(seconds / 0.02)):
            if clock and tick % 25 == 0:
                s.show(b"tick %d" % tick, changed=(960, 0, 30, 10))
            for step in s.actions[done:]:
                done += 1
                is_serious = serious(step) if callable(serious) else serious
                s.finish(step["id"], picture=False, serious=is_serious)
                if change is not None:
                    loop.call_later(0.1, lambda n=done: s.show(b"early %d" % n, changed=change))
                if effect is not None:
                    loop.call_later(effect, lambda n=done: s.show(b"sent %d" % n, changed=(0, 0, 1000, 1000)))
            await asyncio.sleep(0.02)
        await talk

    answer = lines if callable(lines) else (lambda call: "done" if shows(call) else lines)
    return play(main, then=answer, then_check=check, sees=False)


async def nobody(s):
    pass


def after_the_question(*words, gap=0.5, final=True):
    async def scene(s):
        for _ in range(1000):
            if any(state == "asking" for state, _ in s.states):
                break
            await asyncio.sleep(0.05)
        for number, text in enumerate(words):
            await asyncio.sleep(gap)
            await s.say(text, utterance=f"answer{number}", final=final)

    return scene


def questions(s):
    return [text for text in s.said if text.endswith("?")]


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("effect", [None, 1.5, 2.5, 5, 20])
@pytest.mark.parametrize("clock", [False, True])
def test_it_runs_once_whatever_the_picture_shows_and_however_long_it_takes(change, effect, clock):
    s = run(SENDEN, nobody, change=change, effect=effect, clock=clock)
    assert len(s.actions) == 1
    assert len(questions(s)) == (effect in (None, 5, 20))


def test_the_person_gets_one_short_question():
    s = run(SENDEN, nobody)
    assert questions(s) == ['I clicked "Senden", but I can\'t see that it worked. Shall I do it again?']


@pytest.mark.parametrize("words", ["yes", "ja, nochmal", "sí, otra vez", "send it to Anna once more"])
def test_a_clear_yes_lets_it_out_once_more(words):
    s = run("mode do\n" + SENDEN, after_the_question(words), wants="yes")
    assert len(s.actions) == 2


@pytest.mark.parametrize("words", ["no, leave it", "nein, lass es", "um", "it is late today"])
@pytest.mark.parametrize("wants", ["no", "unsure", "nonsense"])
def test_anything_else_does_not(words, wants):
    s = run(SENDEN, after_the_question(words), wants=wants, change=CHANGES[3])
    assert len(s.actions) == 1
    assert len(questions(s)) == 1


def test_half_a_sentence_is_no_yes():
    s = run(SENDEN, after_the_question("yes and", final=False), wants="yes", seconds=8)
    assert len(s.actions) == 1


def test_one_yes_is_for_one_more_time():
    s = run(SENDEN, after_the_question("yes"), wants="yes", seconds=60)
    assert len(s.actions) == 2
    assert len(questions(s)) == 2


def test_the_person_can_ask_for_it_again_before_they_are_asked():
    async def scene(s):
        await asyncio.sleep(1)
        await s.say("send it again", utterance="more")

    assert len(run(SENDEN, scene, wants="yes", seconds=4).actions) == 2


def test_words_from_before_it_ran_do_not_count():
    async def scene(s):
        await s.say("send it, yes, send it", utterance="more")

    assert len(run(SENDEN, scene, wants="yes").actions) == 1


def test_a_check_that_breaks_is_no_yes():
    s = run(SENDEN, after_the_question("yes"), wants=None)
    assert len(s.actions) == 1


def in_turn(lines, **kwargs):
    """The model goes on with the next line as soon as the one before it has gone out."""
    out = []

    async def watch(s):
        out.append(s)

    def answer(call):
        done = len(out[0].actions) if out else 0
        return lines[done] if done < len(lines) else "done"

    return run(answer, watch, change=(0, 0, 1000, 1000), **kwargs)


def test_return_after_send_is_the_same_step():
    s = in_turn(['type field "Message" "hi Anna"', SENDEN, *["key enter"] * 20])
    assert len(s.actions) == 2


def test_return_is_another_step_once_the_click_is_seen_to_work():
    s = in_turn([SENDEN, "key enter"], sure=True)
    assert len(s.actions) == 2


def test_another_message_is_another_step():
    lines = [f'type field "Message" "hi {name}"' for name in ("Anna", "Bob")]
    s = in_turn([lines[0], SENDEN, lines[1], SENDEN])
    assert len(s.actions) == 4


def test_the_next_one_in_a_list_is_another_step_once_the_first_is_seen_to_work():
    s = in_turn([f'click 800 {y} button "Pay"' for y in (100, 300, 500)], sure=True)
    assert len(s.actions) == 3


def test_an_ordinary_step_goes_out_again_as_soon_as_a_new_picture_is_there():
    s = run(MORE, nobody, serious=False, change=CHANGES[1], seconds=2)
    assert len(s.actions) >= 3
    assert not questions(s)


def test_the_core_and_not_the_name_says_what_is_serious():
    s = run('click 500 900 button "Send"', nobody, serious=False, change=CHANGES[1], seconds=2)
    assert len(s.actions) >= 3


@pytest.mark.parametrize("name", ["Senden", "Bezahlen", "Transfer", "Add row", "→"])
@pytest.mark.parametrize("serious", [False, None])
@pytest.mark.parametrize("clock", [False, True])
@pytest.mark.parametrize("words", ["no, leave it", "nein, lass es"])
def test_after_a_no_a_dead_button_is_left_alone(name, serious, clock, words):
    """Whatever it is called, and whatever language the answer is in."""
    before = []

    async def scene(s):
        await after_the_question(words)(s)
        before.append(len(s.actions))

    s = run(f'click 500 900 button "{name}"', scene, serious=serious, clock=clock, wants="no", seconds=50)
    assert len(s.actions) == before[0] <= 3
    assert s.states[-1][0] != "working"


def test_after_a_yes_a_dead_button_is_tried_once_more():
    s = run(MORE, after_the_question("ja"), serious=False, wants="yes", seconds=30)
    assert len(s.actions) == 2


def test_an_ordinary_step_is_not_repeated_for_ever():
    s = run(MORE, nobody, serious=False, clock=True, seconds=50)
    assert len(s.actions) <= 8
    assert s.states[-1][0] != "working"


@pytest.mark.parametrize(("given", "found"), [(True, True), (False, False), ("yes", None), (1, None)])
def test_an_odd_field_counts_as_none(given, found):
    body = {"v": 1, "epoch": 1, "id": "a1", "status": "done", "serious": given}
    assert parse_result(body).serious is found
    assert m.Result(1, "a1", "done", None).serious is None
