"""Speech to text by NeMo-Speech.cpp, which runs Nemotron. Here it is always a made-up one."""

import asyncio
import json
from array import array

import pytest
from made_up_nemo import MadeUpNemo
from test_recognisers import PIECE, sound

from maximus_server.recognisers import RecogniserError, Spoken, recogniser_from
from maximus_server.recognisers.nemo import NemoRecogniser
from maximus_server.settings import BadSettings, SpeechSettings

URL = "http://127.0.0.1:8001/v1"
KEY = "a-key-for-tests"


def hear(server, pieces=None, *, key=None):
    async def main():
        async with server.running() as url:
            async with asyncio.timeout(5):
                heard = NemoRecogniser("nemotron", url, key=key).hear(sound() if pieces is None else pieces)
                return [text async for text in heard]

    return asyncio.run(main())


def test_words_arrive_early_and_the_final_text_counts():
    server = MadeUpNemo([(320, "delta", "make"), (640, "delta", " this blue")], last="Make this blue.")
    assert hear(server) == ["make", "make this blue", "Make this blue."]
    assert server.sound == PIECE * 6
    assert server.asked == {"sample_rate": 16000, "language": "auto", "automatic_punctuation": True}


def test_what_comes_after_a_pause_is_not_lost():
    """The recogniser finishes a part by itself. The person may go on with "but do not send it"."""
    steps = [
        (320, "delta", "write to Sam"),
        (640, "completed", "Write to Sam."),
        (960, "delta", "but do not"),
    ]
    texts = hear(MadeUpNemo(steps, last="But do not send it."))
    assert texts[-1] == "Write to Sam. But do not send it."
    assert "Write to Sam. but do not" in texts


def test_nothing_after_the_last_pause_changes_nothing():
    texts = hear(MadeUpNemo([(320, "delta", "stop"), (640, "completed", "Stop.")], last=""))
    assert texts == ["stop", "Stop."]


@pytest.mark.parametrize(
    ("deltas", "text"),
    [
        (("1.", "1 million"), "1.1 million"),
        (("wait", "wait"), "waitwait"),
        (("make it 2", "0"), "make it 20"),
        (("the", " the"), "the the"),
        (("Yes. ", "Yes."), "Yes."),  # a mark for the language was taken out, with the space before it
    ],
)
def test_live_text_only_grows(deltas, text):
    """What looks like the same words again is what the person said."""
    steps = [(320 * n, "delta", delta) for n, delta in enumerate(deltas, 1)]
    assert hear(MadeUpNemo(steps, last="Something else."))[-2] == text


def test_the_finished_text_takes_the_place_of_the_live_one():
    """Only there are numbers written as digits."""
    steps = [(320, "delta", "twenty five"), (640, "completed", "25"), (960, "delta", "percent")]
    assert hear(MadeUpNemo(steps, last="percent.")) == ["twenty five", "25", "25 percent", "25 percent."]


def test_each_word_has_the_time_when_it_began():
    async def spoken():
        for _ in range(4):
            yield bytes(16_000)  # half a second

    steps = [(16_000, "delta", "make"), (32_000, "delta", " th"), (48_000, "delta", "is one")]
    heard = hear(MadeUpNemo(steps, last="Make this one blue.", places=True), spoken())
    assert heard[1] == Spoken(
        "make th", (("make", pytest.approx(0.05), 0.5), ("th", pytest.approx(0.55), 1.0))
    )
    last = heard[-1]
    assert last.text == "Make this one blue."
    assert [word for word, _, _ in last.words] == last.text.split()
    assert [end for _, _, end in last.words] == [0.5, 1.0, 1.5, 2.0]


def test_a_word_keeps_its_time_when_words_before_it_change():
    """ "Twenty five" becomes "25", and "this" still belongs to where the hand was then."""

    async def spoken():
        for _ in range(6):
            yield bytes(16_000)

    steps = [(32_000, "delta", "make twenty five"), (80_000, "delta", " this")]
    last = hear(MadeUpNemo(steps, last="Make 25 this, please.", places=True), spoken())[-1]
    assert [(word, end) for word, _, end in last.words] == [
        ("Make", 1.0), ("25", 1.0), ("this,", 2.5), ("please.", 3.0),
    ]  # fmt: skip


SECOND = 32_000  #: Bytes of sound.


