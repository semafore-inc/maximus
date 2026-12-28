"""What helps a provider to know a question again, and what the log says about each one."""

import json
import logging
import re
from dataclasses import replace

import httpx
import pytest
from hosted_stage import RULES, TALK, hosted, whole

from maximus_server.conversation import Conversation, Picture
from maximus_server.models import as_openai
from maximus_server.models.openrouter import rules_from
from maximus_server.models.profile import MARKS, SESSION, profile_from
from maximus_server.models.vllm import VllmModel
from maximus_server.settings import BadSettings, Hosted
from maximus_server.testing.service import MadeUpService
from maximus_server.testing.virtual import run_virtual

MARK = {"type": "ephemeral"}


def asked_with(*hints, talks=(TALK,), of=lambda model: [model]):
    """What the service got for these conversations, from each of these models."""
    service = MadeUpService()

    async def main():
        for model in of(hosted(service, rules=replace(RULES, hints=hints))):
            for talk in talks:
                await whole(model, talk)

    run_virtual(main())
    return service.asked


def test_without_hints_nothing_is_added():
    [plain] = asked_with()
    assert "session_id" not in plain
    assert "cache_control" not in json.dumps(plain)


def test_all_questions_of_a_session_have_the_same_name_and_others_another():
    def models(model):
        one = model.for_session()
        return [one, one, one.for_checks(), model.for_session()]

    names = [body["session_id"] for body in asked_with(SESSION, of=models)]
    assert names[0] == names[1]
    assert len(set(names)) == 3  # checks never go on from a step, so they have a name of their own
    assert all(re.fullmatch(r"[0-9a-f]{32}", name) for name in names)


def test_after_everything_was_forgotten_the_name_is_another_one():
    one, other = replace(TALK, key="a"), replace(TALK, key="b")
    names = [body["session_id"] for body in asked_with(SESSION, talks=(one, one, other))]
    assert names[0] == names[1] != names[2]


def test_a_name_tells_the_service_nothing_that_is_ours():
    talk = replace(TALK, key="the key of this session")
    assert "the key of this session" not in json.dumps(asked_with(SESSION, talks=(talk,)))


def test_marks_are_at_the_end_of_the_rules_and_of_the_newest_message():
    talk = TALK.add("assistant", "done").add("user", "a1 done", "go on")
    [body] = asked_with(MARKS, talks=(talk,))
    rules, first, answer, newest = body["messages"]
    assert rules["content"] == [{"type": "text", "text": "rules", "cache_control": MARK}]
    assert newest["content"] == [{"type": "text", "text": "a1 done\ngo on", "cache_control": MARK}]
    assert "cache_control" not in json.dumps([first, answer])


def test_a_picture_can_have_the_mark():
    [body] = asked_with(MARKS)
    text, picture = body["messages"][-1]["content"]
    assert "cache_control" not in text
    assert (picture["type"], picture["cache_control"]) == ("image_url", MARK)


def test_marks_change_nothing_else():
    def bare(content):
        parts = [{"type": "text", "text": content}] if isinstance(content, str) else content
        return [{name: value for name, value in part.items() if name != "cache_control"} for part in parts]

    talk = TALK.add("assistant", "done").add("user", "a", Picture(2, "image/png", b"x"), "b")
    plain, marked = (json.loads(b"".join(as_openai(talk, marked=marked))) for marked in (False, True))
    assert [bare(m["content"]) for m in plain] == [bare(m["content"]) for m in marked]
    assert list(as_openai(Conversation(), marked=True)) == [b"[]"]


def test_the_file_of_a_model_names_its_hints():
    live = {"tested_with": {"model": "a/b", "provider": "c", "thinking": "none"}, "hints": [SESSION, MARKS]}
    assert rules_from(profile_from(live), Hosted("openrouter")).hints == (SESSION, MARKS)
    assert profile_from({}).hints == ()


@pytest.mark.parametrize("hints", ["session", ["else"], [5], [["session"]], None, ["session", "session"]])
def test_a_hint_that_nobody_knows_stops_the_start(hints):
    with pytest.raises(BadSettings, match="hints"):
        profile_from({"hints": hints})


def test_the_log_says_what_was_read_known_and_sent(caplog):
    caplog.set_level(logging.INFO)
    asked_with(talks=(TALK.add("user", Picture(2, "image/png", b"x" * 300_000)),))
    assert re.search(r"100 tokens read \(40 known, \d+ at most\), 10 more", caplog.text)
    assert "sent 2 pictures, 401 KB" in caplog.text
    assert "secret" not in caplog.text


def test_the_log_says_the_same_for_a_model_of_our_own(caplog):
    caplog.set_level(logging.INFO)
    usage = {"prompt_tokens": 9, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 8}}
    end = {"choices": [{"delta": {"content": "wait"}, "finish_reason": "stop"}], "usage": usage}

    async def main():
        answer = httpx.Response(200, text=f"data: {json.dumps(end)}\n\ndata: [DONE]\n\n")
        model = VllmModel("m", "http://model/v1", transport=httpx.MockTransport(lambda _: answer))
        await whole(model)
        await model.close()

    run_virtual(main())
    said = r"an answer: first token \d+ ms, whole \d+ ms, 9 tokens read \(8 known\), 3 more, sent 1 pictures, 0 KB"
    assert re.search(said, caplog.text)
    assert "secret" not in caplog.text
