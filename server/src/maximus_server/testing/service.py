"""A made-up hosted service with OpenRouter's interface: nothing leaves this computer or costs money.

It refuses what the real one would refuse, and also every question that lacks a rule for privacy. A test can
ask it in the same process, through :class:`Inside`, or over HTTP, with :meth:`MadeUpService.running`.
As a program, ``python3 -m maximus_server.testing.service --port 9000``, it points once and is done.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
from collections.abc import AsyncIterator, Callable, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx

MODEL, PROVIDER, NAMED = "org/small", "somebody/fp4", "Somebody"
KEY = "a-key-for-tests"
#: USD for one token. The real service writes prices as text, too.
PRICES = {"prompt": "0.000001", "completion": "0.000004", "image": "0", "request": "0"}
PRIVATE = {
    "only": [PROVIDER], "allow_fallbacks": False, "require_parameters": True,
    "data_collection": "deny", "zdr": True,
}  # fmt: skip
FIELDS = frozenset({"model", "messages", "max_tokens", "temperature", "stream", "reasoning", "provider"})


@dataclass(frozen=True)
class Says:
    """An answer. Times are in seconds."""

    text: str = "wait"
    first: float = 0.05  #: Until it begins.
    between: float = 0.005  #: Between its pieces.
    thinks: str = ""  #: Comes first, and is no part of the answer.
    cost: float | None = 0.001  #: ``None``: the service does not say.
    known_later: bool = True  #: Whether the service can be asked for the cost afterwards.
    breaks_after: int | None = None  #: After so many pieces, the connection is gone.
    breaks_at_end: bool = False  #: The connection is gone when all else has been said.
    counts: bool = True  #: Whether usage comes at all.
    early: float | None = None  #: A cost that it names with the first piece.
    read: int = 100  #: Tokens that it says it has read.
    fails_after: int | None = None  #: After so many pieces, it reports an error.
    code: int = 502  #: Of that error.
    provider: str = ""  #: Who says that it answered, if not the one that was asked.
    finish: str = "stop"
    pieces: int = 4  #: Letters in each.


@dataclass(frozen=True)
class Refuses:
    """An error before the answer."""

    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    kind: str = "made_up"
    cost: float | None = None  #: What it names for it later. ``None``: it has no name for the question.


Answer = Says | Refuses | str


@dataclass(frozen=True)
class _Reply:
    status: int
    headers: Mapping[str, str]
    chunks: AsyncIterator[bytes]


class MadeUpService:
    """Gives each answer in turn, then ``then``. ``then`` can also look at the question first."""

    def __init__(
        self,
        answers: Iterable[Answer] = (),
        *,
        then: Answer | Callable[[Mapping[str, Any]], Answer] = "wait",
        key: str = KEY,
        prices: Mapping[str, str] = PRICES,
        model: str = MODEL,
        provider: str = PROVIDER,
        others: Iterable[str] = (),
    ) -> None:
        self.answers, self.then = list(answers), then
        self.key, self.prices = key, dict(prices)
        self.model, self.provider = model, provider
        self.others = tuple(others)  #: More providers of the same model.
        self.asked: list[dict[str, Any]] = []  #: Every question that it took.
        self.looked: list[str] = []  #: Every other address.
        self.unfit: list[str] = []  #: Why it refused a question that the real one would refuse as well.
        self.hung_up = 0  #: How often somebody left before the end of an answer.
        self.limit: float | None = 5  #: Of the key, in USD.
        self.limit_reset: str | None = None  #: When that begins again, such as ``daily``.
        self.left = 5.0  #: What the key may still spend. Without a limit, it says nothing about that.
        #: What the account has bought and used. ``None``: this key may not see that.
        self.account: tuple[float, float] | None = (100.0, 0.0)
        self.says_spent = True  #: ``False`` answers for the key without any data.
        self.counting = True  #: ``False``: for now, it cannot say what a question did cost.
        self.spent_today = 0.0  #: What the service says that the key has spent before.
        self.up = True  #: ``False`` answers every address with 503.
        self.empty = False  #: ``True``: nobody pays for this account any more.
        self._costs: dict[str, float | None] = {}

    @property
    def providers(self) -> list[str]:
        """Who was asked, question by question."""
        return [body["provider"]["only"][0] for body in self.asked]

    def _named(self, provider: str) -> str:
        return NAMED if provider == self.provider else provider.title()

    @property
    def texts(self) -> list[str]:
        """What it was asked, without pictures. Only for tests."""
        return [json.dumps(body["messages"]) for body in self.asked]

    # ---- the interface --------------------------------------------------------------------------

    async def reply(self, method: str, path: str, key: str | None, body: bytes) -> _Reply:
        """Answers one request."""
        path, _, query = path.removeprefix("/api/v1").partition("?")
        if not self.up:
            return _error(503)
        if key != f"Bearer {self.key}":
            return _error(401)
        if self.empty:
            return _error(402)
        if method == "GET":
            self.looked.append(path)
            return self._look(path, query)
        if method != "POST" or path != "/chat/completions":
            return _error(404)
        question = json.loads(body)
        if why := self._why_not(question):
            self.unfit.append(why)
            return _error(404 if why == "provider" else 400)
        self.asked.append(question)
        answer = self._next(question)
        name = f"gen-{len(self.asked)}"
        if isinstance(answer, Refuses):
            self._costs[name] = answer.cost
            named = {} if answer.cost is None else {"x-generation-id": name}
            return _error(answer.status, {**answer.headers, **named}, answer.kind)
        self._costs[name] = answer.cost if answer.known_later else None
        kind = {"content-type": "text/event-stream", "x-generation-id": name}
        return _Reply(200, kind, self._write(answer, name, self._named(self.providers[-1])))

    def _next(self, question: Mapping[str, Any]) -> Says | Refuses:
        answer = self.answers.pop(0) if self.answers else self.then
        if callable(answer):
            answer = answer(question)
        return Says(answer) if isinstance(answer, str) else answer

    def _look(self, path: str, query: str) -> _Reply:
        if path == "/key":
            if not self.says_spent:
                return _json({})
            spent = {"usage_daily": self.spent_today, "byok_usage_daily": 0}
            left = None if self.limit is None else self.left
            limit = {"limit": self.limit, "limit_reset": self.limit_reset, "limit_remaining": left}
            return _json({"data": {**limit, **spent}})
        if path == "/credits":
            if self.account is None:
                return _error(403)
            return _json({"data": {"total_credits": self.account[0], "total_usage": self.account[1]}})
        if path == f"/models/{self.model}/endpoints":
            all_of = [
                {"tag": one, "provider_name": self._named(one), "pricing": self.prices}
                for one in (self.provider, *self.others)
            ]
            return _json({"data": {"id": self.model, "endpoints": all_of}})
        if path == "/generation":
            cost = self._costs.get(query.removeprefix("id=")) if self.counting else None
            return _error(404) if cost is None else _json({"data": {"total_cost": cost, "is_byok": False}})
        return _error(404)

    def _why_not(self, question: Mapping[str, Any]) -> str:
        fine = [{**PRIVATE, "only": [one]} for one in (self.provider, *self.others)]
        if question.get("provider") not in fine:
            return "provider"
        if unknown := question.keys() - FIELDS - {"session_id"}:  # that one only helps it to remember
            return f"unknown: {', '.join(sorted(unknown))}"
        if question["model"] != self.model or "effort" not in question.get("reasoning", {}):
            return "model"
        return ""

    async def _write(self, answer: Says, name: str, named: str) -> AsyncIterator[bytes]:
        whole = False

        def event(delta: Mapping[str, Any], **more: Any) -> bytes:
            choice = {"index": 0, "delta": delta, "finish_reason": more.pop("finish", None)}
            said = {"id": name, "provider": answer.provider or named, "choices": [choice], **more}
            return f"data: {json.dumps(said)}\n\n".encode()

        try:
            waited = 0.0
            while waited < answer.first:  # the real one writes these, too, so that nobody hangs up
                yield b": OPENROUTER PROCESSING\n\n"
                step = min(1.0, answer.first - waited)
                await asyncio.sleep(step)
                waited += step
            if answer.thinks:
                yield event({"content": "", "reasoning": answer.thinks})
                await asyncio.sleep(answer.between)
            for number, at in enumerate(range(0, len(answer.text), answer.pieces)):
                if number == answer.breaks_after:
                    raise httpx.ReadError("made up")
                if number == answer.fails_after:
                    yield event({"content": ""}, finish="error", error={"code": answer.code, "message": "x"})
                    whole = True
                    return
                early = {} if number or answer.early is None else {"usage": {"cost": answer.early}}
                yield event({"content": answer.text[at : at + answer.pieces]}, **early)
                await asyncio.sleep(answer.between)
            yield event({}, finish=answer.finish)
            usage = {
                "prompt_tokens": answer.read, "completion_tokens": 10,
                "prompt_tokens_details": {"cached_tokens": 40},
                "completion_tokens_details": {"reasoning_tokens": 4 if answer.thinks else 0},
            }  # fmt: skip
            if answer.counts:
                if answer.cost is not None:
                    usage |= {"cost": answer.cost, "is_byok": False}
                yield event({"content": ""}, finish=answer.finish, usage=usage)
            if answer.breaks_at_end:
                raise httpx.ReadError("made up")
            whole = True  # whoever has read this far leaves
            yield b"data: [DONE]\n\n"
        finally:
            self.hung_up += not whole

    # ---- over HTTP ------------------------------------------------------------------------------

    @asynccontextmanager
    async def running(self, port: int = 0) -> AsyncIterator[str]:
        """Serves on this computer, and gives the address."""
        server = await asyncio.start_server(self._serve, "127.0.0.1", port, limit=2**20)
        try:
            yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/api/v1"
        finally:
            server.close()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(ConnectionError, asyncio.IncompleteReadError):
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
            method, path, _ = head[0].split(" ")
            headers = {k.lower(): v.strip() for k, _, v in (line.partition(":") for line in head[1:])}
            body = await reader.readexactly(int(headers.get("content-length", "0")))
            reply = await self.reply(method, path, headers.get("authorization"), body)
            lines = [f"HTTP/1.1 {reply.status} Made-up", "connection: close"]
            writer.write(
                "\r\n".join([*lines, *(f"{k}: {v}" for k, v in reply.headers.items()), "", ""]).encode()
            )
            try:
                async for chunk in reply.chunks:
                    if reader.at_eof():
                        break
                    writer.write(chunk)
                    await writer.drain()
            except httpx.ReadError:
                writer.transport.abort()
            finally:
                await reply.chunks.aclose()  # type: ignore[attr-defined]
        writer.close()


class _Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks: AsyncIterator[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._chunks:
            yield chunk

    async def aclose(self) -> None:
        await self._chunks.aclose()  # type: ignore[attr-defined]


class Inside(httpx.AsyncBaseTransport):
    """Reaches a :class:`MadeUpService` without a network, so that it works on a virtual clock."""

    def __init__(self, service: MadeUpService) -> None:
        self._service = service

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """See :class:`httpx.AsyncBaseTransport`."""
        body = await request.aread()
        path = request.url.raw_path.decode()
        reply = await self._service.reply(request.method, path, request.headers.get("authorization"), body)
        return httpx.Response(reply.status, headers=dict(reply.headers), stream=_Chunks(reply.chunks))


async def _once(data: bytes) -> AsyncIterator[bytes]:
    yield data


def _json(content: Mapping[str, Any]) -> _Reply:
    return _Reply(200, {"content-type": "application/json"}, _once(json.dumps(content).encode()))


def _error(status: int, headers: Mapping[str, str] | None = None, kind: str = "made_up") -> _Reply:
    said = {"error": {"code": status, "message": "the words of the person", "metadata": {"error_type": kind}}}
    return _Reply(status, headers or {}, _once(json.dumps(said).encode()))


def points_once(question: Mapping[str, Any]) -> Answer:
    """For ``then``: points at the middle, is done, and finds that everything has worked."""
    first = str(question["messages"][0])
    return "yes goal" if "You compare two pictures" in first else 'point 500 500 "ok"\ndone'


async def _forever(service: MadeUpService, port: int) -> None:
    async with service.running(port):
        await asyncio.Event().wait()


def main(argv: list[str] | None = None) -> None:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="made-up-service", description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--provider", default=PROVIDER)
    args = parser.parse_args(argv)
    service = MadeUpService(then=points_once, model=args.model, provider=args.provider)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_forever(service, args.port))


if __name__ == "__main__":
    main()
