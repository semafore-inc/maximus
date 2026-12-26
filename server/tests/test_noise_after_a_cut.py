"""After words whose end was lost, a noise releases nothing. Recognisers also make up "Thank you." from silence."""

import asyncio
from itertools import count

import pytest
from stage import play
from test_lost_ends import (
    CLICK,
    CUT,
    break_off,
    check_only_asks,
    fall_silent,
    lose_connection,
    lose_the_words,
    until_asked,
)

from maximus_server import messages as m
from maximus_server.asking import adds_nothing
from maximus_server.joining import Part
from maximus_server.noises import says_nothing_yet

NOISES = [
    ".", "...", "Um.", "uh, um", "Thank you.", "Thanks.", "you", "You.", "Thank you very much.", "Bye.", "Okay.",
    "Please.", "Thanks for watching!", "Thank you for watching.", "See you next time.", "Please subscribe.",
    "[BLANK_AUDIO]", "[Music]", "(silence)", "*coughs*", "♪", "Mm-hmm.", "So, um, thank you.", "Yeah.", "Hmmm.",
    "Uhh.", "Ohh.", "Eh.", "(keyboard clicking)", "[Music", "Thank you for", "I'm sorry.", "The.",
    "Thank you for watching, and I'll see you in the next one.", "Subtitles by the Amara.org community",
    "ご視聴ありがとうございました",
]  # fmt: skip
CUTS = [lose_connection, lose_the_words, fall_silent]


def held_after(scene_after_cut, cut):
    """Cuts a request off, lets things settle, plays the scene, and checks that nothing but a question came of it."""
    marks = []

    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        marks.append(len(s.events))
        await scene_after_cut(s)
        await asyncio.sleep(20)
        assert s.session._way_out.held or s.session.task is None

    s = play(scene, [], then=CLICK, first=0.2, seconds=60)
    after = s.events[marks[0] :]
    assert [d for _, topic, d in after if topic == m.ACTION] == []
    late = {d["state"] for _, topic, d in after if topic == m.TASK} - {"listening"}
    assert late <= {"asking", "failed", "ignored"}


@pytest.mark.parametrize("noise", NOISES)
def test_a_noise_adds_nothing(noise):
    assert adds_nothing("", noise, final=True) or not noise.strip(".♪")
    assert says_nothing_yet(noise, final=True)
    assert adds_nothing(CUT, f"{CUT} {noise}", final=True) or not noise.strip(".♪")


@pytest.mark.parametrize(
    ("text", "final"),
    [
        (CUT, True),
        (CUT.capitalize() + ".", True),
        (f"{CUT} and then print", False),
        (f"{CUT} um but do not", False),
        ("stop", False),
        ("no thank you", True),
        ("play the music", True),
    ],
)
def test_a_real_end_and_new_words_count(text, final):
    assert not adds_nothing(CUT, text, final=final)


def test_words_that_a_recogniser_takes_back_are_no_end():
    assert adds_nothing(CUT, "open the settings", final=True)
    assert adds_nothing("open the settings and", "open the settings um", final=True)
    assert not adds_nothing("open the settings and", "open the settings", final=True)
    assert not adds_nothing("click gener", "click general", final=True)
    assert adds_nothing("click gener", "click general um", final=True)


@pytest.mark.parametrize("final", [False, True])
@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("name", ["u1", "u2"])
@pytest.mark.parametrize("noise", NOISES)
def test_a_noise_releases_nothing(noise, name, cut, final):
    held_after(lambda s: s.say(noise, utterance=name, final=final), cut)


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("noise", NOISES)
def test_a_noise_at_the_end_of_the_known_words_releases_nothing(noise, cut):
    if not noise.strip(".♪"):
        pytest.skip("that is the end of the sentence")
    held_after(lambda s: s.say(f"{CUT} {noise}"), cut)


@pytest.mark.parametrize("cut", CUTS)
def test_several_noises_release_nothing(cut):
    async def noises(s):
        for number, noise in enumerate(NOISES):
            await s.say(noise.lower(), noise, utterance=f"n{number}", gap=0.4)

    held_after(noises, cut)


@pytest.mark.parametrize("cut", CUTS)
def test_words_that_turn_out_to_be_a_noise_release_nothing_for_good(cut):
    """The first guess was a word, but the recogniser took it back."""
    steps = []

    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        steps.append(len(s.actions))
        await s.say("the", "Thank you.", utterance="u2", gap=0.05)
        assert s.session._way_out.held

    s = play(scene, [], then=CLICK, first=0.4, seconds=60)
    assert len(s.actions) == steps[0]


