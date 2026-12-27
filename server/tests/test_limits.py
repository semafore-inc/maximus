"""Words that may stop, limit or change the work hold every input step until the model has read them.

A word list may add caution. It never takes any away, and neither does a timer.
"""

import asyncio

import pytest
from stage import listens, play

from maximus_server import messages as m
from maximus_server.hearing import Relation, Transcript
from maximus_server.lines import parse_line
from maximus_server.models import ModelError
from maximus_server.refusals import forbidden
from maximus_server.rules import may_limit

BAR = 'click 500 300 button "Bar"\n'
SEND = 'click 5 5 button "Send"\n'
DELETE = 'click 5 5 button "Delete"\n'
UNHEARD = "I did not hear all of that. Please say it again."


def typed(stage, text, ask=None):
    stage.session.typed(m.Typed(stage.session.epoch, text, ask))


def tasks(stage):
    return [(t["state"], t["ask"]) for t in stage.of(m.TASK)]


def action(line):
    return parse_line(line).action


# ---- 1. No timer finishes a sentence


@pytest.mark.parametrize("words", ["delete the old drafts", "make it a bar chart"])
def test_words_that_just_stop_are_never_taken_for_finished(words):
    async def scene(s):
        await s.say(words, final=False)

    s = play(scene, then=DELETE + "done", seconds=300)
    assert s.labels == []
    assert s.said == [UNHEARD]
    assert "finished" not in " ".join(x.text for t in s.model.asked for x in t.messages if x.role == "user")
    assert not {"done", "ignored"} & {t[0] for t in tasks(s)}
    assert tasks(s)[-1][0] == "failed"  # its time is up


def test_a_lost_connection_does_not_finish_a_sentence():
    async def scene(s):
        await s.say("delete the old drafts", final=False)
        s.session.disconnected()
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()

    s = play(scene, then=DELETE + "done", seconds=20)
    assert s.labels == []
    assert s.said == [UNHEARD]


def test_device_words_after_the_silence_are_read_with_the_words_before_it():
    async def scene(s):
        await s.say("do not", final=False)
        await asyncio.sleep(16)
        await s.say("delete the files", utterance="u2")

    s = play(scene, then=DELETE + "done")
    assert s.labels == []
    assert any("do not delete the files" in talk.messages[-1].text for talk in s.model.asked)


def test_the_same_sentence_can_go_on_after_a_long_pause():
    async def scene(s):
        await s.say("make it a", final=False)
        await asyncio.sleep(14)
        await s.say("make it a bar chart")

    s = play(scene, then=lambda t: BAR + "done" if "bar chart" in t.messages[-1].text else "wait")
    assert s.labels == ["Bar"]
    assert tasks(s)[-1] == ("done", 1)


def test_nobody_releases_a_cut_no_by_waiting():
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.1)
        await s.say("wait don't", utterance="u2", final=False)

    s = play(scene, ["wait"], then=SEND + "done", seconds=400)
    assert s.labels == []


# ---- 2. Never side talk


@pytest.mark.parametrize(
    "words",
    [
        "wait don't send it give me a second",
        "hey Sam stop",
        "Hey Sam, don't send it",
        "no one sec",
        "cancel that, give me a minute",
        "never mind, I'm on a call",
        "Okay Anna can we not send that",
    ],
)
@pytest.mark.parametrize("final", [True, False])
def test_words_that_may_limit_the_work_are_never_side_talk(words, final):
    heard = Transcript()
    heard.update(m.WordUpdate("u1", "send it to Bob", True), active=False)
    assert heard.update(m.WordUpdate("u2", words, final), active=True).relation is not Relation.ASIDE


def test_side_talk_that_goes_on_with_a_no_is_heard():
    async def scene(s):
        await s.say("send it to Bob")
        await s.say("Hey Sam", "Hey Sam can you wait", "Hey Sam can you wait don't send it", utterance="u2")

    s = play(scene, first=2.0, then=SEND + "done", seconds=20)
    assert s.labels == []


def test_a_step_waits_for_the_model_even_when_a_side_talk_phrase_follows():
    async def scene(s):
        await s.say("send it to Bob")
        await s.say("wait don't send it give me a second", utterance="u2")

    s = play(scene, first=0.5, then=SEND + "done", seconds=20)
    assert s.labels == []


