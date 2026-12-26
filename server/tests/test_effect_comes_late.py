"""The first picture after a step may be from before the program reacts. It proves nothing, so nothing ends with it."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.runtime import Options

SEND = 'click 700 700 button "Send"'
BEFORE, CLOCK, SENT = b"before", b"before, a minute later", b"sent"
CORNER = (960, 0, 40, 20)  #: Where the clock is.
CHECKS = {
    "no": 'no a1 "nothing changed"\nno goal "not sent"',
    "unsure": "unsure a1\nunsure goal",
    "silent": "",
}
MODELS = {
    "repeats": f'{SEND}\ndone "Sent."',
    "finishes": 'done "Sent."',
    "waits": "wait",
    "fails": 'fail "It did not work."',
}


def send(model, check, *, first=CLOCK, shows=0.6, seconds=20):
    """The device sends ``first`` right after the step, and a picture with the effect ``shows`` seconds later."""

    async def scene(s):
        s.obey = False
        answer, look = s.model.stream, s.check_model.stream

        def sees():
            return s.session.frames.latest.data == SENT

        def told(plain, seen, otherwise):
            def stream(conversation, *, max_tokens):
                source = s.model if plain is answer else s.check_model
                source._then = seen if sees() else otherwise
                return plain(conversation, max_tokens=max_tokens)

            return stream

        s.show(BEFORE)
        s.type("send it")
        await asyncio.sleep(0.3)
        s.model.stream = told(answer, 'done "Sent."', MODELS[model])
        s.check_model.stream = told(look, "yes a1\nyes goal", CHECKS[check])
        s.finish(s.actions[0]["id"], picture=False)
        s.ended = asyncio.get_running_loop().time()
        await asyncio.sleep(0.05)
        s.show(first, changed=CORNER)
        if shows is not None:
            await asyncio.sleep(shows)
            s.show(SENT)

    return play(scene, [SEND], seconds=seconds)


def ends(s):
    return [
        (at - s.ended, d["state"])
        for at, t, d in s.events
        if t == m.TASK and d["state"] in ("done", "failed")
    ]


@pytest.mark.parametrize("first", [BEFORE, CLOCK], ids=["the same picture", "a picture with another change"])
@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("model", MODELS)
def test_a_picture_from_before_the_effect_is_not_the_last_word(model, check, first):
    s = send(model, check, first=first)
    assert [state for _, state in ends(s)] == ["done"]
    assert s.said == ["Sent."]
    assert s.labels == ["Send"]


@pytest.mark.parametrize("model", [name for name in MODELS if name != "repeats"])
def test_a_step_that_may_have_worked_does_not_end_before_its_time(model):
    s = send(model, "unsure", shows=None)
    assert ends(s)[0][0] >= Options().proof - 0.01
    assert ends(s)[0][0] < Options().proof + 2
    assert s.labels == ["Send"]


def test_the_same_step_does_not_go_out_again_before_its_time():
    s = send("repeats", "no", shows=None)
    sent = [at - s.ended for at, topic, _ in s.events if topic == m.ACTION]
    assert all(at >= Options().proof - 0.01 for at in sent[1:])


@pytest.mark.parametrize("model", ["finishes", "waits"])
@pytest.mark.parametrize("check", ["unsure", "silent"])
def test_a_step_that_nobody_can_judge_is_not_called_failed(model, check):
    s = send(model, check, shows=None, seconds=60)
    assert [state for _, state in ends(s)] == ["done"]
    assert s.said == ['I clicked "Send". I cannot tell whether that worked, so please check.']


def test_a_step_that_had_time_and_did_not_work_has_failed():
    s = send("finishes", "no", shows=None)
    assert [state for _, state in ends(s)] == ["failed"]
    assert s.said == ["I could not confirm that it worked. Please have a look."]


def test_the_model_may_still_give_up_later():
    s = send("fails", "no", shows=None)
    assert [state for _, state in ends(s)] == ["failed"]
    assert s.said == ["It did not work."]


def test_waiting_for_the_effect_asks_little():
    """Not again and again about the same picture."""
    s = send("waits", "no", shows=None)
    assert len(s.model.asked) <= 7
    assert len(s.check_model.asked) <= 3


def test_new_words_do_not_wait_for_the_effect():
    async def scene(s):
        s.obey = False
        s.show(BEFORE)
        s.type("send it")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], picture=False)
        s.show(CLOCK)
        await asyncio.sleep(0.5)
        s.asked = len(s.model.asked)
        s.type("and open the mail")
        await asyncio.sleep(0.2)
        assert "and open the mail" in s.heard_by_model()
        assert len(s.model.asked) > s.asked

    play(scene, [SEND], then_check="unsure a1\nunsure goal", seconds=1)


def test_a_step_that_is_seen_to_work_costs_no_time():
    """The check says yes to the step, so a "no" to the whole request counts at once."""

    async def scene(s):
        s.obey = False
        s.show(BEFORE)
        s.type("send it and open the mail")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"])
        await asyncio.sleep(0.6)
        assert [a["kind"] for a in s.actions] == ["click", "open_app"]

    play(scene, [SEND, 'done "Sent."', 'open "Mail"'], ["yes a1", "yes a1\nno goal"],
         then_check="yes a1\nno goal", seconds=0.5)  # fmt: skip


def finish_all(s, *ends):
    for step, status in zip(list(s.actions), ends, strict=True):
        s.finish(step["id"], status, picture=False)


def with_ends(words, answers, ends, *, then, check="unsure a1\nunsure goal", seconds=20, slow_check=0.05):
    """The steps of the first answer end as ``ends`` say, and then a picture comes that shows nothing of it."""

    async def scene(s):
        s.obey = False
        s.check_model._first = slow_check
        s.show(BEFORE)
        s.type(words)
        await asyncio.sleep(0.3)
        finish_all(s, *ends)
        s.ended = asyncio.get_running_loop().time()
        await asyncio.sleep(0.05)
        s.show(CLOCK, changed=CORNER)

    return play(scene, answers, then=then, then_check=check, seconds=seconds)


def test_a_no_of_the_person_ends_the_request_without_a_wait():
    """The last step did nothing, so there is nothing to wait for."""
    s = with_ends("copy and send it", [f"key cmd+c\n{SEND}"], ["done", "denied"], then='fail "Not sent."')
    assert s.said == ["Not sent."]
    assert ends(s)[0][0] < 1


def test_a_scroll_is_nothing_to_look_after():
    s = with_ends("find Bob", ["scroll 500 500 0 100"], ["done"], then="wait")
    assert [state for _, state in ends(s)] == ["failed"]
    assert s.said == ["I could not work out the next step."]


def test_a_key_may_be_pressed_again_at_once():
    s = with_ends("next slide, and the next", ["key right"], ["done"], then="key right", seconds=0.5)
    assert len(s.actions) == 2


@pytest.mark.parametrize("model", ["wait", 'done "Sent."', SEND])
def test_nothing_ends_while_somebody_speaks(model):
    async def scene(s):
        s.obey = False
        s.show(BEFORE)
        s.type("send it")
        await asyncio.sleep(0.3)
        finish_all(s, "done")
        await asyncio.sleep(0.05)
        s.show(CLOCK)
        for n in range(1, 12):
            await s.say(" ".join(["and"] + ["then"] * n), utterance="u2", final=False, gap=0.6)
        assert not {"done", "failed"} & {state for state, _ in s.states}

    play(scene, [SEND], then=model, then_check="unsure a1\nunsure goal", seconds=0)


@pytest.mark.parametrize("model", MODELS)
def test_a_check_that_is_slower_than_the_model(model):
    s = with_ends("send it", [SEND], ["done"], then=MODELS[model], seconds=2.5, slow_check=1.5)
    assert ends(s) == []
    assert s.labels == ["Send"]


def test_what_the_model_gave_up_for_is_still_the_reason_after_the_sentence():
    async def scene(s):
        await s.say("make it a bar chart", final=False, gap=6)
        assert not {"done", "failed"} & {state for state, _ in s.states}
        await s.say("make it a bar chart")

    bar = 'click 500 300 button "Bar"'
    s = play(scene, [bar], then='fail "I see no chart."', then_check="unsure a1\nunsure goal")
    assert s.states[-1][0] == "failed"
    assert s.said == ["I see no chart."]
