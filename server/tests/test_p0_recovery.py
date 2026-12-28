"""Regression journeys for content, focus recovery and application discovery."""

import asyncio

import pytest
from stage import play

from maximus_server import messages as m
from maximus_server.shorten import shorter


@pytest.mark.parametrize(
    "text", ["how do I bake bread", "teach me Python", "where is my order", "meeting agenda"]
)
def test_quoted_content_is_typed_as_part_of_a_multistep_request(text):
    async def scene(s):
        s.type(f'Type "{text}" in the title field and save it')
        await asyncio.sleep(2)

    s = play(scene, [f'mode do\nclick 220 310 field "Title"\ntype field "Title" "{text}"\nkey cmd+s\ndone'])
    assert [a["kind"] for a in s.actions] == ["click", "type", "key"]
    assert s.actions[1]["text"] == text
    assert s.states[-1][0] == "done"


def test_quoted_content_preserves_an_explicit_request_for_guidance():
    async def scene(s):
        s.type('Show me how to type "meeting agenda" in the title field')
        await asyncio.sleep(1)

    s = play(scene, ['mode do\nclick 220 310 field "Title"'])
    assert all(a["kind"] not in m.INPUT_KINDS for a in s.actions)


@pytest.mark.parametrize(
    ("first", "status", "reason", "feedback", "recovery"),
    [
        ('open "Chrome"', "failed", "app_not_found", "full installed name", 'open "Google Chrome"'),
        (
            'type field "Title" "Agenda"',
            "stale",
            "target_not_found",
            "no focused control",
            'click 220 310 field "Title"\ntype field "Title" "Agenda"',
        ),
    ],
)
def test_a_failed_step_is_explained_and_recovered_before_the_request_finishes(
    first, status, reason, feedback, recovery
):
    async def scene(s):
        s.type("Open the browser and enter Agenda in the title field")
        await asyncio.sleep(0.2)
        action = s.actions[0]
        s.session.result(m.Result(s.session.epoch, action["id"], status, s.shown, reason=reason))
        s.show()
        await asyncio.sleep(0.2)
        # The repaired steps execute once, then the final goal is checked.
        for action in list(s.actions[1:]):
            s.session.result(m.Result(s.session.epoch, action["id"], "done", s.shown))
            s.show()
        await asyncio.sleep(1)

    s = play(scene, ["mode do\n" + first, recovery + "\ndone"], obey=False)
    assert feedback in "\n".join(msg.text for talk in s.model.asked for msg in talk.messages)
    assert len(s.actions) == 1 + len(recovery.splitlines())
    assert s.states[-1][0] == "done"


def test_failure_reasons_survive_shortening_without_copying_unknown_device_text():
    async def scene(s):
        s.type("Open the browser")
        await asyncio.sleep(0.2)
        action = s.actions[0]
        s.session.result(m.Result(s.session.epoch, action["id"], "failed", s.shown, reason="app_not_found"))
        s.show()
        await asyncio.sleep(0.2)

    s = play(scene, ['mode do\nopen "Chrome"', "wait"], obey=False)
    compact = shorter(s.session.log, "Open the browser", None)
    assert "app_not_found" in compact.messages[-1].text