# ---- 5. The step that is being written


@pytest.mark.parametrize(
    "words",
    [
        "please stop",
        "stop please",
        "hold on",
        "hang on",
        "wait",
        "hold it",
        "cancel",
        "ok stop now",
        "no",
        "not yet",
        "leave it",
        "pause",
        "one moment",
        "whoa",
        "only the first one",
        "that's enough",
    ],
)
@pytest.mark.parametrize("final", [True, False])
def test_a_limiting_word_holds_the_step_that_is_being_written(words, final):
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.5)  # the model is about to write its step
        s.session.heard(m.WordUpdate("u2", words, final))
        await asyncio.sleep(5)  # no timer releases it, even if the model reads nothing
        s.before = list(s.labels)

    s = play(scene, [BAR + "done"], first=1.0, then="wait", seconds=1)
    assert s.before == []


def test_the_model_can_go_on_once_it_has_read_the_words():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.5)
        await s.say("only the first one", utterance="u2")

    s = play(scene, [BAR + "done"], first=1.0, then=BAR + "done", seconds=20)
    assert s.labels == ["Bar"]
    assert tasks(s)[-1][0] == "done"


@pytest.mark.parametrize(
    "words", ["please stop", "ok stop", "stop now please", "Maximus, stop", "please cancel"]
)
def test_a_polite_stop_ends_the_work(words):
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say(words, utterance="u2")

    s = play(scene, first=2.0, then=listens(BAR + "done"))
    assert s.labels == []
    assert s.session.task is None


# ---- 6. Refusals


@pytest.mark.parametrize(
    "said",
    [
        "don't click delete",
        "do not under any circumstances delete it",
        "don't let it delete anything",
        "delete it. don't delete it",
        "never ever press delete",
        "you can't delete that",
        "don't, um, delete it",
        "I don't want you to delete it",
        "please avoid deleting it",
        "stop deleting things",
        "send it but don't delete it",
        "don't send or delete it",
        "don't close it and delete it",
    ],
)
def test_a_refusal_covers_every_risky_verb_in_its_clause(said):
    assert forbidden(action('click 5 5 button "Delete"'), said)


@pytest.mark.parametrize(
    "said",
    [
        "delete it",
        "never mind that, delete it",
        "don't save it. delete it",
        "delete it without saving",
        "don't delete it. yes, delete it",
        "delete the red one but don't delete the blue one",
    ],
)
def test_what_was_asked_for_is_not_refused(said):
    assert not forbidden(action('click 5 5 button "Delete"'), said)


@pytest.mark.parametrize("line", ["key enter", 'type field "To" "hello\\n"', "key cmd+enter"])
def test_not_sending_covers_the_keys_that_send(line):
    assert forbidden(action(line), "write hello but don't send it")


def test_caution_words():
    assert all(map(may_limit, ("don't", "wait", "please stop", "no", "hold on", "only this", "unless")))
    assert not any(map(may_limit, ("make it a bar chart", "open notes and type hello", "")))


# ---- 7. The person's no


@pytest.mark.parametrize("status", ["denied", "refused"])
@pytest.mark.parametrize("trick", ['change "Send the message"', 'title "Send"', 'say "Sending"'])
def test_the_model_cannot_erase_a_no(status, trick):
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status=status)

    s = play(scene, [SEND + "done", trick, SEND + "done"], then=SEND + "done", then_check="unsure goal",
             obey=False, seconds=30)  # fmt: skip
    assert s.labels == ["Send"]
    assert tasks(s)[-1][0] == "failed"


@pytest.mark.parametrize(
    ("words", "again"), [("yes send it now", 2), ("what a day", 1), ("no don't send it", 1)]
)
def test_only_the_persons_new_words_clear_a_no(words, again):
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="denied")
        await s.say(words, utterance="u2")

    s = play(scene, then=SEND + "done", obey=False, seconds=30)
    assert s.labels == ["Send"] * again


# ---- 3. Done needs proof


def test_done_without_a_step_is_checked_on_the_current_picture():
    async def scene(s):
        await s.say("send it to Bob")

    s = play(scene, then='done "Sent."', then_check="no goal", seconds=30)
    assert "Sent." not in s.said
    assert tasks(s)[-1][0] == "failed"
    assert s.check_model.asked


