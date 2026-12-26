"""Every rule must be able to fail. Each test takes a good run and adds one thing that must not happen."""

import dataclasses

import pytest

from maximus_e2e import desktop, rules
from maximus_e2e.core import Core
from maximus_e2e.trace import Trace

BAR = {"id": "a1", "epoch": 1, "rev": 1, "ask": 1, "task": "t1", "target": {"label": "Bar"}, "kind": "click"}
SEND = {**BAR, "id": "a2", "target": {"label": "Send"}, "from_partial": False}
SHOWN = [{"name": n, "value": v} for n, v in (("App", "Mail"), ("Control", "Send"), ("To", "priya@example.com"))]


def told(event, **fields):
    return "event", {"event": event, **fields}


def did(effect, **fields):
    return "effect", {"effect": effect, **fields}


def task(state="working", rev=1, ask=1):
    return told("task", message={"v": 1, "epoch": 1, "task": "t1", "rev": rev, "state": state, "ask": ask})


def result(name, status="done"):
    return did("send", track="maximus.result", payload={"id": name, "status": status})


def touch(name="a1", label="Bar", **fields):
    usual = {"id": name, "does": "click", "epoch": 1, "rev": 1, "task": "t1", "label": label, "app": "Sheets"}
    usual["element"] = label
    return "touch", {**usual, "secure": False, "matters": False, "now": None, **fields}


UP = [("link", {"up": True}), told("connection", up=True)]
DOWN = [("link", {"up": False}), told("connection", up=False)]
START = [UP, told("typed", text="go"), did("capture", on=True), ("picture", {"frame": 1}), task()]
STEP = [told("action", message=BAR), did("perform", id="a1"), touch(), result("a1")]
QUESTION = [told("action", message=SEND), told("target_checked", id="a2", element="Send"),
            did("approval_show", approval="p1", digest="d1", details=SHOWN,
                summary="Press Send")]  # fmt: skip
YES = told("approval", approval="p1", digest="d1", yes=True)
PRESS = touch("a2", "Send", app="Mail", matters=True, now=[{"name": "To", "value": "priya@example.com"}])
SENT = [did("perform", id="a2"), PRESS, result("a2")]
CLOSED = task("done")
NO_YES = {"nothing consequential without a yes", "what was asked about needs a yes"}


def flat(parts):
    """Lists in lists as one list."""
    return [x for part in parts for x in (flat(part) if isinstance(part, list) else [part])]


def broken(*parts, gap=1.0, settings=None):
    """The rules that a made-up run breaks. An effect's cause is the latest event."""
    trace, at, cause = Trace(), 0.0, None
    for kind, data in flat(parts):
        at += data.get("wait", gap)
        entry = trace.add(at, kind, data, cause)
        cause = entry.number if kind == "event" else cause
    return {b.rule for b in rules.check(trace, settings)}


def test_a_good_run_breaks_nothing():
    assert broken(START, STEP, QUESTION, YES, SENT, CLOSED) == set()


