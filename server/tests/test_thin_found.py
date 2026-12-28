"""What a review of the thin loop found: requests that hung, came back or asked without end."""

import asyncio

from thin_stage import SEND, ScriptedReviewer, Stage, play, typed

from maximus_server import messages as m
from maximus_server.joining import Part
from maximus_server.models import End, ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.runtime import Options
from maximus_server.thin.reviewing import Judged, Review


class Broken(ScriptedModel):
    """Breaks off in the middle of these answers, after what it has written so far."""

    def __init__(self, answers, breaks):
        super().__init__(answers, first=0.05, per_piece=0.002)
        self.breaks = breaks

    async def stream(self, conversation, *, max_tokens):
        number = len(self.asked)
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            if number in self.breaks and isinstance(piece, End):
                raise ModelError("it broke off")
            yield piece


def broken(breaks):
    class Set(Stage):
        def __init__(self, answers, **more):
            super().__init__(answers, **more)
            self.model = Broken(answers, breaks)
            self.session._loop._model = self.model

    return Set


def test_continue_after_a_step_without_a_result_asks_the_model_again():
    async def scene(s):
        s.type("send it")
        await asyncio.sleep(1)
        s.out = {}
        await asyncio.sleep(60)
        assert s.end == "failed"
        s.answers_steps = True
        s.type("continue")

    s = play(scene, [SEND], then=SEND, answers_steps=False, options=Options(result=20), seconds=10)
    assert len(s.model.asked) == 2
    assert s.did == ["Send"]
    assert "Shall I do it again?" in s.said[-1]


def test_a_request_that_failed_while_the_person_speaks_does_not_come_back():
    async def scene(s):
        await s.say("open safari", final=False)
        await asyncio.sleep(10)
        assert s.end == "failed"
        s.session.heard(m.WordUpdate("u1", "open safari please", False))
        await asyncio.sleep(30)

    s = play(scene, ['say "x"\nx'] * 9, stage=broken(range(9)))
    assert s.states[-1] == "failed"
    assert not any("did not hear" in one for one in s.said)


def test_a_sentence_that_turns_out_to_be_for_somebody_else_is_closed():
    async def scene(s):
        await s.say("open safari", final=False)
        s.session.heard(m.WordUpdate("u1", "open safari i'll call you back", True))
        await asyncio.sleep(30)
        assert not s.session.is_open

    s = play(scene, then="mode do\nwait")
    assert s.said == []


def test_but_what_was_asked_before_goes_on():
    async def scene(s):
        s.type("open safari")
        await asyncio.sleep(0.02)
        await s.say("open notes", final=False, utterance="u2")
        s.session.heard(m.WordUpdate("u2", "open notes i'll call you back", True))

    s = play(scene, then='open "Safari"\ndone', seconds=20)
    assert "open Safari" in s.did
    assert not any("did not hear" in one for one in s.said)


def test_a_lost_part_without_words_does_not_spoil_the_next_sentence():
    async def scene(s):
        s.session.spoken(Part("mic", 1, "", "lost"))
        await asyncio.sleep(30)
        s.number("mic")
        s.session.spoken(Part("mic", 2, "open safari", "live"))
        await asyncio.sleep(0.2)
        s.session.spoken(Part("mic", 2, "open safari", "final"))

    s = play(scene, ['open "Safari"', "done"], seconds=20)
    assert s.did == ["open Safari"]
    assert s.end == "done"
    assert s.said == []


def test_a_second_try_does_not_begin_with_what_the_first_one_dropped():
    s = play(typed("send it"), ["click the thing", SEND, "done"], stage=broken({0}))
    assert s.did == ["Send"]
    assert "the thing" not in s.question(2)


def test_words_that_are_ours_are_not_ignored_without_end():
    s = play(typed("open safari"), then="ignore", seconds=30)
    assert len(s.model.asked) <= 6
    assert s.end == "asking"


def test_a_review_of_older_words_does_not_count():
    class Late(ScriptedReviewer):
        async def review(self, look):
            found = await super().review(look)
            if not look.says_done:
                stage[0].type("and then the next one")
            return found

    stage = []

    def scene(s):
        stage.append(s)
        s.type("click search")

    reviewer = Late([Review(Judged.ASK, question="Which one?")])
    s = play(scene, then='click 200 100 button "Search"', reacts=False, reviewer=reviewer, seconds=9)
    assert len(reviewer.looks) == 1
    assert "Which one?" not in s.said


def test_a_server_that_does_not_watch_does_not_claim_that_it_waited():
    s = play(
        typed("tell me when it is finished"), then="mode watch\nwait", options=Options(watch=0), seconds=120
    )
    assert not any("long time" in one for one in s.said)
    assert s.end == "asking"
    assert len(s.model.asked) <= 12