def test_an_answer_can_be_done_without_a_step():
    async def scene(s):
        await s.say("what is this button for")

    s = play(scene, then='say "It saves the file."\ndone', then_check="yes goal")
    assert s.said[0] == "It saves the file."
    assert tasks(s)[-1][0] == "done"
    assert "It saves the file." in s.check_model.asked[0].messages[-1].text


@pytest.mark.parametrize("bad", ['click 5 5 button "Delete"', 'click five button "Bar"'])
def test_done_does_not_count_when_a_step_of_the_same_answer_was_not_sent(bad):
    async def scene(s):
        await s.say("make it a bar chart, don't delete anything")

    s = play(scene, then=BAR + bad + '\ndone "Finished."', seconds=60)
    assert "Finished." not in s.said
    assert "done" not in [state for state, *_ in tasks(s)]


def test_done_does_not_count_when_words_overtook_a_step_of_the_same_answer():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.5)
        await s.say("only the first one", utterance="u2")

    s = play(scene, [BAR + 'done "Finished."'], first=1.0, then="wait", seconds=60)
    assert "Finished." not in s.said
    assert tasks(s)[-1][0] == "asking"


@pytest.mark.parametrize("status", ["denied", "refused", "stale", "failed", "cancelled"])
def test_done_needs_a_step_that_ran_or_the_current_picture(status):
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status=status)

    s = play(
        scene, [SEND + 'done "Sent."'], then='done "Sent."', then_check="unsure goal", obey=False, seconds=60
    )
    assert "Sent." not in s.said
    assert tasks(s)[-1][0] == "failed"


# ---- A checker that is no help


NOBODY_KNOWS = 'I clicked "Bar". I cannot tell whether that worked, so please check.'


@pytest.mark.parametrize(("steps", "end"), [("", "failed"), (BAR, "done")])
def test_a_checker_that_never_answers_ends_without_a_claim(steps, end):
    async def scene(s):
        async def never(*_args, **_options):
            await asyncio.Event().wait()

        s.session._checker.check = s.session._checker.look = never
        await s.say("make it a bar chart")

    s = play(scene, then=steps + "done", seconds=60)
    assert tasks(s)[-1][0] == end
    assert s.said == [NOBODY_KNOWS if steps else "I could not check whether it worked. Please have a look."]
    at = next(t for t, topic, e in s.events if topic == m.TASK and e["state"] == end)
    assert at < 25


def test_a_check_that_never_starts_ends_without_a_claim():
    async def scene(s):
        s.runtime.start_check = lambda _turn: None
        await s.say("make it a bar chart")

    s = play(scene, then=BAR + "done", seconds=60)
    assert tasks(s)[-1][0] == "done"
    assert s.said == [NOBODY_KNOWS]


# ---- 8. Side talk that is noticed one word late


@pytest.mark.parametrize("slow", [0.05, 0.4, 0.9])
@pytest.mark.parametrize("between", [0.1, 0.4, 0.8, 1.5])
def test_side_talk_noticed_late_never_leaves_the_request_open(slow, between):
    for start in range(0, 40):

        async def scene(s, start=start):
            typed(s, "make it a bar chart", 1)
            await asyncio.sleep(start * 0.1)
            s.session.control(m.Control(1, "asked", 2))
            s.session.heard(m.WordUpdate("u2", "Hey", False))
            await asyncio.sleep(between)
            s.session.heard(m.WordUpdate("u2", "Hey Sam", False))
            await asyncio.sleep(0.2)
            s.session.heard(m.WordUpdate("u2", "Hey Sam", True))

        def model(talk):
            text = talk.messages[-1].text
            return BAR + "done" if "typed" in text else "wait" if "still speaking" in text else "done"

        s = play(scene, then=model, first=slow, seconds=25)
        assert s.session.task is None, start
        ends = [t for t in tasks(s) if t[0] in ("done", "failed")]
        assert ends[-1][0] == "done", start


# ---- The same rule in less common places


