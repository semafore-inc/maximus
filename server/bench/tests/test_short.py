"""What the made-up models write by reference has to mean the step that they know."""

import pytest

from bench.everyday import TASKS, _Knows, play
from bench.moments import play as moments
from bench.moments.conditions import CONDITIONS
from bench.moments.requests import REQUESTS
from bench.short import in_full, in_short, listed, newest, targets
from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation
from maximus_server.testing.virtual import run_virtual

KNOWN = {"A1": Control("Bar", "button", 5, 6, "A1"), "A2": Control("Full name", "text field", 7, 8, "A2")}


@pytest.mark.parametrize(
    ("full", "short"),
    [
        ('click 5 6 button "Bar"', "click A1"),
        ('double 5 6 button "Bar"', "double A1"),
        ('type text_field "Full name" "Eve"', 'type A2 "Eve"'),
        ('point 5 6 "Here"', 'point A1 "Here"'),
        ('click 5 7 button "Bar"', 'click 5 7 button "Bar"'),
        ('key cmd+s\nclick 5 6 button "Bar"\ndone', "key cmd+s\nclick A1\ndone"),
        ("not a line", "not a line"),
    ],
)
def test_both_ways(full: str, short: str) -> None:
    assert in_short(full, KNOWN) == short
    assert in_full(short, KNOWN) == full
    assert in_short(full, {}) == full


def test_two_fields_of_one_name_are_not_mixed_up() -> None:
    line = 'type field "Name" "Eve"'
    assert (
        in_short(line, {"A1": Control("Name", "field", 1, 1), "A2": Control("Name", "field", 2, 2)}) == line
    )


def test_the_newest_list_counts() -> None:
    first, second = Controls(1, (KNOWN["A1"],)), Controls(2, (KNOWN["A2"],))
    talk = Conversation().add("user", first).add("user", second)
    assert set(listed(talk)) == {"A1", "A2"}
    assert set(newest(talk)) == {"A2"}
    assert newest(Conversation()) == {}


def test_each_place_is_one_control() -> None:
    lines = ['click 1 2 button "A"'] * 2 + ["key enter", 'type field "B" "b"', 'click 1 3 button "A"']
    assert [(c.label, c.x, c.y) for c in targets(lines)] == [("A", 1, 2), ("A", 1, 3)]


def _wrote(monkeypatch: pytest.MonkeyPatch, module: object, name: str) -> list[str]:
    """Collects what the made-up models of a simulator write."""
    kept: list[str] = []
    real = getattr(module, name).stream

    async def stream(self, conversation, *, max_tokens):
        async for piece in real(self, conversation, max_tokens=max_tokens):
            if isinstance(piece, str):
                kept.append(piece)
            yield piece

    monkeypatch.setattr(getattr(module, name), "stream", stream)
    return kept


def test_the_everyday_model_writes_references(monkeypatch: pytest.MonkeyPatch) -> None:
    from bench import everyday

    kept = _wrote(monkeypatch, everyday, _Knows.__name__)
    assert run_virtual(play(TASKS[0])).finished
    assert "mode do\nclick A1\nclick A2\nclick A3" in kept


@pytest.mark.parametrize("task", TASKS, ids=lambda task: task.kind)
def test_a_device_that_sends_no_names_gets_places(task, monkeypatch: pytest.MonkeyPatch) -> None:
    from bench import everyday

    kept = _wrote(monkeypatch, everyday, _Knows.__name__)
    assert run_virtual(play(task, names=False)).finished
    assert not any("A1" in one for one in kept)


@pytest.mark.parametrize("request_", REQUESTS, ids=lambda one: one.name)
def test_every_second_try_of_the_moments_has_names(request_, monkeypatch: pytest.MonkeyPatch) -> None:
    kept = _wrote(monkeypatch, moments, "Knows")
    for seed, has_names in ((0, False), (1, True)):
        kept.clear()
        how = run_virtual(moments.play(request_, CONDITIONS["usual"], seed, "usual"))
        assert how.unwanted == 0
        assert any(line.startswith("click A") for one in kept for line in one.splitlines()) is has_names
