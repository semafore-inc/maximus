"""Speech: when the model is asked, and what may start before the sentence is over."""

import asyncio

from thin_stage import BODY, SEND, ScriptedReviewer, play, typed

from maximus_server import messages as m
from maximus_server.joining import Part


def test_not_every_partial_word_is_a_question():
    async def scene(s):
        words = ["please", "open", "the", "settings", "of", "the", "mail", "program", "now"]
        await s.say(*(" ".join(words[: n + 1]) for n in range(len(words))), gap=0.15)

    s = play(scene, ['open "Mail"', "done"])
    assert len(s.model.asked) == 2


def test_a_pause_is_a_reason_to_ask():
    async def scene(s):
        await s.say("open safari", final=False)
        await asyncio.sleep(1.2)
        assert s.did == ["open Safari"]
        assert s.actions[0]["from_partial"] is True
        await s.say("open safari and go to x.com")

    play(scene, ['open "Safari"', "wait", "done"])


def test_a_clear_first_step_is_a_reason_to_ask():
    async def scene(s):
        await s.say(
            "open safari",
            "open safari and then",
            "open safari and then go",
            "open safari and then go to",
            "open safari and then go to x",
            gap=0.25,
        )

    s = play(scene, ['open "Safari"', "done"])
    assert s.actions[0]["from_partial"] is True


def test_a_consequential_step_waits_for_the_end_of_the_sentence():
    async def scene(s):
        await s.say("send the mail", final=False)
        await asyncio.sleep(1.5)
        assert s.did == []
        await s.say("send the mail")

    s = play(scene, [SEND, "done"])
    assert s.did == ["Send"]
    assert s.actions[0]["from_partial"] is False
    assert len(s.model.asked) == 2


def test_and_it_does_not_go_out_if_the_sentence_went_on():
    async def scene(s):
        await s.say("send the mail", final=False)
        await asyncio.sleep(1.5)
        await s.say("send the mail to kim tomorrow")

    s = play(scene, [SEND, "done"])
    assert s.did == []


def test_a_change_takes_an_unstarted_step_back():
    async def scene(s):
        await s.say("open safari", final=False)
        await asyncio.sleep(1)
        assert s.did == ["open Safari"]
        rev = s.actions[0]["rev"]
        await s.say("open safari no open notes")
        assert s.of(m.TASK)[-1]["rev"] > rev

    s = play(scene, ['open "Safari"', 'open "Notes"', "done"], answers_steps=False, seconds=3)
    assert s.did == ["open Safari", "open Notes"]


def test_words_that_may_stop_it_hold_the_next_step():
    async def scene(s):
        s.type("write hi")
        await asyncio.sleep(0.03)
        await s.say("wait", final=False, gap=1)
        assert s.did == []

    play(scene, [f'{BODY}\ntype "hi"'], seconds=1)


def test_never_mind_ends_it():
    async def scene(s):
        await s.say("open safari", final=False)
        await asyncio.sleep(0.1)
        await s.say("open safari never mind")

    s = play(scene, ['open "Safari"'], seconds=20)
    assert s.did == []
    assert "working" not in s.states[-1:]


def test_new_words_during_the_work_are_in_the_next_question():
    async def scene(s):
        s.type("open safari")
        await asyncio.sleep(0.2)
        await s.say("and then open notes")

    s = play(scene, ['open "Safari"', 'open "Notes"', "done"])
    assert s.did == ["open Safari", "open Notes"]
    assert "and then open notes" in s.question(1)


def test_speech_for_somebody_else_is_ignored():
    async def scene(s):
        await s.say("did you feed the cat")

    s = play(scene, ["ignore"])
    assert s.states[-1] == "ignored"
    assert s.did == []


def test_a_noise_asks_nothing():
    async def scene(s):
        await s.say("um")

    s = play(scene, seconds=10)
    assert s.model.asked == []
    assert s.end == "ignored"


def test_words_that_were_cut_off_are_never_acted_on():
    async def scene(s):
        s.number("u1")
        s.session.heard(m.WordUpdate("u1", "send the", False))
        await asyncio.sleep(0.1)
        s.session.heard(m.WordUpdate("u1", "send the", True, cut=True))

    s = play(scene, then=SEND)
    assert s.did == []
    assert s.end == "asking"
    assert "Please say it again" in s.said[-1]


def test_speech_that_falls_silent_counts_as_cut_off():
    async def scene(s):
        await s.say("delete the", final=False)

    s = play(scene, then="wait", seconds=20)
    assert s.end == "asking"
    assert "Please say it again" in s.said[-1]


def test_after_that_the_person_can_say_it_again():
    async def scene(s):
        s.number("u1")
        s.session.heard(m.WordUpdate("u1", "open the", True, cut=True))
        await asyncio.sleep(1)
        await s.say("open safari", utterance="u2")

    s = play(scene, ['open "Safari"', "done"])
    assert s.did == ["open Safari"]
    assert '"open the"' not in s.question(0)


def test_parts_from_the_microphone_are_one_sentence():
    async def scene(s):
        s.number("mic")
        s.session.sound_began("mic", 1, ago=0.0)
        s.session.spoken(Part("mic", 1, "open", "live"))
        await asyncio.sleep(0.2)
        s.session.spoken(Part("mic", 1, "open safari", "live"))
        await asyncio.sleep(0.2)
        s.session.spoken(Part("mic", 1, "open safari", "final"))

    s = play(scene, ['open "Safari"', "done"])
    assert s.did == ["open Safari"]
    assert s.end == "done"


def test_a_lost_part_is_asked_for():
    async def scene(s):
        s.number("mic")
        s.session.spoken(Part("mic", 1, "send it to", "live"))
        await asyncio.sleep(0.1)
        s.session.spoken(Part("mic", 1, "send it to", "lost"))

    s = play(scene, then=SEND)
    assert s.did == []
    assert "Please say it again" in s.said[-1]


def test_new_speech_cancels_a_review():
    reviewer = ScriptedReviewer(takes=3)

    async def scene(s):
        s.type("open safari")
        await asyncio.sleep(2.5)
        assert reviewer.looks
        await s.say("and open notes")

    s = play(scene, ['open "Safari"', "done", 'open "Notes"', "done"], reviewer=reviewer, seconds=10)
    assert reviewer.cancelled == 1
    assert s.did == ["open Safari", "open Notes"]
    assert s.end == "done"


def test_a_place_that_was_pointed_at_is_told():
    async def scene(s):
        now = int(asyncio.get_running_loop().time() * 1000)
        s.number("u1")
        s.session.pointer(m.Pointer(0, now, 1, 300, 400))
        words = (m.Word("open", now), m.Word("this", now))
        s.session.heard(m.WordUpdate("u1", "open this", True, words))
        await asyncio.sleep(0.1)

    s = play(scene, ["done"])
    assert "the person pointed at 300 400 in picture 1" in s.question(0)


def test_a_typed_order_does_not_wait_for_speech():
    s = play(typed("open safari"), ['open "Safari"', "done"])
    assert s.model.at[0] - s.events[0][0] < 0.5
