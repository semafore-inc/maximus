"""A "no" without a verb, a "no" that names a key or a control, and work that the person gave up."""

import asyncio

import pytest
from stage import listens, play

from maximus_server import messages as m
from maximus_server.joining import Part
from maximus_server.refusals import Said, still_refused

SEND = 'click 5 5 button "Send"\n'
BAR = 'click 500 300 button "Bar"\n'
NEXT = 'click 5 5 button "Next"\n'


def number(s, ask):
    s.session.control(m.Control(s.session.epoch, "asked", ask))
    s.ask = ask


# ---- A no without a verb


@pytest.mark.parametrize(
    "answer",
    [
        "no",
        "no thanks",
        "nope",
        "not yet",
        "please don't",
        "don't",
        "rather not",
        "I'd rather you didn't",
        "nah",
    ],
)
def test_a_plain_no_refuses_what_the_question_offered(answer):
    async def scene(s):
        await s.say("write a mail to Bob and send it")
        await asyncio.sleep(1)
        await s.say(answer, utterance="u2")

    assert play(scene, ['ask "Shall I send it?"'], then=SEND + "done", seconds=15).labels == []


@pytest.mark.parametrize("answer", ["no problem", "why not", "yes", "sure send it"])
def test_these_answers_are_no_refusal(answer):
    async def scene(s):
        await s.say("write a mail to Bob and send it")
        await asyncio.sleep(1)
        await s.say(answer, utterance="u2")

    assert play(scene, ['ask "Shall I send it?"'], then=SEND + "done", seconds=15).labels == ["Send"]


def test_the_no_to_a_question_also_counts_in_the_next_request():
    async def scene(s):
        await s.say("write to Bob")
        await asyncio.sleep(1)
        await s.say("no", utterance="u2")
        await asyncio.sleep(4)
        await s.say("make the title bold", utterance="u3")

    assert play(scene, ['ask "Shall I send it?"', "wait"], then=SEND + "done", seconds=15).labels == []


@pytest.mark.parametrize(
    "words",
    [
        "don't",
        "no don't",
        "don't do it",
        "stop please don't do it",
        "no stop",
        "wait stop",
        "stop stop stop",
        "no forget it",
        "actually never mind",
        "never mind that",
        "don't bother",
        "stop right there",
    ],
)
@pytest.mark.parametrize("together", [False, True])
def test_a_plain_stop_takes_back_what_was_asked(words, together):
    async def scene(s):
        if together:
            await s.say("send it", f"send it to Bob {words}")
        else:
            await s.say("send it to Bob")
            await asyncio.sleep(0.2)
            await s.say(words, utterance="u2")

    assert play(scene, then=SEND + "done", first=1.0, seconds=15).labels == []


@pytest.mark.parametrize(
    "words", ["write it down and then send it", "open the page and press stop", "send it, I don't mind"]
)
def test_these_words_take_nothing_back(words):
    assert "send" not in still_refused([Said("send it to Bob"), Said(words)])


# ---- A no that names something


@pytest.mark.parametrize(
    ("words", "step"),
    [
        ("fill in the form but don't press enter", "key enter\n"),
        ("fill in the form but don't press return", "key enter\n"),
        ("fix the title but don't press backspace", "key backspace\n"),
        ("fill in the form but don't click ok", 'click 5 5 button "OK"\n'),
        ("open the mail but don't press the blue button", 'click 5 5 button "Blue"\n'),
        ("write to Bob but neither send nor save it", SEND),
        ("write to Bob but let's not send it", SEND),
        ("write to Bob we're not sending it yet", SEND),
        ("write a draft but don't reply to Bob yet", SEND),
    ],
)
def test_a_key_or_a_control_can_be_refused_by_name(words, step):
    async def scene(s):
        await s.say(words)

    assert play(scene, then=step + "done", seconds=15).actions == []


