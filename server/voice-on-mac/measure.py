"""Plays a made-up sentence to the whole server, and says how long each step took. No microphone, no window.

The sound goes to the server over a real connection, at the pace of a real microphone, together with a made-up
pointer. A script takes the place of the action model, and answers at once. It takes mono sound of 16 kHz,
such as the clips of the bench. In the folder ``server``, after ``voice-on-mac.sh`` has run once:

    PYTHONPATH=src .build/voice/venv/bin/python voice-on-mac/measure.py --rounds 5 chart.wav
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time
import wave
from pathlib import Path
from typing import Any

import semafore as sf
from semafore.client import connect_agent
from semafore.testing import serve_in_thread

from maximus_server import messages as m
from maximus_server.app import build_agent
from maximus_server.joining import Part
from maximus_server.models.scripted import ScriptedModel
from maximus_server.recognisers.beside import Beside
from maximus_server.recognisers.nemo import NemoRecogniser
from maximus_server.speech import LiveSpeech, transcriber_of

PROGRAM = Path(__file__).with_name("nemotron.sh")
RATE, PACKET = 16_000, 640  # bytes: 20 ms
NEEDS = ("text.control", "app.events", "video.input", "audio.input", "input.transcript")


class Noted(LiveSpeech):
    """Also notes when the server got which words."""

    def __init__(self, transcriber: Any) -> None:
        super().__init__(transcriber)
        self.parts: list[tuple[float, Part]] = []

    def _part(self, ctx: sf.Context, transcript: Any, state: Any) -> Part:
        part = super()._part(ctx, transcript, state)
        self.parts.append((time.monotonic(), part))
        return part


def spoken(path: Path) -> bytes:
    """The sound of a file, without the silence around it."""
    with wave.open(str(path)) as file:
        if (file.getframerate(), file.getnchannels(), file.getsampwidth()) != (RATE, 1, 2):
            raise SystemExit(f"{path.name} is not mono 16-bit sound of 16 kHz")
        pcm = file.readframes(file.getnframes())
    loud = [
        at
        for at in range(0, len(pcm) - 1, 2)
        if abs(int.from_bytes(pcm[at : at + 2], "little", signed=True)) > 200
    ]
    return pcm[loud[0] : loud[-1] + 2]


async def play(url: str, pcm: bytes, noted: Noted) -> dict[str, Any]:
    """One person says it once."""
    conn = await connect_agent(url, required=NEEDS)
    origin, events, shown = time.monotonic(), [], []

    def send(track: str, **fields: Any) -> None:
        conn.send_json({"v": 1, "epoch": 1, **fields}, track=track)

    def point(x: int, y: int) -> None:
        send(m.POINTER_TRACK, at=int((time.monotonic() - origin) * 1000), display=1, x=x, y=y)

    async def read() -> None:
        async for frame in conn:
            if frame["type"] == "app.event":
                events.append((time.monotonic(), frame["payload"]["topic"], frame["payload"]["data"]))
            elif frame["type"] == "input.transcript":
                shown.append((time.monotonic(), frame["payload"]))

    reader = asyncio.create_task(read())
    send(m.HELLO_TRACK)
    camera, mic = conn.open_camera("screen", codec="png"), conn.open_audio("mic", sample_rate=RATE)
    camera.send_image(b"\x89PNG\r\n\x1a\n made up", captured_at_ms=int((time.monotonic() - origin) * 1000))
    point(300, 400)
    quiet = bytes(PACKET)
    await asyncio.sleep(0.5)
    send(m.CONTROL_TRACK, event="asked", ask=1)
    noted.parts.clear()
    padded = pcm + bytes(-len(pcm) % PACKET)
    pieces = [quiet] * 25 + [padded[at : at + PACKET] for at in range(0, len(padded), PACKET)] + [quiet] * 100
    begin = time.monotonic()
    for index, piece in enumerate(pieces):
        await asyncio.sleep(max(0.0, begin + index * 0.02 - time.monotonic()))
        mic.send_pcm(piece)
        if index == 25 + 100:  # two seconds later the hand is somewhere else
            point(900, 900)
    start = begin + 0.5
    end = start + len(pcm) / 2 / RATE
    await asyncio.sleep(1.0)
    conn.close()
    reader.cancel()
    words = [(at, part) for at, part in noted.parts if part.text]
    steps = [at for at, topic, _ in events if topic == m.ACTION]
    final = [at for at, part in words if part.state == "final"]
    return {
        "start": start, "end": end, "words": words, "final": final[-1] if final else None,
        "first": words[0][0] if words else None, "shown": shown[0][0] if shown else None,
        "step": steps[0] if steps else None,
    }  # fmt: skip


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("sound", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    args = parser.parse_args()
    pcm = spoken(args.sound)
    began = time.monotonic()
    beside = Beside(PROGRAM.resolve())
    asyncio.run(beside.ready())
    recogniser = NemoRecogniser("nemotron", beside.url, key=beside.key, beside=beside)
    print(f"the recogniser was ready after {time.monotonic() - began:.1f} s")
    print(f"the sentence takes {len(pcm) / 2 / RATE:.2f} s")
    found = []
    for number in range(args.rounds):
        # A new server each time, because a script answers once.
        noted = Noted(transcriber_of(recogniser))
        model = ScriptedModel(['click 500 300 button "Bar"\n'], then="wait", first=0.0, per_piece=0.0)
        with serve_in_thread(build_agent(model, speech=noted)) as url:
            one = asyncio.run(play(url, pcm, noted))
        found.append(one)
        if number == 0:
            for at, part in one["words"]:
                print(f"  {at - one['start']:6.2f} s  {part.state:5}  {part.text}")
            asked = [
                line for q in model.asked for line in q.messages[-1].text.splitlines() if "pointed at" in line
            ]
            print("  " + (asked[0] if asked else "no word was matched to the pointer"))
    beside.close()
    for name, key, since in (
        ("first sound to first word at the server", "first", "start"),
        ("first sound to first word on the device", "shown", "start"),
        ("first sound to the first step of the script", "step", "start"),
        ("last sound to the final text", "final", "end"),
    ):
        times = [one[key] - one[since] for one in found if one[key] is not None]
        if times:
            middle, spread = statistics.median(times), f"{min(times):.2f} to {max(times):.2f} s"
            print(f"{name}: median {middle:.2f} s, {spread}, n={len(times)}")
        else:
            print(f"{name}: never")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
