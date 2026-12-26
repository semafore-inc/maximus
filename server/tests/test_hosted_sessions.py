"""Whole requests with a hosted model: however it fails, nothing is pressed twice and nothing stays open."""

import asyncio
import logging

import pytest
from hosted_stage import hosted
from stage import Stage, rule_breaks

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.models.making import sparing
from maximus_server.runtime import Options
from maximus_server.testing.service import MadeUpService, Refuses, Says
from maximus_server.testing.virtual import run_virtual

CLICK = 'click 500 500 button "Bar"\n'
OPTIONS = Options(read_ahead=False)


class HostedStage(Stage):
    """The usual stage, but the model and the checker are at a made-up service."""

    def __init__(self, answers=(), *, checks=True, options=OPTIONS, **limits):
        super().__init__(options=options)
        self.service = MadeUpService(answers, then=self.then)
        self.hosted = hosted(self.service, **limits)
        self.session._model = self.hosted
        self.session._checker = Checker(self.hosted.for_checks())
        self.verdict = "yes a1\nyes goal" if checks else 'no goal "nothing changed"'

    def then(self, question):
        first = str(question["messages"][0])
        return self.verdict if "You compare two pictures" in first else "done"

    def look_whether_closed(self):
        self.is_closed = self.session.task is None and not self.session.is_open


async def play(stage, *words, seconds=120):
    stage.show()
    await stage.say(*(words or ("click the bar",)))
    await asyncio.sleep(seconds)
    stage.look_whether_closed()
    return stage


def run(stage, *words, seconds=120):
    async def main():
        return await play(stage, *words, seconds=seconds)

    run_virtual(main())
    assert rule_breaks(stage.events) == []
    return stage


def test_a_request_from_its_words_to_its_end():
    s = run(HostedStage([CLICK]))
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"
    assert s.is_closed
    assert s.hosted.account.spent == pytest.approx(0.001 * len(s.service.asked))


def test_nothing_is_sent_while_nobody_asks():
    async def main():
        s = HostedStage()
        s.session.view(m.View(s.session.epoch, m.LIVE))
        for _ in range(60):
            s.show()
            await asyncio.sleep(1)
        return s

    s = run_virtual(main())
    assert (s.service.asked, s.service.looked) == ([], [])


@pytest.mark.parametrize(
    "fault",
    [
        Says(CLICK + 'click 100 100 button "Other"\n', breaks_after=7),
        Says(CLICK + 'click 100 100 button "Other"\n', fails_after=7),
        Says(CLICK + 'click 100 100 button "Other"\n', fails_after=7, code=429),
        Says(CLICK + 'click 100 100 button "Other"\n', between=30, pieces=len(CLICK)),
    ],
    ids=["gone", "error", "too many", "stuck"],
)
def test_a_step_that_was_sent_before_the_fault_is_not_sent_again(fault):
    """The next question tells the model what it has already written and what came of it."""
    s = run(HostedStage([fault]))
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"
    assert s.is_closed
    again = next(text for text in s.service.texts[1:] if "You compare two pictures" not in text)
    assert "click 500 500" in again


@pytest.mark.parametrize(
    "fault", [Refuses(429), Refuses(429, {"retry-after": "8"}), Refuses(503), Refuses(500), Says("x", first=60)],
    ids=["too many", "with a time", "nobody free", "broken", "silent"],
)  # fmt: skip
def test_after_one_fault_it_is_asked_again(fault):
    s = run(HostedStage([fault, CLICK]))
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"


@pytest.mark.parametrize(
    ("fault", "times", "said"),
    [
        (Refuses(401), 1, "key"),
        (Refuses(402), 1, "no credit left. Add credit"),
        (Refuses(402, {"retry-after": "3"}), 1, "no credit left. Add credit"),
        (Refuses(403), 1, "allow"),
        (Refuses(404), 1, "keep nothing"),
        (Refuses(429, {"retry-after": "900"}), 1, "in a minute"),
        (Refuses(429), 3, "in a minute"),
        (Refuses(500), 3, "not answering"),
        (Says("x", first=60), 3, "not answering"),
    ],
    ids=[
        "key",
        "money",
        "money with a time",
        "forbidden",
        "privacy",
        "long rest",
        "too many",
        "broken",
        "silent",
    ],
)
def test_a_fault_that_stays_ends_the_request_and_says_why(fault, times, said):
    s = HostedStage()
    s.service.then = fault
    run(s, seconds=75)
    assert len(s.service.asked) == times
    assert s.actions == []
    assert s.states[-1][0] == "failed"
    assert said in s.said[-1]
    assert s.is_closed


def test_after_a_failure_the_next_request_works():
    async def main():
        s = await play(HostedStage([Refuses(402), CLICK]), seconds=10)
        assert s.states[-1][0] == "failed"
        await s.say("click the bar", utterance="u2")
        await asyncio.sleep(30)
        return s

    s = run_virtual(main())
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"
    assert rule_breaks(s.events) == []


