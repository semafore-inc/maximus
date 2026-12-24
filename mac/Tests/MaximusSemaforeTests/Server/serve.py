"""The real Maximus server with a made-up model, for the app's tests.

Takes one JSON object as its argument and writes JSON lines: first the port, then what it was asked and which pictures it
got. It ends when its input closes, so that it never outlives the test that started it.
"""

import asyncio
import json
import sys

import semafore as sf
from maximus_server import door, newer
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.models.scripted import ScriptedModel
from maximus_server.session import LiveSession
from maximus_server.settings import Door

given = json.loads(sys.argv[1])


def tell(**what):
    print(json.dumps(what), flush=True)


class Told(ScriptedModel):
    """Says what it was asked."""

    async def stream(self, conversation, *, max_tokens):
        tell(asked=conversation.messages[-1].text)
        async for piece in super().stream(conversation, max_tokens=max_tokens):
            yield piece


take = LiveSession.picture


def picture(self, frame):
    tell(picture=frame.number, at=frame.at, bytes=len(frame.data), kind=frame.media_type)
    take(self, frame)


LiveSession.picture = picture


def telling(name):
    """Says which of these the session got, also those that it then ignores."""
    act = getattr(LiveSession, name)

    def told(self, message):
        tell(**{name: getattr(message, "event", None) or message.id, "epoch": message.epoch})
        return act(self, message)

    setattr(LiveSession, name, told)


telling("result")
telling("control")


def speech():
    if not given.get("speech") or not newer.HAS_LIVE_SPEECH:
        return None
    from maximus_server.speech import LiveSpeech

    return LiveSpeech(sf.models.fake_streaming_transcriber(given["speech"]))


async def main():
    agent = build_agent(demo_model()) if given.get("demo") else build_agent(
        Told(given.get("answers", []), then=given.get("then", "wait")),
        check_model=ScriptedModel(then="".join(f"yes a{n}\n" for n in range(1, 100)) + "yes goal"),
        speech=speech(),
    )
    serving = asyncio.create_task(
        door.serve(agent, "127.0.0.1", given.get("port", 0), Door(given.get("token")), ready=lambda port: tell(port=port, live=newer.HAS_LIVE_SPEECH))
    )
    closed = asyncio.get_running_loop().run_in_executor(None, sys.stdin.read)
    await asyncio.wait([serving, closed], return_when=asyncio.FIRST_COMPLETED)
    if serving.done():
        serving.result()
    # Does not wait for connections that are still open: some tests need a server that is suddenly gone.
    import os

    os._exit(0)


asyncio.run(main())
