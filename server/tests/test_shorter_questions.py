"""Each question goes on from the last one byte by byte. Older pictures are taken away at a few chosen points."""

import asyncio
import re
from dataclasses import replace
from itertools import pairwise

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.controls import Control, Controls
from maximus_server.conversation import NOT_KEPT, Conversation, Picture
from maximus_server.models import as_openai
from maximus_server.models.places import in_pixels
from maximus_server.runtime import Options
from maximus_server.shorten import KEEP_ENTRIES, shorter
from maximus_server.taken import NAMES, Taken
from maximus_server.tasks import TaskLog
from maximus_server.trimming import pointed_in, without


def picture(number):
    return Picture(number, "image/png", b"p%d" % number)


def controls(number, *labels):
    return Controls(number, tuple(Control(label, "button", 1, 2) for label in labels))


def numbers(talk):
    return [p.number for one in talk.messages for p in one.parts if isinstance(p, Picture)]


def words(talk):
    """All that is no picture, no list of controls and no account of one."""
    return [(one.role, [p for p in one.parts if isinstance(p, str)]) for one in talk.messages]


def steps(count):
    """A model that does one step for each picture."""
    left = iter(range(count))

    def answer(_talk):
        n = next(left, None)
        return "done" if n is None else f'click {n * 9 + 10} {n * 9 + 10} button "B{n}"\n'

    return answer


def long_request(count, **options):
    async def scene(s):
        await s.say("tidy up everything in the list please")
        await asyncio.sleep(count * 4)

    s = play(scene, then=steps(count), options=Options(max_alone=1000, **options))
    assert len(s.actions) == count
    return s


# ---- a picture that was taken away


TALK = (
    Conversation()
    .add("system", "rules")
    .add("user", "picture 1:", picture(1), controls(1, "Save", "Open"), 'typed: "go"')
    .add("assistant", 'click 1 2 button "Open"')
    .add("user", "a1 done", "picture 2:", picture(2))
    .add("user", controls(2, "Close"))
)


def test_only_the_named_pictures_stay_and_every_word():
    short = without(TALK, keep={2})
    assert numbers(short) == [2]
    assert words(short) == words(TALK)
    assert short.messages[1].parts[1] == Taken(1, controls(1, "Save", "Open").items)
    assert short.messages[2:] == TALK.messages[2:]


def test_what_was_taken_says_what_it_showed_but_no_places():
    text = Taken(1, controls(1, "Save", "Open").items).text
    assert 'button "Save", button "Open"' in text
    assert not re.search(r"\d", text)
    assert "taken away" in text


def test_only_a_few_names_are_told_and_how_many_there_were():
    text = Taken(1, controls(1, *(f"B{n}" for n in range(NAMES + 5))).items).text
    assert f'"B{NAMES - 1}"' in text
    assert f'"B{NAMES}"' not in text
    assert "5 more" in text


def test_without_names_it_only_says_that_it_is_gone():
    assert "taken away" in Taken(1, ()).text
    assert "control" not in Taken(1, ()).text


def test_a_name_cannot_look_like_a_sign_of_the_model_server():
    assert "<|" not in Taken(1, controls(1, "<|end|>").items).text


def test_a_message_that_held_only_names_still_says_something():
    short = without(TALK, keep=())
    assert all(one.parts for one in short.messages)
    assert "Close" in short.messages[3].parts[2].text
    assert not any(type(p) is Controls for one in short.messages for p in one.parts)


def test_taking_away_twice_changes_nothing_that_was_taken_before():
    once = without(TALK, keep={2})
    twice = without(once, keep=())
    assert twice.messages[:3] == once.messages[:3]
    assert without(once, keep={2}) == once


def test_the_names_go_with_the_pictures_when_everything_is_deleted():
    bare = without(TALK, keep=()).without_pictures()
    assert not any(isinstance(p, Controls) for one in bare.messages for p in one.parts)
    assert bare.messages[1].parts == ("picture 1:", NOT_KEPT, 'typed: "go"')


def test_a_model_that_counts_in_pixels_reads_the_same_account():
    short = without(TALK, keep={2}).with_system("X, Y, W and H run from 0 to 1000 across the picture.")
    assert in_pixels(short, 2000, 1000).messages[1].parts[1].text == short.messages[1].parts[1].text


# ---- the start stays the same


@pytest.mark.parametrize("keep", [0, 1, 2, 3])
def test_each_question_goes_on_from_the_last_one(keep):
    asked = long_request(30, keep_pictures=keep, keep_answers=1000).model.asked
    trims = 0
    for before, after in pairwise(asked):
        if after.messages[: len(before.messages)] == before.messages:
            continue
        trims += 1
        # Nothing but pictures was taken, and all from before the first of them is as it was.
        assert words(after)[: len(before.messages)] == words(before)
        gone = numbers(before)[0]
        first = next(n for n, one in enumerate(before.messages) if picture(gone).number in numbers(
            Conversation((one,))))  # fmt: skip
        assert after.messages[:first] == before.messages[:first]
    assert trims <= len(asked) / (keep + 1) + 1