def begins(loud, *deltas, seconds=4.0, piece=640, level=6_000):
    """Where each word is placed. ``loud``: from which second to which somebody speaks."""

    def sample(n):
        is_loud = any(a <= n / 16_000 < b for a, b in loud)
        return (level if is_loud else 30) * (1 if n % 2 else -1)

    raw = array("h", map(sample, range(int(seconds * 16_000)))).tobytes()

    async def spoken():
        for start in range(0, len(raw), piece):
            yield raw[start : start + piece]

    steps = [(int(at * SECOND), "delta", text) for text, at in deltas]
    texts = hear(MadeUpNemo(steps, last="".join(text for text, _ in deltas), places=True), spoken())
    return [round(begin, 2) for _, begin, _ in texts[-1].words]


def test_a_word_after_a_pause_begins_where_its_sound_does():
    """ "Move this", a pause, "here". The recogniser takes longer over the second word than over the first."""
    assert begins([(0.5, 0.8), (2.0, 2.3)], ("this", 1.2), (" here", 2.9)) == [0.5, 2.0]


def test_without_a_pause_a_word_begins_where_the_one_before_it_ended():
    assert begins([(0.5, 1.7)], ("make", 1.0), (" this", 1.3), (" blue", 1.6)) == [0.5, 0.8, 1.1]


def test_words_that_are_written_down_together_share_the_time():
    assert begins([(0.5, 1.3)], ("make this", 1.5)) == [0.5, 0.9]
    assert begins([(0.5, 0.8), (2.0, 2.6)], ("move", 1.0), (" over here", 2.8)) == [0.5, 2.0, 2.3]


def test_a_click_inside_a_pause_is_no_word():
    assert begins([(0.5, 0.8), (1.5, 1.51), (2.0, 2.3)], ("this", 1.0), (" here", 2.6)) == [0.5, 2.0]


def test_the_pieces_of_the_sound_can_have_any_length():
    [begin] = begins([(1.0, 1.4)], ("here", 1.9), piece=1_035)
    assert begin == 1.0


def test_where_the_sound_says_nothing_the_word_is_placed_by_the_usual_delay():
    assert begins([], ("here", 2.0)) == [1.55]
    assert begins([(1.0, 1.4)], ("here", 2.0), level=40) == [1.55], "too soft to tell"


def test_a_word_is_never_placed_further_back_than_a_word_can_be_long():
    """A hum of the room is no word of 10 s."""
    assert begins([(0.0, 4.0)], ("here", 3.0)) == [2.55]


def test_no_word_has_a_time_if_one_of_them_has_none():
    steps = [(320, "delta", "make"), (640, "delta", " this")]
    assert hear(MadeUpNemo(steps, last="Make this.", places=640)) == ["make", "make this", "Make this."]


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"key": KEY}, "401"), ({"hangs_up_after": 640}, "ended"),
        ({"fault": "resource_exhausted"}, "resource_exhausted"), ({"fault": "a secret word"}, "an error"),
    ],
)  # fmt: skip
def test_a_failure_says_why_and_repeats_nothing(options, reason):
    with pytest.raises(RecogniserError, match=reason) as bad:
        hear(MadeUpNemo([(320, "delta", "make")], **options))
    assert "secret" not in str(bad.value)


def test_an_end_before_the_end_of_the_sound_is_a_failure():
    class Hasty(MadeUpNemo):
        async def _talk(self, ws):
            await ws.send(json.dumps({"type": "input_audio_buffer.committed"}))
            await ws.wait_closed()

    with pytest.raises(RecogniserError, match="before the sound"):
        hear(Hasty())


def test_the_key_is_sent():
    assert hear(MadeUpNemo(key=KEY, last="Yes."), key=KEY) == ["Yes."]


# ---- the settings


def test_the_provider_is_a_setting_and_needs_no_name():
    found = SpeechSettings.from_env({"MAXIMUS_SPEECH_URL": URL, "MAXIMUS_SPEECH_PROVIDER": "nemo"})
    assert isinstance(recogniser_from(found), NemoRecogniser)


def test_a_file_chooses_the_recogniser(tmp_path):
    file = tmp_path / "nemotron.json"
    file.write_text(json.dumps({"repository": "nvidia/x", "live": {"provider": "nemo"}}))
    env = {"MAXIMUS_SPEECH_URL": URL, "MAXIMUS_SPEECH_FILE": str(file)}
    recogniser = recogniser_from(SpeechSettings.from_env(env))
    assert isinstance(recogniser, NemoRecogniser)
    assert recogniser.name == "nemo:nemotron"
    with pytest.raises(BadSettings, match="not both"):
        SpeechSettings.from_env({**env, "MAXIMUS_SPEECH_PROVIDER": "vllm"})
    for live in ({"provider": 5}, {"places": "pixels"}, {}):
        file.write_text(json.dumps({"live": live}))
        with pytest.raises(BadSettings, match="nemotron"):
            recogniser_from(SpeechSettings.from_env(env))
