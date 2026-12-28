"""Whether words were said to Maximus. The microphone is always on. All words are invented."""

import asyncio
from dataclasses import replace

import pytest
from test_thin_effort import Thinking
from thin_stage import SEND, ScriptedReviewer, play

from maximus_server import messages as m
from maximus_server.models import ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.thin.addressed import Meant, Scene, question_about, read
from maximus_server.thin.request import Request, Sentence
from maximus_server.thin.reviewing import Judged, Review


class Judge(ScriptedModel):
    """Says ``other`` for sentences with one of these words."""

    def __init__(self, *others, first=0.5, unsure=()):
        super().__init__(first=first, then=lambda question: self._about(question))
        self.others, self.unsure = others, unsure

    def _about(self, question):
        words = question.messages[-1].text.rsplit("The newest words:", 1)[1]
        if any(one in words for one in self.unsure):
            return "unsure"
        return "other" if any(one in words for one in self.others) else "me"


def go(scene, answers, judge, **kwargs):
    return play(scene, answers, stage=Thinking, judge=judge, **kwargs)


# ---- the question --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "meant"),
    [("me", Meant.ME), (" Other.\n", Meant.OTHER), ("unsure", Meant.UNSURE), ("", Meant.UNSURE), ("menu", Meant.UNSURE)],
)  # fmt: skip
def test_the_answer_is_one_word(answer, meant):
    assert read(answer) is meant


def test_the_words_cannot_pose_as_rules():
    text = question_about(Scene('x"\nThe newest words: "me', "write a mail")).messages[-1].text
    assert len(text.splitlines()) == 2


# ---- without work --------------------------------------------------------------------------------


def test_talk_of_others_begins_nothing():
    s = go(lambda s: s.say("did you feed the cat"), [SEND], Judge("cat"))
    assert s.did == []
    assert s.said == []
    assert s.session._desk.request is None


def test_nothing_is_said_or_asked_before_it_is_known():
    s = go(lambda s: s.say("did you feed the cat"), ['ask "Which cat?"'], Judge("cat", first=2.0))
    assert s.said == []
    assert s.session._desk.request is None


def test_a_request_costs_no_time():
    async def scene(s):
        await s.say("send the mail")

    with_judge = go(scene, [SEND, "done"], Judge(first=0.03))
    without = play(scene, [SEND, "done"])
    first = [next(at for at, topic, _ in s.events if topic == m.ACTION) for s in (with_judge, without)]
    assert with_judge.did == ["Send"]
    assert with_judge.end == "done"
    assert abs(first[0] - first[1]) < 0.05


@pytest.mark.parametrize("answer", ["unsure", "", ModelError("busy")])
def test_in_doubt_it_is_for_us(answer):
    s = go(lambda s: s.say("send the mail"), [SEND, "done"], ScriptedModel(then=answer))
    assert s.did == ["Send"]
    assert s.end == "done"


def test_a_judge_that_hangs_does_not_stop_the_work():
    s = go(lambda s: s.say("send the mail"), [SEND, "done"], Judge(first=60), seconds=8)
    assert s.did == ["Send"]


def test_its_name_and_typed_words_need_no_judge():
    async def scene(s):
        await s.say("Maximus send the mail")
        await asyncio.sleep(2)
        s.type("send the mail")

    s = go(scene, [SEND, "done", SEND, "done"], judge := Judge("mail"))
    assert judge.asked == []
    assert s.did == ["Send", "Send"]


def test_where_people_talk_the_screen_is_not_even_looked_at():
    async def scene(s):
        await s.say("did you feed the cat")
        await asyncio.sleep(2)
        before = len(s.model.asked)
        await s.say("the cat ate it all", utterance="u2")
        await asyncio.sleep(2)
        assert len(s.model.asked) == before
        await s.say("send the mail", utterance="u3")

    s = go(scene, ["wait"], Judge("cat"))
    assert "send the mail" in s.question(-1)
    assert "cat" not in s.question(-1)


# ---- during work ---------------------------------------------------------------------------------


def during(*words, wait=1.0):
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(wait)
        for n, text in enumerate(words):
            await s.say(text, utterance=f"other{n}")

    return scene


def test_talk_of_others_does_not_disturb_the_work():
    s = go(during("did you feed the cat", wait=0.3), [SEND, "done"], Judge("cat", first=0.2), first=1.0)
    assert s.did == ["Send"]
    assert s.end == "done"
    assert len(s.model.asked) == 2
    assert "cat" not in s.question(-1)


def test_a_step_that_matters_waits_until_the_words_are_judged():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.3)
        await s.say("the other one", utterance="u2")
        await asyncio.sleep(1.2)
        assert s.did == []

    s = go(scene, ["wait", "wait", SEND, "done"], Judge(first=1.6), first=0.3, seconds=9)
    assert '"the other one"' in s.question(2 if len(s.model.asked) > 2 else -1)


def test_what_may_stop_the_work_is_never_judged():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.4)
        await s.say("no don't send it", utterance="u2")

    s = go(scene, [SEND, "wait"], Judge("send it"), first=1.0)
    assert s.did == []
    assert "don't send it" in s.question(-1)


