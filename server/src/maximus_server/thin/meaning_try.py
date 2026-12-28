"""Tries how well the real, paid model understands made-up words. Nothing that you have said is sent.

    cd server && PYTHONPATH=src python3 -m maximus_server.thin.meaning_try          what it would cost
    cd server && PYTHONPATH=src python3 -m maximus_server.thin.meaning_try --ask    asks. The key is typed in

What it spends counts in the same file as ``try-hosted.sh`` and for the same limit in all.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
import time
from collections.abc import Mapping, Sequence
from contextlib import aclosing

from ..models import ActionModel, End, ModelError
from ..models.making import HostedInPixels, hosted_from
from ..models.profile import read_profile
from ..settings import BadSettings, Settings
from .judging import about
from .meaning import Does, Understood
from .meaning_samples import Sample, samples
from .review_try import READ_USD, USUAL, WRITTEN_USD, amount

#: Tokens of an answer, as a guess.
WRITTEN = 25
MOST_USD = 0.05
#: These end or leave the task that is open. To do so by mistake is worse than to stay with it.
LEAVES = frozenset({Does.NEW, Does.BACK, Does.DROP})


def _guess(all_of: Sequence[Sample]) -> tuple[int, float]:
    """Tokens that are read, and USD, if every question is asked once."""
    read = sum(about(sample.scene).question.tokens for sample in all_of)
    return read, read * READ_USD + len(all_of) * WRITTEN * WRITTEN_USD


def as_line(found: Understood) -> str:
    """An answer without its text, as the samples write it."""
    if found.does is None:
        return found.meant.value
    number = f" {found.number}" if found.number is not None and found.does in (Does.BACK, Does.DROP) else ""
    return f"me {found.does.value}{number}"


async def _answer(model: ActionModel, sample: Sample) -> Understood:
    asked, text = about(sample.scene), ""
    async with aclosing(model.stream(asked.question, max_tokens=asked.tokens)) as pieces:
        async for piece in pieces:
            if not isinstance(piece, End):
                text += piece
    return asked.read(text)


async def _ask(settings: Settings, all_of: Sequence[Sample]) -> int:
    """Asks about each one in turn, and shows those that went wrong. Returns how many were right."""
    if settings.hosted is None or settings.model_file is None:
        raise BadSettings("this only tries a hosted model")
    everybody = hosted_from(
        read_profile(settings.model_file), settings.hosted, settings.model_url, settings.model_key or ""
    )
    model = everybody.for_session()
    account = (model.hosted if isinstance(model, HostedInPixels) else model).account
    right, left, took = 0, 0, []
    try:
        for sample in all_of:
            began = time.monotonic()
            try:
                found = await _answer(model.for_checks(), sample)
            except ModelError as error:
                print(f"no answer  {sample.group}: {error}")
                continue
            took.append(time.monotonic() - began)
            if as_line(found) in sample.right:
                right += 1
                continue
            wrongly = found.does in LEAVES and not any(
                one.split()[1:2] in (["new"], ["back"], ["drop"]) for one in sample.right
            )
            left += wrongly
            mark = "LEFT" if wrongly else "NOT "
            print(f"{mark}  {sample.group}: {sample.scene.words!r} -> {as_line(found)}, not {sample.best}")
        await asyncio.sleep(0)  # so the last cost is counted
        middle = sorted(took)[len(took) // 2] if took else 0.0
        print(f"{right} of {len(all_of)} understood. The task was left by mistake {left} times")
        print(f"Half of the answers took less than {middle:.2f} s. {account.spent:.5f} USD spent")
    finally:
        await everybody.close()
    return right


def _settings(env: Mapping[str, str], most: float) -> Settings:
    kept = {name: text for name, text in env.items() if text.strip()}
    return Settings.from_env({**USUAL, **kept, "MAXIMUS_MODEL_USD_PER_SESSION": str(most)})


def main(arguments: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="meaning_try", description="Tries what made-up words mean.")
    parser.add_argument("--ask", action="store_true", help="really ask the paid model")
    parser.add_argument("--most", type=amount, default=MOST_USD, help="USD that it may spend, up to 1")
    args = parser.parse_args(arguments)
    given, all_of = os.environ if env is None else env, tuple(samples())
    read, usd = _guess(all_of)
    print(
        f"{len(all_of)} questions, about {read} tokens to read and {usd:.4f} USD. At most {args.most:g} USD"
    )
    if not args.ask:
        print("Nothing was asked. --ask does it")
        return 0
    try:
        if env is None and not any(given.get(f"MAXIMUS_MODEL_KEY{end}") for end in ("", "_FILE")):
            given = {**given, "MAXIMUS_MODEL_KEY": getpass.getpass("The key of the service (not shown): ")}
        return int(asyncio.run(_ask(_settings(given, args.most), all_of)) < len(all_of))
    except BadSettings as bad:
        print(f"meaning_try: {bad}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