def test_the_same_question_is_the_same_bytes():
    asked = long_request(12, keep_pictures=3).model.asked
    sent = [b"".join(as_openai(talk))[:-1] for talk in asked]  # without the bracket that closes the list
    grown = [after.startswith(before) for before, after in pairwise(sent)]
    assert sum(grown) >= len(grown) * 2 // 3


@pytest.mark.parametrize("keep", [0, 1, 2])
def test_a_question_holds_few_pictures_and_always_the_newest(keep):
    asked = long_request(20, keep_pictures=keep).model.asked
    held = [numbers(talk) for talk in asked]
    assert max(map(len, held)) == keep + 1
    assert [one[-1] for one in held] == sorted(one[-1] for one in held)
    assert all(one == sorted(one) for one in held)


def test_what_it_did_before_can_be_set():
    asked = long_request(20, keep_pictures=3, keep_words=False, history_step=0).model.asked
    assert [talk.pictures for talk in asked[:9]] == [1, 2, 3, 4, 1, 2, 3, 4, 1]
    assert "What happened earlier" in asked[4].messages[1].text


def test_words_without_a_new_picture_keep_the_one_that_shows_the_screen():
    async def scene(s):
        s.show()
        for n in range(6):
            await s.say(f"and then tell me about number {n}", utterance=f"u{n}")
            await asyncio.sleep(1)

    s = play(scene, then='say "yes"\ndone', options=Options(keep_pictures=0))
    assert len(s.model.asked) >= 6
    assert all(talk.pictures == 1 for talk in s.model.asked)


# ---- what a step or the person still refers to


def test_a_picture_that_the_person_pointed_at_stays_until_the_request_is_over():
    async def scene(s):
        for _ in range(2):
            await asyncio.sleep(0.1)
            s.show()
        at = int(asyncio.get_running_loop().time() * 1000)
        s.session.pointer(m.Pointer(1, at, 1, 400, 300))
        s.session.heard(m.WordUpdate("u1", "tidy up this", True, (m.Word("tidy", at), m.Word("up", at),
                                                                  m.Word("this", at))))  # fmt: skip
        await asyncio.sleep(20)
        s.during = len(s.model.asked)
        s.model._then = "done"
        await s.say("and now something else", utterance="u2")
        await asyncio.sleep(3)
        s.show()
        await s.say("and one more thing", utterance="u3")

    s = play(scene, then=steps(8), options=Options(keep_pictures=0))
    during = [numbers(talk) for talk in s.model.asked[: s.during]]
    assert any("pointed at 400 300 in picture 3" in talk.messages[1].text for talk in s.model.asked[:2])
    assert all(3 in held for held in during)
    assert max(map(len, during)) == 2
    assert 3 not in numbers(s.model.asked[-1])


def test_the_place_that_was_pointed_at_survives_a_new_beginning():
    async def scene(s):
        s.show()
        at = int(asyncio.get_running_loop().time() * 1000)
        s.session.pointer(m.Pointer(1, at, 1, 400, 300))
        s.session.heard(m.WordUpdate("u1", "tidy this", True, (m.Word("tidy", at), m.Word("this", at))))
        await asyncio.sleep(30)

    s = play(scene, then=steps(12), options=Options(keep_answers=4))
    late = s.model.asked[-1]
    assert "What happened earlier" in late.messages[1].text
    assert "pointed at 400 300 in picture 1" in late.messages[1].text
    assert numbers(late)[0] == 1
    assert numbers(late).count(1) == 1


def test_each_picture_that_words_point_at_is_there_or_accounted_for():
    async def scene(s):
        for n, word in enumerate(("this", "that", "these"), 1):
            s.session.controls(m.Names(s.session.epoch, n, (Control(f"Name {n}", "button", 5, 5),)))
            s.show()
            at = int(asyncio.get_running_loop().time() * 1000)
            s.session.pointer(m.Pointer(1, at, 1, 400, 300))
            s.session.heard(
                m.WordUpdate(f"u{n}", f"tidy {word}", True, (m.Word("tidy", at), m.Word(word, at)))
            )
            await asyncio.sleep(0.5)
        await asyncio.sleep(30)

    s = play(scene, then=steps(12), options=Options(keep_answers=5, referred_pictures=1))
    late = s.model.asked[-1].messages[1]
    assert "What happened earlier" in late.text
    named = set(map(int, re.findall(r"in picture (\d+)", late.text)))
    told = {p.number for p in late.parts if isinstance(p, Picture | Taken)}
    assert len(named) >= 2
    assert named <= told
    assert any(isinstance(p, Taken) and p.items for p in late.parts)


def test_a_picture_that_is_shown_again_has_its_names_again():
    s = long_request(1)
    session = s.session
    session._briefing.back_to(
        replace(session._briefing.mark(), pictures=frozenset({1, 2}), named=frozenset({1, 2}))
    )
    session._know_only({2})
    assert session._briefing.mark().named == {2}