@pytest.mark.parametrize("cut", ["gap", "lost"])
@pytest.mark.parametrize("state", ["live", "final", "gap", "lost"])
@pytest.mark.parametrize("noise", NOISES)
def test_a_noise_after_a_gap_in_the_sound_releases_nothing(noise, state, cut):
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, CUT, cut))
        await asyncio.sleep(0.5)
        s.session.control(m.Control(1, "asked", 2))
        s.session.spoken(Part("mic", 2, noise, state))

    s = play(scene, [], then=CLICK, first=0.1, seconds=60)
    assert s.actions == []
    assert {t["state"] for t in s.of(m.TASK)} <= {"listening", "asking", "failed", "ignored"}


@pytest.mark.parametrize("noise", NOISES)
def test_a_noise_after_a_lost_connection_releases_nothing_from_the_microphone(noise):
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, CUT, "live"))
        await asyncio.sleep(0.02)
        await break_off(s)
        s.session.spoken(Part("mic", 2, noise, "final"))

    s = play(scene, [], then=CLICK, first=0.1, seconds=60)
    assert s.actions == []


@pytest.mark.parametrize("noise", ["um", "Thank you.", "."])
def test_a_noise_does_not_stand_between_the_two_halves_of_a_sentence(noise):
    """ "Do not", a gap, "um", "delete the files"."""

    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, "do not", "gap"))
        s.session.spoken(Part("mic", 2, noise, "final"))
        s.session.spoken(Part("mic", 3, "delete the files", "final"))

    s = play(scene, seconds=5)
    told = " ".join(message.text for message in s.model.asked[-1].messages)
    assert "do not delete the files" in " ".join(told.split())


@pytest.mark.parametrize("cut", [lose_connection, fall_silent])
def test_the_real_end_of_the_same_sentence_still_lets_the_work_go_on(cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await s.say("um", utterance="u1", final=False)
        assert s.session._way_out.held
        await s.say(CUT.capitalize() + ".")

    s = play(scene, [], then=CLICK, first=0.2, seconds=3)
    assert "General" in s.labels


@pytest.mark.parametrize("cut", CUTS)
def test_a_noise_for_earlier_work_releases_nothing(cut):
    marks = []

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(1)
        await s.say("and then click", utterance="u2", final=False, gap=0.05)
        await cut(s, "u2")
        await asyncio.sleep(0.5)
        marks.append(len(s.events))
        for number, noise in enumerate(NOISES):
            await s.say(noise, utterance=f"n{number}")

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.7, seconds=30)
    assert [d for _, t, d in s.events[marks[0] :] if t == m.ACTION] == []


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("texts", [("um",), ("um", "Um.")])
def test_a_noise_uses_up_its_own_number(texts, cut):
    """The next words must not get it, or all that is said about them settles the wrong request."""

    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(0.5)
        await s.say(*texts, utterance="u2", final=len(texts) > 1)
        await until_asked(s)
        await s.say("open the settings", utterance="u3")

    s = play(scene, [], then=CLICK, first=0.2, seconds=35)
    assert s.actions[-1]["ask"] == 3
    assert [state for _, state in answers(s, 2)] == ["ignored"]


@pytest.mark.parametrize("track", ["mic", "words"])
def test_words_that_begin_with_a_sound_keep_their_number(track):
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        hear = {
            "mic": lambda n, text, state: s.session.spoken(Part("mic", n, text, state)),
            "words": lambda n, text, state: s.session.heard(m.WordUpdate(f"u{n}", text, state == "final")),
        }[track]
        hear(1, CUT, "live")
        await asyncio.sleep(0.02)
        await break_off(s)
        await until_asked(s)
        s.session.control(m.Control(1, "asked", 2))
        hear(2, "um", "live")
        await asyncio.sleep(0.3)
        hear(2, "um open the settings", "final")

    s = play(scene, [], then=CLICK, first=0.2, seconds=2)
    assert {a["ask"] for a in s.actions} == {2}


# ---- Only finished words let the work go on

UNFINISHED = [
    ("Thank you for", "Thank you for watching."), ("and then", ""), ("and then", "."), ("and then", "Thank you."),
    ("the", "um"), ("[Mus", "[Music]"), ("close the", ""),
]  # fmt: skip