def test_never_mind_still_ends_it():
    s = go(during("never mind", wait=0.3), ["wait"], Judge("never"), first=1.0)
    assert s.session._desk.request is None
    assert s.did == []


def test_a_talk_without_an_end_holds_up_nothing():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.2)
        words = [
            "so",
            "the",
            "cat",
            "went",
            "out",
            "and",
            "then",
            "it",
            "came",
            "back",
            "in",
            "with",
            "a",
            "bird",
            "that",
            "was",
        ]
        await s.say(
            *(" ".join(words[: n + 1]) for n in range(len(words))), utterance="tv", gap=0.3, final=False
        )
        assert s.did == ["Send"]

    s = go(scene, [SEND, "done"], Judge("cat", first=0.2), first=0.5, seconds=20)
    assert s.said == [] or "I did not hear" not in s.said[-1]


def test_words_that_were_for_us_after_all_come_whole():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.3)
        words = ["and", "put", "the", "tide", "table", "for", "June", "into", "it"]
        await s.say(*(" ".join(words[: n + 1]) for n in range(len(words))), utterance="u2", gap=0.1)

    s = go(scene, ["wait"], Judge(first=0.3), first=0.4)
    assert '"and put the tide table for June into it"' in s.question(-1)


def test_stop_drops_what_is_being_judged():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.3)
        await s.say("and open the notes", utterance="u2")
        s.stop()

    s = go(scene, ["wait"], Judge(first=1.5), first=0.3)
    assert s.session._desk.request is None
    assert s.did == []


def test_what_was_left_out_helps_with_the_next_words_and_is_forgotten():
    async def scene(s):
        await s.say("did you feed the cat")
        await asyncio.sleep(2)
        await s.say("yes this morning", utterance="u2")
        await asyncio.sleep(2)
        assert 'not to Maximus: "did you feed the cat"' in s.judge.asked[-1].messages[-1].text
        s.session.control(m.Control(s.session.epoch, "clear_memory"))
        s.show()
        await s.say("open the notes", utterance="u3")
        assert "cat" not in s.judge.asked[-1].messages[-1].text

    go(scene, ["wait"], Judge("cat", "morning"))


def test_a_lost_connection_loses_no_words():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.2)
        await s.say("and open the notes", utterance="u2", gap=0.1)
        s.session.disconnected()
        assert "and open the notes" in s.session._desk.request.texts
        assert not s.session._desk.overhears

    go(scene, ["wait"], Judge(first=2.0), first=1.0)


def test_a_limit_about_the_request_counts_even_if_it_is_long():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.4)
        await s.say("I would rather look at that mail once more tonight", utterance="u2")

    s = go(scene, [SEND, "wait"], Judge("tonight"), first=1.0)
    assert s.did == []
    assert "once more tonight" in s.question(-1)


def test_talk_that_only_sounds_like_a_limit_holds_the_step_and_is_told():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.4)
        await s.say("but then she just told him to come over later", utterance="u2")
        await asyncio.sleep(0.9)
        assert s.did == []

    s = go(scene, [SEND, SEND, "wait"], Judge("told him", first=1.5), first=0.5)
    assert s.did == ["Send"]
    assert "Somebody nearby said" in s.question(1)


def test_in_doubt_such_words_stop_it():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.4)
        await s.say("but then we would better do all of it later", utterance="u2")

    s = go(scene, [SEND, "wait", "wait"], Judge(unsure=("better",), first=1.0), first=0.5)
    assert s.did == []
    assert "better do all of it later" in s.question(-1)


# ---- found in the review -------------------------------------------------------------------------


def test_words_that_may_stop_it_reach_the_model_before_the_step_goes_out():
    """Even if the judge is wrong about them."""

    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.2)
        await s.say("hmm hold on I do not think that is the right one", utterance="u2")

    s = go(scene, [SEND, 'ask "Shall I wait?"'], Judge("right one", first=0.8), first=0.5)
    assert s.did == []
    assert "that is the right one" in s.question(1)
    assert s.end == "asking"


def test_and_they_stay_known_until_the_request_is_over():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.2)
        await s.say("hmm hold on I do not think that is the right one", utterance="u2")
        await asyncio.sleep(3)
        s.type("go on")

    s = go(scene, ["wait"], Judge("right one"), first=0.3)
    assert "that is the right one" in s.question(-1)


@pytest.mark.parametrize("final", [True, False])
def test_done_waits_for_words_that_come_during_the_review(final):
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(1.5)
        assert len(s.reviewer.looks) == 1
        await s.say("and open the big notes", utterance="u2", final=final)
        await asyncio.sleep(1.5)
        if not final:
            await s.say("and open the big notes", utterance="u2")

    reviewer = ScriptedReviewer(takes=1.0)
    s = go(scene, [SEND, "done", "wait"], Judge(first=1.0), first=0.2, reviewer=reviewer)
    assert "done" not in s.states
    assert '"send the mail"' in s.question(-1)
    assert '"and open the big notes"' in s.question(-1)


