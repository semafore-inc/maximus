"""Once a stop was heard, everything fails towards staying stopped: wrong, slow, broken and silent models."""

import asyncio
import random

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.halting import SHALL_I_GO_ON
from maximus_server.models import ModelError
from maximus_server.refusals import Said, asked_for, still_refused
from maximus_server.runtime import Options

STEP = 'click 300 200 button "Bar"\n'
REST = "".join(f'click {100 * n} 400 button "Part {n}"\n' for n in range(1, 7))
ASKS = 'ask "Save it or cancel?"'
CANCEL = 'click 500 400 button "{}"\n'
NEVER = 1000.0
LIMIT = Options().halted
ENDS = ("failed", "done", "ignored")
STOPS = ["stop", "never mind", "cancel that"]


def model(*answers, then="wait", begins=STEP):
    """Works on the chart until it reads of the stop. Then it gives these answers, one after the other."""
    left, begun = list(answers), []

    def answer(talk):
        if not any("stopped everything" in one.text for one in talk.messages):
            begun.append(talk)
            return begins if len(begun) == 1 else 'wait "the chart is there"'
        said = left.pop(0) if left else then
        if isinstance(said, ModelError):
            raise said
        return said

    return answer


async def stop(s, text="stop", *, typed=False):
    """The person stops everything. ``before`` is how much had been sent by then."""
    s.before, s.stopped = len(s.actions), asyncio.get_running_loop().time()
    if typed:
        s.type(text)
    else:
        await s.say(text, utterance="stop", gap=0.01)


def after_a_stop(*answers, words="stop", typed=False, then=REST, **how):
    """Work on a chart, then a stop. The model answers that with ``answers``, and all else with ``then``."""

    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        await stop(s, words, typed=typed)

    how = {"seconds": 40, "first": 0.3} | how
    return play(scene, then=model(*answers, then=then), **how)


def sent(s):
    return s.labels[s.before :]


def closed(s):
    """When the device heard that the request is over."""
    ends = [at for at, topic, data in s.events if topic == m.TASK and data["state"] in ENDS]
    return ends[-1] - s.stopped if ends else None


# ---- a model that is wrong ---------------------------------------------------------------------


@pytest.mark.parametrize("words", STOPS)
@pytest.mark.parametrize("wrong", ["ignore", "ignore\n" + REST, 'change "make a chart"', REST])
def test_one_wrong_answer_does_not_undo_a_stop(wrong, words):
    s = after_a_stop(wrong, REST + "done" if wrong == "ignore" else "done", "done", words=words, then="done")
    assert sent(s) == []
    assert s.session.task is None
    assert SHALL_I_GO_ON not in s.said


@pytest.mark.parametrize("typed", [False, True])
def test_a_stop_that_is_missed_twice_leads_to_one_question_and_no_step(typed):
    s = after_a_stop(typed=typed)
    assert sent(s) == []
    assert s.said == [SHALL_I_GO_ON]
    assert s.session.task is None  # nobody answered


def test_whoever_typed_it_did_not_speak_to_somebody_else():
    s = after_a_stop(then="ignore\n" + REST, typed=True)
    assert sent(s) == []
    assert s.said == [SHALL_I_GO_ON]


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("answer", ["no", "stop"])
def test_who_does_not_want_it_to_go_on_is_not_asked_once_more_and_again(answer, typed):
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        await stop(s, typed=typed)
        await asyncio.sleep(1.5)
        assert s.said == [SHALL_I_GO_ON]
        await s.say(answer, utterance="u3")

    s = play(scene, then=model(then=REST), first=0.3, seconds=40)
    assert sent(s) == []
    assert s.said.count(SHALL_I_GO_ON) == (1 if answer == "no" else 2)  # another stop is another matter
    assert s.session.task is None


def test_a_yes_to_the_question_lets_it_go_on():
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        await stop(s)
        await asyncio.sleep(1.5)
        assert sent(s) == []
        await s.say("yes", utterance="u3")

    s = play(scene, then=model(then=REST + "done"), first=0.3, seconds=20)
    assert sent(s)[:6] == [f"Part {n}" for n in range(1, 7)]
    assert s.said.count(SHALL_I_GO_ON) == 1


# ---- when it does go on ----------------------------------------------------------------------------


