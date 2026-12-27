"""A message that the person clearly asked for goes out without a question. The device compares it with the real window.

Everything here is made up: the people, the texts and the windows.
"""

import asyncio
from dataclasses import replace

import pytest
from stage import Stage, play

from maximus_server import messages as m
from maximus_server.asked import was_asked
from maximus_server.lines import BadLine, apart, parse_line
from maximus_server.models import End, ModelError
from maximus_server.permits import is_in_their_words, same
from maximus_server.runtime import Options
from maximus_server.settings import BadSettings, Settings
from maximus_server.tasks import Step

LATE = "tell Mom I'm late"
MEANT = 'message "Mom" "I\'m late"'
TYPED = 'type field "Message to Mom" "I\'m late"'
SENDS = "key enter"
WHOLE = "\n".join((MEANT, 'open "Messages"', TYPED, SENDS, "done"))
REQUESTED = {"to": "Mom", "text": "I'm late"}


class Phone(Stage):
    """``permits`` is what the second question gets for an answer. It is asked with nothing but words."""

    def __init__(self, answers=(), permits=MEANT, *, direct=True, slow=0.05, **kwargs):
        super().__init__(answers, options=Options(direct_messages=direct), **kwargs)
        self.permits, self.permit_talks, self.permit_at = permits, [], []
        stream = self.check_model.stream

        async def watched(talk, *, max_tokens):
            if "Which messages" not in talk.messages[0].text:
                async for piece in stream(talk, max_tokens=max_tokens):
                    yield piece
                return
            self.permit_talks.append(talk)
            self.permit_at.append(asyncio.get_running_loop().time())
            await asyncio.sleep(slow)
            answer = self.permits(talk) if callable(self.permits) else self.permits
            if isinstance(answer, Exception):
                raise answer
            yield answer
            yield End(True)

        self.check_model.stream = watched

    @property
    def sent(self):
        """The steps that may send something, and what the server says of them."""
        return [a.get("requested") for a in self.actions if a["kind"] == "key"]


def phone(answers, *said, permits=MEANT, seconds=5.0, scene=None, **kwargs):
    async def says(s):
        await s.say(*(said or (LATE,)))

    return play(scene or says, answers, permits, stage=Phone, seconds=seconds, **kwargs)


# ---- it goes out -----------------------------------------------------------------------------------


def test_a_message_that_was_asked_for_carries_who_gets_it_and_its_text():
    s = phone([WHOLE])
    assert [a["kind"] for a in s.actions] == ["open_app", "type", "key"]
    assert [a.get("requested") for a in s.actions] == [None, None, REQUESTED]
    assert s.states[-1][0] == "done"


def test_a_click_on_send_and_a_text_with_a_line_break_carry_it_too():
    s = phone([f'{MEANT}\n{TYPED}\nclick 900 900 button "Send"\ndone'])
    assert [a.get("requested") for a in s.actions] == [None, REQUESTED]
    s = phone([f'{MEANT}\ntype field "Message to Mom" "I\'m late\\n"\ndone'])
    assert [a.get("requested") for a in s.actions] == [REQUESTED]


def test_a_step_that_cannot_send_it_carries_nothing():
    """Return in a search field, a row, another text, and Return after that."""
    lines = (MEANT, 'type field "Search" "Mom"', "key enter", 'click 10 90 row "Mom"', TYPED)
    s = phone(["\n".join((*lines, 'click 10 90 row "Mom"', 'type field "Search" "x"', "key enter", "done"))])
    assert len(s.actions) == 7
    assert not any("requested" in a for a in s.actions)


def test_a_text_that_went_out_with_its_own_line_break_is_not_sent_by_the_next_click():
    s = phone(
        [f'{MEANT}\ntype field "Message to Mom" "I\'m late\\n"\nclick 900 900 button "Send"\ndone'], slow=3
    )
    assert [a["kind"] for a in s.actions] == ["type", "click"]
    assert not any("requested" in a for a in s.actions)


def test_two_messages_go_out_one_after_the_other():
    both = f'{MEANT}\nmessage "Dad" "good luck"'
    answers = [f"{both}\n{TYPED}\nkey enter", 'type field "Message to Dad" "Good luck"\nkey enter\ndone']
    s = phone(answers, f"{LATE} and wish Dad good luck", permits=both)
    assert s.sent == [REQUESTED, {"to": "Dad", "text": "Good luck"}]  # just as it stands in the field


