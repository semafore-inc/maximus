"""What a hosted model may cost: in a day, in a session, and in all.

Before each question, the most that it can cost is set aside. Without room for that, it is not asked.
After it, only what it did cost counts. If that never becomes known, or the server ends before, all that was
set aside does. While that is still open, a limit that is reached only because of it is not called used up.
"""

from __future__ import annotations

import fcntl
import json
import logging
import math
import os
import secrets
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from .models import ModelError
from .settings import BadSettings

log = logging.getLogger("maximus.spending")

#: The file is always this long, so that one write replaces all of it.
_LENGTH = 160

DAY = "The limit for today is used up, so I cannot ask the model. I can go on tomorrow."
IN_ALL = "All the money that I may spend on the model is used up, so I do not ask it any more."
SESSION = "The limit for this session is used up. Quit Maximus and open it again to go on."
SILENT = "The model service is not answering right now. Please try again in a few minutes."
NO_COUNT = "I cannot count what the model costs right now, so I do not ask it."


def utc_day() -> str:
    """Today, where the services begin their days as well."""
    return datetime.now(UTC).date().isoformat()


@dataclass(frozen=True)
class Limits:
    """In USD."""

    day: float
    session: float
    in_all: float = math.inf  #: Since the file was made. It never begins again.


class _Unreadable(ValueError):
    """Nobody knows what was spent."""


@dataclass(frozen=True)
class _Count:
    """What was spent and is set aside."""

    day: str
    usd: float = 0.0  #: On that day.
    in_all: float = 0.0
    name: str = ""  #: Of the file, from when it was made.
    writes: int = 0  #: Goes up each time. The amounts can go down, because less is spent than was set aside.

    def on(self, day: str) -> _Count:
        """The same on another day, which begins at zero."""
        return self if day == self.day else replace(self, day=day, usd=0.0)

    def follows(self, before: _Count) -> bool:
        """Whether this can have come from what was there before, only by counting."""
        if self.name != before.name or self.writes < before.writes:
            return False
        return self.writes > before.writes or self == before


