"""What a session needs from whatever runs it, and the times it works with."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

Publish = Callable[[str, dict[str, Any]], None]


class Runtime(Protocol):
    """semafore-sdk in a real server, plain asyncio tasks in tests."""

    def publish(self, topic: str, data: dict[str, Any]) -> None:
        """Sends an event to the device."""
        ...

    def replace_intent(self, intent: dict[str, Any]) -> None:
        """Records a changed request. Work that was started for the old one is cancelled."""
        ...

    def start_work(self, turn: int) -> None:
        """Runs :meth:`LiveSession.work` for the current request."""
        ...

    def start_check(self, turn: int) -> None:
        """Runs :meth:`LiveSession.check` beside the work, for the current request."""
        ...

    def start_tidy(self) -> None:
        """Runs :meth:`LiveSession.tidy` beside the work."""
        ...


#: How many looks of a watch come soon after a change, at a hosted model too. See ``Options.watch_quick``.
QUICK_LOOKS = 20


@dataclass(frozen=True)
class Options:
    """Times are in seconds."""

    pause: float = 0.6  #: Silence after which unfinished speech is worth a look.
    first_picture: float = 1.0  #: Wait for a picture before asking without one.
    after_step: float = 0.6  #: Wait for the screen to change after a step.
    idle: float = 1.5  #: Quiet time before a shorter conversation is prepared.
    #: The device closes a request that is not answered within 10 s of the end of speech.
    answer: float = 4.0  #: When to answer if the model has not said anything yet.
    #: The same for new words during work, as long as nobody knows whether they were meant for us.
    answer_unsure: float = 8.0
    no_words: float = 6.0  #: Speech during work that has no words after this long was a noise.
    #: The same without work. Until then nobody knows whether words are still to come.
    no_words_alone: float = 25.0
    patience: float = 3.0  #: How long a finished request may stay unclear before the model has to decide.
    proof: float = 3.0  #: How long to wait for a picture that shows the last step, before saying "done".
    #: How long a sent step may go without a result before it is taken back, and how much longer for each
    #: character of a text. The device gives its app 30 s and 0.05 s each. It may also ask the person first,
    #: without telling us.
    result: float = 300.0
    #: After this long without news of a step, the person hears what we wait for.
    no_news: float = 5.0
    #: How long the device may take to answer that, or a change by the person. Then the request ends. It drops
    #: a step at once, or lets go of it within 5 s.
    result_dropped: float = 10.0
    result_per_char: float = 0.05
    #: How long to wait for a picture on a new connection. Nothing is planned on an older one.
    new_picture: float = 10.0
    look: float = 3.0  #: How long to wait for a newer picture when a step may have run.
    #: The device closes a request after 60 s of silence, and expects a sign of life every 20 s.
    repeat: float = 15.0
    away: float = 120.0  #: How long to give that sign while it is the person's turn.
    reply_again: float = 10.0  #: How old a reply may be to be shown again after a reconnection.
    max_tokens: int = 600
    shorten_at: int = 16_000  #: Rough prompt size at which to prepare a shorter one.
    shorten_now: int = 48_000  #: Rough prompt size at which not to wait for a quiet moment.
    #: Asks about every step whether it worked. The model sees that itself in its next picture. Without this,
    #: only the end of a request is checked, a step that may not have run, and one that it wants to repeat.
    check_each_step: bool = False
    #: Asks the checking model about every step that ``intent.py`` flags, before it is sent. Without this,
    #: only its rules decide, and a flagged step that they are not sure of goes out. A step that is not
    #: flagged asks nobody either way.
    ask_about_intent: bool = False
    max_failed_checks: int = 3
    check: float = 8.0  #: How long the checker has to answer.
    check_late: float = 2.0  #: How much longer until a check counts as stuck.
    max_silent_checks: int = 2  #: Checks in a row without an answer before giving up.
    max_model_errors: int = 3
    stalled: float = (
        40.0  #: How long the model may stay silent within an answer. Longer than its client waits.
    )
    #: Questions to the model, with looks and checks, until the person is asked whether to go on.
    max_alone: int = 60
    #: Speech that stops without an end counts as cut off after this long, never as finished. semafore needs
    #: up to 10 s to say that the sound has stopped, and that is better news.
    silence: float = 12.0
    unheard: float = 1.0  #: How long speech with a missing piece has to clear up before we ask again.
    say_again: float = 30.0  #: How long the person has to say it again. Then those words are left out.
    #: After this long without any answer, new words are asked about at once. No model that works is so slow.
    silent: float = 8.0
    #: So many earlier pictures may go with a question, besides those that something refers to. Before the
    #: next one, all of them are taken away at once. With ``read_ahead`` only ``max_pictures`` counts.
    keep_pictures: int = 1
    #: At most so many stay longer: what the person pointed at in this request, and what a step was planned
    #: on whose effect no picture shows yet.
    referred_pictures: int = 2
    #: Leaves every word where it was when pictures are taken away. ``False`` begins a shorter conversation
    #: instead, with only the log in words. Before December 2026 it was so, with 3 for ``keep_pictures`` and 0
    #: for ``history_step``.
    keep_words: bool = True
    #: Up to this share of the screen, only the part that changed goes with a question, next to the last whole
    #: picture. It needs a device that sends such parts. 0 always sends whole pictures.
    changed_part: float = 0.0
    keep_answers: int = 12  #: After so many questions, a shorter conversation begins.
    #: The log in a shorter conversation begins at the same entry until so many more have come. Older requests
    #: are one line each. With 0 it begins one entry later with each new one, and nothing tells of the rest.
    history_step: int = 30
    max_pictures: int = 12  #: The most pictures in one question. Before that, older ones are taken away.
    #: Has the model server read the newest picture of the live view before words come, and checks only while
    #: the model is not asked anything. ``False`` does neither. It is only for a model server of one's own:
    #: it reads pictures that nobody has asked about, and a hosted one takes money for each.
    read_ahead: bool = False
    read_ahead_every: float = 1.0  #: At most this often, if the screen keeps changing.
    read_ahead_for: float = (
        120.0  #: For this long after somebody has spoken. Later, only once they speak again.
    )
    read_ahead_wait: float = 0.5  #: How long a question waits until its own picture has been read.
    #: How long to watch the live view for something that the person waits for. 0 does not watch at all.
    watch: float = 1800.0
    watch_often: float = 2.0  #: How soon to look again, if the screen keeps changing.
    watch_seldom: float = 10.0  #: The same after a while in which nothing came of it.
    #: So many looks of a watch come soon after a change, because what somebody waits for mostly happens
    #: within seconds. The time between them grows from ``watch_soon`` while the screen goes on changing.
    #: Once it rests, the next look comes at once. After them it goes on as above. The server sets
    #: :data:`QUICK_LOOKS`.
    watch_quick: int = 0
    watch_soon: float = 0.2
    watch_errors: int = 8  #: Looks in a row without an answer before giving up.
    max_setbacks: int = 4  #: Steps in a row that did not work before giving up.