@pytest.mark.parametrize("means", ["ignore", 'change "only the six parts"', "ignore\n" + REST])
def test_work_goes_on_if_the_model_says_what_was_meant_and_writes_the_steps_again(means):
    asked = [means] if REST in means else [means, REST]
    s = after_a_stop(*asked, REST + "done", then="wait", seconds=6)
    assert sent(s) == [f"Part {n}" for n in range(1, 7)]
    assert SHALL_I_GO_ON not in s.said


def test_a_new_wish_needs_no_question():
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        await stop(s)
        await asyncio.sleep(0.1)
        await s.say("open the settings of the chart", utterance="u3")

    settings = 'click 900 50 button "Settings"\n'
    s = play(scene, then=model(then=settings + "done"), first=0.3, seconds=20)
    assert sent(s) == ["Settings"]
    assert SHALL_I_GO_ON not in s.said


def test_an_answer_that_has_not_read_the_new_wish_does_not_count_for_it():
    """The old steps were held once already when the new words came. They wait for one more look."""

    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        await stop(s)
        await asyncio.sleep(0.45)  # the first answer after the stop is there
        s.model._first = 0.6
        await s.say("did you lock the front door Sam", utterance="u3")

    s = play(scene, then=model(REST, REST, then="done"), first=0.3, seconds=20)
    assert sent(s) == []


# ---- a model that is slow, broken or silent -----------------------------------------------------


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("words", STOPS)
@pytest.mark.parametrize("answers", ["never", "gone", "wait", "nothing", "nonsense"])
def test_a_request_ends_soon_after_a_stop_without_a_useful_answer(answers, words, typed):
    kinds = {"gone": ModelError("gone"), "nothing": "", "nonsense": "Sure, I will stop."}

    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        if answers == "never":
            s.model._first = NEVER
        await stop(s, words, typed=typed)

    s = play(scene, then=model(then=kinds.get(answers, "wait")), first=0.3, seconds=40)
    assert sent(s) == []
    assert closed(s) <= LIMIT + 0.1
    assert s.said == []


@pytest.mark.parametrize("slow", [2.0, 4.0, 6.0])
def test_a_slow_model_that_misses_the_stop_sends_nothing(slow):
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        s.model._first = slow
        await stop(s)

    s = play(scene, then=model(then=REST), first=0.3, seconds=60)
    assert sent(s) == []
    assert s.session.task is None
    assert closed(s) <= 2 * LIMIT + Options().halted_ask + 0.1


def test_a_question_does_not_stay_up_after_a_stop():
    async def scene(s):
        await s.say("send the chart to Bob")
        await asyncio.sleep(1)
        assert s.states[-1][0] == "asking"
        s.model._first = NEVER
        await stop(s)
        await asyncio.sleep(0.1)
        assert s.states[-1][0] == "working"

    s = play(scene, then=model(begins='ask "Which Bob?"'), first=0.3, seconds=20)
    assert closed(s) <= LIMIT + 0.1
    assert s.session.task is None


def test_a_question_that_the_model_asks_about_the_stop_stays():
    s = after_a_stop('ask "Should I undo the chart too?"', then="wait", seconds=LIMIT * 4)
    assert s.states[-1][0] == "asking"
    assert s.session.task is not None


def test_a_lost_connection_does_not_keep_it_open():
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        s.model._first = NEVER
        await stop(s)
        await asyncio.sleep(1)
        s.session.disconnected()
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(s.session.epoch, None, ()))

    s = play(scene, then=model(), first=0.3, seconds=30)
    assert s.session.task is None
    assert sent(s) == []


def test_words_after_the_stop_get_the_usual_time():
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        s.model._first = LIMIT + 3
        await stop(s)
        await s.say("open the settings of the chart", utterance="u3")

    settings = 'click 900 50 button "Settings"\n'
    s = play(scene, then=model(then=settings + "done"), first=0.3, seconds=60)
    assert sent(s) == ["Settings"]


def test_once_the_model_has_said_that_it_was_side_talk_it_has_its_usual_time():
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        await stop(s)
        await asyncio.sleep(0.4)
        s.model._first = LIMIT + 3

    s = play(scene, then=model("ignore", REST, REST + "done"), first=0.3, seconds=60)
    assert sent(s) == [f"Part {n}" for n in range(1, 7)]


