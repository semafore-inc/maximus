"""The real Maximus server with a made-up model, for the app's tests.

Takes one JSON object as its argument and writes JSON lines: first the port, then what it was asked and which pictures it
got. It ends when its input closes, so that it never outlives the test that started it.
"""

import asyncio
import inspect
import json
import pathlib
import sys
import time

import semafore as sf
from maximus_server import door, messages, newer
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


#: Whether this server takes only what changed of a picture. An older one gets every picture in full.
HAS_AREAS = getattr(newer, "HAS_AREAS", False) and given.get("areas", True)
#: Whether this server says if it can hear.
SAYS_VOICE = "voice" in inspect.signature(messages.ready_message).parameters
#: Whether this server knows the live view.
HAS_LIVE_VIEW = hasattr(LiveSession, "view") and "rate" in inspect.signature(messages.ready_message).parameters
take = LiveSession.picture
#: By the number of a picture: how many areas it came with, and how many ms it took to put it together.
came = {}


def picture(self, frame, **when):
    if folder := given.get("keep"):
        pathlib.Path(folder, f"{frame.number}.jpg").write_bytes(frame.data)
    tell(picture=frame.number, at=frame.at, bytes=len(frame.data), kind=frame.media_type, **came.pop(frame.number, {}))
    take(self, frame, **when)


class ToldParts:
    """A picture in parts that says how it was put together."""

    def __init__(self, picture):
        self._picture = picture

    def __getattr__(self, name):
        return getattr(self._picture, name)

    async def image(self):
        found, start = self._picture, time.perf_counter()
        try:
            image = await found.image()
        except sf.PictureUnreadable:
            # The runtime has asked for a full one.
            tell(unreadable=found.seq)
            raise
        came[found.seq] = {"areas": len(found.areas), "ms": (time.perf_counter() - start) * 1000}
        return image


if hasattr(newer, "HAS_AREAS"):
    newer.HAS_AREAS = HAS_AREAS
if HAS_AREAS:
    in_parts = newer.picture_in_parts
    newer.picture_in_parts = lambda ctx, track: (found := in_parts(ctx, track)) and ToldParts(found)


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
if HAS_LIVE_VIEW:
    follow = LiveSession.view

    def followed(self, view):
        tell(view=view.view, epoch=view.epoch)
        return follow(self, view)

    LiveSession.view = followed


heard = LiveSession.heard


def told_words(self, update):
    known = {"cut": update.cut} if hasattr(update, "cut") else {}
    if given.get("words") is not None and update.epoch is not None:
        tell(words=update.text, final=update.final, **known)
    return heard(self, update)


LiveSession.heard = told_words

if given.get("words") is not None:
    # An older server does not say it yet.
    ready = messages.ready_message
    messages.ready_message = lambda *all, **named: {**ready(*all, **named), "words": given["words"]}


def speech():
    if not given.get("speech") or not newer.HAS_LIVE_SPEECH:
        return None
    from maximus_server.speech import LiveSpeech

    named = {"works": lambda: hearing[0]} if CAN_STOP_HEARING else {}
    return LiveSpeech(sf.models.fake_streaming_transcriber(given["speech"]), **named)


#: Whether this server tells the app when its recogniser stops and works again.
CAN_STOP_HEARING = hasattr(messages, "VOICE")
#: A test says otherwise with a line of its own.
hearing = [True]


def listen_to_the_test():
    """Ends when the input closes."""
    for line in sys.stdin:
        hearing[0] = json.loads(line)["hearing"]


async def main():
    agent = build_agent(demo_model()) if given.get("demo") else build_agent(
        Told(given.get("answers", []), then=given.get("then", "wait")),
        check_model=ScriptedModel(then="".join(f"yes a{n}\n" for n in range(1, 100)) + "yes goal"),
        speech=speech(),
    )
    serving = asyncio.create_task(
        door.serve(agent, "127.0.0.1", given.get("port", 0), Door(given.get("token")), ready=lambda port: tell(port=port, live=newer.HAS_LIVE_SPEECH, areas=HAS_AREAS, voice=SAYS_VOICE, stops=CAN_STOP_HEARING, liveView=HAS_LIVE_VIEW))
    )
    closed = asyncio.get_running_loop().run_in_executor(None, listen_to_the_test)
    await asyncio.wait([serving, closed], return_when=asyncio.FIRST_COMPLETED)
    if serving.done():
        serving.result()
    # Does not wait for connections that are still open: some tests need a server that is suddenly gone.
    import os

    os._exit(0)


asyncio.run(main())