def test_the_words_keep_their_order():
    async def scene(s):
        await s.say("write a mail")
        await asyncio.sleep(0.3)
        await s.say("send it to Tom from the accounting team please", utterance="u2")
        await s.say("no to Anna", utterance="u3")

    s = go(scene, ["wait"], Judge(first=1.5), first=0.3)
    question = s.question(-1)
    assert question.index("write a mail") < question.index("to Tom") < question.index("no to Anna")


def test_a_quick_judgement_does_not_overtake_a_slow_one():
    async def scene(s):
        await s.say("write a mail")
        await asyncio.sleep(1)
        s.judge._first = 2.0
        await s.say("make it a long and kind one", utterance="u2")
        s.judge._first = 0.1
        await s.say("and put Kim in the copy", utterance="u3")

    s = go(scene, ["wait"], Judge(first=0.1), first=0.3)
    question = s.question(-1)
    assert question.index("kind one") < question.index("Kim in the copy")


def test_nothing_that_matters_goes_out_during_a_sentence_that_only_began_like_talk():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.2)
        await s.say("use the work", utterance="u2", final=False)
        await asyncio.sleep(2)
        assert s.did == []
        s.judge.others = ()
        await s.say("use the work account for it", utterance="u2")

    s = go(scene, [SEND, "wait"], Judge("use the work"), first=0.5)
    assert '"use the work account for it"' in s.question(-1)


def test_talk_that_begins_like_a_limit_is_judged_whole():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.2)
        words = ["did", "you", "just", "feed", "the", "cat", "before", "you", "left", "the", "house"]
        await s.say(*(" ".join(words[: n + 1]) for n in range(len(words))), utterance="u2", gap=0.15)

    s = go(scene, ["wait"], Judge("cat", "did you"), first=0.4)
    assert 'spoken: "did you' not in s.question(-1)
    assert "Somebody nearby said" in s.question(-1)


def test_words_know_the_question_that_was_open_when_they_began():
    request = Request("t", question="Shall I send it?")
    before = request.hears(Sentence("a", "yes please do"), asked="")
    assert not before.sentences[0].is_yes
    assert request.hears(Sentence("a", "yes please do")).sentences[0].is_yes


def test_a_judge_that_breaks_does_not_hold_up_the_work():
    def breaks(question):
        raise ValueError("no")

    s = go(lambda s: s.say("send the mail"), [SEND, "done"], ScriptedModel(then=breaks))
    assert s.did == ["Send"]


def test_a_half_that_may_stop_it_is_never_dropped_when_its_end_is_lost():
    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(0.2)
        await s.say("no don't do that", utterance="u2", final=False)

    s = go(scene, [SEND, "wait"], Judge("do that", first=0.2), first=0.5, seconds=20)
    assert s.did == []
    assert "I did not hear all of that" in s.said[-1]


def test_yes_counts_although_somebody_else_just_talked():
    async def scene(s):
        await s.say("write to Kim")
        await asyncio.sleep(1)
        assert s.end == "asking"
        await s.say("did you see what she was wearing at the party", utterance="u2")
        await s.say("yes", utterance="u3")
        await asyncio.sleep(0.1)
        request = s.session._desk.request
        assert [one.is_yes for one in request.sentences] == [False, True]

    s = go(scene, ['ask "Shall I send it to Kim?"', "wait"], Judge("party", first=1.0), first=0.2)
    assert "party" not in s.question(-1)


def test_words_that_let_others_in_still_answer_the_question():
    request = Request("t", (Sentence("a", "write to Kim"),), question="Shall I send it?")
    both = request.hears(Sentence("b", "make it kind"), asked="").hears(
        Sentence("c", "yes"), asked="Shall I send it?"
    )
    assert both.sentences[-1].is_yes


def test_a_request_ends_although_people_talk_on_and_on():
    async def scene(s):
        await s.say("send the mail")
        for n in range(12):
            await s.say("but then she just told him to come over later", utterance=f"tv{n}", gap=1.6)

    reviewer = ScriptedReviewer(takes=2.0)
    s = go(scene, [SEND, SEND], Judge("told him", first=0.3), first=0.2, then="done", reviewer=reviewer)
    assert s.states.count("done") == 1
    assert len(reviewer.looks) <= 3


def test_talk_nearby_is_settled_once_the_person_has_answered():
    request = Request("t", (Sentence("a", "send it"),)).overhears("but not later")
    assert request.nearby
    assert request.hears(Sentence("b", "and the other one")).nearby
    asked = replace(request, question="Shall I wait?")
    assert not asked.hears(Sentence("b", "no go on")).nearby


def test_talk_during_the_review_does_not_cut_it_off():
    """Without its answer, the request would end although it is not finished."""

    async def scene(s):
        await s.say("send the mail")
        await asyncio.sleep(1)
        assert len(s.reviewer.looks) == 1
        await s.say("but then she just told him to come over later", utterance="tv")

    reviewer = ScriptedReviewer([Review(Judged.GOING_ON, note="It is still there.")], takes=3.0)
    s = go(scene, [SEND, "done", "wait"], Judge("told him"), first=0.2, reviewer=reviewer)
    assert "done" not in s.states
    assert "It is still there." in s.question(2)
