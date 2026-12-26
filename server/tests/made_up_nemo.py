"""A made-up recogniser that speaks like NeMo-Speech.cpp's live transcription, checked against the source of 0.4.0.

It hears nothing. After a pause, it finishes a part of the text by itself, and goes on with the next part.
"""

import contextlib
import json
from http import HTTPStatus

from websockets.asyncio.server import serve

ABOUT = "conversation.item.input_audio_transcription"


class MadeUpNemo:
    """``steps`` are pairs: after how many bytes of sound, and what is sent then."""

    def __init__(self, steps=(), *, last="", key=None, hangs_up_after=None, fault=None, places=False):
        self.steps, self.last, self.key = list(steps), last, key
        self.hangs_up_after, self.fault = hangs_up_after, fault
        self.places = (
            places  # says how much sound it has used, as 0.4.0 does. A number: only after so much of it
        )
        self.sound, self.asked, self.commits = b"", None, 0

    @contextlib.asynccontextmanager
    async def running(self):
        async with serve(self._talk, "127.0.0.1", 0, process_request=self._let_in) as server:
            yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1"

    def _let_in(self, connection, request):
        if request.path != "/v1/audio/transcriptions/realtime":
            return connection.respond(HTTPStatus.NOT_FOUND, "")
        if self.key is not None and request.headers.get("Authorization") != f"Bearer {self.key}":
            return connection.respond(HTTPStatus.UNAUTHORIZED, "")
        return None

    async def _talk(self, ws):
        async def tell(kind, **fields):
            if self.places is True or (self.places and len(self.sound) >= self.places):
                fields = {"audio_processed": len(self.sound) / 32_000, **fields}
            await ws.send(json.dumps({"type": kind, "event_id": "event_1", **fields}))

        steps = list(self.steps)
        await tell("session.created", session={"input_audio_format": "pcm16", "sample_rate": 16000})
        async for message in ws:
            if isinstance(message, bytes):
                self.sound += message
                if self.fault:
                    await tell("error", error={"message": "a secret word", "code": self.fault})
                if self.hangs_up_after is not None and len(self.sound) >= self.hangs_up_after:
                    await ws.close(1011)
                    return
                while steps and len(self.sound) >= steps[0][0]:
                    _, kind, text = steps.pop(0)
                    await tell(f"{ABOUT}.{kind}", **{"delta" if kind == "delta" else "transcript": text})
                continue
            event = json.loads(message)
            if event["type"] == "session.update":
                self.asked = event["session"]
                await tell("session.updated", session=self.asked)
            elif event["type"] == "input_audio_buffer.commit":
                self.commits += 1
                await tell(f"{ABOUT}.completed", transcript=self.last)
                await tell("input_audio_buffer.committed")