@pytest.mark.parametrize("track", ["mic", "words"])
@pytest.mark.parametrize(("first", "end"), UNFINISHED)
def test_words_that_are_not_finished_release_nothing(first, end, track):
    """Nobody knows yet what becomes of them. Their end may get lost, or turn out to be a noise."""

    async def scene(s):
        hear = {
            "mic": lambda n, text, state: s.session.spoken(Part("mic", n, text, state)),
            "words": lambda n, text, state: s.session.heard(m.WordUpdate(f"u{n}", text, state == "final")),
        }[track]
        s.session.control(m.Control(1, "asked", 1))
        hear(1, CUT, "gap" if track == "mic" else "live")
        await asyncio.sleep(0.02)
        if track == "words":
            await break_off(s)
        s.session.control(m.Control(1, "asked", 2))
        hear(2, first, "live")
        await asyncio.sleep(1.5)
        hear(2, end, "final")

    s = play(scene, [], then=CLICK, first=0.1, seconds=60)
    assert s.actions == []


@pytest.mark.parametrize("cut", CUTS)
@pytest.mark.parametrize("name", ["u1", "u2"])
def test_they_do_once_they_are_finished_with_the_same_words(name, cut):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await until_asked(s)
        s.before = len(s.actions)
        await s.say("close the window", utterance=name, final=False, gap=1)
        assert len(s.actions) == s.before
        await s.say("close the window", utterance=name)

    windows = count()
    s = play(scene, then=lambda _: CLICK.replace('"', f'"{next(windows)} ', 1), first=0.2, seconds=3)
    assert len(s.actions) > s.before


def test_words_are_cut_off_again_after_something_was_typed():
    """What was typed makes up for the first cut, but not for words that were spoken at that time."""

    async def scene(s):
        await s.say("sort the list", final=False, gap=0.05)
        await lose_connection(s, "u1")
        await s.say("sort the list the blue one", final=False, gap=0.2)
        s.type("only the first")
        await s.say("sort the list the blue one but", final=False, gap=0.05)
        await lose_connection(s, "u1")
        s.before = len(s.actions)

    s = play(scene, [], then=CLICK, first=0.2, seconds=30)
    assert len(s.actions) == s.before


def test_words_from_before_a_second_cut_do_not_make_up_for_it():
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await lose_connection(s, "u1")
        await s.say("save the file", utterance="u2", final=False)
        await s.say(f"{CUT} but do not", final=False)
        await lose_connection(s, "u1")
        await s.say("save the file", utterance="u2")

    s = play(scene, [], then=CLICK, first=0.2, seconds=30)
    assert s.actions == []


@pytest.mark.parametrize(
    ("text", "state"), [("", "lost"), ("um", "lost"), ("Thank you.", "lost"), ("um", "gap"), ("", "gap")]
)
def test_a_piece_that_is_lost_after_something_was_typed_holds_again(text, state):
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, CUT, "gap"))
        await asyncio.sleep(1)
        s.session.typed(m.Typed(1, "carry on with that", 2))
        await asyncio.sleep(1)
        s.session.control(m.Control(1, "asked", 3))
        s.before = len(s.actions)
        s.session.spoken(Part("mic", 2, text, state))

    s = play(scene, [], then=CLICK, first=0.2, seconds=30)
    assert 0 < s.before == len(s.actions)


def test_a_sentence_from_before_a_cut_does_not_release_it_later():
    """The silence of a first sentence is noticed 12 s later, and the second one made up only for that."""

    async def scene(s):
        await s.say("sort the list and", final=False, gap=1)
        await s.say("close the window", utterance="u2", gap=1)
        await s.say("but do not", "", utterance="u3", gap=0.5)
        s.before = len(s.actions)
        await s.say("the other", utterance="u4", final=False)

    s = play(scene, [], then=CLICK, first=0.2, seconds=30)
    assert len(s.actions) == s.before


@pytest.mark.parametrize("end", ["click save", "click safe", "click Save.", "click"])
def test_the_end_of_one_sentence_is_not_the_end_of_another(end):
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await s.say("click save", utterance="u2", final=False, gap=0.05)
        await lose_connection(s, "u1")
        await asyncio.sleep(1)
        await s.say(end, utterance="u2")

    s = play(scene, [], then=CLICK, first=0.2, seconds=30)
    assert s.actions == []


def test_a_sentence_that_began_after_the_silence_counts_once_it_ends():
    async def scene(s):
        await s.say("sort the list and", final=False, gap=5)
        await s.say("close the window", utterance="u2", final=False, gap=9)
        s.before = len(s.model.asked)
        await s.say("close the window", utterance="u2")

    s = play(scene, [], then=CLICK, first=0.2, seconds=8)
    assert len(s.model.asked) > s.before
    assert ("working", 1) in s.states[-3:]


