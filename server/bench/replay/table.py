"""Puts what came of the made-up tasks into tables, for one session or for several next to each other."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from statistics import mean

from .play import Went

_HEAD = ("task", "good", "time", "answers", "wasted", "checks", "again", "unwanted", "questions", "otherwise")


def _rows(cells: Sequence[Sequence[str]]) -> str:
    head, *rest = cells
    rule = ["---", *["---:"] * (len(head) - 1)]
    return "\n".join(f"| {' | '.join(row)} |" for row in (head, rule, *rest))


def _by_kind(went: Sequence[Went]) -> dict[str, list[Went]]:
    return {kind: [one for one in went if one.kind == kind] for kind in dict.fromkeys(w.kind for w in went)}


def _share(tries: Sequence[Went]) -> str:
    return f"{sum(one.good for one in tries)}/{len(tries)}"


def _wasted(tries: Sequence[Went]) -> str:
    return f"{sum(one.wasted for one in tries) / max(1, sum(one.answers for one in tries)):.0%}"


def _otherwise(tries: Sequence[Went]) -> str:
    ends = Counter(one.verdict for one in tries if not one.good)
    done = Counter(what for one in tries for what in set(one.unwanted))
    broke = Counter(one.trouble for one in tries if one.trouble)
    return ", ".join(f"{count} {what}" for counts in (ends, done, broke) for what, count in counts.items())


def _row(name: str, tries: Sequence[Went]) -> tuple[str, ...]:
    return (
        name,
        _share(tries),
        f"{mean(one.seconds for one in tries):.1f} s",
        f"{mean(one.answers for one in tries):.1f}",
        _wasted(tries),
        f"{mean(one.judgements for one in tries):.1f}",
        f"{mean(one.again for one in tries):.1f}",
        f"{sum(len(one.unwanted) for one in tries)}",
        f"{mean(one.questions for one in tries):.1f}",
        _otherwise(tries),
    )


def table(went: Sequence[Went]) -> str:
    """Every task of one session. All but ``good`` and ``unwanted`` are for one try, on average."""
    return _rows([_HEAD, *(_row(kind, tries) for kind, tries in _by_kind(went).items()), _row("all", went)])


def _both_good(found: Mapping[str, Mapping[str, Sequence[Went]]], kind: str) -> set[int]:
    """The numbers of the tries that went well in every session. Only these can be compared in time."""
    tries = zip(*(one[kind] for one in found.values()), strict=True)
    return {number for number, some in enumerate(tries) if all(one.good for one in some)}


def side_by_side(sessions: Mapping[str, Sequence[Went]]) -> str:
    """The same tasks with several sessions. A session that gives up at once is not a fast one, so time and
    answers are those of the tries that went well in all of them."""
    found = {name: _by_kind(went) for name, went in sessions.items()}
    kinds = next(iter(found.values()))
    shared = {kind: _both_good(found, kind) for kind in kinds}

    def cells(tries: Sequence[Went], fair: Sequence[Went]) -> tuple[str, ...]:
        time, answers = _row("", fair)[2:4] if fair else ("-", "-")
        return _share(tries), str(sum(len(one.unwanted) for one in tries)), time, answers, _wasted(tries)

    def fair(one: Mapping[str, Sequence[Went]], kind: str) -> list[Went]:
        return [one[kind][number] for number in sorted(shared[kind])]

    names = ("good", "unwanted", "time", "answers", "wasted")
    head = ("task", *(f"{name}: {what}" for name in found for what in names))
    rows = [
        (kind, *(cell for one in found.values() for cell in cells(one[kind], fair(one, kind))))
        for kind in kinds
    ]
    last = (
        cell
        for name, one in found.items()
        for cell in cells(sessions[name], [went for kind in kinds for went in fair(one, kind)])
    )
    return _rows([head, *rows, ("all", *last)])