def test_a_control_that_was_refused_by_name_can_be_asked_for():
    async def scene(s):
        await s.say("open the mail but don't press the blue button")
        await asyncio.sleep(5)
        await s.say("now press the blue button", utterance="u2")

    s = play(scene, [BAR + "done"], then='click 5 5 button "Blue"\ndone', seconds=15)
    assert s.labels == ["Bar", "Blue"]


def test_ok_and_return_are_free_again_in_later_work():
    async def scene(s):
        await s.say("open the mail but don't press enter")
        await asyncio.sleep(5)
        await s.say("write hello and press enter", utterance="u2")

    s = play(scene, [BAR + "done"], then="key enter\ndone", seconds=15)
    assert len(s.actions) == 2


@pytest.mark.parametrize(
    ("line", "words"),
    [
        ('type field "To" "Bob"', "type Bob into the To field"),
        ('click 5 5 button "X"', "click the X"),
        ('click 5 5 button "Go"', "click go"),
        ("key esc", "press escape"),
        ("key cmd+z", "undo it"),
        ("key cmd+b", "make it bold"),
    ],
)
@pytest.mark.parametrize("asked", [False, True])
def test_a_denied_step_can_be_asked_for_by_its_name(line, words, asked):
    async def scene(s):
        await s.say("go on with it and click go")
        await asyncio.sleep(0.5)
        s.finish(s.actions[0]["id"], status="denied")
        s.obey = True
        await asyncio.sleep(2)
        await s.say("yes" if asked else words, utterance="u2")

    question = f"Shall I {words}?" if asked else "What now?"
    s = play(scene, [line + "\ndone", f'ask "{question}"'], then=line + "\ndone", obey=False, seconds=15)
    assert len(s.actions) == 2


# ---- Work that was given up


@pytest.mark.parametrize("how", ["never mind", "the Stop button"])
def test_work_that_was_given_up_does_not_come_back(how):
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.2)
        if how == "never mind":
            await s.say(how, utterance="u2")
        else:
            s.session.control(m.Control(2, "stop"))
        await asyncio.sleep(2)
        await s.say("make it bold", utterance="u3")

    assert play(scene, then=SEND + "done", first=1.0, seconds=15).labels == []


def test_work_that_was_given_up_can_be_asked_for_again():
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(0.2)
        await s.say("never mind", utterance="u2")
        await asyncio.sleep(2)
        await s.say("ok send it", utterance="u3")

    assert play(scene, then=SEND + "done", first=1.0, seconds=15).labels == ["Send"]


@pytest.mark.parametrize("words", ["stop", "never mind", "no wait stop"])
def test_a_lone_stop_without_work_is_a_question_for_the_model_and_does_nothing(words):
    async def scene(s):
        await s.say("send it to Bob")
        await asyncio.sleep(4)
        await s.say(words, utterance="u2")

    s = play(scene, then=listens(SEND + "done"), seconds=10)
    assert s.labels == ["Send"]
    last = s.of(m.TASK)[-1]
    assert (last["state"], last["ask"], s.said) == ("done", 2, [])


def test_stop_may_begin_a_request():
    async def scene(s):
        await s.say("stop", "stop the music")

    assert play(scene, then='click 5 5 button "Pause"\ndone', seconds=10).labels == ["Pause"]


@pytest.mark.parametrize("track", ["words", "microphone"])
@pytest.mark.parametrize("state", ["live", "gap"])
def test_a_no_at_the_end_of_a_sentence_that_stop_ended_is_kept(track, state):
    async def scene(s):
        def say(text, kind):
            if track == "microphone":
                s.session.spoken(Part("mic", s.ask, text, kind))
            else:
                s.session.heard(m.WordUpdate(f"u{s.ask}", text, kind == "final", epoch=s.session.epoch))

        number(s, 1)
        say("write to Bob and", state)
        await asyncio.sleep(0.8)
        s.session.control(m.Control(2, "stop"))
        await asyncio.sleep(0.3)
        say("write to Bob and don't send it", "final")
        await asyncio.sleep(2)
        number(s, 2)
        say("finish the mail", "final")

    assert play(scene, ["wait", "wait"], then=SEND + "done", seconds=15).labels == []