def test_a_step_that_waits_is_dropped_when_the_answer_to_the_newer_words_is_lost():
    """The model was given "only drafts", but its answer never came. That is not the same as having agreed."""

    async def scene(s):
        await s.say("clean up the old mails", final=False)
        await asyncio.sleep(1)
        await s.say("clean up the old mails only drafts", final=False)
        await asyncio.sleep(1.4)
        await s.say("clean up the old mails only drafts")

    answers = [DELETE + "done", ModelError("gone"), ModelError("gone")]
    s = play(scene, answers, first=0.3, then="wait", seconds=20)
    assert s.labels == []


@pytest.mark.parametrize("words", ["um the blue", "wait not"])
def test_work_never_goes_on_by_itself_after_words_were_cut_off(words):
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.05)
        await s.say(words, utterance="u2", final=False)

    def model(talk):
        return "wait" if "still" in talk.messages[-1].text else BAR + "done"

    s = play(scene, ["wait"], first=2.0, then=model, seconds=100)
    assert s.labels == []
    assert s.states[-1][0] == "asking"


def test_the_persons_next_words_let_the_work_go_on():
    async def scene(s):
        await s.say("make it a bar chart")
        await s.say("wait not", utterance="u2", final=False)
        await asyncio.sleep(100)
        assert s.labels == []
        await s.say("go ahead and draw the chart", utterance="u3")

    def model(talk):
        return BAR + "done" if "draw the chart" in talk.messages[-1].text else "wait"

    s = play(scene, first=2.0, then=model, seconds=20)
    assert s.labels == ["Bar"]


def test_a_no_that_the_model_ignored_still_counts():
    async def scene(s):
        typed(s, "send it to Bob", 1)
        s.ask = 1
        await s.say("Hey Sam, don't send it", utterance="u2")

    s = play(scene, ["ignore"], first=0.5, then=SEND + "done", seconds=30)
    assert s.labels == []


def test_another_way_to_do_a_refused_step_is_refused_too():
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="denied")

    s = play(scene, [SEND + "done"], then="key cmd+enter\ndone", then_check="no goal", obey=False, seconds=30)
    assert s.labels == ["Send"]


def test_what_was_being_said_during_a_no_does_not_take_it_back():
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.3)
        await s.say("yes and", utterance="u2", final=False)
        s.finish(s.actions[0]["id"], status="denied")
        await s.say("yes and then send the other one", utterance="u2")

    s = play(scene, then=SEND + "done", then_check="no goal", obey=False, seconds=30)
    assert s.labels == ["Send"]


def test_side_talk_that_turns_out_to_be_for_us_gets_its_number_back():
    async def scene(s):
        typed(s, "make it a bar chart", 1)
        s.ask = 1
        await s.say("Hey Sam", "Hey Sam no wait", "Hey Sam no wait make it blue", utterance="u2")

    def model(talk):
        return 'click 5 5 button "Blue"\ndone' if "blue" in talk.messages[-1].text else "wait"

    s = play(scene, then=model)
    assert s.labels == ["Blue"]
    assert tasks(s)[-1] == ("done", 2)


def test_word_times_are_kept_when_words_are_joined():
    async def scene(s):
        await s.say("please open", final=False)
        await asyncio.sleep(14)
        s.session.heard(m.WordUpdate("u2", "this", False, (m.Word("this", 1.0),)))
        await asyncio.sleep(0.2)
        s.words = s.session._transcript.get("u1").words

    s = play(scene)
    assert [w.text for w in s.words] == ["this"]


def test_the_checker_may_be_silent_once():
    silent = [True]

    async def scene(s):
        ask = s.session._checker.check

        async def check(*args, **more):
            if silent:
                silent.clear()
                await asyncio.Event().wait()
            return await ask(*args)

        s.session._checker.check = check
        await s.say("make it a bar chart")

    s = play(scene, [BAR + "done"], then="done", seconds=60)
    assert tasks(s)[-1][0] == "done"


def test_a_checker_that_breaks_ends_without_a_claim(caplog):
    async def scene(s):
        async def broken(*_args, **_kwargs):
            raise ValueError("private words")

        s.session._checker.check = s.session._checker.look = broken
        typed(s, "make it a bar chart", 1)

    s = play(scene, then=BAR + "done", seconds=120)
    assert tasks(s)[-1] == ("done", 1)
    assert s.said == [NOBODY_KNOWS]
    assert "private words" not in caplog.text
