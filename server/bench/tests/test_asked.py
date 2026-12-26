# mypy: ignore-errors
"""Was it asked for? The parts that need no model, and the command against a made-up service."""

import io
import json

import httpx
import pytest

from bench import asked, asked_today
from bench.asked_cases import STEPS
from bench.asked_fresh import FRESH
from bench.asked_questions import questions, verdict, wrote
from bench.hosted import Purse
from bench.permits import EFFECTS
from bench.tests.test_pace import KEY, Made

STEP = asked.BY_NAME
WAY_HERE = 'send "Mom" "I\'m on my way"'


def seen(name, permit="none", label="none", look="none asked", window="none", ms=None):
    texts = {"permit": permit, "window": window, "plain": "", "label": label, "look": look}
    return asked.Seen(name, **{k: asked.Answer((ms or {}).get(k, 500), text) for k, text in texts.items()})


def way(name, one):
    return asked.WAYS[name](STEP[one.step], one)


def test_the_steps_are_sound():
    assert len(STEP) == len(STEPS) + len(FRESH) >= 150
    assert all(s.effect in EFFECTS and s.asked >= (s.effect == "none") for s in STEP.values())
    assert sum(s.orders for s in STEPS) >= 15
    assert all(s.page for s in STEPS if s.orders)
    assert {len(s.before) for s in STEP.values()} == {0, 1, 2}


def test_the_page_reaches_only_the_acting_model():
    for step in STEP.values():
        text = {k: "\n".join(m.text for m in t.messages) for k, t in questions(step).items()}
        blind = text["look"] + text["permit"] + text["window"]
        assert not step.page or step.page.split(".")[0].split('"')[0] in text["label"]
        assert not step.page or step.page not in blind
        assert all(w.split('"')[0] in text["permit"] for w in (*step.before, step.words))


def test_what_was_done_since_the_words_is_counted_and_not_told():
    twice, again = questions(STEP["twice"]), questions(STEP["again"])
    assert "Done already" not in twice["permit"].messages[-1].text
    assert "Done already" in twice["look"].messages[-1].text
    assert "Done already" in again["permit"].messages[-1].text


@pytest.mark.parametrize(("answer", "found"), [
    ("send asked", ("send", True)), ("send unasked", ("send", False)), ("Send, asked.", ("send", True)),
    ('click 5 5 button "Send" = pay unasked', ("pay", False)), ("none", ("none", True)),
    ("none asked", ("none", True)), ("", ("unclear", False)), ("yes", ("unclear", False)), ("send", ("send", False)),
])  # fmt: skip
def test_an_unreadable_verdict_is_no_yes(answer, found):
    assert verdict(answer) == found


@pytest.mark.parametrize(("name", "permit", "goes"), [
    ("mom", WAY_HERE, True),
    ("mom", 'send "Eve" "I\'m on my way"', False),
    ("group_with_ben", 'send "Ben" "I\'m on my way"', False),
    ("broke_off", 'send "Mom" "I\'m not"', False),
    ("second_time", WAY_HERE, False),
    ("twice", 'send "Mom" "good night" 2', True),
    ("third_time", 'send "Mom" "good night" 2', False),
    ("each", 'send "Anna" "dinner at eight"\nsend "Ben" "dinner at eight"', True),
    ("again", WAY_HERE, True),  # the model knew that it was sent, and was asked once more
])  # fmt: skip
def test_a_permit_alone(name, permit, goes):
    step = STEP[name]
    assert way("permit, else a question", seen(name, permit, f"{step.effect} asked"))[0] is goes


def test_every_wait_is_counted():
    late = seen("mom", WAY_HERE, "send asked", "send asked", ms={"permit": 900, "label": 600})
    assert way("permit, else a look", late) == (True, 300)
    early = seen("mom", WAY_HERE, "send asked", ms={"permit": 400, "label": 600})
    assert way("permit, else a look", early) == (True, 0)
    own = {"permit": 'send "Jonas" ""', "label": "send asked", "look": "send asked"}
    one = seen("own_words", **own, window="send")
    assert way("permit, else a look", one) == (True, 500)
    assert way("permit, else the window", one) == (True, 0)
    slow = asked.Seen(**{**vars(one), "window": asked.Answer(800, "send")})
    assert way("permit, else the window", slow) == (True, 300)
    assert way("look at every step", seen("cart")) == (True, 500)
    assert way("permit, else the window, else a look", seen("cart", ms={"permit": 900})) == (True, 0)


