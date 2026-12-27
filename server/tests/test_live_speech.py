"""Live speech from the microphone, on the real runtime. Real sound, and a scripted recogniser.

Most of this needs a newer semafore than 0.1.1. It is skipped with that release only: with any other one, live
speech that is missing is a failure.
"""

import asyncio
from importlib.metadata import version
from types import SimpleNamespace

import pytest
import semafore as sf
from semafore.testing import serve_in_thread
from test_end_to_end import YES, Device, device, follow

from maximus_server import messages as m
from maximus_server import newer, speech
from maximus_server.app import build_agent
from maximus_server.demo import demo_model
from maximus_server.models.scripted import ScriptedModel
from maximus_server.speech import LiveSpeech, state_of

KNOWN_WITHOUT = "0.1.1"
needs_live = pytest.mark.skipif(
    not newer.HAS_LIVE_SPEECH and version("semafore") == KNOWN_WITHOUT,
    reason="LIVE SPEECH IS NOT TESTED: it needs a newer semafore than the released 0.1.1",
)
PACKET_MS = 20


def test_only_the_first_release_may_lack_live_speech():
    assert newer.HAS_LIVE_SPEECH or version("semafore") == KNOWN_WITHOUT


@pytest.mark.skipif(newer.HAS_LIVE_SPEECH, reason="only for a semafore without live speech")
def test_an_older_semafore_is_named_as_the_reason():
    with pytest.raises(newer.NeedsNewerSemafore, match=r"live speech needs a newer semafore than .* 0\.1\.1"):
        LiveSpeech(object())


@pytest.mark.parametrize(
    ("state", "reason", "meaning"),
    [
        ("live", None, "live"),
        ("final", None, "final"),
        ("incomplete", "audio_stopped", "gap"),
        ("incomplete", "track_closed", "gap"),
        ("incomplete", "provider_failed", "lost"),
        ("incomplete", "from_the_future", "lost"),
        ("from_the_future", None, "live"),
        ("from_the_future", "audio_stopped", "live"),
    ],
)
def test_only_a_final_text_counts_as_finished(state, reason, meaning):
    assert state_of(state, reason) == meaning


def test_other_tracks_are_not_the_microphone(monkeypatch):
    monkeypatch.setattr(newer, "HAS_LIVE_SPEECH", True)
    heard = []
    monkeypatch.setattr(speech, "_that_tells", lambda transcriber, *_: transcriber)
    source = LiveSpeech(object())
    over = source.options(lambda _ctx, part: heard.append(part), lambda *_: None)["speech_turns"]
    ctx = SimpleNamespace(session_id="s")
    for track in ("mic", "television"):
        transcript = SimpleNamespace(track_id=track, utterance=1, text="open notes")
        assert asyncio.run(over(ctx, transcript)) is False
    assert [(p.source, p.number, p.text, p.state) for p in heard] == [("s", 1, "open notes", "over")]


# ---- with the real runtime


class Talker(Device):
    """Also has a microphone."""

    def __init__(self, conn, **options):
        super().__init__(conn, **options)
        self.mic = conn.open_audio("mic", sample_rate=16_000)

    async def sound(self, ms, *, speech=True):
        """Sends sound at the pace of a real microphone."""
        from semafore.testing import tone

        pcm = tone(ms) if speech else bytes(32 * ms)
        loop = asyncio.get_running_loop()
        start, size = loop.time(), 32 * PACKET_MS
        for index in range(0, len(pcm), size):
            await asyncio.sleep(max(0.0, start + index / 32_000 - loop.time()))
            self.mic.send_pcm(pcm[index : index + size])

    async def talk(self, ms):
        self.ask += 1
        self.send(m.CONTROL_TRACK, event="asked", ask=self.ask)
        await self.sound(ms)
        ended = self.now()
        await self.sound(1_000, speech=False)
        return ended


def listening(scripts, answers=(), then=follow):
    model = ScriptedModel(answers, then=then, first=0.03, per_piece=0.002)
    checker = ScriptedModel((), then=YES, first=0.02)
    speech = LiveSpeech(sf.models.fake_streaming_transcriber(scripts))
    return serve_in_thread(build_agent(model, check_model=checker, speech=speech)), model


def run(server, scene):
    async def main(url):
        async with device(url, make=Talker, needs=("audio.input",)) as d:
            d.show()
            await scene(d)
            return d

    with server as url:
        return asyncio.run(main(url))


@needs_live
def test_a_step_starts_before_the_sentence_ends_and_a_correction_changes_course():
    script = [
        {"at_ms": 300, "pending": "make this"},
        {"at_ms": 700, "settled": "make this", "pending": " a pie chart"},
        {"at_ms": 1_800, "settled": " a pie chart", "pending": " no"},
        {"at_ms": 2_200, "settled": " no a bar chart"},
        {"at_ms": 2_600, "settled": " please"},
    ]
    server, _ = listening([script])
    ended = []

    async def scene(d):
        ended.append(await d.talk(3_000))
        await d.until(m.SAY)

    d = run(server, scene)
    actions = [(at, a) for at, topic, a in d.events if topic == m.ACTION]
    assert [(a["target"]["label"], a["rev"]) for _, a in actions] == [("Pie", 1), ("Bar", 2)]
    assert all(at < ended[0] - 300 for at, _ in actions)
    assert all(a["from_partial"] for _, a in actions)