@pytest.mark.parametrize("track", ["mic", "words"])
@pytest.mark.parametrize("wait", [5, 45])
@pytest.mark.parametrize(
    "later", ["open the settings", "open the sittings and click um", "Open the settings and. Thank you."]
)
def test_words_that_are_taken_back_late_release_nothing(later, wait, track):
    said = "open the settings and click"

    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        if track == "mic":
            s.session.spoken(Part("mic", 1, said, "gap"))
            await asyncio.sleep(wait)
            s.session.spoken(Part("mic", 1, later, "final"))
        else:
            s.session.heard(m.WordUpdate("u1", said, False))
            await break_off(s)
            await asyncio.sleep(wait)
            s.session.heard(m.WordUpdate("u1", later, True))

    s = play(scene, [], then=CLICK, first=0.2, seconds=20)
    assert s.actions == []


@pytest.mark.parametrize(
    ("known", "now"), [("and do", "and don't"), ("and s", "and stop"), ("and can", "and cancel")]
)
def test_a_word_that_grows_into_a_warning_holds_until_the_next_words(known, now):
    async def scene(s):
        await s.say(f"print the report {known}", final=False, gap=0.05)
        await lose_connection(s, "u1")
        await s.say(f"print the report {now}", final=False, gap=0.5)
        assert s.session._way_out.held
        await until_asked(s)
        assert s.session._way_out.held
        s.before = len(s.model.asked)
        await s.say("um carry on and print it", utterance="u2")

    s = play(scene, seconds=3)
    given = " ".join(message.text for call in s.model.asked[s.before :] for message in call.messages[1:])
    assert "carry on" in given
    assert "report" not in given


@pytest.mark.parametrize("wait", [9, 14, 25])
@pytest.mark.parametrize("first", ["um", "so", "Thank you"])
@pytest.mark.parametrize("cut", CUTS)
def test_somebody_who_hesitates_for_long_is_still_heard(first, cut, wait):
    """The number is not closed while they speak, or the device would refuse what comes of their words."""

    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await cut(s, "u1")
        await asyncio.sleep(1)
        await s.say(first, utterance="u2", final=False, gap=wait)
        assert "ignored" not in {state for _, state in answers(s, 2)}
        s.before = len(s.actions)
        await s.say(f"{first} close the window instead", utterance="u2")

    s = play(scene, [], then=CLICK, first=0.2, seconds=5)
    assert len(s.actions) > s.before


def test_the_question_is_not_repeated_after_every_noise():
    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await lose_the_words(s, "u1")
        for number in range(5):
            await s.say("um", "", utterance=f"n{number}", gap=3)

    s = play(scene, [], then=CLICK, first=0.2, seconds=2)
    assert len(s.said) == 1


async def lose_silent_speech(s, _):
    s.ask += 1
    s.session.control(m.Control(1, "asked", s.ask))
    await break_off(s)


@pytest.mark.parametrize("noise", NOISES)
def test_a_noise_does_not_make_up_for_speech_that_was_lost_before_its_first_word(noise):
    marks = []

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(1)
        await lose_silent_speech(s, "")
        marks.append(len(s.events))
        await s.say(noise, utterance="u2")

    clicks = [f'click {n * 90} 5 button "B{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.2, seconds=60)
    check_only_asks(s, marks[0], 2)


@pytest.mark.parametrize("noise", NOISES)
@pytest.mark.parametrize("name", ["u1", "u2"])
def test_a_noise_does_not_bring_back_a_request_that_was_given_up(name, noise):
    """Nobody said it again, so nothing is held any more, and nobody knows the words any more."""

    def then(turn):
        return CLICK if any(CUT in part.text for part in turn.messages) else "ignore"

    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await lose_the_words(s, "u1")
        await asyncio.sleep(40)
        assert s.session.task is None
        text = noise if name == "u2" else f"{CUT} {noise}"
        await s.say(text, utterance=name)

    s = play(scene, [], then=then, first=0.2, seconds=60)
    assert s.actions == []


def test_a_piece_that_turns_out_to_be_missing_late_is_not_overlooked():
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, "um", "gap"))
        await asyncio.sleep(45)
        s.session.spoken(Part("mic", 1, "um", "lost"))
        await asyncio.sleep(0.5)
        s.session.control(m.Control(1, "asked", 2))
        s.session.spoken(Part("mic", 2, "click general", "final"))

    s = play(scene, [], then=CLICK, first=0.2, seconds=20)
    assert s.actions == []


