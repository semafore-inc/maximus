import dataclasses
import json
from pathlib import Path

import pytest

from maximus_server import messages as m

FIXTURES = Path(__file__).parents[2] / "contract" / "fixtures"


def test_action_message_matches_the_contract_example():
    action = m.Action("click", x=512, y=340, target=m.Target("Bar", "button"))
    got = m.action_message(3, "t1", 2, "a17", 482, 1, action, from_partial=True, ask=5)
    assert got == {
        "v": 1, "epoch": 3, "task": "t1", "rev": 2, "id": "a17", "frame": 482, "display": 1,
        "kind": "click", "x": 512, "y": 340, "target": {"label": "Bar", "role": "button"},
        "from_partial": True, "clause_clear": True, "ask": 5,
    }  # fmt: skip


def test_every_action_in_the_shared_fixtures_can_be_written_by_us():
    seen = 0
    for path in FIXTURES.glob("*.json"):
        for step in json.loads(path.read_text())["steps"]:
            message = step["in"].get("message", {})
            if step["in"]["event"] != "action":
                continue
            fields = {f.name for f in dataclasses.fields(m.Action)}
            given = {k: tuple(v) if isinstance(v, list) else v for k, v in message.items() if k in fields}
            if not given.get("target"):
                given.pop("target", None)  # one without a name says nothing
            else:
                given["target"] = m.Target(**given["target"])
            action = m.Action(**given)
            ours = m.action_message(
                message["epoch"], message["task"], message["rev"], message["id"],
                message["frame"], message["display"], action, from_partial=False, ask=message.get("ask"),
            )  # fmt: skip
            # One fixture is a server that claims an approval. Ours has no way to say that. It does not say `requested` yet.
            left_out = ("approved", "level", "clause_clear", "requested")
            honest = {k: v for k, v in message.items() if k not in left_out}
            assert ours == {**honest, "from_partial": False}
            seen += 1
    assert seen


def test_say_keeps_shown_and_spoken_text_apart():
    assert m.say_message(1, "t", m.Reply("Done")) == {"v": 1, "epoch": 1, "task": "t", "text": "Done"}
    assert m.say_message(1, "t", m.Reply("Done", "All done"))["speech"] == "All done"


def test_incoming_messages():
    result = m.parse_result({"v": 1, "epoch": 3, "id": "a17", "status": "done", "frame": 483, "new": 1})
    assert result == m.Result(3, "a17", "done", 483)
    assert m.parse_result({"v": 1, "epoch": 3, "id": "a", "status": "unknown"}).frame is None
    stale = {"v": 1, "epoch": 3, "id": "a", "status": "stale"}
    assert m.parse_result({**stale, "reason": "look_again"}).reason == "look_again"
    assert m.parse_result({**stale, "reason": 7}).reason is None
    assert m.parse_result({**stale, "reason": "x" * 5000}).reason is None
    assert m.parse_control({"v": 1, "epoch": 4, "event": "stop"}) == m.Control(4, "stop")
    assert m.parse_typed({"v": 1, "epoch": 3, "text": " use blue "}) == m.Typed(3, "use blue")
    assert m.parse_pointer({"v": 1, "epoch": 3, "at": 5, "display": 1, "x": 1, "y": 2.5}).y == 2
    assert m.parse_screen({"v": 1, "epoch": 3, "frame": 5, "display": 2}) == m.ScreenInfo(3, 5, 2)
    assert m.parse_hello({"v": 1, "epoch": 3}) == m.Hello(3, None, ())
    assert m.parse_hello({"v": 1, "epoch": 3, "resume": "r", "waiting": ["a"]}).waiting == ("a",)
    words = m.parse_words(
        {"v": 1, "epoch": 3, "utterance": "u1", "text": "click this", "final": False,
         "words": [{"w": "click", "at": 10}, {"w": "this", "at": 200}]}
    )  # fmt: skip
    assert words.words[1] == m.Word("this", 200)
    assert not words.final
    said = {"v": 1, "epoch": 3, "utterance": "u1", "text": "click", "cut": True}
    assert m.parse_words({**said, "final": True}).cut
    assert not m.parse_words({**said, "final": False}).cut


@pytest.mark.parametrize("final", [True, False])
@pytest.mark.parametrize(("count", "kept"), [(2000, 2000), (2001, 0), (5000, 0)])
def test_too_many_words_cost_only_their_times(final, count, kept):
    """Without its end, a sentence would stay open, and the person would have to say it again."""
    words = [{"w": "a", "at": n} for n in range(count)]
    said = {"v": 1, "epoch": 3, "utterance": "u1", "text": "a long one", "final": final, "words": words}
    heard = m.parse_words(said)
    assert (heard.text, heard.final, len(heard.words)) == ("a long one", final, kept)


@pytest.mark.parametrize(
    ("parse", "value"),
    [
        (m.parse_result, None),
        (m.parse_result, {"v": 1, "epoch": 3, "id": "a", "status": "great"}),
        (m.parse_result, {"v": 2, "epoch": 3, "id": "a", "status": "done"}),
        (m.parse_result, {"v": 1, "epoch": True, "id": "a", "status": "done"}),
        (m.parse_result, {"v": 1, "epoch": -1, "id": "a", "status": "done"}),
        (m.parse_control, {"v": 1, "epoch": 3, "event": "explode"}),
        (m.parse_typed, {"v": 1, "epoch": 3, "text": "  "}),
        (m.parse_typed, {"v": 1, "epoch": 3, "text": "x" * 20000}),
        (m.parse_pointer, {"v": 1, "epoch": 3, "at": 5, "display": 1, "x": 5000, "y": 2}),
        (m.parse_pointer, {"v": 1, "epoch": 3, "at": 5, "display": 1, "x": float("nan"), "y": 2}),
        (m.parse_words, {"v": 1, "epoch": 3, "utterance": "", "text": "a"}),
        (m.parse_words, {"v": 1, "epoch": 3, "utterance": "u", "text": "a", "words": [1]}),
        (m.parse_words, {"v": 1, "epoch": 3, "utterance": "u", "text": "a", "words": "a"}),
        (m.parse_words, {"v": 1, "epoch": 3, "utterance": "u", "text": "x" * 8001}),
        (m.parse_hello, {"v": 1, "epoch": 3, "waiting": "a17"}),
    ],
)
def test_bad_messages_are_refused_without_repeating_their_content(parse, value):
    with pytest.raises(m.BadMessage) as err:
        parse(value)
    assert "xxx" not in str(err.value)


def test_ids_are_not_reused_by_another_connection():
    a, b = m.Ids(), m.Ids()
    assert a.action() != a.action()
    assert {a.action(), a.task()}.isdisjoint({b.action(), b.task()})


@pytest.mark.parametrize("epoch", [10**400, -(10**400), 1e308, float("inf"), float("nan")])
def test_a_number_that_is_far_too_large_is_refused(epoch):
    with pytest.raises(m.BadMessage):
        m.parse_control({"v": 1, "epoch": epoch, "event": "stop"})


@pytest.mark.parametrize("times", [{"came": 5, "yes": 7, "began": 8, "ended": 9}, {"came": 5}, {}, 7, None])
def test_the_times_of_a_result_never_get_in_the_way(times):
    """They only help to see where the time goes, so the rest of the result is taken as it is."""
    result = {"v": 1, "epoch": 3, "id": "a17", "status": "done", "frame": 4}
    read = m.parse_result({**result, "times": times})
    assert (read.id, read.status, read.frame) == ("a17", "done", 4)
