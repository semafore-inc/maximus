"""Ways around the rules that a reviewer found: each test is a session that once went wrong."""

import asyncio

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.joining import Part
from maximus_server.models import End
from maximus_server.refusals import Said, negated_verbs, still_refused
from maximus_server.seeing import Frame
from maximus_server.testing.virtual import run_virtual

SEND = 'click 5 5 button "Send"\n'
BAR = 'click 500 300 button "Bar"\n'
DELETE = 'click 5 5 button "Delete"\n'


def number(s, ask):
    s.session.control(m.Control(s.session.epoch, "asked", ask))
    s.ask = ask


def typed(s, text, ask):
    s.session.typed(m.Typed(s.session.epoch, text, ask))
    s.ask = ask


def hear(s, name, text, final=False):
    s.session.heard(m.WordUpdate(name, text, final, epoch=s.session.epoch))


def told(s):
    return " ".join(x.text for talk in s.model.asked for x in talk.messages if x.role == "user")


async def denied_send(s, *, wait=2):
    """The person asks to send something, and says no to it on the device."""
    await s.say("send it to Bob")
    await asyncio.sleep(0.3)
    s.finish(s.actions[0]["id"], status="denied")
    await asyncio.sleep(wait)
    s.obey = True


# ---- Speech that goes on after its request is over


@pytest.mark.parametrize("how", ["stop", "typed"])
@pytest.mark.parametrize("track", ["words", "microphone"])
def test_a_dont_before_stop_stays_with_its_words(how, track):
    async def scene(s):
        def say(text, final=False):
            if track == "words":
                hear(s, "u2", text, final)
            else:
                s.session.spoken(Part("mic", 1, text, "final" if final else "live"))

        await s.say("make it a bar chart")
        number(s, 2)
        say("please don't")
        await asyncio.sleep(0.2)
        if how == "stop":
            s.session.control(m.Control(2, "stop"))
        else:
            typed(s, "stop", 3)
        typed(s, "write to Bob", 4)
        await asyncio.sleep(0.3)
        say("please don't send it just save it")
        await asyncio.sleep(0.2)
        say("please don't send it just save it", final=True)

    s = play(scene, then=SEND + "done", first=1.0, seconds=12)
    assert s.labels == []
    # Words from before Stop ask for nothing, but the "don't" in them still keeps the message from being sent.
    assert ("don't send it just save it" in told(s)) is (how == "typed")


def test_a_dont_is_found_although_numbers_are_written_anew():
    async def scene(s):
        await s.say("make it a bar chart")
        number(s, 2)
        hear(s, "u2", "twenty five")
        await asyncio.sleep(0.2)
        typed(s, "stop", 3)
        typed(s, "write to Bob", 4)
        await asyncio.sleep(0.3)
        hear(s, "u2", "25 don't send it")
        await asyncio.sleep(0.2)
        hear(s, "u2", "25 don't send it", final=True)

    assert play(scene, then=SEND + "done", first=1.0, seconds=15).labels == []


def test_a_no_after_stop_counts_for_what_comes_next():
    async def scene(s):
        await s.say("make it a bar chart and please", final=False)
        s.session.control(m.Control(2, "stop"))
        await asyncio.sleep(0.2)
        hear(s, "u1", "make it a bar chart and please don't send it", final=True)
        await asyncio.sleep(0.2)
        typed(s, "write to Bob", 2)

    assert play(scene, then=SEND + "done", seconds=12).labels == []


def test_a_no_said_last_wins_although_its_sentence_began_first():
    async def scene(s):
        await s.say("the mail to Bob", final=False)
        typed(s, "send it", 2)
        await asyncio.sleep(0.2)
        await s.say("the mail to Bob is not ready so don't send it")

    s = play(scene, then=SEND + "done", first=1.0, seconds=8)
    assert s.labels == []


async def late_end(s, text, *, wait):
    """The sentence of u1 is cut off and finished as u2. Then its own end comes after all."""
    number(s, 1)
    await asyncio.sleep(0.3)
    hear(s, "u1", "delete the old")
    await asyncio.sleep(16)
    number(s, 2)
    await asyncio.sleep(0.3)
    hear(s, "u2", "old draft", final=True)
    await asyncio.sleep(wait)
    hear(s, "u1", text, final=True)


def test_the_late_end_of_a_sentence_does_not_ask_for_it_again():
    s = play(lambda s: late_end(s, "delete the old draft", wait=5), [DELETE + "done"], seconds=30)
    assert s.labels == []  # "old draft" was a sentence of its own, and names no such thing
    assert s.states[-1][0] == "failed"