# ---- Other


@pytest.mark.parametrize("late", [0.1, 1.3, 2.5])
def test_the_same_step_again_is_not_done_after_the_first(late):
    async def scene(s):
        stage.append(s)
        finished = set()
        await s.say("click next twice")
        for _ in range(16):
            for action in s.actions:
                if action["id"] not in finished:
                    finished.add(action["id"])
                    s.finish(action["id"], "done", picture=False)
                    asyncio.get_running_loop().call_later(late, s.show)
            await asyncio.sleep(0.5)

    stage = []

    def answer(_):
        if len(stage[0].actions) >= 2:
            return "done"
        return NEXT + ("done" if stage[0].actions else "wait")

    s = play(scene, then=answer, obey=False, seconds=15)
    assert s.labels == ["Next", "Next"]


@pytest.mark.parametrize("empty", ["", "..."])
def test_side_talk_without_new_words_does_not_block_what_follows(empty):
    async def scene(s):
        await s.say("I'm on a call", final=False)
        await asyncio.sleep(0.1)
        s.session.heard(m.WordUpdate("u1", empty, False, epoch=1))
        await asyncio.sleep(2)
        await s.say("send it to Bob", utterance="u2")

    s = play(scene, then=SEND + "done", seconds=30)
    assert s.labels == ["Send"]
    assert s.session._open == {}


@pytest.mark.parametrize("track", ["words", "microphone"])
def test_a_noise_during_work_does_not_keep_the_request_open(track):
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.2)
        number(s, 2)
        if track == "words":
            s.session.heard(m.WordUpdate("u2", "", True, epoch=1))
        else:
            s.session.spoken(Part("mic", 1, "", "final"))

    s = play(scene, then=BAR + "done", first=1.0, seconds=60)
    assert "done" in [state for state, _ in s.states]
    assert s.session.task is None


def test_the_answer_never_mind_to_please_say_it_again_ends_the_request():
    async def scene(s):
        number(s, 1)
        s.session.spoken(Part("mic", 1, "and hold on um please", "lost"))
        await asyncio.sleep(4)
        number(s, 2)
        s.session.spoken(Part("mic", 2, "never mind", "final"))

    s = play(scene, then=listens(BAR + "done"), seconds=30)
    assert s.actions == []
    assert s.session.task is None


def test_speech_that_goes_on_after_clear_memory_keeps_its_number():
    async def scene(s):
        number(s, 1)
        s.session.spoken(Part("mic", 1, "make it a bar chart do not", "live"))
        await asyncio.sleep(14)
        s.session.control(m.Control(1, "clear_memory"))
        await asyncio.sleep(2)
        s.session.spoken(Part("mic", 1, "make it a bar chart do not write to Bob", "final"))

    s = play(scene, then='fail "I cannot do that."', seconds=30)
    assert (s.of(m.TASK)[-1]["state"], s.of(m.TASK)[-1]["ask"]) == ("failed", 1)


@pytest.mark.parametrize("words", ["make it a bar chart", "and hold on um please"])
def test_nothing_starts_from_words_with_a_missing_piece(words):
    async def scene(s):
        number(s, 1)
        s.session.spoken(Part("mic", 1, words, "lost"))

    s = play(scene, then=BAR + "done", seconds=10)
    assert s.actions == []
    assert s.said == ["I did not hear all of that. Please say it again."]


@pytest.mark.parametrize(
    "words",
    [
        "press enter and send it",
        "that's enough text, send it",
        "leave it as it is and send it",
        "oh no, I forgot the date. Add it and send it",
        "never mind the title, just send it",
        "it's fine don't change it. Send it",
        "don't use the blue button. Send it",
        "press the red button not the blue one. Send it",
        "neither is good but send it",
        "actually no wait send it",
        "type stop and send it",
        "email Bob the file and then stop",
    ],
)
def test_ordinary_requests_with_such_words_still_work(words):
    assert play(lambda s: s.say(words), then=SEND + "done", seconds=20).labels == ["Send"]
