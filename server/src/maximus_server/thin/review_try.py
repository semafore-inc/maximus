"""Tries the reviewer on a few made-up screens with the real, paid model. Nothing of your screen is sent.

    cd server && PYTHONPATH=src python3 -m maximus_server.thin.review_try          what it would cost
    cd server && PYTHONPATH=src python3 -m maximus_server.thin.review_try --ask    asks. The key is typed in

It needs Pillow. What it spends counts in the same file as ``try-hosted.sh`` and for the same limit in all.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..models import ModelError
from ..models.hosted import HostedModel
from ..models.making import HostedInPixels, hosted_from
from ..models.profile import read_profile
from ..settings import BadSettings, Settings
from .review import reviewer_from
from .review_facts import question_about
from .review_samples import Sample, samples

SERVER = Path(__file__).parents[3]
#: As in ``try-hosted.sh``.
USUAL = {
    "MAXIMUS_MODEL_SERVICE": "openrouter",
    "MAXIMUS_MODEL_FILE": str(SERVER / "deploy" / "models" / "deepseek-v4.1-flash-1214.json"),
    "MAXIMUS_MODEL_SPENT_FILE": "~/.local/state/maximus/spent.json",
    "MAXIMUS_MODEL_USD_IN_ALL": "4.80",
}
#: USD for one token at deepinfra/fp8 on 28 December 2026, only to say beforehand what it may cost. The limits
#: go by the prices that the service names at that moment.
READ_USD, WRITTEN_USD = 0.098e-6, 0.294e-6
WRITTEN = 600  #: Tokens of an answer with little thinking, as a guess.
MOST_USD = 0.05


def _guess(all_of: Sequence[Sample]) -> tuple[int, float]:
    """Tokens that are read, and USD, if every question is asked once."""
    read = sum(question_about(sample.look).tokens for sample in all_of)
    return read, read * READ_USD + len(all_of) * WRITTEN * WRITTEN_USD


def amount(text: str) -> float:
    """What may be spent, for a command line."""
    amount = float(text)
    if not 0 < amount <= 1:
        raise ValueError
    return amount


def _settings(env: Mapping[str, str], most: float) -> Settings:
    kept = {name: text for name, text in env.items() if text.strip()}
    return Settings.from_env({**USUAL, **kept, "MAXIMUS_MODEL_USD_PER_SESSION": str(most)})


async def _ask(settings: Settings, all_of: Sequence[Sample]) -> int:
    """Asks about each one in turn. Returns how many answers were as expected."""
    if settings.hosted is None or settings.model_file is None:
        raise BadSettings("this only tries a hosted model")
    everybody = hosted_from(
        read_profile(settings.model_file), settings.hosted, settings.model_url, settings.model_key or ""
    )
    model = everybody.for_session()
    asked: HostedModel = model.hosted if isinstance(model, HostedInPixels) else model
    reviewer, right = reviewer_from(settings, model), 0
    try:
        for sample in all_of:
            began = time.monotonic()
            try:
                found = await reviewer.review(sample.look)
            except ModelError as error:
                print(f"no answer  {sample.name}: {error}")
                continue
            fits = found.judged in sample.right
            right += fits
            said = found.note or found.question
            seconds = time.monotonic() - began
            print(f"{'ok ' if fits else 'NOT'}  {sample.name}: {found.judged.value}, {seconds:.1f} s. {said}")
        await asyncio.sleep(0)  # so the last cost is counted
        print(f"{right} of {len(all_of)} as expected, {asked.account.spent:.5f} USD spent")
    finally:
        await everybody.close()
    return right


def main(arguments: Sequence[str] | None = None, *, env: Mapping[str, str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="review_try", description="Tries the reviewer on made-up screens.")
    parser.add_argument("--ask", action="store_true", help="really ask the paid model")
    parser.add_argument("--most", type=amount, default=MOST_USD, help="USD that it may spend, up to 1")
    args = parser.parse_args(arguments)
    given, all_of = os.environ if env is None else env, samples()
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
        print(f"review_try: {bad}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