# ---- "cancel" on the screen ----------------------------------------------------------------------


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("label", ["Cancel", "Cancel order"])
@pytest.mark.parametrize("words", ["cancel", "cancel it", "cancel that"])
def test_cancel_can_mean_a_button(words, label, typed):
    async def scene(s):
        await s.say("open the order for the lamp")
        await asyncio.sleep(1)
        await stop(s, words, typed=typed)

    click = CANCEL.format(label)
    s = play(scene, then=model('change "cancel the order"', click, click + "done"), seconds=20)
    assert sent(s) == [label]
    assert s.session.counters["blocked_forbidden"] == 0


@pytest.mark.parametrize("typed", [False, True])
@pytest.mark.parametrize("words", ["cancel", "cancel it"])
def test_cancel_can_be_the_answer_to_a_question(words, typed):
    async def scene(s):
        await s.say("close the letter")
        await asyncio.sleep(1)
        await stop(s, words, typed=typed)

    click = CANCEL.format("Cancel")
    s = play(scene, then=model(click, click + "done", begins=ASKS), seconds=20)
    assert sent(s) == ["Cancel"]
    assert SHALL_I_GO_ON not in s.said


def test_what_was_not_chosen_stays_refused():
    async def scene(s):
        await s.say("close the letter")
        await asyncio.sleep(1)
        await stop(s, "cancel")

    save = CANCEL.format("Save")
    s = play(scene, then=model(then=save, begins=ASKS), seconds=20)
    assert sent(s) == []


def test_who_cancelled_one_thing_can_press_cancel_in_the_next():
    async def scene(s):
        await s.say("make a bar chart with six parts")
        await asyncio.sleep(1)
        await stop(s, "cancel it")
        await asyncio.sleep(1)
        assert s.session.task is None
        await s.say("close the window with the question", utterance="u3")

    s = play(scene, then=model("done", CANCEL.format("Cancel") + "done"), seconds=20)
    assert sent(s) == ["Cancel"]


@pytest.mark.parametrize(
    ("said", "refused", "asked"),
    [
        (["send it to Bob", "cancel it"], {"send"}, {"send"}),
        (["open the order", "cancel"], {"order"}, {"order"}),
        (["cancel the order", "don't cancel that"], {"cancel"}, {"cancel", "order"}),
        (["cancel the meeting no don't"], {"cancel"}, {"cancel"}),
    ],
)
def test_a_cancel_that_takes_all_back_refuses_what_came_before_and_not_itself(said, refused, asked):
    words = [Said(text) for text in said]
    assert still_refused(words) & {"send", "cancel"} == refused & {"send", "cancel"}
    assert asked_for(words) & {"send", "cancel"} == asked & {"send", "cancel"}


@pytest.mark.parametrize(
    ("answer", "refused"),
    [
        ("cancel", {"save"}),
        ("no cancel it", {"save"}),
        ("don't cancel", {"save", "cancel"}),
        ("no", {"save", "cancel"}),
    ],
)
def test_the_answer_that_was_offered_is_no_refusal_of_itself(answer, refused):
    assert still_refused([Said(answer, refuses="Save it or cancel?")]) == refused


# ---- any order of mistakes -----------------------------------------------------------------------


@pytest.mark.parametrize("typed", [False, True])
def test_no_order_of_answers_lets_a_step_out_that_nobody_wanted_twice(typed):
    """The answers after the stop are drawn. This keeps its own books of what the model has said since."""
    went_on = 0
    for seed in range(300):
        dice = random.Random(seed)
        kinds = [REST, REST, "ignore", 'change "go on"', "wait", "", "nonsense", ModelError("gone"), "done"]
        both = ["ignore\n" + REST, REST + 'change "go on"', REST + "done"]
        answers = [dice.choice([*kinds, *both]) for _ in range(12)]
        s = after_a_stop(*answers, typed=typed, then="wait", first=dice.choice([0.05, 0.4, 1.7, 4.0]))
        read = answers[: len([q for q in s.model.asked if "stopped everything" in str(q.messages[-9:])])]
        if not sent(s):
            continue
        went_on += 1
        read = [one for one in read if isinstance(one, str)]
        assert sum("click" in one for one in read) >= 2, (seed, read)
        assert any("change" in one or ("ignore" in one and not typed) for one in read), (seed, read)
    assert went_on > 10