@pytest.mark.parametrize(
    ("limits", "said"), [({"day": 0.0001}, "today"), ({"session": 0.0001}, "this session")]
)
def test_a_limit_ends_the_request_before_anything_is_asked(limits, said):
    s = run(HostedStage([CLICK], **limits))
    assert s.service.asked == []
    assert s.states[-1][0] == "failed"
    assert said in s.said[-1]
    assert s.is_closed


def test_a_limit_that_is_reached_after_a_step_ends_the_request_as_well():
    """The step has run, but its check is not paid for any more. So nobody says that it is done."""
    s = run(HostedStage([Says(CLICK, cost=0.02)], day=0.045, session=50))
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "failed"
    assert "today" in s.said[-1]
    assert s.is_closed
    assert len(s.service.asked) == 1


def test_stop_while_the_service_is_silent_leaves_nothing_open():
    async def main():
        s = HostedStage([Says(CLICK, first=15)])
        s.show()
        await s.say("click the bar")
        await asyncio.sleep(3)
        s.session.control(m.Control(s.session.epoch + 1, "stop"))
        await asyncio.sleep(60)
        s.look_whether_closed()
        return s

    s = run_virtual(main())
    assert s.actions == []
    assert s.is_closed
    assert s.service.hung_up == 1


def test_the_times_of_a_request_are_logged_without_a_word_of_it(caplog):
    caplog.set_level(logging.INFO, "maximus.speed")
    s = HostedStage([Says(CLICK, first=0.8), Says(CLICK.replace("Bar", "Other"), first=0.2)])
    run(s, "click the bar")
    [line] = [r.getMessage() for r in caplog.records if r.name == "maximus.speed"]
    assert "(done)" in line
    assert "first token 8" in line
    assert "first step 8" in line
    assert "after the last word" in line
    for private in ("Bar", "bar", "click"):
        assert private not in line
    assert s.session.speeds().startswith("1 requests, first token 8")


def test_a_request_that_fails_has_no_times_to_show(caplog):
    caplog.set_level(logging.INFO, "maximus.speed")
    s = HostedStage()
    s.service.then = Refuses(401)
    run(s)
    assert "(failed): first token none, first step none" in caplog.text


def test_a_request_that_is_stopped_has_its_times_too(caplog):
    caplog.set_level(logging.INFO, "maximus.speed")

    async def main():
        s = HostedStage([Says(CLICK, first=15)])
        s.show()
        await s.say("click the bar")
        await asyncio.sleep(3)
        s.session.control(m.Control(s.session.epoch + 1, "stop"))
        return s

    s = run_virtual(main())
    assert "(given up): first token none" in caplog.text
    assert s.session.speeds().startswith("1 requests")


class CheckStage(HostedStage):
    """The service has faults only when it is asked for a check."""

    def __init__(self, *faults):
        super().__init__([CLICK])
        self.faults = list(faults)

    def then(self, question):
        said = super().then(question)
        return self.faults.pop(0) if said == self.verdict and self.faults else said


def test_a_check_that_could_not_be_made_is_no_step_that_failed():
    """The model must not hear that something did not work, or it does it a second time."""
    s = run(CheckStage(Refuses(429, {"retry-after": "3"})))
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "done"
    assert not any("not finished" in t or "do not show" in t or "did not work" in t for t in s.service.texts)


def test_when_the_money_is_used_up_at_the_check_the_request_says_so():
    s = run(CheckStage(*[Refuses(402)] * 9))
    assert s.labels == ["Bar"]
    assert s.states[-1][0] == "failed"
    assert "no credit left" in s.said[-1]
    assert s.is_closed


def test_a_check_that_never_works_ends_the_request():
    s = run(CheckStage(*[Refuses(500)] * 99))
    assert s.labels == ["Bar"]
    assert s.is_closed
    assert len(s.service.asked) < 8


@pytest.mark.parametrize("fault", [Refuses(500), Refuses(429, {"retry-after": "0"})], ids=["500", "at once"])
def test_new_pictures_do_not_make_a_check_that_fails_ask_all_the_time(fault):
    """A step that has just run gets time, and each picture meanwhile is a reason to look again."""

    async def main():
        s = CheckStage(*[fault] * 99)
        s.show()
        await s.say("click the bar")
        for n in range(120):
            await asyncio.sleep(0.25)
            s.show(b"clock %d" % n)
        await asyncio.sleep(60)
        s.look_whether_closed()
        return s

    s = run_virtual(main())
    assert rule_breaks(s.events) == []
    assert s.labels == ["Bar"]
    assert "check" in s.said[-1] or "tell" in s.said[-1]
    assert s.is_closed
    assert len(s.service.asked) < 9


def test_waiting_for_something_on_a_busy_screen_asks_seldom():
    """Each look is paid for. Half an hour of a film in the background was 184 questions."""

    async def main():
        s = HostedStage(options=sparing(OPTIONS))
        s.service.then = 'wait "the end of the download"'
        s.session.view(m.View(s.session.epoch, m.LIVE))
        s.show()
        await s.say("tell me when the download is done")
        for n in range(1800):
            await asyncio.sleep(1)
            s.show(b"film %d" % n)
        await asyncio.sleep(30)
        return s

    s = run_virtual(main())
    assert "stopped watching after 30 minutes" in s.said[-1]
    assert 50 < len(s.service.asked) < 75
