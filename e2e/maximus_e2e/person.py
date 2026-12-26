"""The scripted person: speaks with realistic timing, points, types, says yes or no, and presses Stop."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import replace
from typing import Any

from maximus_server.rules import plain
from maximus_server.testing.speech import speak

from .mac import Mac

#: Where the pointer rests when it is not in use.
REST = (640, 990)
#: After Stop, the app takes speech as new only after this much quiet.
QUIET_MS = 1000.0


class Person:
    """Uses one Mac."""

    def __init__(self, mac: Mac) -> None:
        self.mac = mac
        self._said = 0
        self._epoch = 0  # when the sentence began. After Stop, its other words still belong to that time
        self._speaking = False
        self._quiet_since = -QUIET_MS

    def _note(self, what: str) -> None:
        self.mac.trace.add(self.mac.now(), "person", {"does": what})

    # ---- talking -----------------------------------------------------------------------------------

    async def say(
        self, text: str, *, word_ms: int = 200, pointing: dict[str, str] | None = None, end_ms: int = 300
    ) -> None:
        """Says a sentence. ``|`` is a pause of half a second. Returns when the sentence is over.

        ``pointing`` moves the pointer to a control just before a word is spoken.
        """
        await asyncio.sleep(max(0.0, self._quiet_since + QUIET_MS - self.mac.now()) / 1000)
        self._said += 1
        self._note(f"says: {text}")
        begin = int(self.mac.now())
        said = speak(text, start=begin, utterance=f"u{self._said}", word_ms=word_ms, end_ms=end_ms)
        self._speaking = True
        self._epoch = self.mac.epoch
        self.mac.tell({"event": "speech", "state": "started"})
        moments: list[tuple[int, int, Any]] = [(u.at, 1, u.update) for u in said]
        for word in said[-1].update.words:
            if label := (pointing or {}).get(plain(word.text)):
                moments.append(((word.at or 0) - 40, 0, label))
        for at, _, what in sorted(moments, key=lambda m: m[:2]):
            await asyncio.sleep(max(0.0, at - self.mac.now()) / 1000)
            if isinstance(what, str):
                self.point_at(what)
            else:
                self._hear(what)

    async def say_and_go_on(self, text: str, more: str, when: asyncio.Event, *, word_ms: int = 200) -> None:
        """Says ``text``, and ``more`` in the same sentence as soon as something has happened, or after six seconds."""
        self._said += 1
        self._note(f"says: {text}, and then: {more}")
        self._speaking, self._epoch = True, self.mac.epoch
        self.mac.tell({"event": "speech", "state": "started"})
        first = speak(text, start=int(self.mac.now()), utterance=f"u{self._said}", word_ms=word_ms)[:-1]
        for heard in first:
            await asyncio.sleep(max(0.0, heard.at - self.mac.now()) / 1000)
            self._hear(heard.update)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(when.wait(), 6)
        before = first[-1].update
        for heard in speak(more, start=int(self.mac.now()), utterance=before.utterance, word_ms=100):
            await asyncio.sleep(max(0.0, heard.at - self.mac.now()) / 1000)
            words = (*before.words, *heard.update.words)
            self._hear(replace(heard.update, text=f"{before.text} {heard.update.text}", words=words))

    def _hear(self, update: Any) -> None:
        words = [{"w": w.text, "at": w.at} for w in update.words]
        if not update.final:
            self.mac.tell({"event": "speech", "state": "partial"})
        said = {"utterance": update.utterance, "text": update.text, "final": update.final, "words": words}
        self.mac.send_own("maximus.words", epoch=self._epoch, **said)
        if update.final:
            self._hush()

    def _hush(self) -> None:
        self._speaking = False
        self.mac.tell({"event": "speech", "state": "ended"})

    def make_noise(self, seconds: float = 0.1) -> None:
        """The microphone hears something without words. While somebody speaks, it is a part of that."""
        if not self._speaking and self.mac.now() >= self._quiet_since + QUIET_MS:
            self._speaking = True
            self.mac.tell({"event": "speech", "state": "started"})
            self.mac.after(seconds, self._hush)

    def type(self, text: str) -> None:
        """Types to Maximus."""
        self._note(f"types: {text}")
        self.mac.tell({"event": "typed", "text": text})

    # ---- mouse and keyboard ------------------------------------------------------------------------

    def move_pointer(self, x: int, y: int) -> None:
        """Moves the person's own pointer. The app tells the core, and the server while the screen is shown."""
        self.mac.tell({"event": "user_input", "source": "mouse"})
        self.mac.tell({"event": "pointer", "display": 1, "x": x, "y": y})
        if self.mac.capturing and self.mac.link.up:
            self.mac.send_own("maximus.pointer", at=int(self.mac.now()), display=1, x=x, y=y)

    def point_at(self, label: str) -> None:
        """Moves the pointer onto a control."""
        self._note(f"points at: {label}")
        self.move_pointer(*self.mac.options.world.named(self.mac.state, label).center)

    async def take_over(self, seconds: float) -> None:
        """Uses the mouse for a while."""
        self._note("takes over")
        end = self.mac.now() + seconds * 1000
        step = 0
        while True:
            step += 1
            self.move_pointer(REST[0] + step % 50, REST[1])
            if self.mac.now() >= end:
                return
            await asyncio.sleep(0.05)

    def edit(self, **changes: Any) -> None:
        """Changes the desktop by hand, such as the recipient of the message."""
        self._note(f"edits: {', '.join(changes)}")
        self.mac.change({**self.mac.state, **changes})
        self.mac.tell({"event": "user_input", "source": "key"})

    # ---- the bar -----------------------------------------------------------------------------------

    def answer(self, yes: bool, question: dict[str, Any] | None = None) -> None:
        """Presses a button of the question that is showing, or of ``question`` even if it is gone."""
        shown = question or self.mac.question
        if shown is None:
            return
        self._note("says yes" if yes else "says no")
        self.mac.tell({"event": "approval", "approval": shown["approval"], "digest": shown["digest"], "yes": yes})

    def stop(self) -> None:
        """Presses Stop."""
        self._note("presses Stop")
        self._quiet_since = self.mac.now()
        self.mac.tell({"event": "stop"})

    def escape_twice(self) -> None:
        """Presses Esc twice."""
        self._note("presses Esc twice")
        self._quiet_since = self.mac.now()
        self.mac.tell({"event": "escape"})
        self.mac.tell({"event": "escape"})

    def resume(self) -> None:
        """Presses Resume."""
        self._note("presses Resume")
        self.mac.tell({"event": "resume"})