class Spending:
    """What the whole server spends. With a ``file``, the day and the whole go on after a new start.

    Several servers of one computer can share the file. Whoever deletes it or puts back an older one while a
    server runs does not get the money again: from then on, that server asks nothing.
    """

    def __init__(
        self, limits: Limits, file: Path | None = None, *, today: Callable[[], str] = utc_day
    ) -> None:
        self.limits = limits
        self._file, self.day = file, today
        self._known = _Count(today())
        self._written: _Count | None = None  #: What the file held when this server saw it last.
        self._held = 0.0  #: Set aside by this server and still open.
        self.doubtful = 0.0  #: The part of it that counts only because nobody knows the cost yet.
        try:
            if file is not None:
                file.parent.mkdir(parents=True, exist_ok=True)
            self._add(0.0, today())
        except (OSError, _Unreadable):
            raise BadSettings(f"{file} cannot be used to count what the model costs") from None

    @property
    def today(self) -> float:
        """What was spent today and is set aside, as far as this server knows."""
        return self._known.on(self.day()).usd

    @property
    def in_all(self) -> float:
        """The same since the file was made."""
        return self._known.in_all

    @property
    def most_in_a_day(self) -> float:
        """The limit for a day, or what is left of the one in all if that is less."""
        return min(self.limits.day, max(0.0, self.limits.in_all - self.in_all))

    def session(self) -> Account:
        """The account of one more session."""
        return Account(self)

    def take(self, most: float) -> str:
        """Sets something aside, and returns the day that it counts for."""
        day = self.day()
        try:
            full = self._add(most, day, self.limits)
        except (OSError, _Unreadable) as error:
            log.error("what the model costs cannot be counted: %s", type(error).__name__)
            raise ModelError("the cost cannot be counted", tell=NO_COUNT, again=False) from None
        if full and self.doubtful >= most:
            raise not_known_yet()
        if full == IN_ALL:
            log.warning("the limit in all is reached. MAXIMUS_MODEL_USD_IN_ALL changes it")
            raise ModelError("the limit in all is reached", tell=IN_ALL, again=False)
        if full:
            log.warning("the limit for a day is reached. MAXIMUS_MODEL_USD_PER_DAY changes it")
            raise ModelError("the limit for a day is reached", tell=DAY, again=False)
        self._held += most
        return day

    def at_least(self, usd: float, day: str | None = None) -> None:
        """What the service has counted on that day. A new copy of the server has not seen all of it.

        It does not know the questions that are still open, so what is set aside for them comes on top. If it
        has seen one of them already, the cost of that one counts twice for the rest of the day. That does
        not add up: the next time, the higher of the two counts stays, not their sum.
        """
        if day is not None and day != self.day():
            return  # asked before midnight and answered after it: that is about yesterday
        usd += self._held
        try:
            with self._book(self.day()) as (known, write):
                if usd > known.usd:
                    write(replace(known, usd=usd, in_all=known.in_all + usd - known.usd))
        except (OSError, _Unreadable) as error:  # the next question fails for the same reason, and says so
            log.error("what the model costs cannot be counted: %s", type(error).__name__)

    def change(self, before: float, after: float, day: str, *, is_open: bool) -> bool:
        """Something else counts for a question of that day. ``False`` if nobody can write that."""
        self._held = max(0.0, self._held - before + (after if is_open else 0.0))
        try:
            self._add(after - before, day)
            return True
        except (OSError, _Unreadable) as error:
            log.error("what the model costs cannot be counted: %s", type(error).__name__)
            return False

    def _add(self, usd: float, day: str, limits: Limits | None = None) -> str:
        """Counts something for that day. Returns which limit does not allow it, and then counts nothing."""
        today = self.day()
        with self._book(today) as (known, write):
            new = replace(
                known,
                usd=max(0.0, known.usd + usd) if day == today else known.usd,
                in_all=max(0.0, known.in_all + usd),
            )
            if limits is not None and new.in_all > limits.in_all:
                return IN_ALL
            if limits is not None and new.usd > limits.day:
                return DAY
            write(new)
            return ""

    @contextmanager
    def _book(self, today: str) -> Iterator[tuple[_Count, Callable[[_Count], None]]]:
        """What was spent, and how to write down something else. Meanwhile, nobody else can."""

        def remember(new: _Count) -> None:
            self._known = new

        if self._file is None:
            yield self._known.on(today), remember
            return
        make = os.O_CREAT if self._written is None else 0
        file = os.open(self._file, os.O_RDWR | make | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(file, fcntl.LOCK_EX)
            known = _read(os.pread(file, 1000, 0))
            if self._written is not None and not known.follows(self._written):
                log.error("%s was changed by hand. Start the server again to go on", self._file)
                raise _Unreadable
            self._written = known

            def write(new: _Count) -> None:
                usd, in_all = round(new.usd, 8), round(new.in_all, 8)
                new = _Count(new.day, usd, in_all, new.name or secrets.token_hex(4), new.writes + 1)
                said = {"day": new.day, "usd": usd, "all": in_all, "name": new.name, "writes": new.writes}
                os.pwrite(file, (json.dumps(said).ljust(_LENGTH - 1) + "\n").encode(), 0)
                os.ftruncate(file, _LENGTH)  # somebody may have formatted it while no server ran
                os.fsync(file)  # it counts even if the computer stops right after the question
                self._written = new
                remember(new)

            yield known.on(today), write
        finally:
            os.close(file)


def _read(text: bytes) -> _Count:
    if not text:
        return _Count("")
    try:
        found = json.loads(text)
        day, usd = found["day"], found["usd"]
        in_all = found["all"]
        name, writes = found.get("name", ""), found.get("writes", 0)  # older files have none
    except (ValueError, KeyError, TypeError):
        raise _Unreadable from None
    amounts = (usd, in_all)
    if not isinstance(name, str) or type(writes) is not int:
        raise _Unreadable
    if not isinstance(day, str) or any(type(a) not in (int, float) or not 0 <= a < math.inf for a in amounts):
        raise _Unreadable
    return _Count(day, float(usd), float(in_all), name, writes)


class Account:
    """What one session spends. It counts for the day as well."""

    def __init__(self, spending: Spending) -> None:
        self.spending = spending
        self.spent = 0.0  #: And what is set aside.
        self.doubtful = 0.0  #: See :attr:`Spending.doubtful`.

    def set_aside(self, most: float) -> Hold:
        """Before a question. Raises :class:`ModelError` if there is no room for it."""
        if not 0 <= most < math.inf:
            raise ModelError("the most that a question can cost is unknown", tell=NO_COUNT, again=False)
        if self.spent + most > self.spending.limits.session:
            if self.doubtful >= most:
                raise not_known_yet()
            log.warning("the limit for a session is reached. MAXIMUS_MODEL_USD_PER_SESSION changes it")
            raise ModelError("the limit for a session is reached", tell=SESSION, again=False)
        day = self.spending.take(most)
        self.spent += most
        return Hold(self, most, day)


class Hold:
    """What is set aside for one question."""

    def __init__(self, account: Account, most: float, day: str) -> None:
        self.most = most
        self._account, self._day = account, day
        self._counted = most  #: For now.
        self._doubtful = 0.0
        self._open = True

    def count(self, usd: float) -> None:
        """So much counts until the cost is known."""
        self._change(usd, is_open=True)

    def doubt(self) -> None:
        """The question is over, and its cost is not known yet."""
        if self._open:
            self._doubt(self._counted)

    def settle(self, cost: float) -> None:
        """What it did cost in the end. More than was set aside counts too."""
        self._change(cost, is_open=False)

    def _change(self, usd: float, *, is_open: bool) -> None:
        if not self._open:
            return
        self._open = is_open
        self._doubt(0.0)
        if self._account.spending.change(self._counted, usd, self._day, is_open=is_open):
            self._account.spent = max(0.0, self._account.spent - self._counted + usd)
            self._counted = usd

    def _doubt(self, usd: float) -> None:
        for book in (self._account, self._account.spending):
            book.doubtful = max(0.0, book.doubtful - self._doubtful + usd)
        self._doubtful = usd


def not_known_yet() -> ModelError:
    """There is no room now, but only because the service does not say what earlier questions did cost."""
    log.warning("no question for now: the service does not say what the last ones did cost")
    return ModelError("the cost of earlier questions is not known yet", tell=SILENT, again=False)


__all__ = ["Account", "Hold", "Limits", "Spending", "utc_day"]