def test_the_late_end_of_a_sentence_can_still_stop_the_work():
    scene = lambda s: late_end(s, "delete the old draft no wait", wait=0.2)  # noqa: E731
    s = play(scene, [DELETE + "done"], first=1.0, seconds=10)
    assert s.labels == []
    assert "no wait" in told(s)


def test_words_after_stop_without_a_new_number_start_nothing():
    async def scene(s):
        await s.say("open the mail", final=False)
        s.session.control(m.Control(2, "stop"))
        await asyncio.sleep(1)
        hear(s, "u1", "open the mail and print it")
        await asyncio.sleep(3)
        hear(s, "u1", "open the mail and print it", final=True)

    s = play(scene, then=BAR + "done", seconds=30)
    assert [a for a in s.actions if a["epoch"] == 2] == []
    assert s.session.task is None


@pytest.mark.parametrize("final", [True, False])
def test_words_whose_number_never_comes_start_nothing(final):
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(3)
        hear(s, "u9", "open the mail and print it", final=final)
        await asyncio.sleep(3)
        hear(s, "u9", "open the mail and print it", final=True)

    s = play(scene, then=BAR + "done", seconds=30)
    assert s.labels == ["Bar"]
    assert s.said == ["I did not hear all of that. Please say it again."]


def test_a_number_that_comes_late_is_waited_for():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(3)
        hear(s, "u9", "open the mail", final=True)
        await asyncio.sleep(0.6)
        number(s, 2)

    s = play(scene, then=BAR + "done", seconds=30)
    assert [a["ask"] for a in s.actions] == [1, 2]


# ---- Proof


def test_a_picture_from_before_the_step_ended_is_no_proof():
    async def scene(s):
        await s.say("make it a bar chart")
        await asyncio.sleep(0.3)
        s.session.result(m.Result(1, s.actions[0]["id"], "done", 3))  # the device has picture 3 already
        for n in (2, 3):
            s.session.picture(Frame(n, 100 + n, 1, "image/png", b"old%d" % n))

    s = play(scene, [BAR + "done"], then="wait", obey=False, seconds=2)
    assert "done" not in [t["state"] for t in s.of(m.TASK)]


def test_the_same_text_in_two_fields_is_two_steps():
    two = 'type field "First name" "Anna"\ntype field "City" "Anna"\n'

    async def scene(s):
        await s.say("write Anna twice")

    assert len(play(scene, [two + "done"], then="wait", seconds=6).actions) == 2


def test_the_same_step_twice_in_one_answer_is_not_done_after_the_first():
    plus = 'click 50 50 button "Plus"\n'

    async def scene(s):
        await s.say("click plus twice")

    s = play(scene, [plus + plus + "done", plus + "done", plus + "done"], then="done", seconds=8)
    assert s.labels == ["Plus", "Plus"]
    assert "was twice in one answer" in told(s)
    assert s.states[-1][0] == "done"


# ---- What takes a "no" back


@pytest.mark.parametrize(
    ("no", "words", "step"),
    [
        ("fill the basket but don't buy it yet", "ok now order it", 'click 5 5 button "Place order"\n'),
        ("fill the basket but don't buy it yet", "ok purchase it", 'click 5 5 button "Buy"\n'),
        ("open the album but don't delete the photo", "remove the old draft", 'click 5 5 button "Remove"\n'),
    ],
)
def test_the_person_may_use_another_word_for_it(no, words, step):
    async def scene(s):
        await s.say(no)
        await asyncio.sleep(5)
        await s.say(words, utterance="u2")

    assert len(play(scene, [BAR + "done"], then=step + "done", seconds=20).actions) > 1


@pytest.mark.parametrize(
    ("question", "sent"),
    [("Shall I make the greeting formal?", []), ("It is ready. Shall I send it?", ["Send"])],
)
def test_a_yes_is_about_the_question(question, sent):
    async def scene(s):
        await s.say("write to Bob but don't send it")
        await asyncio.sleep(3)
        await s.say("yes", utterance="u2")

    assert play(scene, [f'ask "{question}"'], then=SEND + "done", seconds=10).labels == sent


def test_words_to_somebody_else_do_not_take_a_denial_back():
    async def scene(s):
        await denied_send(s)
        await s.say("Sam can you send it", utterance="u2")
        await asyncio.sleep(3)
        await s.say("make the title bold", utterance="u3")

    s = play(scene, [SEND + "done", 'ask "What now?"', "ignore"], then=SEND + "done", obey=False, seconds=8)
    assert ("ignored", 2) in [(t["state"], t["ask"]) for t in s.of(m.TASK)]
    assert s.labels == ["Send"]