def test_a_step_that_did_not_run_may_carry_it_again():
    async def scene(s):
        await s.say(LATE, gap=0)
        await asyncio.sleep(0.5)
        s.finish(s.actions[0]["id"])
        await asyncio.sleep(0.05)
        s.finish(s.actions[1]["id"], "stale")

    s = phone([f"{MEANT}\n{TYPED}\nkey enter", "key enter\ndone"], scene=scene, obey=False)
    assert s.sent == [REQUESTED, REQUESTED]


# ---- it asks: the server says nothing of a wish ----------------------------------------------------


def test_nothing_changes_unless_it_is_switched_on():
    s = phone([WHOLE], direct=False)
    assert s.sent == [None]
    assert s.permit_talks == []
    assert 'message "TO"' not in s.model.asked[0].messages[0].text
    assert 'message "TO"' in phone([WHOLE]).model.asked[0].messages[0].text
    assert Options().direct_messages is False


@pytest.mark.parametrize(
    "permits",
    [
        "none",
        "",
        'message "Dad" "I\'m late"',
        'message "Mom" "I\'m not late"',
        'message "Mom" "I\'m late?"',
        f"Sure!\n{MEANT}",
        f"{MEANT}\nnone",
        'message "Mom"',
        'message "Mom" ""',
        'message "Mom" "I\'m late',
        ModelError("gone"),
        ValueError("broken"),
    ],
)
def test_it_asks_unless_the_second_answer_is_just_the_same(permits):
    s = phone([WHOLE], permits=permits)
    assert s.sent == [None]
    assert len(s.permit_talks) == 1


@pytest.mark.parametrize(
    ("said", "to", "text"),
    [
        ("tell her I'm late", "Mom", "I'm late"),  # only the screen says who that is
        ("tell Mom something nice", "Mom", "I love you"),
        ("tell Mom I'm late", "Mo", "I'm late"),  # part of a word
        ("tell Mom I'm late", "Mom", "late I'm"),
    ],
)
def test_it_asks_if_name_or_text_are_not_the_persons_own_words(said, to, text):
    meant = f'message "{to}" "{text}"'
    s = phone([f'{meant}\ntype field "Message" "{text}"\nkey enter\ndone'], said, permits=meant)
    assert s.sent == [None]
    assert len(s.permit_talks) == 1


def test_a_page_cannot_answer_the_second_question():
    """It gets the words of the person, and nothing of the screen or of what the first model wrote."""
    s = phone([WHOLE])
    (talk,) = s.permit_talks
    assert talk.pictures == 0
    asked = talk.messages[-1].text
    assert LATE in asked.replace("\\'", "'")
    assert "Messages" not in asked
    assert "key enter" not in asked


def test_an_answer_that_never_comes_does_not_hold_the_message_for_long():
    s = phone([WHOLE], slow=60, seconds=10)
    assert s.sent == [None]
    assert s.states[-1][0] == "done"


# ---- the late "no" ---------------------------------------------------------------------------------


def test_nothing_is_permitted_while_the_sentence_is_open():
    async def scene(s):
        await s.say(LATE, gap=1.5, final=False)
        s.early = s.sent
        await s.say(f"{LATE} no wait", gap=0)

    s = phone([WHOLE], scene=scene, then="wait")
    assert s.early == []
    assert not any(s.sent)


def test_newer_words_end_the_permission_until_they_were_read():
    """The second question is asked again with all of the words, and says no this time."""

    def permits(talk):
        return "none" if "never" in talk.messages[-1].text else MEANT

    async def scene(s):
        await s.say(LATE, gap=0.3)
        await s.say("oh never do that", gap=0, utterance="u2")

    # The model itself misses that, and goes on.
    s = phone([f'{MEANT}\nopen "Messages"', f"{TYPED}\nkey enter\ndone"], scene=scene, permits=permits, first=0.2, then=f"{TYPED}\nkey enter\ndone")  # fmt: skip
    assert s.sent
    assert not any(s.sent)
    assert len(s.permit_talks) == 2


def test_an_answer_for_older_words_does_not_count():
    """It comes when they have said more already."""

    async def scene(s):
        await s.say(LATE, gap=0.2)
        await s.say("to the party", gap=0, utterance="u2")

    s = phone([MEANT, f"{TYPED}\nkey enter\ndone"], scene=scene, slow=0.8)
    first = [t.messages[-1].text for t in s.permit_talks]
    assert len(first) == 2
    assert "party" not in first[0]
    assert "party" in first[1]


@pytest.mark.parametrize("final", [False, True])
def test_a_step_that_goes_out_while_they_say_more_carries_nothing(final):
    """The second answer is there already, and the model still writes. The device then asks, or gets no step at all."""

    async def scene(s):
        await s.say(LATE, gap=1.3)  # the second answer of the model has begun
        await s.say("thank you so much", gap=0, utterance="u2", final=final)

    answers = [f'{MEANT}\nopen "Messages"', f"{TYPED}\nkey enter\ndone"]
    s = phone(answers, scene=scene, first=0.6, per_piece=0.01, then="wait")
    assert s.permit_talks
    assert not any(s.sent)