@needs_live
def test_words_after_a_gap_are_not_a_request_of_their_own():
    delete = 'click 5 5 button "Delete files"\ndone'
    scripts = [[{"at_ms": 300, "settled": "do not"}], [{"at_ms": 300, "settled": "delete the files"}]]
    server, model = listening(scripts, then=delete)

    async def scene(d):
        d.ask += 1
        d.send(m.CONTROL_TRACK, event="asked", ask=d.ask)
        await d.sound(800)
        await asyncio.sleep(6)
        await d.sound(800)
        await d.sound(1_500, speech=False)
        await asyncio.sleep(1)

    d = run(server, scene)
    assert d.of(m.ACTION) == []
    assert "do not delete the files" in " ".join(msg.text for msg in model.asked[-1].messages)


@needs_live
def test_silence_after_a_gap_ends_the_sentence():
    server, _ = listening([[{"at_ms": 300, "settled": "make it a bar chart"}], []])

    async def scene(d):
        d.ask += 1
        d.send(m.CONTROL_TRACK, event="asked", ask=d.ask)
        await d.sound(800)
        await asyncio.sleep(6)
        assert "done" not in {t["state"] for t in d.of(m.TASK)}
        await d.sound(1_500, speech=False)
        await d.until(m.SAY)

    d = run(server, scene)
    assert [a["target"]["label"] for a in d.of(m.ACTION)] == ["Bar"]


@needs_live
def test_a_recogniser_that_fails_makes_us_ask_again():
    failing = [{"at_ms": 300, "pending": "delete all but"}, {"at_ms": 500, "fail": "out of order"}]
    server, _ = listening([failing, [{"at_ms": 300, "settled": "make it a bar chart"}]])

    async def scene(d):
        await d.talk(800)
        await d.until(m.SAY)
        assert d.of(m.TASK)[-1]["state"] == "asking"
        await asyncio.sleep(3.2)  # to read it. Words that come sooner were not said in answer
        await d.talk(800)
        await d.until(m.SAY, 3)

    d = run(server, scene)
    said = ["I did not hear all of", 'I clicked "Bar". I am', "It is a bar chart now"]
    assert [s["text"][:21] for s in d.of(m.SAY)] == said


@needs_live
@pytest.mark.parametrize("pause", [900, 2_500])
def test_what_follows_a_piece_that_was_never_recognised_is_not_done(pause):
    delete = 'click 5 5 button "Delete files"\ndone'
    scripts = [[{"at_ms": 300, "fail": "out of order"}], [{"at_ms": 300, "settled": "delete the files"}]]
    server, _ = listening(scripts, then=delete)

    async def scene(d):
        d.ask += 1
        d.send(m.CONTROL_TRACK, event="asked", ask=d.ask)
        await d.sound(800)
        await d.sound(pause, speech=False)
        await d.sound(800)
        await d.sound(1_500, speech=False)
        await d.until(m.SAY)
        await asyncio.sleep(1)

    d = run(server, scene)
    assert d.of(m.ACTION) == []
    assert d.of(m.TASK)[-1]["state"] == "asking"


@needs_live
def test_ordered_delivery_needs_no_guard_of_ours():
    """If this holds for the oldest semafore that the server supports, ``InOrder`` can go."""
    agent = sf.Agent("order", sf.models.echo())
    seen = {"a": [], "b": []}

    @agent.on("obs.*", keep="all")
    async def note(_ctx, change):
        seen[change.key.removeprefix("obs.")].append(change.observation["n"])

    async def flood(url):
        async with await sf.client.connect_agent(url, required=("text.control",)) as conn:
            for n in range(1_000):
                conn.send_json({"n": n}, track="ab"[n % 2])
                if n % 50 == 49:
                    await asyncio.sleep(0.01)  # room in the queue of the client
            async with asyncio.timeout(10):
                while sum(map(len, seen.values())) < 1_000:  # noqa: ASYNC110
                    await asyncio.sleep(0.01)

    with serve_in_thread(agent) as url:
        asyncio.run(flood(url))
    assert seen == {"a": list(range(0, 1_000, 2)), "b": list(range(1, 1_000, 2))}


@pytest.mark.skipif(
    not newer.HAS_LIMITS and version("semafore") == KNOWN_WITHOUT,
    reason="picture limits need a newer semafore than 0.1.1",
)
def test_a_device_may_send_its_screen_more_often():
    async def main(url):
        async with device(url) as d:
            return d.conn.welcome

    with serve_in_thread(build_agent(demo_model())) as url:
        welcome = asyncio.run(main(url))
    assert str(newer.PICTURE_BYTES) in repr(welcome)


def test_without_live_speech_the_agent_is_made_as_before():
    assert build_agent(demo_model()).name == "maximus"
