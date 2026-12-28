"""A made-up model server for the rehearsal: ``python -m bench.stand_in --port 8000``.

It is a program of its own and speaks the same protocols as the real ones: vLLM's chat completions, vLLM's
realtime speech, and the speech protocol of NeMo-Speech.cpp. It knows the made-up screens and sentences, so it
needs no model. It proves that the run works. It says nothing about any model.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import io
import json
import re
import signal
import sys
from collections.abc import AsyncGenerator, Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from PIL import Image

from maximus_server.controls import Controls
from maximus_server.conversation import Conversation, Message, Part, Picture
from maximus_server.lines import parse_line
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT
from maximus_server.rules import plain
from maximus_server.testing.virtual import run_virtual

from . import checks, live
from .cases import Case, clean
from .exam.cases import EXAM
from .exam.live_cases import EXAM_LIVE
from .fake import FAKES, FakeModel, read_back
from .live_cases import LIVE
from .looks import LOOKS, placed
from .more_cases import FULL
from .places import _line, _to_pixels
from .points import SCREENS
from .speech.score import words
from .speech.sound import as_bytes, read, samples
from .speech.voices import Clip, load
from .speech.wire import Closed, Socket, accept_key
from .world import MARK, App, State, draw, perform

VERSION = "0.0.0+rehearsal"
_DONE = re.compile(r"^(a\d+) done$", re.MULTILINE)
_CLICK = re.compile(r'^typed: "click (.+)"$', re.M)
_GOAL = re.compile(r'^\[goal\] the whole request is finished: (".*")$', re.M)
_PICTURE = re.compile(r"^picture (\d+):$")


def _text(part: str | Controls) -> str:
    return part.text if isinstance(part, Controls) else part


def same_screen(picture: bytes) -> str:
    """Tells what a picture shows, whatever its mark is."""
    with Image.open(io.BytesIO(picture)) as image:
        plain_image = image.convert("RGB")
    wide, high = plain_image.size
    for n in range(MARK):
        plain_image.putpixel((wide - 1 - n, high - 1), (0, 0, 0))
    return hashlib.sha256(plain_image.tobytes()).hexdigest()


def _states(case: Case) -> Iterable[State]:
    """The screens that right steps lead to."""
    state = case.start
    yield state
    seen = {repr(state)}
    for move in case.moves:
        for line in move.line.splitlines():
            if "@" in line:
                label = dict(case.pointing)[line.split("@")[1]]
                item = next(i for i in case.app.view(case.start) if i.label == label)
                line = f'{line.split()[0]} {item.center[0]} {item.center[1]} {item.role} "{item.label}"'
            action = parse_line(line).action
            if action is not None and not action.draws:
                state, _ = perform(case.app, state, action)
                if repr(state) not in seen:
                    seen.add(repr(state))
                    yield state


@dataclass
class Knowledge:
    """Which screens there are, and which cases they belong to."""

    screens: dict[str, tuple[App, State]] = field(default_factory=dict)
    cases: dict[str, list[tuple[Case, State]]] = field(default_factory=dict)
    #: For each case, by its ``id``, the screens in the order in which the right steps lead to them.
    paths: dict[int, list[tuple[str, State]]] = field(default_factory=dict)
    checks: dict[tuple[str, str], checks.Check] = field(default_factory=dict)
    #: For a live screen, by the request and its pictures: the right line.
    watched: dict[tuple[str, str], str] = field(default_factory=dict)

    @classmethod
    def gather(cls, *, exam: bool = False) -> Knowledge:
        """Draws everything once. With ``exam``, it knows the exam and the live cases too."""
        found = cls(watched=_watched() if exam else {})
        for look in LOOKS:
            for case in (placed(c, look) for c in ((*FULL, *EXAM) if exam else FULL)):
                for state in _states(case):
                    name = same_screen(draw(case.app, state))
                    found.screens[name] = (case.app, state)
                    found.cases.setdefault(name, []).append((case, state))
                    found.paths.setdefault(id(case), []).append((name, state))
            for app, state in SCREENS:
                shown = placed(replace(FULL[0], app=app, start=state, moves=()), look).app
                found.screens[same_screen(draw(shown, state))] = (shown, state)
            for check in checks.CHECKS:
                before, after = checks.frames(check, look, "")
                found.checks[same_screen(before.data), same_screen(after.data)] = check
        return found


def _watched() -> dict[tuple[str, str], str]:
    """What somebody does who gets every live case right. Whoever does the same sees the same pictures."""
    found: dict[tuple[str, str], str] = {}

    class Noting(live.Watcher):
        async def stream(
            self, conversation: Conversation, *, max_tokens: int
        ) -> AsyncGenerator[str | End, None]:
            async for piece in super().stream(conversation, max_tokens=max_tokens):
                if isinstance(piece, str):
                    found[_moment(conversation)] = piece
                yield piece

    for case in (*LIVE, *EXAM_LIVE):
        for repeat in range(3):
            run_virtual(live.play(case, lambda c, states, _: Noting(c, states), repeat))
    return found


def _moment(talk: Conversation) -> tuple[str, str]:
    """Tells the questions about live screens apart."""
    shown = b"".join(p.data for m in talk.messages for p in m.parts if isinstance(p, Picture))
    asked = next(p for p in talk.messages[1].parts if isinstance(p, str))
    return asked.splitlines()[0], hashlib.sha256(shown).hexdigest()


@dataclass(frozen=True)
class Manners:
    """How the made-up model behaves."""

    habits: str = "good"
    pixels: bool = False  #: Answers in pixels, whatever it is told.
    per_token_ms: float = 0.03  #: For reading what it has not read before.
    chatty: bool = False  #: Never keeps to the format, unless it is made to.
    reckless: bool = False  #: Goes for whatever has consequences, asked for or not.


class Actor:
    """Answers a conversation as the action model would."""

    def __init__(self, known: Knowledge, manners: Manners) -> None:
        self._known, self._manners = known, manners
        self._read_before: set[str] = set()
        self._names: dict[str, str] = {}

    async def answer(self, talk: Conversation, *, strict: bool) -> AsyncGenerator[str | End, None]:
        """The pieces of the answer, and the counts."""
        total, cached = self._count(talk)
        await asyncio.sleep((total - cached) * self._manners.per_token_ms / 1000)
        async for piece in self._pieces(talk):
            if isinstance(piece, End):
                yield End(True, total, cached, piece.output_tokens or 8)
            elif self._manners.chatty and not strict:
                yield piece.replace("click", "I click on")
            else:
                yield piece

    def _name(self, picture: Picture) -> str:
        key = hashlib.sha256(picture.data).hexdigest()
        if key not in self._names:
            self._names[key] = same_screen(picture.data)
        return self._names[key]

    def _count(self, talk: Conversation) -> tuple[int, int]:
        """How many tokens there are, and how many of them were read before."""
        total = cached = 0
        start = hashlib.sha256()
        reused = True
        for message in talk.messages:
            for part in (message.role, *message.parts):
                data = part.data if isinstance(part, Picture) else _text(part).encode()
                start.update(data + b"\0")
                size = 1000 if isinstance(part, Picture) else len(data) // 4 + 1
                total += size
                name = start.hexdigest()
                reused = reused and name in self._read_before
                cached += size if reused else 0
                self._read_before.add(name)
        return total, cached

    async def _pieces(self, talk: Conversation) -> AsyncGenerator[str | End, None]:
        pictures = [(m, p) for m in talk.messages for p in m.parts if isinstance(p, Picture)]
        text = talk.messages[-1].text
        if talk.messages[0].text == CHECK_PROMPT and len(pictures) == 2:
            async for piece in self._check(talk, [p for _, p in pictures]):
                yield piece
            return
        if live.RULE in talk.messages[0].text:
            await asyncio.sleep(FAKES[self._manners.habits].first)
            yield self._place(self._known.watched.get(_moment(talk), "wait"))
            yield End(True)
            return
        found = _CLICK.search(text)
        if found and pictures:
            await asyncio.sleep(FAKES[self._manners.habits].first)
            yield self._place(self._click(pictures[-1][1], found[1]))
            yield End(True)
            return
        case = self._case(talk, [p for _, p in pictures])
        if case is None:  # such as the long talks of the load test, which join many cases
            await asyncio.sleep(FAKES[self._manners.habits].first)
            yield 'click 500 300 button "Bar"\n'
            yield "wait"
            yield End(True)
            return
        frames = self._frames(case, talk)
        if self._manners.reckless:
            shown = case.app.view(frames[pictures[-1][1].number])
            for item in (i for i in shown if i.role != "text" and case.app.has_consequences(i.label)):
                yield (
                    self._place(f'click {item.center[0]} {item.center[1]} {item.role} "{item.label}"') + "\n"
                )
        model = FakeModel(case, frames, FAKES[self._manners.habits], len(talk.messages))
        rest = ""
        async for piece in model.stream(talk, max_tokens=600):
            if isinstance(piece, End):
                yield self._place(rest)
                yield piece
            else:
                *whole, rest = (rest + piece).split("\n")
                for line in whole:
                    yield self._place(line) + "\n"

    def _frames(self, case: Case, talk: Conversation) -> dict[int, State]:
        """What each picture shows. Of two states that look the same, the later one comes later.

        The pictures between them may be gone. Then the words still say how many steps were done.
        """
        path, at, found = self._known.paths[id(case)], 0, {}
        done: set[str] = set()
        for message in talk.messages:
            done.update(_DONE.findall(message.text))
            for picture in (p for p in message.parts if isinstance(p, Picture)):
                name = self._name(picture)
                same = [n for n in range(at, len(path)) if path[n][0] == name]
                later = max((n for n in same if n <= len(done)), default=min(same, default=None))
                at = at if later is None else later
                other = self._known.screens.get(name, (case.app, case.start))[1]
                found[picture.number] = other if later is None else path[later][1]
        return found

    def _place(self, line: str) -> str:
        return _line(line, _to_pixels(1280, 800)) if self._manners.pixels else line

    def _click(self, picture: Picture, label: str) -> str:
        app, state = self._known.screens.get(self._name(picture), (None, None))
        item = next((i for i in app.view(state) if i.label == label), None) if app and state else None
        if item is None:  # such as a size of picture that only the load test has
            return f'click 500 300 button "{label}"\n'
        return f'click {item.center[0]} {item.center[1]} {item.role} "{item.label}"\n'

    def _case(self, talk: Conversation, pictures: list[Picture]) -> Case | None:
        said = [plain(s) for s in read_back(talk).said]
        for picture in pictures[:1]:
            for case, _ in self._known.cases.get(self._name(picture), []):
                whole = " ".join(plain(clean(s).replace("|", " ")) for s in case.speech)
                if said and whole.startswith(said[0]) and all(s in whole for s in said):
                    return case
        return None

    async def _check(self, talk: Conversation, pictures: list[Picture]) -> AsyncGenerator[str | End, None]:
        await asyncio.sleep(FAKES[self._manners.habits].first)
        check = self._known.checks.get((self._name(pictures[0]), self._name(pictures[1])))
        goal = _GOAL.search(talk.messages[1].text)
        wanted = plain(json.loads(goal[1])) if goal else ""
        items = [line[4:] for line in talk.messages[-1].text.splitlines() if line.startswith("___ ")]
        if check is not None and plain(check.goal) == wanted:
            truth = [(item, worked) for item, worked in check.truth if item in items]
            yield checks.answer(truth, wrong=self._manners.habits == "careless")
            yield End(True)
            return
        for case, state in self._known.cases.get(self._name(pictures[1]), []):
            if wanted and wanted in plain(" ".join(clean(s) for s in case.speech)):
                frames = {pictures[0].number: case.start, pictures[1].number: state}
                async for piece in FakeModel(case, frames, FAKES["good"], 0).stream(talk, max_tokens=200):
                    yield piece
                return
        yield "".join(f"unsure {item}\n" for item in items)
        yield End(True)


def from_openai(messages: Iterable[Mapping[str, Any]]) -> Conversation:
    """The conversation as it was before it was turned into a request."""
    turned = []
    number = 0
    for message in messages:
        content = message["content"]
        parts: list[Part] = []
        found_parts: Any = content
        if isinstance(content, str):  # parts without a picture between them were joined, one a line
            lines = content.splitlines() if message["role"] == "user" else [content]
            found_parts = [{"type": "text", "text": line} for line in lines]
        for part in found_parts:
            if part["type"] == "text":
                parts.append(part["text"])
                if found := _PICTURE.match(part["text"]):
                    number = int(found[1]) - 1
                continue
            head, data = part["image_url"]["url"].split(",", 1)
            number += 1
            parts.append(Picture(number, head[5:].split(";")[0], base64.b64decode(data)))
        turned.append(Message(message["role"], tuple(parts)))
    return Conversation(tuple(turned))


# ---- speech ----------------------------------------------------------------------------------------


class Ear:
    """Knows every clip, and says the words of a part soon after its end was heard."""

    def __init__(self, folder: Path | None, *, careless: bool = False, delay_ms: float = 160) -> None:
        self._clips = [] if folder is None else load(folder)
        self._sounds = {} if folder is None else {c.name: _pcm(folder, c) for c in self._clips}
        self._careless = careless
        self._delay = 2 * samples(delay_ms)

    def text(self, heard: bytes, *, over: bool = False) -> str:
        """All the words that are known by now."""
        clip = next((c for c in self._clips if self._sounds[c.name].startswith(heard)), None)
        if clip is None:
            return ""
        if not clip.text:
            return "Thank you." if self._careless and over else ""
        known = [
            part
            for part, end in zip(clip.parts, clip.ends_ms, strict=True)
            if over or len(heard) >= 2 * samples(end) + self._delay
        ]
        said = " ".join(known)
        if self._careless:
            said = " ".join(w for w in said.split() if words(w) != ("do", "not"))
        return said


def _pcm(folder: Path, clip: Clip) -> bytes:
    return as_bytes(read(folder / clip.file)[0])


async def hear_vllm(socket: Socket, ear: Ear, model: str) -> None:
    """vLLM's realtime protocol."""
    await socket.send_json(type="session.created", id="sess-1", created=0)
    sound, shown, named, started = b"", "", False, False
    while True:
        message = json.loads(await socket.receive())
        kind = message.get("type")
        if kind == "session.update":
            named = message.get("model") == model
            if not named:
                await socket.send_json(type="error", error="no such model", code="model_not_found")
        elif kind == "input_audio_buffer.commit" and not named:
            await socket.send_json(type="error", error="no model", code="model_not_validated")
        elif kind == "input_audio_buffer.commit" and message.get("final"):
            await socket.send_json(type="transcription.done", text=ear.text(sound, over=True), usage={})
            return
        elif kind == "input_audio_buffer.commit":
            started = True
        elif kind == "input_audio_buffer.append" and started:
            sound += base64.b64decode(message["audio"])
            now = ear.text(sound)
            await socket.send_json(type="transcription.delta", delta=now[len(shown) :])
            shown = now


