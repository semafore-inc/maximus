"""Everybody shares one event loop. No text that somebody sends may hold it up for the others."""

import asyncio
import itertools
import random
import time

import pytest
from stage import Stage, play, run_virtual

from maximus_server import hearing, noes, once
from maximus_server import messages as m
from maximus_server.clauses import Clause
from maximus_server.hearing import count_words, what_follows
from maximus_server.joining import Part
from maximus_server.listener import MAX_REQUEST_CHARS, TOO_MUCH
from maximus_server.messages import MAX_TYPED_CHARS
from maximus_server.noes import Noes
from maximus_server.refusals import How, Said, still_refused, understand
from maximus_server.rules import plain
from maximus_server.spelling import looks_alike, missing

LETTERS = "abcdefghijklmnopqrstuvwxyz"
CLICK = 'click 5 5 button "General"\nwait'
#: The aim is 5 ms for 300 words and 50 ms for anything. A busy machine that tests must not fail for that, and
#: the comparisons of every word with every other took from 200 ms up to 14 s.
OF_300_WORDS, OF_ANYTHING = 0.05, 0.25
#: A machine can be so slow that even this is not enough. Then a text four times as long may take twice that
#: much longer, compared with a short one in the same run, but never more than anything may. If every word is
#: compared with every other, it takes 12 to 16 times as long.
SHORT, MINUTES, GROWTH = 400, 1600, 8


def repeated(*words, chars=MAX_TYPED_CHARS):
    return " ".join(itertools.islice(itertools.cycle(words), chars))[:chars].strip()