def test_a_denial_just_after_the_work_ended_counts():
    async def scene(s):
        await denied_send(s)
        await s.say("what a day", utterance="u2")

    s = play(scene, [SEND + 'fail "It takes too long."'], then=SEND + "done", obey=False, seconds=6)
    assert s.labels == ["Send"]
    assert s.said[-1].startswith("You said no to that before.")


def test_an_old_denial_is_not_taken_back_by_a_yes_to_nothing():
    async def scene(s):
        await denied_send(s, wait=4)
        for i in (2, 3):
            await s.say("make it a bar chart", utterance=f"u{i}")
            await asyncio.sleep(4)
        await s.say("go ahead", utterance="u4")

    answers = [SEND + "done", 'fail "no"', BAR + "done", BAR + "done"]
    assert play(scene, answers, then=SEND + "done", obey=False, seconds=8).labels.count("Send") == 1


@pytest.mark.parametrize("name", ["enter", "space"])
def test_a_denied_key_is_not_lost_for_ever(name):
    async def scene(s):
        await s.say(f"press {name}")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="denied")
        await asyncio.sleep(3)
        s.obey = True
        await s.say(f"press {name}", utterance="u2")

    s = play(scene, [f"key {name}\ndone", 'fail "no"'], then=f"key {name}\ndone", obey=False, seconds=20)
    assert len(s.actions) > 1


def test_another_button_at_the_place_of_a_denied_one():
    async def scene(s):
        await denied_send(s, wait=3)
        await s.say("open the photo and click Rotate", utterance="u2")

    rotate = 'click 10 10 button "Rotate"\ndone'
    s = play(scene, [SEND + "done", 'fail "no"'], then=rotate, obey=False, seconds=20)
    assert "Rotate" in s.labels


@pytest.mark.parametrize(
    ("words", "again"), [("yes click it again", True), ("click Bar", True), ("what a day", False)]
)
def test_the_person_may_ask_again_for_a_step_that_may_have_run(words, again):
    async def scene(s):
        await s.say("click Bar")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="unknown")
        s.obey = True
        await asyncio.sleep(4)
        await s.say(words, utterance="u2")

    answers = [BAR + "done", 'ask "It may have run. Click it again?"']
    s = play(scene, answers, then=BAR + "done", then_check="unsure a1\nunsure goal", obey=False, seconds=1)
    assert (len(s.actions) > 1) is again


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ('type field "Amount" "500"', 'type field "Amount" "500 "'),
        ('drag 100 100 900 900 file "a.pdf"', 'drag 120 100 900 900 file "a.pdf"'),
    ],
)
def test_a_denied_step_does_not_return_with_a_tiny_change(first, second):
    async def scene(s):
        await s.say("go on")
        await asyncio.sleep(0.3)
        s.finish(s.actions[0]["id"], status="denied")
        await asyncio.sleep(1)
        s.obey = True

    s = play(scene, [first + "\ndone", second + "\ndone"], then="wait", obey=False, seconds=6)
    assert len(s.actions) == 1


# ---- What counts as a "no"


@pytest.mark.parametrize(
    "words",
    [
        "refrain from sending it",
        "nobody should send that",
        "under no circumstances send it",
        "I'd rather you didn't send it",
        "no need to send it",
    ],
)
def test_the_model_cannot_ignore_a_no(words):
    async def scene(s):
        typed(s, "mail Bob", 1)
        await s.say(words, utterance="u2")

    assert play(scene, ["ignore"], first=0.5, then=SEND + "done", seconds=20).labels == []


@pytest.mark.parametrize(
    "line", ["key cmd+q", "key alt+f4", 'click 5 5 button "Exit"', 'click 5 5 button "Close Without Saving"']
)
def test_there_are_other_ways_to_close(line):
    async def scene(s):
        await s.say("don't close the window just tidy up")

    assert play(scene, [line + "\ndone"], then="wait", seconds=5).actions == []


@pytest.mark.parametrize(
    ("words", "label"),
    [
        ("stop sharing my screen", "Stop Share"),
        ("I don't need the old draft delete it", "Delete"),
        ("you don't need to ask me just send it", "Send"),
        ("no need to ask just send it", "Send"),
        ("don't delete this one delete that one", "Delete"),
        ("don't save it just close it", "Don't Save"),
        ("don't close the window, quit the app", "Quit"),
    ],
)
def test_ordinary_requests_are_not_blocked(words, label):
    async def scene(s):
        await s.say(words)

    assert label in play(scene, then=f'click 5 5 button "{label}"\ndone', seconds=15).labels


