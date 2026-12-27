"""A request such as "tell me when the download is finished" stays open, and looks at the screen when it changes."""

import asyncio
from dataclasses import replace
from itertools import pairwise

import pytest
from stage import Stage, listens, play
from test_live_view import feed, looks
from test_pictures_are_deleted import kept

from maximus_server import messages as m
from maximus_server.conversation import Picture
from maximus_server.models import ModelError
from maximus_server.prompt import ACTION_PROMPT, LIVE_RULE
from maximus_server.runtime import Options
from maximus_server.traffic import Traffic

WAIT = 'wait "the download is finished"'
TELL = "tell me when the download is finished"
OPEN = 'click 500 300 button "Open"\n'
STOPPED = "I have stopped watching after 30 minutes. I did not see it happen."


def newest(talk):
    return [p.number for x in talk.messages for p in x.parts if isinstance(p, Picture)][-1]


def until(number, then='done "It is finished."', wait=WAIT):
    """A model that waits until this picture is there."""
    return lambda talk: then if newest(talk) >= number else wait


async def ask(s, text=TELL, view="live"):
    await looks(s, view)
    await s.say(text)


def times(s, start=0):
    return [round(at, 2) for at in s.asked_at if at >= start]


class Watched(Stage):
    """Notes when the model is asked."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.asked_at, stream = [], self.model.stream

        async def noted(talk, **how):
            self.asked_at.append(asyncio.get_running_loop().time())
            async for piece in stream(talk, **how):
                yield piece

        self.model.stream = noted


def watch(scene, *args, **kwargs):
    return play(scene, *args, stage=Watched, **kwargs)


# ---- It waits, and then it tells -----------------------------------------------------------------


def test_the_person_is_told_once_it_happens():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(600)
        s.shown = 99
        s.show()

    s = watch(scene, then=until(100), seconds=5)
    assert s.said == ["It is finished."]
    assert [state for state, _ in s.states][-1] == "done"
    assert "failed" not in [state for state, _ in s.states]
    assert len(s.model.asked) == 2


def test_the_bar_says_what_it_waits_for():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(60)
        s.shown = 99
        s.show()

    tasks = watch(scene, then=until(100), seconds=5).of(m.TASK)
    waiting = [t for t in tasks if t["title"] == "Waiting: the download is finished"]
    assert {t["state"] for t in waiting} == {"working"}
    assert tasks[-1]["title"] == TELL


def test_the_device_hears_often_enough_that_the_request_is_open():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(1500)

    s = watch(scene, then=until(100), seconds=0)
    news = [at for at, topic, _ in s.events if topic == m.TASK]
    assert max(b - a for a, b in pairwise(news)) <= 20
    assert news[-1] > 1480


def test_it_acts_afterwards_as_always():
    async def scene(s):
        await ask(s, "when the download is finished open it")
        await asyncio.sleep(60)
        s.shown = 99
        s.show()

    s = watch(scene, then=lambda t: "done" if "is click" in t.messages[-1].text else until(100, OPEN)(t))
    assert s.labels == ["Open"]
    assert s.states[-1][0] == "done"
    assert len(s.check_model.asked) >= 1


def test_waiting_gives_no_permission():
    """What the person forbade stays forbidden, whatever the screen says afterwards."""

    async def scene(s):
        await ask(s, "tell me when the download is finished but do not delete it")
        await asyncio.sleep(60)
        s.shown = 99
        s.show()

    s = watch(scene, then=until(100, 'click 1 1 button "Delete"\n'), seconds=20)
    assert s.actions == []


# ---- When it looks -------------------------------------------------------------------------------


def test_nothing_is_asked_while_nothing_changes():
    async def scene(s):
        await ask(s)
        s.show(b"same")
        await asyncio.sleep(30)
        for _ in range(300):
            s.show(b"same")
            await asyncio.sleep(1)

    assert len(watch(scene, then=WAIT, seconds=0).model.asked) == 2


def test_the_first_change_is_asked_at_once_and_later_ones_less_and_less_often():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(60)
        s.began = asyncio.get_running_loop().time()
        await feed(s, 200)

    s = watch(scene, then=WAIT, seconds=0)
    asked = times(s, s.began)
    assert asked[0] - s.began <= 0.05
    gaps = [b - a for a, b in pairwise(asked)]
    assert 2 <= gaps[0] <= 2.5
    assert gaps[-1] == pytest.approx(10, abs=0.5)
    assert all(b >= a - 0.3 for a, b in pairwise(gaps))
    assert max(gaps) <= 10.5


def test_after_a_quiet_time_a_change_is_asked_at_once_again():
    async def scene(s):
        await ask(s)
        await feed(s, 200)
        await asyncio.sleep(30)
        s.began = asyncio.get_running_loop().time()
        await feed(s, 5)

    asked = times(s := watch(scene, then=WAIT, seconds=0), 0)
    asked = [at for at in asked if at >= round(s.began, 2)]
    assert asked[0] - s.began <= 0.05
    assert asked[1] - asked[0] <= 2.5


def test_the_last_change_is_never_missed():
    async def scene(s):
        await ask(s)
        await feed(s, 200)
        s.shown = 9999
        s.show()

    assert watch(scene, then=until(10_000), seconds=15).said == ["It is finished."]


def test_what_was_there_for_a_moment_is_seen_too():
    """Only the newest picture every ten seconds would miss a message that is gone after four."""

    async def scene(s):
        await ask(s)
        await feed(s, 200)
        real, s.shown = s.shown, 5000
        await feed(s, 4)
        s.shown = 9000 + real
        s.message = range(5001, 5017)
        await feed(s, 20)

    s = watch(scene, then=WAIT, seconds=0)
    shown = {p.number for t in s.model.asked for x in t.messages for p in x.parts if isinstance(p, Picture)}
    assert shown & set(s.message)


def test_words_of_other_people_go_first():
    traffic = Traffic()

    async def scene(s):
        s.session._traffic = traffic
        await ask(s)
        await asyncio.sleep(60)
        with traffic.question():
            s.show()
            await asyncio.sleep(3)
            s.before = len(s.model.asked)
        await asyncio.sleep(1)

    s = watch(scene, then=WAIT, seconds=0)
    assert s.before == 1
    assert len(s.model.asked) == 2


def test_a_crowd_cannot_keep_a_watch_from_looking_for_ever():
    traffic = Traffic()

    async def scene(s):
        s.session._traffic = traffic
        await ask(s)
        with traffic.question():
            s.shown = 99
            s.show()
            await asyncio.sleep(20)
            s.told = list(s.said)

    assert watch(scene, then=until(100)).told == ["It is finished."]


# ---- It ends -------------------------------------------------------------------------------------


@pytest.mark.parametrize("busy", [False, True])
def test_it_stops_after_half_an_hour_and_says_so(busy):
    async def scene(s):
        await ask(s)
        await (feed(s, 1900, 1) if busy else asyncio.sleep(1900))

    s = watch(scene, then=WAIT)
    ended = next(at for at, t, d in s.events if t == m.TASK and d["state"] == "failed")
    assert 1800 <= ended <= 1805
    assert s.said == [STOPPED]
    assert s.session.task is None


def test_how_long_it_watches_can_be_set():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(70)

    s = watch(scene, then=WAIT, options=Options(watch=60))
    assert s.said == ["I have stopped watching after 1 minute. I did not see it happen."]


@pytest.mark.parametrize("end", ["stop", "off", "words"])
def test_stop_a_pause_and_words_end_it(end):
    async def scene(s):
        await ask(s)
        await asyncio.sleep(60)
        if end == "stop":
            s.session.control(m.Control(2, "stop"))
        elif end == "off":
            await looks(s, "off")
        else:
            await s.say("never mind", utterance="u2")
        await asyncio.sleep(3)
        s.before = len(s.model.asked)
        s.left = s.session.task
        s.shown = 99
        await feed(s, 30)

    s = watch(scene, then=listens(until(100, OPEN)), seconds=0)
    assert s.left is None
    assert s.actions == []
    assert len(s.model.asked) == s.before


def test_new_words_change_what_it_waits_for():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(1000)
        await s.say("tell me when the upload is finished instead", utterance="u2")
        await asyncio.sleep(1000)

    def script(talk):
        return 'wait "the upload is finished"' if "upload" in str([x.text for x in talk.messages]) else WAIT

    s = watch(scene, then=script, seconds=0)
    assert s.of(m.TASK)[-1]["title"] == "Waiting: the upload is finished"
    assert s.states[-1][0] == "working"  # the time counts from the new words


def test_the_time_counts_from_the_newest_words():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(1000)
        await s.say("and also tell me when it fails", utterance="u2")
        await asyncio.sleep(1000)
        s.during = s.states[-1][0]
        await asyncio.sleep(1000)

    s = watch(scene, then=WAIT, seconds=0)
    assert (s.during, s.states[-1][0]) == ("working", "failed")


def test_a_new_request_has_its_own_title_again():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(10)
        await s.say("tell me when the upload is finished instead", utterance="u2")
        await asyncio.sleep(10)
        s.shown = 99
        s.show()

    s = watch(scene, then=until(100))
    assert s.states[-1][0] == "done"
    assert "upload" in s.of(m.TASK)[-1]["title"]


def test_somebody_who_begins_to_speak_does_not_wait_for_a_look():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(20)
        s.show()  # the answer to this takes three seconds
        await asyncio.sleep(1)
        s.began = asyncio.get_running_loop().time()
        await s.say("how far", "how far is it", utterance="u2", gap=0.6)

    s = watch(scene, then=WAIT, first=3, seconds=10)
    after = [i for i, at in enumerate(s.asked_at) if at >= s.began]
    assert "how far" in s.model.asked[after[0]].messages[-1].text
    assert s.asked_at[after[0]] <= s.began + 1.3


def test_a_look_that_a_noise_ended_is_made_again():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(20)
        s.shown = 99
        s.show()
        await asyncio.sleep(0.02)
        s.began = asyncio.get_running_loop().time()
        s.session.control(m.Control(1, "asked", 2, "speech"))

    s = watch(scene, then=until(100), seconds=10)
    assert s.said == ["It is finished."]
    assert s.asked_at[-1] >= s.began + 2  # there may be words in it


def test_a_question_in_between_is_answered_and_the_watch_goes_on():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(60)
        await s.say("how far is it", utterance="u2")
        await asyncio.sleep(60)
        s.shown = 99
        s.show()

    def script(talk):
        new = "how far" in talk.messages[-1].text
        return 'say "At 40 percent."\nwait' if new else until(100)(talk)

    s = watch(scene, then=script)
    assert s.said == ["At 40 percent.", "It is finished."]
    assert s.states[-1][0] == "done"


def test_talk_with_somebody_else_does_not_end_it():
    async def scene(s):
        await ask(s)
        for number in range(2, 8):
            await asyncio.sleep(60)
            await s.say("Sam did you eat yet", utterance=f"u{number}")
        await asyncio.sleep(60)
        s.shown = 99
        s.show()

    s = watch(scene, then=lambda t: "ignore" if "Sam" in t.messages[-1].text else until(100)(t))
    assert s.said == ["It is finished."]
    assert len(s.model.asked) <= 2 + 6


# ---- What is no watch ----------------------------------------------------------------------------


@pytest.mark.parametrize("view", ["request", None])
def test_without_the_live_view_nothing_is_watched(view):
    async def scene(s):
        if view:
            await looks(s, view)
        await s.say(TELL)
        await feed(s, 10)

    s = watch(scene, then=WAIT)
    assert s.states[-1][0] == "asking"
    assert s.model.asked[0].messages[0].text == ACTION_PROMPT


def test_it_can_be_switched_off():
    async def scene(s):
        await ask(s)

    s = watch(scene, then=WAIT, options=Options(watch=0), seconds=10)
    assert s.states[-1][0] == "asking"
    assert s.model.asked[0].messages[0].text == ACTION_PROMPT


def test_the_rule_is_told_only_with_the_live_view():
    async def scene(s):
        await ask(s, "make it blue")
        await asyncio.sleep(5)
        await looks(s, "request")
        await s.say("make it red", utterance="u2")

    s = watch(scene, then="done")
    first, last = s.model.asked[0], s.model.asked[-1]
    assert first.messages[0].text == ACTION_PROMPT + LIVE_RULE
    assert last.messages[0].text == ACTION_PROMPT


def test_words_that_nobody_understands_are_no_watch():
    async def scene(s):
        await ask(s, "the thing over with")
        await feed(s, 30)

    s = watch(scene, then="wait")
    assert s.states[-1][0] == "asking"
    assert not any("Waiting" in t["title"] for t in s.of(m.TASK))


def test_a_model_that_forgets_what_it_waits_for_is_asked_once():
    async def scene(s):
        await ask(s)
        await feed(s, 60)

    s = watch(scene, then=lambda t: WAIT if "what for" in t.messages[-1].text else "wait", seconds=0)
    assert s.states[-1][0] == "working"
    assert "Waiting: the download is finished" in [t["title"] for t in s.of(m.TASK)]


def test_a_sentence_that_goes_on_is_no_watch_yet():
    async def scene(s):
        await looks(s, "live")
        await s.say("tell me when", "tell me when the", gap=1, final=False)
        s.during = [t["title"] for t in s.of(m.TASK)]
        await s.say(TELL)

    s = watch(scene, then=WAIT)
    assert not any("Waiting" in title for title in s.during)
    assert s.of(m.TASK)[-1]["title"].startswith("Waiting")


def test_a_sentence_that_was_cut_off_is_no_watch():
    async def scene(s):
        await looks(s, "live")
        await s.say(TELL, final=False)
        await asyncio.sleep(20)
        await feed(s, 100)

    s = watch(scene, then=WAIT, seconds=0)
    assert not any("Waiting" in t["title"] for t in s.of(m.TASK))
    assert "asking" in [state for state, _ in s.states]


# ---- The person uses their computer meanwhile ----------------------------------------------------


def test_it_goes_on_while_the_person_uses_the_computer():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(10)
        s.session.control(m.Control(1, "takeover"))
        await feed(s, 30)
        s.shown = 99
        s.show()
        await asyncio.sleep(12)
        s.told = list(s.said)
        s.session.control(m.Control(1, "resume"))

    s = watch(scene, then=until(100))
    assert s.told == ["It is finished."]
    assert s.states[-1][0] == "done"


def test_no_step_comes_while_the_person_uses_the_computer():
    async def scene(s):
        await ask(s, "when the download is finished open it")
        await asyncio.sleep(10)
        s.session.control(m.Control(1, "takeover"))
        s.shown = 99
        s.show()
        await asyncio.sleep(30)
        s.during = len(s.actions)
        s.session.control(m.Control(1, "resume"))
        s.show()

    s = watch(scene, then=lambda t: "done" if "is click" in t.messages[-1].text else until(100, OPEN)(t))
    assert s.during == 0
    assert s.labels == ["Open"]
    assert s.states[-1][0] == "done"


def test_short_use_of_the_computer_costs_no_questions():
    async def scene(s):
        await ask(s)
        for _ in range(50):
            await asyncio.sleep(5)
            s.session.control(m.Control(1, "takeover"))
            await asyncio.sleep(3)
            s.session.control(m.Control(1, "resume"))

    assert len(watch(scene, then=WAIT, seconds=0).model.asked) == 1


# ---- What it costs, and what can go wrong --------------------------------------------------------


def test_the_conversation_does_not_grow():
    async def scene(s):
        await ask(s)
        await feed(s, 1700, 1)

    s = watch(scene, then=WAIT, seconds=0)
    assert 40 < len(s.model.asked) <= Options().max_alone  # however long it lasts
    assert s.said == []
    assert max(talk.pictures for talk in s.model.asked) <= 4
    assert max(len(talk.messages) for talk in s.model.asked) <= 5
    assert len({talk.messages[:3] for talk in s.model.asked[1:]}) == 1  # the same beginning: read once
    assert kept(s.session)
    assert len(kept(s.session)) <= 16


def test_talking_models_do_not_pile_up_pictures_either():
    async def scene(s):
        await ask(s)
        await feed(s, 300)

    s = watch(scene, then=f'say "Not yet."\n{WAIT}', seconds=0)
    assert max(talk.pictures for talk in s.model.asked) <= 4


def test_a_done_that_is_not_true_goes_on_watching():
    async def scene(s):
        await ask(s)
        s.shown = 49
        s.show()
        await feed(s, 60)
        s.shown = 99
        s.show()

    def script(talk):
        early = newest(talk) == 50 and "check:" not in talk.messages[-1].text
        return "done" if early else until(100)(talk).replace(WAIT, "wait")

    s = watch(scene, then=lambda t: WAIT if newest(t) < 50 else script(t), checks=["no goal"], seconds=15)
    assert s.states[-1][0] == "done"
    assert s.said == ["It is finished."]


def test_a_model_server_that_is_away_for_a_minute_does_not_end_it():
    async def scene(s):
        await ask(s)
        s.gone = True
        await feed(s, 40)
        s.gone = False
        s.shown = 9999
        s.show()

    class Away(Watched):
        gone = False

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            stream = self.model.stream

            async def away(talk, **how):
                if self.gone:
                    raise ModelError("gone")
                async for piece in stream(talk, **how):
                    yield piece

            self.model.stream = away

    s = play(scene, stage=Away, then=until(10_000), seconds=15)
    assert s.said == ["It is finished."]


def test_only_failures_in_a_row_count():
    async def scene(s):
        await ask(s)
        await feed(s, 900)

    gone = [ModelError("gone")] * 6
    s = watch(scene, [WAIT, *gone, WAIT, *gone, WAIT], then=WAIT, seconds=0)
    assert s.states[-1][0] == "working"


def test_looking_does_not_keep_a_step_from_being_checked():
    async def scene(s):
        s.check_model._first = 3
        await ask(s, "press start and tell me when it is finished")
        await feed(s, 30)

    s = watch(
        scene, ['click 5 5 button "Start"\n'], then=WAIT, options=Options(check_each_step=True), seconds=0
    )
    assert s.session.counters["checks_put_off"] <= 1  # by the question about the result
    assert s.session.counters["checks"] == 1


def test_what_happens_at_the_last_moment_still_counts():
    async def scene(s):
        await ask(s)
        s.check_model._first = 3
        await asyncio.sleep(1799 - asyncio.get_running_loop().time())
        s.shown = 99
        s.show()

    s = watch(scene, then=until(100), seconds=10)
    assert s.said == ["It is finished."]


def test_it_goes_on_after_a_lost_connection():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(60)
        s.session.disconnected()
        s.runtime.close()
        await asyncio.sleep(5)
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        await looks(s, "live")
        s.show()
        await feed(s, 60)
        s.shown = 9999
        s.show()

    s = watch(scene, [WAIT], then=until(10_000, wait="wait"), seconds=15)
    assert s.said == ["It is finished."]
    assert s.states[-1][0] == "done"


def test_a_question_to_the_person_does_not_become_a_watch():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(5)
        s.session.disconnected()
        s.session.reconnected(s.runtime, m.Hello(1, None, ()))
        await looks(s, "live")
        s.show()

    s = watch(scene, ['ask "Which one?"'], then=WAIT)
    assert s.states[-1][0] == "asking"


def test_the_choice_for_no_live_view_ends_it():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(10)
        await looks(s, "request")

    s = watch(scene, then=WAIT)
    assert s.states[-1][0] == "failed"
    assert s.said == ["I can only watch the screen in the live view."]


def test_a_host_counts_it_as_open():
    async def scene(s):
        await ask(s)
        await asyncio.sleep(200)
        s.open = s.session.is_open

    assert watch(scene, then=WAIT).open


# ---- The first looks are quick -------------------------------------------------------------------

QUICK = Options(watch_often=10.0, watch_seldom=30.0, watch_quick=3)


def test_what_comes_soon_is_seen_at_once_although_later_looks_are_rare():
    """A hosted model is asked rarely, and a button that came after a second was clicked ten seconds later."""

    async def scene(s):
        await ask(s)
        await asyncio.sleep(1.5)
        s.shown = 99
        s.show()
        s.shown_at = asyncio.get_running_loop().time()

    s = watch(scene, then=until(100), options=QUICK, seconds=15)
    assert s.said == ["It is finished."]
    assert s.asked_at[-1] - s.shown_at < 0.05


def test_quick_looks_are_used_up_and_then_it_is_as_rare_as_before():
    async def scene(s):
        await ask(s)
        for _ in range(200):
            await asyncio.sleep(0.25)
            s.show()

    s = watch(scene, then=WAIT, options=QUICK, seconds=0)
    gaps = [round(b - a, 1) for a, b in pairwise(s.asked_at)]
    assert all(gap < 1 for gap in gaps[:3])
    assert all(gap >= 9.9 for gap in gaps[4:])


def test_after_a_quiet_time_a_change_is_looked_at_at_once_again():
    async def scene(s):
        await ask(s)
        for _ in range(100):
            await asyncio.sleep(0.25)
            s.show()
        await asyncio.sleep(60)
        s.show()
        s.shown_at = asyncio.get_running_loop().time()

    s = watch(scene, then=WAIT, options=QUICK, seconds=2)
    assert 0 <= s.asked_at[-1] - s.shown_at < 0.3


def test_while_something_turns_the_time_between_looks_grows():
    async def scene(s):
        await ask(s)
        for _ in range(100):
            await asyncio.sleep(0.1)
            s.show()

    s = watch(scene, then=WAIT, options=replace(QUICK, watch_quick=20), seconds=0)
    gaps = [b - a for a, b in pairwise(s.asked_at)]
    assert gaps[0] < 0.5
    assert all(b >= a - 0.11 for a, b in pairwise(gaps))
    assert 1.8 < gaps[-1] < 2.3


def test_once_it_stops_turning_the_next_look_comes_at_once():
    """A page that has loaded rests. Otherwise the person would wait until the end of the grown time."""

    async def scene(s):
        await ask(s)
        for _ in range(97):
            await asyncio.sleep(0.1)
            s.show()
        s.shown = 199
        s.show()
        s.shown_at = asyncio.get_running_loop().time()

    s = watch(scene, then=until(200), options=replace(QUICK, watch_quick=20), seconds=5)
    assert s.said == ["It is finished."]
    assert s.asked_at[-1] - s.shown_at < 0.35


def test_a_clock_with_seconds_uses_the_quick_looks_up():
    """It changes and rests all the time. Without a limit, each second would cost a question."""

    async def scene(s):
        await ask(s)
        for _ in range(120):
            await asyncio.sleep(1.0)
            s.show()

    s = watch(scene, then=WAIT, options=replace(QUICK, watch_quick=5), seconds=0)
    assert len(s.asked_at) <= 1 + 5 + 120 / 10 + 1
