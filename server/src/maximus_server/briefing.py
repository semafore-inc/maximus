"""Puts what is new into the model's next message, and remembers what it has been told."""

from __future__ import annotations

from dataclasses import dataclass

from .conversation import Part, Picture
from .hearing import Transcript, Utterance
from .prompt import quoted
from .rules import plain
from .seeing import Frame, Frames, PointerTrail, what_was_meant


@dataclass(frozen=True)
class Mark:
    """What the model knew, and was about to be told, at some moment."""

    pictures: frozenset[int]
    latest: Frame | None
    notes: tuple[Part, ...]


class Briefing:
    """Keeps track of what the model knows, so that each message holds only what is new."""

    def __init__(self) -> None:
        self._reset()

    def _reset(self) -> None:
        self._told: dict[str, tuple[str, bool]] = {}
        self._notes: list[Part] = []
        self._pictures: set[int] = set()
        self._latest: Frame | None = None

    def note(self, text: str) -> None:
        """Adds a line to the next message."""
        self._notes = [*(note for note in self._notes if note != text), text]

    def show(self, frame: Frame) -> None:
        """Adds a picture to the next message."""
        self._notes.extend(self._show(frame))

    def mark(self) -> Mark:
        """See :meth:`back_to`."""
        return Mark(frozenset(self._pictures), self._latest, tuple(self._notes))

    def back_to(self, mark: Mark) -> None:
        """The model forgets the pictures that it was shown since. Notes from before are told again."""
        self._pictures, self._latest = set(mark.pictures), mark.latest
        self._notes = [*mark.notes, *self._notes]

    def has_words(self, transcript: Transcript, utterances: tuple[str, ...]) -> bool:
        """Whether something was said, or finished, that the model has not been told."""
        return any(
            u.id not in self._told or self._told[u.id][1] != u.final or not _same(self._told[u.id][0], u.text)
            for u in _heard(transcript, utterances)
        )

    def has_new_text(self, transcript: Transcript, utterances: tuple[str, ...]) -> bool:
        """As ``has_words``, but the end of a sentence alone does not count."""
        return any(
            not _same(self._told.get(u.id, ("", False))[0], u.text) for u in _heard(transcript, utterances)
        )

    def unread(self, transcript: Transcript, utterances: tuple[str, ...]) -> str:
        """The words that the model has not been told, with two before them: "do" may be known, "not" new."""
        parts = []
        for said in _heard(transcript, utterances):
            if self._told.get(said.id, ("", False))[0] == said.text:
                continue
            told, now = plain(self._told.get(said.id, ("", False))[0]).split(), plain(said.text).split()
            if told != now:
                parts.append(" ".join(now[max(0, len(told) - 2) :] if now[: len(told)] == told else now))
        return ". ".join(parts)

    def knows(self, utterance: str) -> bool:
        """Whether the model was told any of this utterance."""
        return utterance in self._told

    def know_finished(self, utterance: str) -> None:
        """Takes the end of a sentence as told, when it adds nothing the model needs."""
        if utterance in self._told:
            self._told = {**self._told, utterance: (self._told[utterance][0], True)}

    def forget_utterance(self, utterance: str) -> None:
        """It was for somebody else. If it turns out to be for us, the model has to read all of it again."""
        self._told = {name: told for name, told in self._told.items() if name != utterance}

    def forget_notes(self) -> None:
        """Drops the lines for the next message."""
        self._notes = []

    def restart(self, picture: Frame | None) -> None:
        """A new, shorter conversation holds only this picture."""
        self._pictures = set() if picture is None else {picture.number}
        self._latest = picture

    def forget_words(self) -> None:
        """The request is over. What was said for it is in the conversation, and not needed here."""
        self._told = {}

    def forget(self) -> None:
        """Forgets everything."""
        self._reset()

    def compose(
        self,
        transcript: Transcript,
        utterances: tuple[str, ...],
        frames: Frames,
        trail: PointerTrail,
        read: Frame | None = None,
    ) -> tuple[Part, ...]:
        """The next message. The newest picture comes last, next to the words about it.

        Unless it was ``read`` already: then it comes first, as it did when it was read.
        """
        parts: list[Part] = []
        if read is not None and frames.latest is not self._latest:
            self._latest = frames.latest
            parts = self._show(read)
        parts += self._notes
        self._notes = []
        self._told = {name: told for name, told in self._told.items() if name in utterances}
        for utterance in _heard(transcript, utterances):
            parts += self._words(utterance, frames, trail)
            self._told = {**self._told, utterance.id: (utterance.text, utterance.final)}
        if frames.latest is not None and frames.latest is not self._latest:
            self._latest = frames.latest
            parts += self._show(frames.latest)
        return tuple(parts) or ("Go on.",)

    def _show(self, frame: Frame) -> list[Part]:
        if frame.number in self._pictures:
            return []
        self._pictures.add(frame.number)
        return picture_parts(frame)

    def _words(self, said: Utterance, frames: Frames, trail: PointerTrail) -> list[Part]:
        told, was_final = self._told.get(said.id, ("", False))
        if was_final == said.final and _same(told, said.text):
            return []
        before, now = told.split(), said.text.split()
        grew = [plain(w) for w in now[: len(before)]] == [plain(w) for w in before]
        end = "finished" if said.final else "still speaking"
        if said.typed:
            line = f"typed: {quoted(said.text)}"
        elif not before:
            line = f"heard ({end}): {quoted(said.text)}"
        elif grew and len(now) == len(before):
            line = f"heard ({end}): nothing more"
        elif grew:
            line = f"heard more ({end}): {quoted(' '.join(now[len(before) :]))}"
        else:
            line = f"heard instead ({end}): {quoted(said.text)}"
        parts: list[Part] = []
        for meant in what_was_meant(said.words, frames, trail):
            if meant.index < len(before) and grew:
                continue
            frame = frames.get(meant.frame)
            if frame is not None:
                parts += self._show(frame)
            parts.append(
                f'"{meant.word}" was said while the person pointed at {meant.x} {meant.y} '
                f"in picture {meant.frame}"
            )
        return [line, *parts]


def picture_parts(frame: Frame) -> list[Part]:
    """How a picture is shown to the model."""
    return [f"picture {frame.number}:", Picture(frame.number, frame.media_type, frame.data)]


def _same(told: str, text: str) -> bool:
    """Whether these are the same words. Nearly always they are written the same, too."""
    return told == text or plain(told) == plain(text)


def _heard(transcript: Transcript, utterances: tuple[str, ...]) -> list[Utterance]:
    found = (transcript.get(name) for name in transcript.newest_last(utterances))
    return [u for u in found if u is not None and not u.aside and u.text]
