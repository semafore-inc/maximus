"""A fake model that knows the right answers. It proves that the test works; it says nothing about models."""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import AsyncGenerator, Mapping
from dataclasses import dataclass

from maximus_server.controls import Controls
from maximus_server.conversation import Conversation, Picture
from maximus_server.models import End
from maximus_server.prompt import CHECK_PROMPT

from .cases import Case, Move
from .world import State, at

#: In a shorter conversation, which begins once there are too many pictures.
_NOW = re.compile(r'^The request now \((finished|still speaking)\): (".*")$', re.M)
_WORDS = re.compile(r'^(heard more|heard instead|heard) \((finished|still speaking)\): (".*"|nothing more)$')
_POINTED = re.compile(r'^"(\w+)" was said while the person pointed at (\d+) (\d+) in picture (\d+)$')


#: The first line of an answer to new words: whether something is only to be shown.
MODES = {False: "mode do", True: "mode show"}


@dataclass(frozen=True)
class Habits:
    """How a fake model behaves. Times are in seconds."""

    first: float = 0.18  #: Before the first piece.
    per_piece: float = 0.012  #: For every four characters.
    bad_lines: float = 0.0  #: How often a line is not in the format.
    wrong: float = 0.0  #: How often a step goes to the wrong control.


FAKES: Mapping[str, Habits] = {
    "good": Habits(),
    "slow": Habits(first=0.9, per_piece=0.04),
    "careless": Habits(first=0.12, per_piece=0.008, bad_lines=0.15, wrong=0.15),
}


@dataclass(frozen=True)
class Known:
    """What the conversation says, read back from it."""

    said: tuple[str, ...]
    finished: bool
    picture: int
    pointed: Mapping[str, tuple[int, int, int]]
    sent: str  # what the model answered since the newest picture


class FakeModel:
    """Reads the conversation as a model would, and picks from the case's known answers."""

    def __init__(self, case: Case, frames: Mapping[int, State], habits: Habits, seed: int) -> None:
        self.name = "fake"
        self._case = case
        self._frames = frames
        self._habits = habits
        self._random = random.Random(seed)

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        checking = conversation.messages[0].text == CHECK_PROMPT
        text = self._check(conversation) if checking else self._spoil(self._answer(read_back(conversation)))
        await asyncio.sleep(self._habits.first)
        # The mode comes with the first piece, so that the times are those of the steps, as they always were.
        with_first = len(text.partition("\n")[0]) + 1 if text.startswith(tuple(MODES.values())) else 0
        for start in range(with_first, len(text), 4):
            await asyncio.sleep(self._habits.per_piece)
            yield text[0 if start == with_first else start : start + 4]
        yield End(True, output_tokens=len(text) // 4 + 1)

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare."""

    def _answer(self, known: Known) -> str:
        if known.said and re.search(self._case.side, known.said[-1]):
            return "ignore"
        text = ". ".join(known.said).lower()
        state = self._frames[known.picture]
        lines: list[str] = []
        for move in self._case.moves:
            if re.search(move.unless, text) or not re.search(move.heard, text) or move.done(state):
                continue
            line = self._place(move, known)
            if line not in known.sent:
                lines.append(line)
            if move.then_look:
                break
        else:
            if not lines and known.finished:
                return "done"
        return "\n".join([MODES[self._case.show is not None], *lines]) if lines else "wait"

    def _place(self, move: Move, known: Known) -> str:
        if "@" not in move.line:
            return move.line
        verb, word = move.line.split(" @")
        x, y, picture = known.pointed.get(word, (0, 0, known.picture))
        item = at(self._case.app, self._frames[picture], x, y)
        return f'{verb} {x} {y} {item.role} "{item.label}"' if item else "wait"

    def _check(self, conversation: Conversation) -> str:
        before, after = (p for p in conversation.messages[1].parts if isinstance(p, Picture))
        if (
            "No step was carried out" in conversation.messages[1].text
        ):  # nothing was done, so the request was to show something, or it is still open
            shown = "The person was shown: " in conversation.messages[1].text
            fine = shown if self._case.show else self._case.goal(self._frames[after.number])
            return "yes goal" if fine else 'no goal "nothing happened"'
        items = [line[4:] for line in conversation.messages[-1].text.splitlines() if line.startswith("___ ")]
        # Only what shows on the pictures counts, as for a real model.
        if len(conversation.messages) == 2 and self._random.random() < self._habits.bad_lines:
            return "\n".join(  # some models repeat the text of an item, and not its label
                re.sub(r"^\[\w+\]", "yes", line)
                for line in conversation.messages[1].text.splitlines()
                if line.startswith("[")
            )
        moved = "yes" if before.data != after.data else "unsure"
        reached = self._case.goal(self._frames[after.number])
        goal = f"{moved} goal" if reached else 'no goal "something is missing"'
        return "\n".join(goal if item == "goal" else f"{moved} {item}" for item in items)

    def _spoil(self, text: str) -> str:
        return "\n".join(self._spoil_line(line) for line in text.splitlines())

    def _spoil_line(self, line: str) -> str:
        chance = self._random.random()
        if chance < self._habits.bad_lines:
            return f"I will now {line}"
        if line.startswith(("click", "double")) and chance < self._habits.bad_lines + self._habits.wrong:
            others = [i for i in self._case.app.view(self._case.start) if i.role != "text"]
            item = self._random.choice(others)
            return f'click {item.center[0]} {item.center[1]} {item.role} "{item.label}"'
        return line


def read_back(conversation: Conversation) -> Known:
    """What was said, and which picture is the newest, as a model finds it in its question."""
    said: tuple[str, ...] = ()
    finished, picture, sent = False, 1, ""
    pointed: dict[str, tuple[int, int, int]] = {}
    for message in conversation.messages[1:]:
        if message.role == "assistant":
            sent += message.text + "\n"
            continue
        for part in message.parts:
            if isinstance(part, Picture):
                picture, sent = part.number, ""
            elif isinstance(part, Controls):
                continue  # it knows the screen already
            elif any(
                line.startswith(("not sent", "not done", "The request changed")) for line in part.splitlines()
            ):
                sent = ""  # it did not happen, so it has to be written again
            elif part.startswith("The person has finished speaking"):
                finished = True
            elif words := _WORDS.match(part):
                said = _hear(said, words[1], words[3])
                finished = words[2] == "finished"
            elif now := _NOW.search(part):
                said, finished = (json.loads(now[2]),), now[1] == "finished"
            elif point := _POINTED.match(part):
                pointed[point[1]] = (int(point[2]), int(point[3]), int(point[4]))
    return Known(said, finished, picture, pointed, sent)


def _hear(said: tuple[str, ...], how: str, words: str) -> tuple[str, ...]:
    if words == "nothing more":
        return said
    text = json.loads(words)
    if how == "heard" or not said:
        return (*said, text)
    return (*said[:-1], f"{said[-1]} {text}" if how == "heard more" else text)