@pytest.mark.parametrize("end", ["", "um"])
def test_a_sound_during_work_may_have_been_the_start_of_stop(end):
    """ "Um", and then its end is lost: that holds the work. A whole "um" does not."""

    async def scene(s):
        await s.say("sort the list")
        await asyncio.sleep(0.5)
        await s.say("um", end, utterance="u2", gap=0.05)
        s.sent = len(s.actions)

    clicks = [f'click {n * 90} 5 button "{n}"' for n in range(1, 11)]
    s = play(scene, clicks, first=0.2, seconds=5)
    assert (len(s.actions) > s.sent) == bool(end)


# ---- Speech without words and without other work


def answers(s, ask):
    return [(at, d["state"]) for at, t, d in s.events if t == m.TASK and d["ask"] == ask]


def test_every_noise_is_answered_before_the_device_gives_up():
    """The device waits 10 s after the person is silent. Enough unanswered noises look like a dead server."""

    async def scene(s):
        for number in range(1, 7):
            s.at = asyncio.get_running_loop().time()
            s.session.control(m.Control(1, "asked", number))
            await asyncio.sleep(9)
            assert [state for at, state in answers(s, number) if at == s.at] == ["listening"]

    s = play(scene, seconds=60)
    assert {answers(s, number)[-1][1] for number in range(1, 7)} == {"ignored"}
    assert s.model.asked == []


def test_somebody_who_takes_long_to_begin_is_not_cut_off():
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.numbered, s.ask = {"u1"}, 1
        await asyncio.sleep(20)
        await s.say("open the settings")

    s = play(scene, then=CLICK, seconds=3)
    assert "ignored" not in {state for _, state in answers(s, 1)}
    assert "General" in s.labels


def test_a_sound_that_is_not_a_word_is_answered_in_time_too():
    async def scene(s):
        await s.say("um", final=False)
        await asyncio.sleep(8)

    s = play(scene, seconds=1)
    assert answers(s, 1)[0][1] == "listening"
    assert answers(s, 1)[0][0] <= 8


def test_speech_without_words_that_lost_its_connection_gets_no_listening_again():
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        await asyncio.sleep(1)
        await break_off(s)

    s = play(scene, seconds=60)
    assert [state for _, state in answers(s, 1)] == ["listening", "ignored"]


@pytest.mark.parametrize("words", ["and click general", "and"])
def test_a_sentence_that_fell_silent_while_we_asked_holds_too(words):
    """Our question about an earlier sentence was open meanwhile, so nobody watched this one."""

    async def scene(s):
        await s.say(CUT, final=False, gap=0.05)
        await lose_connection(s, "u1")
        await asyncio.sleep(1)
        s.ask += 1
        s.session.typed(m.Typed(1, "carry on with that", s.ask))
        await asyncio.sleep(4)
        await s.say(words, utterance="u2", final=False)
        await asyncio.sleep(12.5)
        s.before = len(s.actions)

    s = play(scene, [], then=CLICK, first=0.2, seconds=60)
    assert 0 < s.before == len(s.actions)


@pytest.mark.parametrize("end", [("open the settings click General", "gap"), ("", "final"), ("", "gap")])
def test_a_sentence_that_was_given_up_and_goes_on_can_be_cut_again(end):
    """The update that loses the end has no new words."""

    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        s.session.spoken(Part("mic", 1, "open the settings", "lost"))
        await asyncio.sleep(2)
        s.session.spoken(Part("mic", 1, "open the settings", "gap"))
        await asyncio.sleep(3)
        s.session.typed(m.Typed(1, "send the mail", 2))
        await asyncio.sleep(1)
        s.session.spoken(Part("mic", 1, "open the settings click General", "live"))
        await asyncio.sleep(0.3)
        s.before = len(s.actions)
        s.session.spoken(Part("mic", 1, *end))

    s = play(scene, [], then=CLICK, first=0.2, seconds=30)
    assert 0 < s.before == len(s.actions)


@pytest.mark.parametrize("cut", CUTS)
def test_a_sentence_that_overlaps_the_answer_can_be_cut_too(cut):
    async def scene(s):
        await s.say(CUT, "", gap=0.1)
        await asyncio.sleep(5)
        await s.say("sort the list", utterance="u2", final=False)
        await s.say("close the window", utterance="u3")
        assert s.actions
        await cut(s, "u2")
        s.before = len(s.actions)
        if cut is fall_silent:
            await s.say("and open the mail", utterance="u4")

    s = play(scene, [], then=CLICK, first=0.1, seconds=30)
    if cut is fall_silent:  # a whole sentence was said since, so that one counts
        assert not any("sort the list" in message.text for message in s.model.asked[-1].messages)
    else:
        assert len(s.actions) == s.before
