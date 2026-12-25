"""A made-up recogniser that speaks like vLLM's ``/v1/realtime``, checked against the source of vLLM 0.35.0.

It hears nothing. It writes its scripted words once enough sound has arrived.
"""

import asyncio
import base64
import contextlib
import json
from http import HTTPStatus

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

MODEL = "org/hears"
KEY = "a-key-for-tests"


class MadeUpVllm:
    """``words`` are pairs: after how many bytes of sound, and what is written then."""

    def __init__(self, words=(), *, key=None, last="", quits_after=None, hangs_up_after=None, answer=None):
        self.words, self.key, self.last = list(words), key, last
        self.quits_after, self.hangs_up_after, self.answer = quits_after, hangs_up_after, answer
        self.sound, self.ended, self.connections, self.headers = b"", 0, 0, []
        self.left = asyncio.Event()

    @contextlib.asynccontextmanager
    async def running(self):
        async with serve(self._talk, "127.0.0.1", 0, process_request=self._let_in) as server:
            self.port = server.sockets[0].getsockname()[1]
            yield f"http://127.0.0.1:{self.port}/v1"

    def _let_in(self, connection, request):
        self.headers.append(dict(request.headers.raw_items()))
        if self.answer is not None:
            response = connection.respond(HTTPStatus(self.answer[0]), "")
            for name, value in self.answer[1].items():
                response.headers[name] = value
            return response
        if request.path != "/v1/realtime":
            return connection.respond(HTTPStatus.NOT_FOUND, "")
        if self.key is not None and request.headers.get("Authorization") != f"Bearer {self.key}":
            return connection.respond(HTTPStatus.UNAUTHORIZED, "")
        return None

    async def _talk(self, ws):
        self.connections += 1
        knows_model = writes = False
        words, heard = list(self.words), 0

        async def tell(kind, **fields):
            await ws.send(json.dumps({"type": kind, **fields}))

        try:
            await tell("session.created", id="sess-1", created=1)
            async for message in ws:
                event = json.loads(message)
                if event["type"] == "session.update":
                    knows_model = event.get("model") == MODEL
                    if not knows_model:
                        await tell(
                            "error",
                            error=f"The model `{event['model']}` does not exist.",
                            code="model_not_found",
                        )
                elif event["type"] == "input_audio_buffer.append":
                    pcm = base64.b64decode(event["audio"], validate=True)
                    if not pcm or len(pcm) % 2:
                        await tell("error", error="Invalid audio data", code="invalid_audio")
                        continue
                    self.sound += pcm
                    heard += len(pcm)
                elif not knows_model:
                    await tell("error", error="Model not validated.", code="model_not_validated")
                elif event.get("final"):
                    self.ended += 1
                    for _, text in words:
                        await tell("transcription.delta", delta=text)
                    written = "".join(text for _, text in self.words)
                    await tell("transcription.done", text=self.last or written, usage=None)
                    words = []
                    continue
                else:
                    writes = True
                if self.hangs_up_after is not None and heard >= self.hangs_up_after:
                    await ws.close(1011)
                    return
                if self.quits_after is not None and heard >= self.quits_after:
                    await tell("transcription.done", text="".join(t for _, t in self.words), usage=None)
                    continue
                while writes and words and heard >= words[0][0]:
                    await tell("transcription.delta", delta=words.pop(0)[1])
        except ConnectionClosed:
            pass
        finally:
            self.left.set()
