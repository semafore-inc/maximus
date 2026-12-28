"""The recognisers side by side, and what each one wrote where they made mistakes."""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence

from .folder import Clip
from .play import Heard
from .score import Tally, judge

_TITLE = 26
SYNTHETIC = (
    "This was a made-up voice. It shows that the tool works, and nothing about how you are heard:\n"
    "made-up voices speak far more clearly than people do. python -m bench.hearing record records yours."
)
EXPLAINED = """\
Word errors       wrong, missing and added words, for each 100 that were said
Wrong names       a name counts as right if its letters are there: "git hub" is GitHub
Wrong numbers     "fourteen eighty two" and "1482" are the same here. In digits: written as "1482"
Lost refusals     "not", "stop", "just" and so on that are not in their place. This one must be 0
First text kept   how often the second text was not used, because it was late, failed or lost a refusal
Delay             from the end of the sound to the last text. To notice the end, the server needs 0.5 s"""


def report(clips: Sequence[Clip], found: Mapping[str, Sequence[Heard]], *, synthetic: bool) -> str:
    """Everything that ``compare`` prints."""
    columns = [_column(clips, heard) for heard in found.values()]
    lines = [_row("", list(found))]
    lines += [_row(title, [column[title] for column in columns]) for title in columns[0]] if columns else []
    parts = ["\n".join(lines), EXPLAINED, _mistakes(clips, found)]
    return "\n\n".join([*parts, SYNTHETIC] if synthetic else parts)


def _column(clips: Sequence[Clip], heard: Sequence[Heard]) -> dict[str, str]:
    tally = Tally.of(judge(c.text, h.text, c.names) for c, h in zip(clips, heard, strict=True))
    delays = [h.after_ms for h in heard if h.after_ms is not None]
    return {
        "Word errors": tally.words_wrong,
        "Wrong names": tally.names_wrong,
        "Wrong numbers": tally.numbers_wrong,
        "Numbers in digits": tally.in_digits,
        "Lost refusals": tally.refusals_lost,
        "First text kept": f"{sum(h.first_kept for h in heard)}/{len(heard)}",
        "Failed": f"{sum(h.fault is not None for h in heard)}/{len(heard)}",
        "Delay, middle": f"{statistics.median(delays):.0f}ms" if delays else "–",
        "Delay, longest": f"{max(delays):.0f}ms" if delays else "–",
    }


def _row(title: str, cells: Sequence[str]) -> str:
    return f"{title:<{_TITLE}}" + "".join(f"  {cell:>14}" for cell in cells)


def _mistakes(clips: Sequence[Clip], found: Mapping[str, Sequence[Heard]]) -> str:
    """Each sentence that somebody got wrong, with what everybody wrote."""
    lines = ["Sentences with a mistake:"]
    for number, clip in enumerate(clips):
        texts = {name: heard[number] for name, heard in found.items()}
        if all(judge(clip.text, one.text, clip.names).wrong == 0 for one in texts.values()):
            continue
        lines += ["", f"  {'said':<16}{clip.text}"]
        lines += [f"  {name:<16}{one.text or _why(one)}" for name, one in texts.items()]
    return "\n".join(lines) if len(lines) > 1 else "No sentence has a mistake."


def _why(heard: Heard) -> str:
    return f"({heard.fault or 'nothing'})"
