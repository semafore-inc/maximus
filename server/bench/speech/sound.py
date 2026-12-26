"""Sound as a list of whole numbers: one channel, 16 bits, 16,000 a second. Made here, never recorded."""

from __future__ import annotations

import math
import random
import sys
import wave
from array import array
from collections.abc import Iterable, Sequence
from functools import lru_cache
from pathlib import Path

RATE = 16_000
LOUD = 32_767
_REACH = 12  #: How many samples to each side the filter looks at, at the lower of the two rates.


def silence(ms: float) -> array[int]:
    """Nothing at all."""
    return array("h", bytes(2 * samples(ms)))


def samples(ms: float) -> int:
    """How many samples last this long."""
    return round(ms * RATE / 1000)


def milliseconds(count: int) -> float:
    """How long this many samples last."""
    return round(count * 1000 / RATE, 1)


def hiss(ms: float, level: float, seed: int) -> array[int]:
    """Soft noise as from a fan, stronger in the low tones (pink, after Paul Kellet's filter)."""
    rough = random.Random(seed)
    a = b = c = 0.0
    out = []
    for _ in range(samples(ms)):
        white = rough.uniform(-1, 1)
        a = 0.99765 * a + white * 0.0990460
        b = 0.96300 * b + white * 0.2965164
        c = 0.57000 * c + white * 1.0526913
        out.append(a + b + c + white * 0.1848)
    return scaled(out, level)


def typing(ms: float, level: float, seed: int) -> array[int]:
    """Short clicks, as from a keyboard."""
    rough = random.Random(seed)
    out = [0.0] * samples(ms)
    at = 0.0
    while (at := at + rough.uniform(70, 260)) < ms:
        strength = rough.uniform(0.4, 1)
        for n in range(min(samples(18), len(out) - samples(at))):
            out[samples(at) + n] += strength * rough.uniform(-1, 1) * math.exp(-n / 60)
    return scaled(out, level)


def hum(ms: float, level: float, seed: int) -> array[int]:
    """A steady low tone with overtones, as from a machine."""
    base = random.Random(seed).choice((50, 60))
    turn = 2 * math.pi * base / RATE
    out = [math.sin(turn * n) + 0.5 * math.sin(3 * turn * n) for n in range(samples(ms))]
    return scaled(out, level)


def tune(ms: float, level: float, seed: int) -> array[int]:
    """A few notes in a row."""
    rough = random.Random(seed)
    out: list[float] = []
    while len(out) < samples(ms):
        turn = 2 * math.pi * 220 * 2 ** (rough.choice((0, 2, 4, 7, 9, 12)) / 12) / RATE
        size = samples(280)
        out += [math.sin(turn * n) * math.exp(-3 * n / size) for n in range(size)]
    return scaled(out[: samples(ms)], level)


def loudness(sound: Sequence[float]) -> float:
    """The root of the mean square."""
    return math.sqrt(sum(s * s for s in sound) / len(sound)) if sound else 0.0


def scaled(sound: Sequence[float], level: float) -> array[int]:
    """The same sound with this loudness, from 0 to 1. What would be too loud is cut off."""
    now = loudness(sound)
    by = level * LOUD / now if now else 0.0
    return array("h", (max(-LOUD, min(LOUD, round(s * by))) for s in sound))


def mixed(one: Sequence[int], two: Sequence[int]) -> array[int]:
    """Both at once, as long as the first."""
    return array("h", (max(-LOUD, min(LOUD, a + b)) for a, b in zip(one, two, strict=True)))


def trimmed(sound: Sequence[int], quiet: float = 0.02) -> array[int]:
    """Without the silence at both ends. ``quiet`` is a share of the loudest sample."""
    limit = quiet * max((abs(s) for s in sound), default=0)
    loud = [n for n, s in enumerate(sound) if abs(s) > limit]
    return array("h", sound[loud[0] : loud[-1] + 1]) if loud else array("h")


@lru_cache(maxsize=512)
def _weights(phase: int, up: int, share: float) -> tuple[tuple[int, float], ...]:
    """The filter for one place between two samples: how much of which neighbour."""
    reach = math.ceil(_REACH / share)
    offset, found = phase / up, []
    for n in range(-reach, reach + 1):
        x = (n - offset) * share
        if abs(x) < _REACH:
            sinc = math.sin(math.pi * x) / (math.pi * x) if x else 1.0
            found.append((n, share * sinc * (0.5 + 0.5 * math.cos(math.pi * x / _REACH))))
    whole = sum(w for _, w in found)
    return tuple((n, w / whole) for n, w in found)


def resampled(sound: Sequence[int], rate: int) -> array[int]:
    """The same sound at :data:`RATE`, without the tones that do not fit into it."""
    if rate == RATE:
        return array("h", sound)
    divide = math.gcd(rate, RATE)
    up, down = RATE // divide, rate // divide
    share = min(1.0, RATE / rate)
    out, size = array("h"), len(sound)
    for n in range(size * up // down):
        at, phase = divmod(n * down, up)
        near = _weights(phase, up, share)
        value = sum(sound[at + k] * w for k, w in near if 0 <= at + k < size)
        out.append(max(-LOUD, min(LOUD, round(value))))
    return out


def write(path: Path, sound: array[int]) -> None:
    """Writes a WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(as_bytes(sound))


def read(path: Path) -> tuple[array[int], int]:
    """A WAV file with 16 bits, as one channel, and its rate."""
    with wave.open(str(path), "rb") as file:
        if file.getsampwidth() != 2:
            raise ValueError(f"{path.name} does not have 16 bits")
        channels, rate = file.getnchannels(), file.getframerate()
        # Some programs that write to a pipe leave a wrong length, so everything that is there is read.
        sound = from_bytes(file.readframes(file.getnframes()))
    return sound[::channels], rate


def as_bytes(sound: array[int]) -> bytes:
    """Little-endian, as the recognisers want it."""
    if sys.byteorder == "big":
        sound = array("h", sound)
        sound.byteswap()
    return sound.tobytes()


def from_bytes(data: bytes) -> array[int]:
    """The other way round."""
    sound = array("h", data[: len(data) // 2 * 2])
    if sys.byteorder == "big":
        sound.byteswap()
    return sound


def joined(parts: Iterable[Sequence[int]]) -> array[int]:
    """One after the other."""
    out = array("h")
    for part in parts:
        out.extend(part)
    return out