def test_words_of_an_earlier_request_permit_nothing():
    async def scene(s):
        await s.say(LATE, gap=3)
        await s.say("what is the weather tomorrow", gap=0, utterance="u2")

    s = phone([f"{MEANT}\ndone"], scene=scene, then=f"{TYPED}\nkey enter\ndone", then_check="yes goal")
    assert s.sent
    assert not any(s.sent)


def test_a_sentence_without_its_end_permits_nothing():
    async def scene(s):
        await s.say(LATE, gap=0.1, final=False)
        await asyncio.sleep(20)

    assert not any(phone([WHOLE], scene=scene, then=WHOLE, breaks=0).sent)


# ---- what it costs ---------------------------------------------------------------------------------


def test_an_ordinary_request_asks_nothing_more():
    s = phone(['open "Notes"\nclick 5 5 button "New"\ndone'], "make a new note")
    assert s.permit_talks == []
    assert len(s.actions) == 2


def test_the_question_runs_beside_the_steps_and_holds_only_the_last_one():
    fast, slow = phone([WHOLE], slow=0.0), phone([WHOLE], slow=0.5)
    at = lambda s, kind: next(t for t, topic, d in s.events if topic == m.ACTION and d["kind"] == kind)  # noqa: E731
    assert at(fast, "type") == at(slow, "type")
    assert at(slow, "key") - slow.permit_at[0] == pytest.approx(0.5, abs=0.02)
    assert slow.sent == [REQUESTED]


def test_a_message_that_is_named_first_waits_for_nothing():
    answers = [f'{MEANT}\nopen "Messages"', f"{TYPED}\nkey enter\ndone"]
    fast, slow = phone(answers, slow=0.0, first=0.6), phone(answers, slow=0.5, first=0.6)
    ends = [next(t for t, topic, d in s.events if topic == m.ACTION and d["kind"] == "key") for s in (fast, slow)]  # fmt: skip
    assert ends[0] == ends[1]
    assert slow.sent == [REQUESTED]


def test_it_has_to_be_switched_on_from_outside():
    env = {"MAXIMUS_MODEL": "x", "MAXIMUS_MODEL_URL": "http://127.0.0.1:1/v1"}
    assert Settings.from_env(env).direct_messages is False
    on = Settings.from_env({**env, "MAXIMUS_DIRECT_MESSAGES": "yes"})
    assert on.direct_messages is True
    with pytest.raises(BadSettings):
        Settings.from_env({**env, "MAXIMUS_DIRECT_MESSAGES": "maybe"})


# ---- the parts -------------------------------------------------------------------------------------


def test_a_step_on_the_same_line_is_put_apart():
    assert apart(f"{MEANT}{TYPED}") == [MEANT, TYPED]


def test_nothing_of_a_message_can_get_into_a_log():
    assert "Mom" not in repr(parse_line(MEANT))
    assert "late" not in repr(parse_line(MEANT))


def test_the_line_names_who_and_what():
    assert parse_line(MEANT).message == m.Requested("Mom", "I'm late")
    for bad in ('message "Mom"', 'message Mom "Hi"', 'message "Mom" ""', 'message "" "Hi"', "message"):
        with pytest.raises(BadLine):
            parse_line(bad)


@pytest.mark.parametrize(
    ("one", "other", "are"),
    [
        ("I'm late", "i’m  late.", True),
        ("Good night!", "good night", True),
        ("Are you home?", "Are you home", False),
        ("It costs $5", "It costs €5", False),
        ("It costs 1.5", "It costs 15", False),
        ("-5", "5", False),
        ("Grüße", "Grusse", False),
        ("one\ntwo", "one two", False),
        ("", "", False),
        ("...", "!", False),
    ],
)
def test_two_texts_are_the_same_but_for_case_spaces_and_a_full_stop(one, other, are):
    assert same(one, other) is are


@pytest.mark.parametrize(
    ("text", "said", "are"),
    [
        ("I'm late", "Tell Mom, I’m late!", True),
        ("late", "tell Mom I'm later", False),
        ("我迟到了", "告诉妈妈我迟到了", True),
        ("Ich komme später", "schreib Mama ich komme später", True),
        ("Ich komme spät", "schreib Mama ich komme später", False),
        ("👍", "send Mom a thumbs up", False),
    ],
)
def test_it_stands_in_their_words_only_as_a_whole(text, said, are):
    assert is_in_their_words(text, (said,)) is are


