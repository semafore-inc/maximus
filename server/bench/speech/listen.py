"""Plays the clips to a recogniser as a microphone would, and times what comes back."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Callable, Iterable, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from pathlib import Path

from . import sound
from .hear import Heard, HearingError, Recogniser
from .score import compare, lost, places, words
from .voices import LEAD_MS, Clip

PACKET_MS = 80
LATE_S = 20.0  #: A clip has failed when it is still going on this long after its end.


@dataclass(frozen=True)
class ListenResult:
    """One clip, once. Times are in milliseconds."""

    clip: str
    lang: str
    sessions: int
    repeat: int
    noisy: bool
    said: int  #: Words.
    wrong: int
    keys: int  #: Words that turn the meaning round, and how many of them were lost.
    keys_lost: int
    invented: int  #: Words heard where nothing was said.
    seconds: float  #: How long the clip is.
    #: For each part, from its last sound until its last word was shown. ``None`` if it never was.
    word_ms: tuple[float | None, ...]
    #: From the end of the sound until the final text.
    final_ms: float | None
    #: How often shown words were changed or taken back later.
    changed: int
    heard: str
    error: str = ""
    #: From the first sound of the voice until any text was shown. ``None`` if none was, or nobody spoke.
    first_ms: float | None = None


async def _packets(data: bytes, began: float) -> AsyncGenerator[bytes, None]:
    """Each packet leaves when its last sound has been spoken, as from a real microphone."""
    loop = asyncio.get_running_loop()
    size = 2 * sound.samples(PACKET_MS)
    for number, start in enumerate(range(0, len(data), size)):
        await asyncio.sleep(began + (number + 1) * PACKET_MS / 1000 - loop.time())
        yield data[start : start + size]


async def listen(
    clip: Clip, folder: Path, recogniser: Recogniser, *, sessions: int = 1, repeat: int = 0
) -> ListenResult:
    """Plays one clip."""
    data = sound.as_bytes(sound.read(folder / clip.file)[0])
    loop = asyncio.get_running_loop()
    began = loop.time()
    shown: list[tuple[float, Heard]] = []
    error = ""
    try:
        async with (
            asyncio.timeout(clip.ms / 1000 + LATE_S),
            aclosing(recogniser.hear(_packets(data, began), clip.lang or "en")) as pieces,
        ):
            async for heard in pieces:
                shown.append(((loop.time() - began) * 1000, heard))
    except HearingError as bad:
        error = str(bad)
    except TimeoutError:
        error = "it took too long"
    return judge(clip, shown, sessions=sessions, repeat=repeat, error=error)


def judge(
    clip: Clip, shown: Sequence[tuple[float, Heard]], *, sessions: int = 1, repeat: int = 0, error: str = ""
) -> ListenResult:
    """Counts and times. ``shown`` holds each text and when it came, in milliseconds since the clip began."""
    texts = [(at, words(heard.text)) for at, heard in shown]
    final = next(((at, words(heard.text)) for at, heard in shown if heard.final), None)
    end = final[1] if final else ()
    said = words(clip.text)
    match = compare(said, end)
    return ListenResult(
        clip=clip.name,
        lang=clip.lang,
        sessions=sessions,
        repeat=repeat,
        noisy=clip.name.endswith(("_hiss", "_typing")),
        said=len(said),
        wrong=match.wrong if said else 0,
        keys=len(places(clip.keys, said)),
        keys_lost=lost(clip.keys, said, match),
        invented=0 if said else max((len(text) for _, text in texts), default=0),
        seconds=round(clip.ms / 1000, 2),
        word_ms=_word_times(clip, texts, match.where),
        final_ms=round(final[0] - clip.ms, 1) if final else None,
        changed=_changes([text for _, text in texts]),
        heard=" ".join(end),
        error=error,
        first_ms=_first(clip, texts),
    )


def _first(clip: Clip, texts: Sequence[tuple[float, tuple[str, ...]]]) -> float | None:
    first = next((at for at, text in texts if text), None)
    return None if first is None or not clip.text else round(first - LEAD_MS, 1)


def _word_times(
    clip: Clip,
    texts: Sequence[tuple[float, tuple[str, ...]]],
    where: Sequence[int | None],
) -> tuple[float | None, ...]:
    """When the last word of each part was first shown, wherever it stood in the text of that moment."""
    said = words(clip.text)
    seen = [(at, compare(said, text, so_far=True).where) for at, text in texts]
    times: list[float | None] = []
    last = -1
    for part, over in zip(clip.parts, clip.ends_ms, strict=True):
        last += len(words(part))
        first = None
        if where[last] is not None:  # a word that is wrong in the end is an error, and not here again
            first = next((at for at, found in seen if found[last] is not None), None)
        times.append(None if first is None else round(first - over, 1))
    return tuple(times)


def _changes(texts: Sequence[tuple[str, ...]]) -> int:
    """Counts the words that did not stay. The newest word may still grow, so it does not count."""
    count = 0
    before: tuple[str, ...] = ()
    for text in texts:
        count += sum(one != two for one, two in zip(before[:-1], text, strict=False))
        count += max(0, len(before) - 1 - len(text))
        before = text
    return count


@dataclass(frozen=True)
class Round:
    """How many people speak at once, and what."""

    sessions: int
    clips: tuple[str, ...]


def rounds(clips: Sequence[Clip], speakers: Sequence[int] = (2, 4, 8), turns: int = 3) -> tuple[Round, ...]:
    """Everything alone first. Then a part of it with more people at once, who say different things."""
    spoken = [c.name for c in clips if c.lang == "en" and not c.name.endswith(("_hiss", "_typing"))]
    more = []
    for sessions in speakers:
        many = max(turns * sessions, 3 * turns + 1)
        more.append(Round(sessions, tuple(spoken[n % len(spoken)] for n in range(many))))
    return (Round(1, tuple(c.name for c in clips)), *more)


async def play_round(
    chosen: Round,
    clips: Sequence[Clip],
    folder: Path,
    recogniser: Recogniser,
    keep: Callable[[str, ListenResult], None],
    skip: Callable[[str], bool] = lambda _: False,
) -> None:
    """Plays a round. ``keep`` gets each result with a name for it, as soon as it is known."""
    by_name = {c.name: c for c in clips}
    waiting = [(f"{chosen.sessions}/{n}/{name}", n, name) for n, name in enumerate(chosen.clips)]
    waiting = [w for w in waiting if not skip(w[0])]

    async def worker(number: int) -> None:
        await asyncio.sleep(0.13 * number)  # people do not start together
        while waiting:
            key, repeat, name = waiting.pop(0)
            result = await listen(by_name[name], folder, recogniser, sessions=chosen.sessions, repeat=repeat)
            keep(key, result)

    await asyncio.gather(*(worker(n) for n in range(chosen.sessions)))


def summary(results: Iterable[ListenResult]) -> dict[str, float | int | None]:
    """Counts over many clips. The times are put together by the report."""
    kept = list(results)
    spoken = [r for r in kept if r.said]
    quiet = [r for r in kept if not r.said]
    minutes = sum(r.seconds for r in quiet) / 60
    said = sum(r.said for r in spoken)
    return {
        "clips": len(kept),
        "words": said,
        "word_errors": round(sum(r.wrong for r in spoken) / said, 4) if said else None,
        "keys": sum(r.keys for r in spoken),
        "keys_lost": sum(r.keys_lost for r in spoken),
        "invented_a_minute": round(sum(r.invented for r in quiet) / minutes, 2) if minutes else None,
        "changed": sum(r.changed for r in kept),
        "errors": sum(bool(r.error) for r in kept),
    }