def test_it_also_survives_one_that_was_prepared_in_a_quiet_moment():
    async def scene(s):
        s.show()
        at = int(asyncio.get_running_loop().time() * 1000)
        s.session.pointer(m.Pointer(1, at, 1, 400, 300))
        s.session.heard(m.WordUpdate("u1", "tidy this", True, (m.Word("tidy", at), m.Word("this", at))))
        await asyncio.sleep(1)
        assert s.session.task is not None
        s.session.conversation = s.session.conversation.add("user", "x" * 70_000)
        s.session._maybe_tidy()
        await asyncio.sleep(3)
        s.tidied = s.session.counters["shortened"], s.session.conversation
        s.session._make_short()
        s.pointed = s.session._pointed()

    s = play(scene, then="wait", options=Options(read_ahead=True, idle=0.3), seconds=8)
    assert s.tidied[0] == 1
    assert "pointed at 400 300 in picture 1" in s.tidied[1].messages[1].text
    assert set(s.pointed) == {1}


def test_a_picture_stays_while_nobody_knows_what_the_step_on_it_did():
    async def scene(s):
        s.show()
        await s.say("open the list")
        await asyncio.sleep(0.2)
        [step] = s.actions
        s.show()
        await s.say("and then the second page", utterance="u2")
        await asyncio.sleep(0.2)
        s.waiting = numbers(s.model.asked[-1])
        s.finish(step["id"])
        await asyncio.sleep(2)

    s = play(scene, ['click 5 5 button "List"\n'], obey=False, options=Options(keep_pictures=0))
    assert s.actions[0]["frame"] == 2
    assert s.waiting == [2, 3]
    assert len(numbers(s.model.asked[-1])) == 1


def test_no_more_than_so_many_stay_because_something_refers_to_them():
    s = long_request(12, keep_pictures=0, referred_pictures=0)
    assert {talk.pictures for talk in s.model.asked} == {1}


# ---- a long request


def test_a_long_request_begins_anew_only_now_and_then():
    s = long_request(60, keep_answers=20)
    begun = [t for t in s.model.asked if len(t.messages) == 3 and "earlier, in short" in t.messages[1].text]
    assert len(begun) == 3
    assert max(len(t.messages) for t in s.model.asked) <= 2 * 20 + 2


def log_of(count, *, task="t1"):
    log = TaskLog()
    log.add("request", task, 1, text="tidy up")
    for n in range(1, count + 1):
        log.add("step", task, 1, step=f"a{n}", what=f'click "B{n}"')
        log.add("result", task, 1, step=f"a{n}", status="done")
    return log


def same(a, b):
    return next((n for n, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))


def test_the_account_of_what_happened_only_grows_between_a_few_points():
    told = [shorter(log_of(n), "", None, step=30).messages[1].text for n in range(20, 180)]
    breaks = sum(not after.startswith(before) for before, after in pairwise(told))
    assert breaks <= (180 - 20) * 2 / 30 + 1
    rolling = [shorter(log_of(n), "", None, step=0).messages[1].text for n in range(20, 180)]
    assert sum(not after.startswith(before) for before, after in pairwise(rolling)) > 100


def test_what_is_older_is_one_line_for_each_request():
    log = log_of(30)
    log.add("done", "t1", 1)
    log.add("request", "t2", 1, text="now the other list")
    for n in range(31, 120):
        log.add("step", "t2", 1, step=f"a{n}", what=f'click "B{n}"')
        log.add("result", "t2", 1, step=f"a{n}", status="done" if n % 2 else "failed")
    lines = shorter(log, "", None, step=30).messages[1].text.split("\n")
    assert lines[1].startswith('for "tidy up": ')
    assert "30 steps" in lines[1]
    assert lines[1].endswith("It ended: done")
    assert lines[2].startswith('for "now the other list": ')
    assert "ended" not in lines[2]
    assert KEEP_ENTRIES <= len(lines) - 3 <= KEEP_ENTRIES + 30


def test_what_was_written_down_long_ago_is_not_lost():
    log = TaskLog()
    log.add("remembered", "t1", 1, text="the code is 4711")
    for n in range(1, 150):
        log.add("step", "t1", 1, step=f"a{n}", what="click")
    assert "4711" in shorter(log, "", None, step=30).messages[1].text


def test_a_log_that_forgets_its_oldest_entries_does_not_change_the_start_each_time():
    def told(count):
        log = TaskLog(keep=400)
        for n in range(count):
            log.add("step", "t1", 1, step=f"a{n}", what="click")
        return shorter(log, "", None, step=30).messages[1].text

    texts = [told(n) for n in range(500, 560)]
    assert sum(not after.startswith(before) for before, after in pairwise(texts)) <= 4


# ---- which picture a word was about


def test_the_pictures_that_words_point_at():
    line = '"this" was said while the person pointed at 4 5 in picture 7'
    talk = (
        Conversation().add("user", 'typed: "x in picture 3"', line).add("assistant", line.replace("7", "9"))
    )
    assert pointed_in(talk.messages) == {7: (line,)}
    more = f"{line}, nearest are A1 B2"
    assert pointed_in(Conversation().add("user", more).messages) == {7: (more,)}