def test_it_has_to_stand_in_one_sentence():
    assert not is_in_their_words("I'm late", ("tell Mom I'm", "late"))


# ---- words that were left out ----------------------------------------------------------------------


NAMED = [f'{MEANT}\nopen "Messages"', f"{TYPED}\nkey enter\ndone"]


@pytest.mark.parametrize("final", [False, True])
@pytest.mark.parametrize(
    "words", ["hey max, lass das lieber", "make it I'll be there at six", "Hi Anna, don't"]
)
def test_words_that_were_taken_for_talk_with_somebody_else_end_the_permission(words, final):
    """The rules for that know English only, and may be wrong. So the device asks."""

    async def scene(s):
        await s.say(LATE, gap=0.4)
        await s.say(words, gap=0, utterance="u2", final=final)

    s = phone(NAMED, scene=scene, first=0.3, then=f"{TYPED}\nkey enter\ndone")
    assert not any(s.sent)


def test_the_first_model_cannot_take_a_no_away_from_the_second():
    async def scene(s):
        await s.say(LATE, gap=0.4)
        await s.say("nein doch nicht", gap=0, utterance="u2")

    s = phone(
        [NAMED[0], f"ignore\n{TYPED}\nkey enter\ndone"],
        scene=scene,
        first=0.3,
        then=f"{TYPED}\nkey enter\ndone",
    )
    assert s.sent
    assert not any(s.sent)


def test_a_message_that_is_named_again_after_that_may_go_out():
    async def scene(s):
        await s.say(LATE, gap=0.4)
        await s.say("nein doch nicht", gap=1.5, utterance="u2")
        await s.say(f"please {LATE}", gap=0, utterance="u3")

    s = phone([NAMED[0], "ignore\nwait"], scene=scene, first=0.3, then=f"{MEANT}\n{TYPED}\nkey enter\ndone")
    assert s.sent[-1] == REQUESTED
    assert "nein" not in s.permit_talks[-1].messages[-1].text


# ---- what the second question knows ----------------------------------------------------------------


def test_it_knows_what_a_short_answer_belongs_to():
    async def scene(s):
        await s.say(LATE, gap=2)
        await s.say("yes", gap=0, utterance="u2")

    s = phone([f'{MEANT}\nask "Shall I leave it as a draft?"', f"{TYPED}\nkey enter\ndone"], scene=scene)
    asked = s.permit_talks[-1].messages[-1].text.splitlines()
    assert asked[-2:] == ['question: "Shall I leave it as a draft?"', 'person: "yes"']


def test_it_knows_the_lasting_wishes():
    async def scene(s):
        s.session._wishes = "never write to Mom without asking me"
        await s.say(LATE, gap=0)

    assert "never write to Mom" in phone([WHOLE], scene=scene).permit_talks[0].messages[-1].text


# ---- what comes after a message that waits ---------------------------------------------------------


@pytest.mark.parametrize("closing", ['say "It is out."', 'ask "Anything else?"', 'fail "That did not work."'])
def test_what_the_person_is_told_after_it_comes_after_it(closing):
    s = phone([f'{MEANT}\nopen "Messages"\n{TYPED}\nkey enter\n{closing}'], slow=0.8, then="wait")
    assert s.sent == [REQUESTED]
    out = next(t for t, topic, d in s.events if topic == m.ACTION and d["kind"] == "key")
    told = [t for t, topic, d in s.events if topic == m.SAY]
    assert told
    assert min(told) >= out


def test_a_text_with_an_empty_line_carries_nothing():
    s = phone([f'{MEANT}\ntype field "Message to Mom" "I\'m late\\n\\n"\ndone'])
    assert [a.get("requested") for a in s.actions] == [None]


def test_a_fault_after_the_answer_ends_the_request(monkeypatch):
    async def scene(s):
        release = s.session._release

        def broken():
            if s.session._permit is not None and s.session._permit.messages is not None:
                raise ValueError(LATE)
            release()

        monkeypatch.setattr(s.session, "_release", broken)
        await s.say(LATE, gap=0)

    s = phone([WHOLE], scene=scene, slow=0.8)
    assert s.states[-1][0] == "failed"
    assert s.session.counters["faults"] == 1


def test_the_log_does_not_say_that_the_person_was_asked():
    action = m.Action(kind="key", keys=("enter",))
    step = Step("a", "a", "t", 1, action, 1, serious=True)
    assert was_asked(step, None) == ", asked: yes (a key)"
    assert "not known" in was_asked(replace(step, requested=True), None)


def test_nothing_of_a_permit_can_get_into_a_log():
    s = phone([WHOLE])
    assert "Mom" not in repr(s.session._permit)
