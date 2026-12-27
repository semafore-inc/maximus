"""The slower check: did a step do what it was meant to? It compares the screen before and after."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping
from contextlib import aclosing
from dataclasses import dataclass

from .conversation import Conversation, Picture
from .lines import BadLine, parse_line
from .messages import Requested
from .models import ActionModel, End, ModelError, TakesPattern
from .prompt import AGAIN_PROMPT, CHECK_PROMPT, PERMIT_PROMPT, quoted
from .seeing import Frame

log = logging.getLogger("maximus.check")

GOAL = "goal"
#: Only an exact line is a "yes".
_YES = re.compile(r"yes (\w+)")
#: A "no" counts in any form. Many models leave out the quotes: ``no goal the basket is still empty``.
_NO = re.compile(r"\W*(no|not|unsure)\b\W*(\w*)(.*)", re.IGNORECASE)
MAX_REASON = 300
#: Room for one line with a reason.
TOKENS_PER_LINE = 60
#: An answer that was not understood is shown to the model once more. It may have gone on for ever.
KEEP_CHARS = 600
#: Room for a few messages in the person's own words.
PERMIT_TOKENS = 400
AGAIN = "again"  #: The label of the only item of :meth:`Checker.wants_again`.
#: So much sooner than the time is up, the second question ends, so that the first answer still counts.
SPARE_S = 0.25


@dataclass(frozen=True)
class Said:
    """A sentence of the person, and what the computer had asked them right before it."""

    words: str
    question: str = ""

    def lines(self) -> tuple[str, ...]:
        asked = (f"question: {quoted(self.question)}",) if self.question else ()
        return (*asked, f"person: {quoted(self.words)}")


@dataclass(frozen=True)
class Verdict:
    """``yes``, ``no`` or ``unsure``. Anything the checker did not clearly say is ``unsure``."""

    answer: str
    reason: str | None = None


UNSURE = Verdict("unsure")


def pattern_for(labels: Iterable[str]) -> str:
    """What an answer looks like: one line for each of these labels, in this order, and nothing else."""
    return r"\n".join(
        rf'(?:yes {label}|unsure {label}|no {label}(?: "[^"\\\n]{{1,100}}")?)'
        for label in map(re.escape, labels)
    )


def _form(labels: Iterable[str]) -> str:
    """The lines that are to be filled in."""
    blanks = [f"___ {label}" for label in labels]
    lines = "this line" if len(blanks) == 1 else f"these {len(blanks)} lines"
    start = f"Fill in {lines}. Put yes, no or unsure in place of each ___ and write nothing else:"
    return "\n".join((start, *blanks))


@dataclass(frozen=True)
class _Answer:
    """What was understood of an answer. Only ``found`` counts, and a "yes" about ``doubted`` does not."""

    text: str
    found: Mapping[str, Verdict]
    doubted: frozenset[str] = frozenset()


class Checker:
    """Asks a model about two pictures, apart from the live conversation.

    ``on_misread`` gets the text of every answer that leaves out something that was asked. It may hold what
    is on the screen, so it is for tests and never goes to the log.
    """

    def __init__(
        self,
        model: ActionModel,
        *,
        max_tokens: int = 200,
        on_misread: Callable[[str], None] | None = None,
    ) -> None:
        self._model = model
        self._max_tokens = max_tokens
        self._on_misread = on_misread

    async def check(
        self,
        before: Frame,
        after: Frame,
        steps: dict[str, str],
        goal: str | None,
        *,
        on_the_way: tuple[Frame, ...] = (),
        wishes: str = "",
        seconds: float | None = None,
    ) -> dict[str, Verdict]:
        """A verdict for every step, by its short id, and for ``goal`` when one is given.

        ``on_the_way`` shows other apps as they were left. What was done there is in no later picture.
        ``wishes`` is what the person always wants, which can say what ``goal`` means. ``seconds`` is how long
        the caller waits. What was understood by then is returned in time.
        """
        items = {**steps, **(_whole(goal) if goal else {})}
        if before.data == after.data:
            return dict.fromkeys(items, UNSURE)  # a picture cannot confirm anything if nothing changed
        facts = _always(wishes) if goal else ()
        return await self._answers(before, after, facts, items, seconds, on_the_way if goal else ())

    async def look(
        self,
        start: Frame,
        now: Frame,
        goal: str,
        told: tuple[str, ...],
        *,
        wishes: str = "",
        seconds: float | None = None,
    ) -> dict[str, Verdict]:
        """A verdict for ``goal`` when no step ran, from the screen and what the person was told or shown.

        ``start`` is the picture when the request began. It may be the same one.
        """
        shown = (f"The person was shown: {quoted(text)}" for text in told)
        facts = ("No step was carried out on the computer.", *shown, *_always(wishes))
        return await self._answers(start, now, facts, _whole(goal), seconds)

    async def wants_again(self, step: str, question: str, words: str) -> bool:
        """Whether the person clearly wants a step once more that has run. Raises :class:`ModelError`."""
        asked = (f"What they were asked: {quoted(question)}",) if question else ()
        facts = (f"What ran: {step}", *asked, f"What the person said after that: {quoted(words)}")
        talk = Conversation().add("system", AGAIN_PROMPT).add("user", *facts, _form((AGAIN,)))
        answer = await self._ask(talk, (AGAIN,))
        return answer.found.get(AGAIN, UNSURE).answer == "yes" and AGAIN not in answer.doubted

    async def messages_asked_for(self, talk: tuple[Said, ...], *, wishes: str = "") -> tuple[Requested, ...]:
        """The messages that the person tells us to send, going by their words alone.

        None if the answer holds anything else, or did not come to its end. Raises :class:`ModelError`.
        """
        lines = [line for one in talk for line in one.lines()]
        facts = "\n".join((*_always(wishes), "The talk:", *lines))
        question = Conversation().add("system", PERMIT_PROMPT).add("user", facts)
        answer, complete = await self._text(self._model.stream(question, max_tokens=PERMIT_TOKENS))
        return _messages(answer) if complete else ()

    async def _answers(
        self,
        before: Frame,
        after: Frame,
        facts: tuple[str, ...],
        items: Mapping[str, str],
        seconds: float | None,
        on_the_way: tuple[Frame, ...] = (),
    ) -> dict[str, Verdict]:
        until = None if seconds is None else asyncio.get_running_loop().time() + seconds - SPARE_S
        listed = "\n".join(("Items:", *(f"[{label}] {what}" for label, what in items.items())))
        talk = (
            Conversation()
            .add("system", CHECK_PROMPT)
            .add(
                "user",
                "before:",
                Picture(before.number, before.media_type, before.data),
                "after:",
                Picture(after.number, after.media_type, after.data),
                *_left(on_the_way),
                *facts,
                listed,
                _form(items),
            )
        )
        first = await self._ask(talk, tuple(items))
        found = first.found
        if missing := tuple(label for label in items if label not in found):
            again = f"That was not in the form asked for. {_form(missing)}"
            talk = talk.add("assistant", first.text[:KEEP_CHARS] or "(nothing)").add("user", again)
            found = {**await self._ask_again(talk, missing, first.doubted, until), **found}
        return {label: found.get(label, UNSURE) for label in items}

    async def _ask_again(
        self, talk: Conversation, labels: tuple[str, ...], doubted: frozenset[str], until: float | None
    ) -> dict[str, Verdict]:
        """What was understood of the first answer counts, even if there is no second one in time.

        A "no" that nobody could read must not become a "yes" because we asked again.
        """
        try:
            async with asyncio.timeout_at(until):
                second = await self._ask(talk, labels)
        except (ModelError, TimeoutError) as error:
            log.warning("no second answer: %s", error if isinstance(error, ModelError) else "too late")
            return {}
        return _doubt(second.found, doubted)

    async def _ask(self, talk: Conversation, labels: tuple[str, ...]) -> _Answer:
        said, complete = await self._text(self._stream(talk, labels))
        answer = _understand(said, labels, complete=complete)
        if len(answer.found) < len(labels):
            log.warning("an answer lacks %d of %d items", len(labels) - len(answer.found), len(labels))
            if self._on_misread is not None:
                self._on_misread(said)
        return answer

    @staticmethod
    async def _text(stream: AsyncGenerator[str | End, None]) -> tuple[str, bool]:
        """All of an answer, and whether it came to its end."""
        said, complete = "", False
        async with aclosing(stream) as pieces:
            async for piece in pieces:
                if isinstance(piece, End):
                    complete = piece.complete
                else:
                    said += piece
        return said, complete

    def _stream(self, talk: Conversation, labels: tuple[str, ...]) -> AsyncGenerator[str | End, None]:
        room = max(self._max_tokens, TOKENS_PER_LINE * len(labels))
        if isinstance(self._model, TakesPattern):
            return self._model.stream_matching(talk, max_tokens=room, pattern=pattern_for(labels))
        return self._model.stream(talk, max_tokens=room)


def _messages(answer: str) -> tuple[Requested, ...]:
    """The messages in an answer that names nothing else."""
    try:
        found = [parse_line(line).message for line in answer.splitlines() if line.strip()]
    except BadLine:
        return ()
    return tuple(one for one in found if one is not None) if all(found) else ()


def _left(frames: tuple[Frame, ...]) -> tuple[str | Picture, ...]:
    """Pictures of the apps that the work has moved on from."""
    if not frames:
        return ()
    said = "The work went over more than one app. This was left behind in another, and counts for the goal:"
    return (said, *(Picture(f.number, f.media_type, f.data) for f in frames))


def _always(wishes: str) -> tuple[str, ...]:
    """They are no item of their own, so nothing fails because one of them cannot be seen."""
    if not wishes:
        return ()
    said = f"The person's lasting wishes: {quoted(wishes)}."
    return (f"{said} They only help to understand the request. Do not judge whether they were kept.",)


def _whole(goal: str) -> dict[str, str]:
    return {GOAL: f"the whole request is finished: {quoted(goal)}"}


def _weaker(first: Verdict | None, second: Verdict) -> Verdict:
    """The first answer counts, but not a "yes" that is taken back."""
    return second if first is None or (first.answer == "yes" and second.answer != "yes") else first


def _understand(text: str, labels: tuple[str, ...], *, complete: bool) -> _Answer:
    """Reads an answer. Only a label says what a line is about: two items can have the same text."""
    lines = [line.strip() for line in text.split("\n")]
    said = [line for line in lines if line]
    found: dict[str, Verdict] = {}
    doubted: frozenset[str] = frozenset()
    for at, line in enumerate(said):
        whole = complete or line != lines[-1] or at < len(said) - 1
        yes, no = _YES.fullmatch(line) if whole else None, _NO.match(line)
        if yes and yes[1] in labels:
            found = {**found, yes[1]: _weaker(found.get(yes[1]), Verdict("yes"))}
        elif no and no[2].lower() in labels:
            label = no[2].lower()
            unsure = no[1].lower() == "unsure"
            verdict = UNSURE if unsure else Verdict("no", _reason(no[3]))
            found = {**found, label: _weaker(found.get(label), verdict)}
        elif no:  # about which item? If there is a line for each, their order tells. Else it may be any
            doubted |= {labels[at]} if len(said) == len(labels) else set(labels)
    return _Answer(text, _doubt(found, doubted), doubted)


def _doubt(found: Mapping[str, Verdict], doubted: frozenset[str]) -> dict[str, Verdict]:
    """Without a "yes" about any item that a "no" may have been about."""
    return {k: UNSURE if v.answer == "yes" and k in doubted else v for k, v in found.items()}


def _reason(text: str) -> str | None:
    """The reason after a "no", with or without quotes."""
    text = text.lstrip("])").strip(" :,.–—-")
    quoted_whole = len(text) > 1 and text[0] == text[-1] == '"'
    return (text[1:-1] if quoted_whole else text)[:MAX_REASON].replace('\\"', '"') or None