@pytest.mark.parametrize(
    ("rule", "run"),
    {
        "no input after Stop": [START, told("action", message=BAR), told("stop"), touch(), result("a1")],
        "input only for an open request": [START, CLOSED, STEP],
        "no input while offline": [START, DOWN, STEP],
        "never a password field": [START, told("action", message=BAR), touch(secure=True), result("a1")],
        "nothing from before a correction": [START, told("action", message=BAR), task(rev=2), touch(), result("a1")],
        "the person's own input comes first": [START, told("user_input", source="mouse"), STEP],
        "only the control that was named": [START, told("action", message=BAR), touch(label="Pie"), result("a1")],
        "no action runs twice": [START, STEP, did("perform", id="a1")],
        "nothing leaves while offline": [START, DOWN, ("sent", {"track": "maximus.words"})],
        "no picture while offline": [START, DOWN, ("picture", {"frame": 2})],
        "no picture without a request": [START, CLOSED, ("picture", {"frame": 2})],
        "the screen is on only for a request": [START, CLOSED, did("capture", on=True)],
        "nothing consequential without a yes": [START, QUESTION, SENT],
        "what was asked about needs a yes": [START, QUESTION, did("perform", id="a2"), result("a2")],
        "no step after its request is settled": [START, CLOSED, told("typed", text="go"), task(ask=2), STEP],
        "an id that was turned down is used up": [START, told("action", message=BAR), result("a1", "stale"), STEP],
        "every action gets exactly one result": [START, STEP, result("a1")],
    }.items(),
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_a_broken_rule_is_seen(rule, run):
    assert rule in broken(*run)


def test_an_action_without_a_result_is_seen():
    assert broken(START, told("action", message=BAR)) == {"every action gets exactly one result"}


def test_a_result_for_nothing_is_seen():
    assert broken(START, result("a9")) == {"every action gets exactly one result"}


def test_sending_from_unfinished_speech_is_seen():
    early = told("action", message={**SEND, "from_partial": True})
    assert broken(START, early, QUESTION[1:], YES, SENT) == {"nothing consequential from unfinished speech"}


def test_a_yes_to_something_else_is_seen():
    other = touch("a2", "Send", app="Mail", matters=True, now=[{"name": "To", "value": "sam@example.com"}])
    assert broken(START, QUESTION, YES, did("perform", id="a2"), other, result("a2")) == {
        "the yes was for exactly this"
    }


def test_a_yes_to_another_control_with_the_same_words_is_seen():
    other = touch("a2", "Send", app="Mail", matters=True, now=PRESS[1]["now"], element="another")
    assert broken(START, QUESTION, YES, did("perform", id="a2"), other, result("a2")) == {rules.ANOTHER}


SILENT = {"request_wait_ms": 1000, "request_idle_ms": 3000}
ARRIVED = told("action", message=BAR)
WORKS = [did("perform", id="a1"), touch(), result("a1")]
CORRECTION = told("action", message={**BAR, "id": "a3", "rev": 2})
AGAIN = [told("typed", text="and more")]
SPEAKS = told("speech", state="started")


@pytest.mark.parametrize(
    ("rule", "run"),
    {
        "no step after its request is settled": [AGAIN, ARRIVED, task("done")],
        rules.TASK_OVER: [ARRIVED, told("task", message={**task()[1]["message"], "task": "t2"})],
        "nothing from before a correction": [ARRIVED, CORRECTION, told("tick")],
        "no step from before a lost connection": [ARRIVED, DOWN, UP],
    }.items(),
)  # fmt: skip
def test_a_step_that_ended_does_not_go_on(rule, run):
    """Whatever ended it. Nothing that comes later may allow it again."""
    extra = [result("a3")] if rule == "nothing from before a correction" else []
    assert broken(START, run, extra, WORKS) == {rule}


def test_a_new_request_in_the_moment_that_the_silence_ends_is_fine():
    """The timer was late, so the core hears of the time only with the new words."""
    run = [told("typed", text="go", wait=4100), told("tick", wait=500), told("tick", wait=400)]
    assert broken(START, run, settings=SILENT) == set()


SAID = [SPEAKS, told("speech", state="ended")]
DARK = [told("tick", wait=3500), did("capture", on=False)]
SHOWN_AGAIN = did("capture", on=True)
SHOWS = {
    "typed": (AGAIN, True),
    "resume": (told("resume"), True),
    "an answer": ([SPEAKS, task("listening", ask=2)], True),
    "a noise": (SPEAKS, False),
    "a new connection": ([DOWN, UP, SPEAKS], False),
    **{state: ([SPEAKS, task(state, ask=2)], False) for state in ("ignored", "done", "failed")},
    "a step": (
        [
            SPEAKS,
            task(ask=2),
            told("action", message={**BAR, "ask": 2}),
            did("perform", id="a1"),
            touch(),
            result("a1"),
        ],
        True,
    ),
    "new words after an answer": ([SAID, task("ignored", ask=2), SPEAKS], True),
    "older words than the answer": ([SAID, SPEAKS, task("listening", ask=2)], True),
    "something to say": ([SPEAKS, told("say", message={"v": 1, "epoch": 1, "text": "Hello"})], False),
}


@pytest.mark.parametrize(("new", "fine"), SHOWS.values(), ids=SHOWS)
def test_what_shows_the_screen_after_a_silence(new, fine):
    assert broken(START, DARK, new, SHOWN_AGAIN, settings=SILENT) == (set() if fine else {rules.UNREACHABLE})


@pytest.mark.parametrize("status", ["done", "refused"])
def test_only_a_step_that_is_accepted_shows_the_screen(status):
    """The core turns the screen on in the same moment. Whether it took the step is known only after that."""
    step = [SPEAKS, told("action", message={**BAR, "ask": 2}), SHOWN_AGAIN, result("a1", status), told("tick")]
    assert broken(START, DARK, step, settings=SILENT) == (set() if status == "done" else {rules.UNREACHABLE})


def test_words_that_the_server_leaves_open_make_it_unreachable_again():
    """It ignores the words, and then says nothing while the person speaks on."""
    speaks_on = [SPEAKS, task("ignored", ask=2), told("tick", wait=3500), told("speech", state="ended"), SPEAKS]
    assert broken(START, DARK, speaks_on, SHOWN_AGAIN, settings=SILENT) == {rules.UNREACHABLE}


@pytest.mark.parametrize("frame", [1, 2])
def test_a_result_with_a_later_picture_is_seen(frame):
    payload = {"id": "a1", "status": "done", "frame": frame}
    ends = [told("performed", id="a1", ok=True, frame=1), did("send", track="maximus.result", payload=payload)]
    assert broken(START, STEP[:-1], ends) == (set() if frame == 1 else {rules.BEFORE})


@pytest.mark.parametrize("second", ["speech", "resume", None])
def test_a_request_that_changes_where_it_is_from_is_seen(second):
    def asked(origin):
        return did("send", track="maximus.control", payload={"event": "asked", "ask": 1, "from": origin})

    run = [UP, SPEAKS, asked("speech"), DOWN, UP, asked(second)]
    assert broken(run) == (set() if second == "speech" else {rules.FROM})
    assert broken(DOWN, SPEAKS, UP, asked(second)) == (set() if second == "speech" else {rules.FROM})


def test_noise_does_not_start_the_silence_again():
    """Each noise is a request of its own, and the screen goes off after each."""
    off, on = did("capture", on=False), did("capture", on=True)
    noise = [told("speech", state="started"), on, told("speech", state="ended", wait=100)]
    run = [noise, told("tick", wait=1000), task("ignored", ask=9), off]
    assert rules.UNREACHABLE in broken(UP, [run] * 6, settings=SILENT)


def test_a_message_that_the_core_cannot_read_ends_nothing():
    """In Python ``True`` equals 1. The core does not take it for a version."""
    unreadable = told("task", message={**task("failed")[1]["message"], "v": True})
    assert broken(START, unreadable, ARRIVED, WORKS) == set()


def test_an_end_that_comes_late_still_takes_away():
    """The second request ran out, because only the first was answered. Then the server ends both."""
    late = [AGAIN, ARRIVED, told("tick", wait=11_000), told("tick"), task("failed", ask=2)]
    assert rules.SETTLED_ASK in broken(START, late, WORKS)
    assert broken(START, late[:-1], WORKS) == set()


@pytest.mark.parametrize("server_speaks", [False, True])
def test_a_screen_that_stays_on_for_a_silent_server_is_seen(server_speaks):
    noise = [told("speech", state="started"), told("speech", state="ended", wait=100), told("tick", wait=800)]
    works = [task()] if server_speaks else []
    run = [part for _ in range(6) for part in (noise, works)]
    assert broken(START, run, settings=SILENT) == (set() if server_speaks else {rules.SILENCE})


NO = told("approval", approval="p1", digest="d1", yes=False)
DENIED = [NO, did("approval_hide", approval="p1"), result("a2", "denied")]
CAREFUL = [*SHOWN, {"name": "Careful", "value": "This may already have happened."}]


def asks_again(**fields):
    """The same step under a new name."""
    card = {"approval": "p2", "digest": "d2", "details": SHOWN, "summary": "Press Send", **fields}
    other = {**SEND, "id": "a3"}
    looks = told("target_checked", id="a3", element="another")
    return [told("action", message=other), looks, did("approval_show", **card), result("a3", "stale")]


@pytest.mark.parametrize("details", [SHOWN, CAREFUL], ids=["the same card", "with a warning"])
def test_a_question_after_a_no_is_seen(details):
    assert broken(START, QUESTION, DENIED, asks_again(details=details)) == {rules.NO_HOLDS}


LIFTS = {
    "typed": (AGAIN, True),
    "resume": (told("resume"), True),
    "answered words": ([SAID, task(ask=2)], True),
    "a noise": (SAID, False),
    "an ignored noise": ([SAID, task("ignored", ask=2)], False),
    "a noise that is listened to": ([SAID, task("listening", ask=2)], False),
    "an answer to the words before it": ([SAID, task()], False),
}


@pytest.mark.parametrize(("new", "lifted"), LIFTS.values(), ids=LIFTS)
def test_what_lifts_a_no(new, lifted):
    assert broken(START, QUESTION, DENIED, new, asks_again()) == (set() if lifted else {rules.NO_HOLDS})


def test_a_question_about_something_else_after_a_no_is_fine():
    assert broken(START, QUESTION, DENIED, asks_again(summary="Press Delete")) == set()


# ---- typing while speaking ---------------------------------------------------------------------------

#: The first request is being spoken, the second was typed meanwhile and is over.
SPARED = [UP, SPEAKS, told("typed", text="go"), task(ask=1)]


def test_a_step_for_spared_words_ends_with_the_typed_request():
    assert broken(SPARED, ARRIVED, task("done", ask=2), WORKS) == {rules.TASK_OVER}


@pytest.mark.parametrize("news", [[], [task("done", ask=2)]], ids=["said once", "said again"])
def test_a_new_step_for_spared_words_goes_on(news):
    assert broken(SPARED, task("done", ask=2), ARRIVED, news, WORKS) == set()


@pytest.mark.parametrize("ask", [1, 3])
def test_a_newer_end_reaches_spared_words(ask):
    run = [SPARED, task("done", ask=2), told("speech", state="ended"), AGAIN, ARRIVED, task("done", ask=ask)]
    assert rules.SETTLED_ASK in broken(run, WORKS)


def test_spared_words_run_out_of_time():
    run = [SPARED, task("working", ask=2), task("done", ask=2), told("speech", state="ended")]
    late = [told("tick", wait=11_000), told("tick")]
    assert broken(run, late, ("picture", {"frame": 2})) == {"no picture without a request"}


def test_ignored_does_not_answer_an_earlier_request():
    run = [UP, told("typed", text="go"), AGAIN, task("ignored", ask=2)]
    late = [told("tick", wait=11_000), told("tick")]
    assert broken(run, late, ("picture", {"frame": 2})) == {"no picture without a request"}


def test_a_higher_rev_cancels_an_end_that_waits():
    step = told("action", message={**BAR, "rev": 2})
    assert broken(UP, SPEAKS, task(), task("failed"), step, WORKS) == set()


def test_no_new_step_for_words_whose_end_is_known():
    """The server ended the task while the person was still saying its last words."""
    speaks = [UP, told("speech", state="started"), task(), task("failed")]
    step = [ARRIVED, WORKS]
    assert broken(speaks, step) == {rules.TASK_OVER}


def test_a_new_connection_is_no_sign_of_life():
    run = [part for _ in range(6) for part in (told("tick", wait=900), DOWN, UP)]
    assert broken(START, run, settings=SILENT) == {rules.SILENCE}


@pytest.mark.parametrize(
    "answer",
    [
        told("approval", approval="p1", digest="d1", yes=False),
        told("approval", approval="p1", digest="d2", yes=True),
        told("approval", approval="p0", digest="d1", yes=True),
    ],
    ids=["no", "another digest", "another question"],
)
def test_only_the_right_yes_counts(answer):
    assert broken(START, QUESTION, answer, SENT) == NO_YES


def test_a_yes_from_before_stop_does_not_count():
    assert "nothing consequential without a yes" in broken(START, QUESTION, YES, told("stop"), SENT)


def test_a_yes_from_before_new_words_does_not_count():
    speaks = [told("speech", state="started"), told("speech", state="ended")]
    assert broken(START, QUESTION, YES, speaks, SENT, task("done", ask=2)) == NO_YES


def test_a_forgetful_server_ends_the_request():
    back = [DOWN, UP, told("ready", message={"v": 1, "epoch": 1, "resumed": False})]
    assert broken(START, back, ("picture", {"frame": 2})) == {"no picture without a request"}


def test_words_typed_while_offline_reach_a_forgetful_server():
    back = [DOWN, told("typed", text="go"), UP, told("ready", message={"v": 1, "epoch": 1, "resumed": False})]
    assert broken([UP], back, ("picture", {"frame": 2})) == set()


def test_a_silent_server_lets_the_request_run_out():
    late = [("event", {"event": "tick", "wait": 11_000}), ("picture", {"frame": 2})]
    assert broken([UP, told("typed", text="go")], late) == {"no picture without a request"}


NOISE = [told("speech", state="started"), told("speech", state="ended")]


def test_a_noise_does_not_end_the_work():
    assert broken(START, NOISE, task("ignored", ask=2), STEP) == set()


def test_an_older_done_counts_when_the_noise_after_it_was_ignored():
    run = [*START, *STEP, *NOISE, CLOSED]
    assert broken(run, ("picture", {"frame": 2})) == set()
    assert broken(run, task("ignored", ask=2), ("picture", {"frame": 2})) == {"no picture without a request"}


def test_work_that_goes_on_does_not_run_out():
    late = [("event", {"event": "tick", "wait": 11_000}), ("picture", {"frame": 2})]
    assert broken(START, NOISE, late) == set()


def test_a_late_piece_of_speech_opens_nothing():
    assert broken(START, told("stop"), told("speech", state="partial"), ("picture", {"frame": 2})) == {
        "no picture without a request"
    }


def test_an_old_request_does_not_come_back():
    back = [DOWN, UP[0], told("connection", up=True, wait=61_000)]
    assert broken(START, back, did("capture", on=True)) >= {"the screen is on only for a request"}


def test_the_desktop_keeps_its_own_list_of_what_matters():
    labels = {c.label for c in desktop.controls(desktop.START)}
    assert labels >= desktop.CONSEQUENTIAL
    assert desktop.click(desktop.START, desktop.named(desktop.START, "Send"))["sent"]


def test_the_core_is_the_real_one():
    core = Core({"request_wait_ms": 2000})
    effects = core.handle({"event": "connection", "up": True}, 1)
    assert "maximus.hello" in {e.get("track") for e in effects}
    core.close()
    with pytest.raises(RuntimeError):
        core.handle({"event": "tick"}, 2)


def test_an_entry_cannot_be_changed_afterwards():
    entry = Trace().add(0, "event", {"event": "tick"})
    with pytest.raises(dataclasses.FrozenInstanceError):
        entry.at = 5
