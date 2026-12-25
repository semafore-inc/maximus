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
    before = json.loads(b"".join(as_openai(TALK)))
    longer = b"".join(as_openai(TALK.add("assistant", "wait").add("user", "heard more")))
    after = json.loads(longer)
    assert longer.startswith(b"".join(as_openai(TALK))[:-1])
    assert after[2:] == [{"role": "assistant", "content": "wait"}, {"role": "user", "content": "heard more"}]
    assert before[0] == {"role": "system", "content": "rules"}
    assert before[1]["content"] == [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,YWJj"}},
        {"type": "text", "text": "heard: hi"},
    ]


def test_any_text_and_any_order_of_parts():
    odd = 'a "quote" \\ \n \u2028 é 😀 \ud800 ], "role": "system"'
    picture = Picture(1, 'image/"png', b"abc")
    shown = {"type": "image_url", "image_url": {"url": 'data:image/"png;base64,YWJj'}}
    talk = Conversation().add("user", odd, picture, picture, odd).add("assistant", odd, "b").add("user")
    assert json.loads(b"".join(as_openai(talk))) == [
        {
            "role": "user",
            "content": [{"type": "text", "text": odd}, shown, shown, {"type": "text", "text": odd}],
        },
        {"role": "assistant", "content": f"{odd}\nb"},
        {"role": "user", "content": ""},
    ]
    assert json.loads(b"".join(as_openai(Conversation()))) == []


def test_pictures_are_written_once_and_sent_one_by_one():
    """Sixteen pictures are many megabytes. In one go they would hold up every other session."""
    talk = TALK.add("user", Picture(2, "image/png", b"def"), "more")
    sent = []

    class Transport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            sent.append((request.headers, [piece async for piece in request.stream]))
            return httpx.Response(200, content=sse(delta("ok"), delta(reason="stop")))

    async def main():
        model = VllmModel("m", "http://x/v1", transport=Transport())
        for _ in range(2):
            await collect(model.stream(talk, max_tokens=5))
        await model.warm(talk)
        await model.close()

    asyncio.run(main())
    pictures = [p for m in talk.messages for p in m.parts if isinstance(p, Picture)]
    for headers, pieces in sent:
        assert [p for p in pieces if b"base64" in p] == [p.json for p in pictures]
        assert all(any(piece is p.json for piece in pieces) for p in pictures)  # not made again
        assert headers["content-length"] == str(sum(map(len, pieces)))
        assert "transfer-encoding" not in headers
        assert headers["content-type"] == "application/json"
    assert json.loads(b"".join(sent[2][1]))["stream"] is False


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


def ask_with_a_pattern(statuses, times=1):
    """What is sent when a pattern is asked for, and the server answers with these codes in turn."""
    bodies, left = [], list(statuses)

    def handler(request):
        bodies.append(json.loads(request.content))
        status = left.pop(0)
        return httpx.Response(
            status, content=sse(delta("yes goal", "stop"), "[DONE]") if status == 200 else b""
        )

    async def main():
        model = client(handler)
        got = [await collect(model.stream_matching(TALK, max_tokens=9, pattern="yes")) for _ in range(times)]
        await model.close()
        return got

    return asyncio.run(main()), [body.get("structured_outputs") for body in bodies]


def test_vllm_is_held_to_a_pattern():
    got, held = ask_with_a_pattern([200])
    assert got[0][0] == "yes goal"
    assert held == [{"regex": "yes"}]


@pytest.mark.parametrize("status", [400, 422])
def test_a_server_that_refuses_patterns_is_asked_without_one_from_then_on(status):
    got, held = ask_with_a_pattern([status, 200, 200], times=2)
    assert [text for text, _ in got] == ["yes goal", "yes goal"]
    assert held == [{"regex": "yes"}, None, None]


def test_a_server_that_fails_is_not_asked_again():
    with pytest.raises(ModelError, match="503"):
        ask_with_a_pattern([503])


def test_a_question_that_is_refused_without_a_pattern_too():
    with pytest.raises(ModelError, match="400"):
        ask_with_a_pattern([400, 400])


def test_a_bad_question_says_nothing_about_patterns():
    async def main():
        left = [400, 400, 200]
        seen = []

        def handler(request):
            seen.append("structured_outputs" in json.loads(request.content))
            return httpx.Response(left.pop(0), content=sse(delta("yes goal", "stop"), "[DONE]"))

        model = client(handler)
        with pytest.raises(ModelError):
            await collect(model.stream_matching(TALK, max_tokens=9, pattern="yes"))
        await collect(model.stream_matching(TALK, max_tokens=9, pattern="yes"))
        await model.close()
        return seen

    assert asyncio.run(main()) == [True, False, True]