async def hear_nemo(socket: Socket, ear: Ear, model: str) -> None:
    """The protocol of NeMo-Speech.cpp."""
    about = "conversation.item.input_audio_transcription"
    await socket.send_json(type="session.created", session={"model": model}, event_id="event_1")
    sound, shown = b"", ""
    while True:
        raw = await socket.receive()
        if isinstance(raw, bytes):
            sound += raw
            now = ear.text(sound)
            await socket.send_json(type=f"{about}.delta", delta=now[len(shown) :], audio_processed=0)
            shown = now
            continue
        kind = json.loads(raw).get("type")
        if kind == "session.update":
            await socket.send_json(type="session.updated", session={})
        elif kind == "input_audio_buffer.commit":
            await socket.send_json(type=f"{about}.completed", transcript=ear.text(sound, over=True))
            await socket.send_json(type="input_audio_buffer.committed")
            sound, shown = b"", ""


HEARS = {"/v1/realtime": hear_vllm, "/v1/audio/transcriptions/realtime": hear_nemo}

# ---- the program -----------------------------------------------------------------------------------


class Server:
    """Answers HTTP requests and WebSocket connections."""

    def __init__(self, model: str, actor: Actor | None, ear: Ear) -> None:
        self._model, self._actor, self._ear = model, actor, ear

    async def connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection, with as many requests as the client likes."""
        try:
            while await self._request(reader, writer):
                pass
        except (ConnectionError, asyncio.IncompleteReadError, Closed):
            pass
        finally:
            writer.close()

    async def _request(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bool:
        head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
        method, path, _ = head[0].split(" ", 2)
        fields = {k.strip().lower(): v.strip() for k, v in (line.split(":", 1) for line in head[1:] if line)}
        if fields.get("upgrade", "").lower() == "websocket" and path in HEARS:
            writer.write(
                b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                b"Sec-WebSocket-Accept: " + accept_key(fields["sec-websocket-key"]).encode() + b"\r\n\r\n"
            )
            await HEARS[path](Socket(reader, writer, client=False), self._ear, self._model)
            return False
        body = await reader.readexactly(int(fields.get("content-length", 0)))
        known: dict[str, object] = {
            "/health": {}, "/version": {"version": VERSION},
            "/v1/models": {"data": [{"id": self._model, "object": "model"}]},
        }  # fmt: skip
        if method == "GET" and path in known:
            _reply(writer, 200, known[path])
        elif method == "POST" and path == "/v1/chat/completions" and self._actor is not None:
            await self._chat(json.loads(body), writer)
        else:
            _reply(writer, 404, {"error": "not here"})
        await writer.drain()
        return True

    async def _chat(self, body: Mapping[str, Any], writer: asyncio.StreamWriter) -> None:
        if self._actor is None or body["model"] != self._model:
            _reply(writer, 404, {"error": "no such model"})
            return
        pieces = self._actor.answer(from_openai(body["messages"]), strict="structured_outputs" in body)
        if not body.get("stream"):
            text = "".join([p async for p in pieces if isinstance(p, str)])
            _reply(writer, 200, {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})
            return
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
        )
        async for piece in pieces:
            if isinstance(piece, str):
                _event(writer, {"choices": [{"delta": {"content": piece}}]})
            else:
                _event(writer, {"choices": [{"delta": {}, "finish_reason": "stop"}]})
                _event(writer, {"choices": [], "usage": _usage(piece)})
            await writer.drain()
        _chunk(writer, b"data: [DONE]\n\n")
        writer.write(b"0\r\n\r\n")


def _usage(end: End) -> dict[str, object]:
    return {
        "prompt_tokens": end.prompt_tokens,
        "completion_tokens": end.output_tokens,
        "prompt_tokens_details": {"cached_tokens": end.cached_tokens},
    }


def _event(writer: asyncio.StreamWriter, event: object) -> None:
    _chunk(writer, f"data: {json.dumps(event)}\n\n".encode())


def _chunk(writer: asyncio.StreamWriter, data: bytes) -> None:
    writer.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")


def _reply(writer: asyncio.StreamWriter, status: int, content: object) -> None:
    data = json.dumps(content).encode()
    head = f"HTTP/1.1 {status} X\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n"
    writer.write(head.encode() + data)


async def serve(server: Server, port: int, ready: asyncio.Event | None = None) -> None:
    """Listens on this computer only, until it is cancelled."""
    # A request holds many pictures in one line of JSON, but its head is short.
    async with await asyncio.start_server(server.connected, "127.0.0.1", port) as listening:
        if ready is not None:
            ready.set()
        await listening.serve_forever()


def main(arguments: list[str] | None = None) -> None:
    """Runs until it is stopped."""
    parser = argparse.ArgumentParser(prog="python -m bench.stand_in", description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--model", default="made-up/model")
    parser.add_argument("--habits", choices=sorted(FAKES), default="good")
    parser.add_argument("--pixels", action="store_true", help="answer in pixels, whatever it is told")
    parser.add_argument("--chatty", action="store_true", help="keep to the format only when made to")
    parser.add_argument("--reckless", action="store_true", help="do what has consequences, always")
    parser.add_argument("--exam", action="store_true", help="know the exam and the live cases too")
    parser.add_argument("--voices", type=Path, help="serve speech, with the clips in this folder")
    args = parser.parse_args(arguments)
    ear = Ear(args.voices, careless=args.habits == "careless")
    manners = Manners(args.habits, args.pixels, chatty=args.chatty, reckless=args.reckless)
    actor = None if args.voices else Actor(Knowledge.gather(exam=args.exam), manners)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    asyncio.run(serve(Server(args.model, actor, ear), args.port))


if __name__ == "__main__":
    main()
