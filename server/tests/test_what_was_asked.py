"""The log says when the device asked the person before a step, and about what kind of thing. Never what it was called."""

import logging

import pytest
from stage import play

from maximus_server import messages as m

SECRET = "Zanzibar"


@pytest.fixture
def steps(caplog):
    """The ends of the lines about steps."""
    caplog.set_level(logging.DEBUG)

    def lines():
        texts = [r.getMessage() for r in caplog.records if r.getMessage().startswith("step ")]
        return [text.partition("after the last word")[2] for text in texts]

    return lines


def run(line, status, *, reason=None, serious=None, found=None):
    async def scene(s):
        s.obey = False
        await s.say("please do it", gap=0.5)
        epoch = s.session.epoch
        s.session.result(m.Result(epoch, s.actions[0]["id"], status, None, reason, found, serious=serious))

    play(scene, [line], then="wait")


@pytest.mark.parametrize(
    ("line", "found", "about"),
    [
        (f'click 500 300 button "Send {SECRET}"', m.Target(f"Send {SECRET}", "button"), "a serious name"),
        (f'click 500 300 button "{SECRET}"', m.Target("Send", "button"), "a serious name"),
        (f'click 500 300 button "Send {SECRET}"', m.Target(SECRET, "button"), "a serious name"),
        (f'click 500 300 button "{SECRET}"', m.Target("", "button"), "no readable name"),
        (f'click 500 300 button "{SECRET}"', m.Target(SECRET, "button"), "something else"),
        (f'click 500 300 button "{SECRET}"', None, "something else"),
        # What it lands on decides, and the result names only where it began.
        (f'drag 100 100 700 700 image "{SECRET}"', m.Target("", "image"), "a drag"),
        ("key enter", m.Target(SECRET, "text field"), "a key"),
        (f'open "{SECRET}"', None, "an app"),
        (f'type field "{SECRET}" "{SECRET}"', m.Target(SECRET, "text field"), "a text"),
    ],
)
def test_a_serious_step_was_asked_about(steps, caplog, line, found, about):
    run(line, "done", serious=True, found=found)
    assert steps() == [f", asked: yes ({about})"]
    assert SECRET not in caplog.text


def test_a_no_of_the_person_is_told_too(steps):
    run('click 500 300 button "Send"', "denied", reason="person_said_no")
    assert steps() == [", asked: no (a serious name)"]


@pytest.mark.parametrize("status", ["failed", "unknown"])
def test_a_yes_counts_however_the_step_ended(steps, status):
    run('click 500 300 button "Send"', status, serious=True)
    assert steps()[0] == ", asked: yes (a serious name)"


@pytest.mark.parametrize(
    ("status", "reason", "serious"),
    [
        ("done", None, False),
        ("done", None, None),  # an older device does not say
        ("denied", "already_denied", None),  # turned down without another question
        ("stale", "screen_moved", None),
        ("cancelled", None, None),  # nobody knows whether a question was open
    ],
)
def test_nothing_is_said_if_nobody_was_asked(steps, status, reason, serious):
    run('click 500 300 button "Send"', status, reason=reason, serious=serious)
    assert steps()[0] == ""