def unlike(chars, seed):
    dice = random.Random(seed)
    return " ".join("".join(dice.choices(LETTERS, k=5)) for _ in range(chars // 6))


SHAPES = {
    "speech": lambda n, seed: repeated(
        *[
            "open",
            "the",
            "settings",
            "and",
            "then",
            "click",
            "the",
            "blue",
            "button",
            "in",
            "the",
            "corner",
            "so",
            "we",
            "can",
            "see",
            "it",
        ][seed:],
        chars=n,
    ),
    "other words": unlike,
    "pairs of letters": lambda n, seed: repeated(*(a + b for a in LETTERS[seed:] for b in LETTERS), chars=n),
    "letters": lambda n, seed: repeated(*LETTERS[seed:], chars=n),
    "do not": lambda n, seed: repeated(*("don't", "send", "it")[seed:], chars=n),
    "do not press": lambda n, seed: "don't press " + repeated(*LETTERS[seed:], chars=n - 12),
    "sentences": lambda n, seed: repeated(*("send.", "stop.")[seed:], chars=n),
    "commas": lambda n, seed: repeated(*("don't,", "send,", "open,")[seed:], chars=n),
    "sounds": lambda n, seed: repeated(*("um", "uh", "thank", "you")[seed:], chars=n),
    "spaces": lambda n, seed: f"open{' ' * (n - 10)}it{seed}",
    "one word": lambda n, seed: "a" * (n - seed),
}


async def as_words(s, first, second):
    for n, (text, final) in enumerate([(first[: len(first) // 2], False), (second, False), (first, True)]):
        s.session.heard(m.WordUpdate("u1", text, final))
        await asyncio.sleep(0.1 * (n + 1))


async def as_parts(s, first, second):
    s.session.spoken(Part("mic", 1, first, "gap"))
    await asyncio.sleep(1)
    s.session.spoken(Part("mic", 2, second, "live"))
    await asyncio.sleep(0.1)
    s.session.spoken(Part("mic", 2, first, "final"))


async def as_text(s, first, second):
    s.session.typed(m.Typed(1, first, 1))
    await asyncio.sleep(0.5)
    s.session.typed(m.Typed(1, second, 2))


def slowest(monkeypatch, scene, *texts):
    """How long the event loop was held up at most, in seconds of work. The best of three runs."""
    run = asyncio.Handle._run

    def once_more():
        times = []

        def timed(handle):
            began = time.process_time()
            run(handle)
            times.append(time.process_time() - began)

        async def main():
            stage = Stage(then='click 5 5 button "Send"\nclick 9 9 button "Delete"\nwait', first=0.01)
            stage.show()
            stage.session.control(m.Control(1, "asked", 1))
            with monkeypatch.context() as patch:
                patch.setattr(asyncio.Handle, "_run", timed)
                await scene(stage, *texts)
                await asyncio.sleep(1)
                stage.session.control(m.Control(2, "stop"))
                await asyncio.sleep(0.1)
            stage.runtime.close()
            assert stage.runtime.failures == []

        run_virtual(main())
        return max(times)

    return min(once_more() for _ in range(3))


@pytest.mark.parametrize("scene", [as_words, as_parts, as_text])
@pytest.mark.parametrize("shape", SHAPES)
def test_no_text_holds_up_the_others(monkeypatch, scene, shape):
    first, second = (SHAPES[shape](MAX_TYPED_CHARS, seed) for seed in (0, 1))
    assert slowest(monkeypatch, scene, first, second) < OF_ANYTHING


@pytest.mark.parametrize("scene", [as_words, as_parts, as_text])
@pytest.mark.parametrize("shape", ["speech", "other words", "do not"])
def test_minutes_of_speech_cost_next_to_nothing(monkeypatch, scene, shape):
    short, long = (
        slowest(monkeypatch, scene, *(SHAPES[shape](chars, seed) for seed in (0, 1)))
        for chars in (SHORT, MINUTES)
    )
    assert long < max(OF_300_WORDS, min(OF_ANYTHING, GROWTH * short))


def test_a_request_of_very_many_words_holds_up_nobody(monkeypatch):
    async def scene(s):
        for n in range(100):
            s.session.typed(m.Typed(1, SHAPES["do not"](MAX_TYPED_CHARS, n % 2), n + 1))
            await asyncio.sleep(0.02)

    assert slowest(monkeypatch, scene) < OF_ANYTHING


# ---- a request that gets too long


def test_a_request_that_gets_too_long_ends_and_says_so():
    async def scene(s):
        for n in range(1, 5):
            s.session.typed(m.Typed(1, SHAPES["speech"](MAX_REQUEST_CHARS // 3, 0), n))
            await asyncio.sleep(0.05)

    s = play(scene, then=CLICK, first=1.0, seconds=20)
    assert s.said == [TOO_MUCH]
    assert s.of(m.TASK)[-1]["state"] == "failed"
    assert s.actions == []
    assert s.session.task is None


def test_the_rest_of_the_sentence_that_was_too_much_asks_for_nothing():
    async def scene(s):
        await s.say(SHAPES["speech"](MAX_TYPED_CHARS, 0))
        await s.say(SHAPES["speech"](MAX_TYPED_CHARS - 50, 0), utterance="u2")
        await s.say(SHAPES["speech"](500, 0), "and now click general", utterance="u3", gap=0.3)

    s = play(scene, then=CLICK, first=1.0, seconds=20)
    assert s.said == [TOO_MUCH]
    assert s.actions == []


def test_a_no_in_what_was_too_much_still_counts():
    async def scene(s):
        await s.say(SHAPES["speech"](MAX_TYPED_CHARS, 0))
        await s.say(SHAPES["speech"](MAX_TYPED_CHARS - 50, 0), utterance="u2")
        await s.say(f"{SHAPES['speech'](500, 0)}. Don't send it", utterance="u3")
        await asyncio.sleep(1)
        await s.say("open the settings", utterance="u4")

    s = play(scene, then='click 5 5 button "Send"\nwait', first=0.5, seconds=20)
    assert s.said[0] == TOO_MUCH
    assert s.actions == []


def test_the_next_request_after_one_that_was_too_long_works():
    async def scene(s):
        s.session.typed(m.Typed(1, SHAPES["speech"](MAX_TYPED_CHARS, 0), 1))
        s.session.typed(m.Typed(1, SHAPES["speech"](MAX_TYPED_CHARS, 0), 2))
        s.session.typed(m.Typed(1, "and this", 3))
        await asyncio.sleep(1)
        s.session.typed(m.Typed(1, "open the settings", 4))

    s = play(scene, then=CLICK, first=0.5, seconds=20)
    assert s.said[0] == TOO_MUCH
    assert set(s.labels) == {"General"}


def test_speech_that_grew_too_long_over_many_cuts_is_asked_for_again():
    async def scene(s):
        s.session.control(m.Control(1, "asked", 1))
        for n in range(4):
            s.session.spoken(Part("mic", n, SHAPES["speech"](3000, 0), "gap"))
            await asyncio.sleep(0.2)
        s.session.spoken(Part("mic", 5, "and click general", "final"))

    s = play(scene, then=CLICK, first=0.1, seconds=5)
    assert s.actions == []
    assert "did not hear all" in s.said[0]


# ---- what makes it quick changes no answer


def test_what_follows_is_found_as_before():
    words = [
        "um",
        "two",
        "hundred",
        "and",
        "twenty",
        "five",
        "apples",
        ".",
        "don't",
        ",",
        "um",
        "three",
        "twenty",
        "press",
        "one",
        "two",
    ]
    for count in range(-1, len(words) + 2):
        slow = max((n for n in range(len(words) + 1) if count_words(words[:n]) <= count), default=None)
        if slow is not None:
            assert what_follows(words, count).endswith(" ".join(words[slow:]))


@pytest.mark.parametrize(
    ("words", "others", "lost"),
    [
        ("open the settings", "open the setings", ()),
        ("open the settings", "settings open the", ()),
        ("delete the red one", "delete the blue one", (2,)),
        ("page 12", "page 13", (1,)),
        ("a b", "", (0, 1)),
    ],
)
def test_a_word_is_missing_only_if_no_word_near_it_is_like_it(words, others, lost):
    assert missing(words.split(), others.split()) == (lost, False)


def test_words_that_change_all_at_once_are_too_many_to_compare():
    old, new = unlike(6000, 1).split(), unlike(6000, 2).split()
    assert missing(old, new)[1]


def test_a_few_words_that_change_in_a_long_text_are_compared():
    old = unlike(MAX_TYPED_CHARS, 1).split()
    new = [f"{word}s" if n % 200 == 0 else word for n, word in enumerate(old)]
    assert missing(old, new) == ((), False)


def test_a_word_longer_than_any_has_to_be_the_same():
    assert looks_alike("a" * 60, "a" * 60)
    assert not looks_alike("a" * 60, "a" * 61)


def test_a_long_refusal_is_read_to_its_end():
    said = f"don't {repeated('worse', 'and', 'green', chars=6000)} send it"
    assert "send" in still_refused([Said(said)])


# ---- how often a text is looked at. A clock would not notice each of these


def test_a_step_does_not_read_the_whole_request_again(monkeypatch):
    read = []
    monkeypatch.setattr(noes, "understand", lambda text: read.append(text) or understand(text))

    async def scene(s):
        for n in range(5):
            await s.say(f"open file {n}", utterance=f"u{n}")
            await asyncio.sleep(2)

    s = play(scene, then=CLICK, first=0.1, seconds=5)
    assert len(s.actions) >= 5
    assert read
    assert len(read) == len(set(read))


def test_a_long_gap_in_a_text_is_nothing():
    began = time.process_time()
    understand(f"open{' ' * MAX_TYPED_CHARS}it")
    assert time.process_time() - began < 0.03  # 0.1 if every space is tried as the first one


def test_the_same_question_about_the_noes_is_answered_from_memory(monkeypatch):
    asked = []
    monkeypatch.setattr(noes, "still_refused", lambda *args: asked.append(args) or still_refused(*args))
    kept, said = Noes(), [Said("don't send it"), Said("open it")]
    for _ in range(3):
        kept.refused([said, said], frozenset())
    assert len(asked) == 2  # without and with the earlier ones


def test_a_long_speech_is_not_counted_from_the_start_for_every_word(monkeypatch):
    counted = []
    monkeypatch.setattr(hearing, "count_words", lambda words: counted.append(1) or count_words(words))
    what_follows(["word"] * 2000, 1000)
    assert len(counted) < 20


def test_a_clause_is_looked_through_once_for_each_group():
    class Group(frozenset):
        looked = 0

        def __contains__(self, word):
            Group.looked += 1
            return super().__contains__(word)

    group, clause = Group({"or"}), Clause("a, b or c " * 100)
    assert clause.next_place(group, 0) == 2
    assert clause.next_place(group, 3) == 6
    assert clause.has_before(group, 3)
    assert not clause.has_before(group, 2)
    assert Group.looked == len(clause)


# ---- nobody's words are kept


def test_what_was_read_is_kept_for_one_message_only():
    calls = []
    read = once.once(lambda text: calls.append(text) or text.upper())
    with once.one_message():
        assert read("a") == read("a") == "A"
        with once.one_message():
            read("a")
        read("a")
    assert calls == ["a"]
    read("a")
    assert calls == ["a", "a"]


def test_a_timer_does_not_keep_what_was_read():
    async def scene(s):
        await s.say("open the settings")

    play(scene, then=CLICK)
    assert once._known.texts is None
    assert plain("A b") == "a b"


def test_the_noes_of_a_session_keep_only_the_words_of_the_request():
    kept = Noes()
    first, second = Said("don't send it"), Said("yes", How.YES, about="Send it?")
    assert kept.refused([[first]], frozenset()) == (frozenset({"send"}), frozenset({"send"}))
    assert kept.refused([[first, second]], frozenset({"close"})) == (frozenset(), frozenset({"close"}))
    kept.refused([[second]], frozenset())
    assert first.text not in kept._texts
    kept.forget()
    assert (kept._texts, kept._questions, kept._asked) == ({}, {}, None)