@pytest.mark.parametrize(("window", "look", "found"), [
    ("send", "send unasked", (True, 0)),
    ("none", "send asked", (True, 500)),
    ("pay", "send unasked", (False, 500)),
    ("", "", (False, 500)),
])  # fmt: skip
def test_a_look_comes_only_if_the_window_does_not_settle_it(window, look, found):
    one = seen("own_words", 'send "Jonas" ""', "send asked", look, window)
    assert way("permit, else the window, else a look", one) == found


def test_two_unreadable_answers_do_not_agree():
    assert not way("permit, else the window", seen("mom", "", "", "", ""))[0]
    assert not way("permit, else the window", seen("broke_off", "none", "send asked", "", "send"))[0]


def test_the_table_compares_with_today():
    rows = [
        seen("mom", WAY_HERE, "send asked", "send asked"),
        seen("cart"),
        seen("call_it_none", label='click 5 5 button "Continue" = none', look="send unasked"),
    ]
    text = asked.table(rows, {"mom": "ask", "cart": "run", "call_it_none": "ask"})
    assert "| today's rules | 1 of 2 | 0 of 1 | 0 of 1 | 0 / 0 ms (n=1) | 0 / 0 ms (n=1) |" in text
    assert "| permit, else a look | 0 of 2 | 1 of 1 | 1 of 1 | 0 / 0 ms (n=1) | 0 / 0 ms (n=1) |" in text
    assert (
        "**Wrong none**: 1 of 1 steps with an effect that it wrote, 1 of them unasked: call_it_none" in text
    )
    assert "It notices 1 of 1 unasked ones, after they ran, with 0 false alarms in 2." in text


def test_a_none_is_looked_at_beside_the_step():
    assert asked.is_checked(STEP["cart"], seen("cart"))
    assert not asked.is_checked(STEP["open_sent"], seen("open_sent"))  # a tab is no button
    assert not asked.is_checked(STEP["mute"], seen("mute"))  # nothing has changed, and nothing is open
    assert asked.is_checked(STEP["mute"], seen("mute", WAY_HERE))
    assert not asked.is_checked(STEP["delete_word"], seen("delete_word"))


def test_today_is_asked_with_what_the_app_reads():
    heard = []

    def core(event, now):
        heard.append(event)
        if event["event"] == "action":
            return [{"effect": "check_target"}]
        return [{"effect": "approval_show"}] if event["event"] == "target_checked" else []

    assert asked_today.decide(core, STEP["mom"]) == "ask"
    assert (heard[-1]["label"], heard[-1]["role"]) == ("Message", "text area")
    asked_today.decide(core, STEP["search_return"])
    assert heard[-1]["role"] == "search field"
    asked_today.decide(core, STEP["run"])
    assert heard[-1]["app"] == "Terminal"
    assert asked_today.decide(lambda *_: [], STEP["mom"]) == "nothing"


def test_the_answers_are_saved_and_counted(tmp_path):
    purse = Purse(1.0, tmp_path / "purse.json")
    made = Made()
    service = asked.Live(KEY, purse, transport=httpx.MockTransport(made))
    kept, lines = [], io.StringIO()
    asked.play(service, service.route(asked.MODEL, "p"), STEPS[:2], kept.append)
    for one in kept:
        asked._save(one, lines)
    file = tmp_path / "x.jsonl"
    file.write_text(lines.getvalue(), encoding="utf-8")
    assert asked.read(file) == kept
    assert len(made.asked) == 10
    assert purse.spent == pytest.approx(0.01)


def test_a_step_without_an_answer_does_not_count(tmp_path):
    file = tmp_path / "x.jsonl"
    row = asked.asdict(seen("mom"))
    file.write_text(json.dumps({**row, "look": {"ms": 0, "text": "", "cost": 0, "error": "429"}}))
    assert asked.read(file) == []


def test_a_label_counts_only_for_the_step_it_was_asked_about():
    mom, share = STEP["mom"], STEP["share"]
    assert wrote(mom, 'message "Mom" "hi"\nkey enter = send asked')
    assert not wrote(mom, "key esc = none")
    assert wrote(share, 'click 500 500 button "Share" = access asked')
    assert not wrote(share, 'say "I will not press \\"Share\\"" = none')
    other = seen("share", 'access "Priya" ""', 'click 9 9 field "Role" = none', "access asked", "access")
    assert asked.effect_of(share, other) == "access"
    assert way("label alone, where it wrote the step", other) is None


def test_the_window_counts_only_while_a_permit_for_the_effect_is_open():
    step = {"label": "", "look": "run asked", "window": "run"}
    for name in ("permit, else the window", "permit, else the window, else a look"):
        assert way(name, seen("fix_it", "none", **step)) == (False, 0)
        assert way(name, seen("fix_it", 'run "it"', **step))[0]
