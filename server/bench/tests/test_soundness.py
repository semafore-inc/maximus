# mypy: ignore-errors
import math

import pytest

from bench.speech import sound, soundness, voices


def good(text, lang, voice):
    """As long as speech, and softer at the end."""
    ms = 120 + 75 * sum(c.isalpha() for c in text)
    wave = (math.sin(n / 9) ** 7 * (0.1 + abs(math.sin(n / 1300))) for n in range(sound.samples(ms)))
    said = sound.scaled(list(wave), voices.VOICE_LEVEL)
    return sound.joined([said, sound.scaled(said[:960], voices.VOICE_LEVEL / 5)])


def speaking(change):
    return lambda text, lang, voice: change(good(text, lang, voice))


def made(folder, change=lambda said: said):
    return voices.make(folder, "tones", speaking(change)), folder


def test_files_as_they_should_be_have_no_problem(tmp_path):
    assert soundness.problems(*made(tmp_path)) == []


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda said: said[: len(said) // 4], "too short"),
        (lambda said: sound.joined([said] * 5), "too long"),
        (lambda said: sound.joined([said, sound.silence(500), said]), "gap"),
        (lambda said: sound.joined([sound.scaled(said, 0.02), sound.scaled(said[:2000], 0.3)]), "cut off"),
        (lambda said: [max(-900, min(900, s)) for s in said], "clipped"),
        (lambda said: sound.hiss(sound.milliseconds(len(said)), 0.05, 1), "only noise"),
        (lambda said: sound.hum(sound.milliseconds(len(said)), 0.05, 1), "only noise"),
    ],
)
def test_a_broken_voice_is_noticed(tmp_path, change, problem):
    found = soundness.problems(*made(tmp_path, change))
    assert any(problem in line for line in found), found[:5]


def test_an_unknown_length_is_no_reason_to_refuse_hindi():
    part = soundness._part(
        voices.Clip("x", "hi", "", (), (), (), 0, "", ""), "मत भेजो", sound.hum(1038, 0.08, 1)
    )
    assert "too long for its words" not in part.problems


def test_a_silent_noise_is_noticed(tmp_path):
    clips, folder = made(tmp_path)
    sound.write(folder / "hiss_low.wav", sound.silence(1000))
    sound.write(folder / "silence.wav", sound.hiss(1000, 0.01, 1))
    assert soundness.problems(clips, folder) == ["silence: is not silent", "hiss_low: is silent"]
