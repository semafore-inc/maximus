import asyncio
import json

import httpx
import pytest

from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End, ModelError, as_openai
from maximus_server.models.scripted import ScriptedModel
from maximus_server.models.vllm import VllmModel
from maximus_server.testing.virtual import run_virtual

TALK = Conversation().add("system", "rules").add("user", Picture(1, "image/png", b"abc"), "heard: hi")


def test_a_conversation_only_grows():
    longer = TALK.add("assistant", "wait")
    assert longer.messages[: len(TALK.messages)] == TALK.messages
    assert len(TALK.messages) == 2
    assert longer.pictures == 1
    assert "abc" not in repr(longer)


def test_openai_form_is_a_stable_prefix():
    before = as_openai(TALK)
    after = as_openai(TALK.add("assistant", "wait").add("user", "heard more"))
    assert after[: len(before)] == before
    assert before[0] == {"role": "system", "content": "rules"}
    assert before[1]["content"] == [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,YWJj"}},
        {"type": "text", "text": "heard: hi"},
    ]


async def collect(stream):
    pieces, end = [], None
    async for item in stream:
        if isinstance(item, End):
            end = item
        else:
            pieces.append(item)
    return "".join(pieces), end


def sse(*events):
    return "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in events).encode()


def delta(text=None, reason=None, **more):
    return {"choices": [{"delta": {"content": text, **more}, "finish_reason": reason}]}


def client(handler, **more):
    return VllmModel("m", "http://model/v1", transport=httpx.MockTransport(handler), **more)


def test_vllm_streams_text_with_thinking_off():
    seen = {}

    def handler(request):
        seen.update(
            json.loads(request.content), auth=request.headers.get("authorization"), url=str(request.url)
        )
        usage = {"prompt_tokens": 9, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 8}}
        body = sse(delta("wa"), delta("it"), delta("", "stop"), {"choices": [], "usage": usage}, "[DONE]")
        return httpx.Response(200, content=body)

    async def main():
        model = client(handler, api_key="k")
        got = await collect(model.stream(TALK, max_tokens=50))
        await model.close()
        return got

    text, end = asyncio.run(main())
    assert text == "wait"
    assert end == End(True, prompt_tokens=9, cached_tokens=8, output_tokens=3)
    assert seen["url"] == "http://model/v1/chat/completions"
    assert seen["auth"] == "Bearer k"
    assert seen["chat_template_kwargs"] == {"enable_thinking": False, "preserve_thinking": True}
    assert (seen["temperature"], seen["max_tokens"], seen["stream"]) == (0, 50, True)


def test_vllm_reports_a_cut_off_answer_and_thinking():
    def handler(request):
        return httpx.Response(
            200, content=sse(delta(None, reasoning="hmm"), delta("cli", "length"), "[DONE]")
        )

    text, end = asyncio.run(collect(client(handler).stream(TALK, max_tokens=5)))
    assert text == "cli"
    assert not end.complete
    assert end.thought


def test_a_stream_that_breaks_off_is_not_complete():
    _, end = asyncio.run(
        collect(client(lambda r: httpx.Response(200, content=sse(delta("cli")))).stream(TALK, max_tokens=5))
    )
    assert not end.complete


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(500, text="secret words"),
        lambda r: httpx.Response(200, content=b"data: {secret words\n\n"),
        lambda r: httpx.Response(200, content=sse({"error": {"message": "secret words"}})),
    ],
)
def test_model_errors_never_repeat_content(handler):
    with pytest.raises(ModelError) as err:
        asyncio.run(collect(client(handler).stream(TALK, max_tokens=5)))
    assert "secret" not in str(err.value)


def test_a_model_that_cannot_be_reached():
    def handler(request):
        raise httpx.ConnectError("no")

    with pytest.raises(ModelError):
        asyncio.run(collect(client(handler).stream(TALK, max_tokens=5)))


def test_warming_reads_the_prompt_and_writes_almost_nothing():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": []})

    asyncio.run(client(handler).warm(TALK))
    assert seen["max_tokens"] == 1
    assert not seen["stream"]


def test_the_scripted_model_takes_the_time_it_is_told_to():
    async def main():
        model = ScriptedModel(["click", lambda talk: str(len(talk.messages))], first=0.1, per_piece=0.01)
        loop = asyncio.get_running_loop()
        start = loop.time()
        first = await collect(model.stream(TALK, max_tokens=9))
        took = loop.time() - start
        second = await collect(model.stream(TALK, max_tokens=9))
        third = await collect(model.stream(TALK, max_tokens=9))
        return first, took, second, third, model

    first, took, second, third, model = run_virtual(main())
    assert first == ("click", End(True))
    assert took == pytest.approx(0.12)
    assert (second[0], third[0]) == ("2", "wait")
    assert len(model.asked) == 3