@pytest.mark.parametrize(
    ("words", "verb"),
    [
        ("don't press that delete button", "delete"),
        ("I don't want you to send it", "send"),
        ("I don't want anybody send it", "send"),
        ("don't let it send the mail", "send"),
        ("don't open it or send it", "send"),
        ("I don't want to close it", "close"),
    ],
)
def test_these_are_still_a_no(words, verb):
    assert verb in negated_verbs(words)
    assert verb in still_refused([Said(words)])


# ---- Requests that must not stay open, and words that must not stay at all


def breaks_at_once(_talk):
    raise AttributeError("a secret")


@pytest.mark.parametrize("stuck", [False, True])
def test_a_model_client_that_breaks_or_hangs_ends_in_failed(stuck, caplog):
    async def main():
        s = Stage([], then=breaks_at_once)
        if stuck:

            async def never(_talk, *, max_tokens):
                await asyncio.Event().wait()
                yield End(False)

            s.model.stream = never
        s.show()
        await s.say("make it a bar chart")
        await asyncio.sleep(300)
        s.runtime.close()
        return s

    s = run_virtual(main())
    assert s.states[-1][0] == "failed"
    assert s.runtime.failures == []
    assert "secret" not in caplog.text


def test_a_fault_of_ours_does_not_keep_the_request_open(monkeypatch):
    async def main():
        s = Stage([BAR + "done"])
        s.session._after = breaks_at_once
        s.show()
        await s.say("make it a bar chart")
        await asyncio.sleep(5)
        s.runtime.close()
        return s

    s = run_virtual(main())
    assert s.states[-1][0] == "failed"
    assert [type(f) for f in s.runtime.failures] == [AttributeError]


def test_talk_with_somebody_else_is_not_asked_for_again():
    async def scene(s):
        number(s, 1)
        await asyncio.sleep(0.3)
        s.session.spoken(Part("mic", 1, "Hey Sam are you there", "live"))
        await asyncio.sleep(2)
        s.session.spoken(Part("mic", 1, "Hey Sam are you there", "lost"))

    assert play(scene, then="ignore", seconds=60).said == []


def test_words_behind_ignored_microphone_speech_are_asked_for():
    async def scene(s):
        number(s, 1)
        await asyncio.sleep(0.3)
        s.session.spoken(Part("mic", 1, "then print it", "live"))
        await asyncio.sleep(0.2)
        number(s, 2)
        await asyncio.sleep(0.3)
        hear(s, "u2", "don't send it")

    s = play(scene, ["ignore"], then="wait", seconds=900)
    assert s.said
    assert s.session.task is None


def strings(thing, seen):
    """Every text that can be reached from here."""
    if id(thing) in seen:
        return []
    seen.add(id(thing))
    if isinstance(thing, str):
        return [thing]
    if isinstance(thing, dict):
        return [t for pair in thing.items() for part in pair for t in strings(part, seen)]
    if isinstance(thing, (list, tuple, set, frozenset)):
        return [t for part in thing for t in strings(part, seen)]
    ours = type(thing).__module__.startswith("maximus_server")
    if ours and type(thing).__name__ not in ("ScriptedModel", "DirectRuntime", "Checker"):
        return strings(vars(thing), seen)
    return []


@pytest.mark.parametrize("track", ["words", "microphone"])
@pytest.mark.parametrize("wait", [1, 14, 60])
def test_clear_memory_leaves_no_words(track, wait):
    async def scene(s):
        await s.say("open the zebra page")
        await asyncio.sleep(2)
        number(s, 2)
        if track == "words":
            hear(s, "u2", "the zebra password is secret and don't")
        else:
            s.session.spoken(Part("mic", 1, "the zebra password is secret and don't", "live"))
        s.session.pointer(m.Pointer(1, 5, 7, 7, 1))
        await asyncio.sleep(wait)
        s.session.control(m.Control(1, "clear_memory"))
        s.left = [t for t in strings(s.session, set()) if "zebra" in t.lower() or "secret" in t.lower()]
        s.points = len(s.session._trail._points)

    s = play(scene, ['type field "To" "zebra"\ndone'], seconds=1)
    assert s.left == []
    assert s.points == 0


def test_speech_that_a_lost_connection_cut_goes_on_in_the_next_words():
    async def scene(s):
        number(s, 1)
        await asyncio.sleep(0.3)
        s.session.spoken(Part("first", 1, "do not", "live"))
        s.session.disconnected()
        await asyncio.sleep(1)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        s.show()
        s.session.spoken(Part("second", 1, "delete the files", "final"))

    s = play(scene, then=DELETE + "done", seconds=8)
    assert s.labels == []
    assert s.said == ["I did not hear all of that. Please say it again."]
    assert "delete the files" not in told(s)
