"""Connects live sessions to semafore-sdk.

The runtime carries the messages, cancels work whose request has changed, and refuses what such work still
tries to send. The session decides what to do. See ``contract/README.md`` for the messages.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Any, Literal

import semafore as sf
from semafore.models import PythonModel
from semafore.provider import ChatProvider, ChatRequest, ToolCall

from . import messages as m
from . import newer, revisions
from .checker import Checker
from .guests import Guests
from .joining import Part
from .models import ActionModel, PerSession
from .ordering import AfterHello, InOrder, Newest
from .pictures import Assembler
from .runtime import Options, Runtime
from .seeing import Frame
from .session import LiveSession
from .speech import SpeechSource
from .thin.minds import Minds
from .thin.reviewing import Reviewer
from .thin.session import ThinSession
from .traffic import Traffic

log = logging.getLogger("maximus.app")

Session = LiveSession | ThinSession
#: Makes the reviewer of one session from the model of that session, so that its limits hold for both.
Reviewers = Callable[[ActionModel], Reviewer]
#: The same for its other ways to be asked.
MindsOf = Callable[[ActionModel], Minds]

INTENT = "maximus.intent"
#: How long a lost connection can be continued, and how many are kept.
KEEP_SECONDS = 120.0
KEEP_SESSIONS = 50
#: Where a session keeps the mark that tells it from another one with the same name. The device cannot write
#: or read this. For how long the runtime may take to show it, and how often to look.
MARK = "maximus.mark"
MARK_SECONDS = 5.0
MARK_LOOK = 0.005
#: How often to look whether the server can still hear people, in seconds.
VOICE_LOOK = 0.5


class _NoChat(ChatProvider):
    """The runtime wants a chat model for replies of its own. Maximus never uses them."""

    name = "none"

    async def stream(self, request: ChatRequest) -> AsyncIterator[str | ToolCall]:
        nothing: tuple[str, ...] = ()
        for text in nothing:
            yield text


@dataclass
class _Connection:
    """One runtime session and the live session it carries."""

    live: Session
    token: str | None = None
    tracks: dict[str, InOrder] = field(default_factory=dict)
    newest: dict[str, Newest] = field(default_factory=dict)
    refused: int = 0
    early: AfterHello = field(default_factory=AfterHello)
    assembler: Assembler = field(default_factory=Assembler)
    mark: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    marked: bool = False
    voice: bool | None = None  #: What the device was told last, once it was told.


@dataclass
class _SdkRuntime:
    """The session's :class:`~maximus_server.runtime.Runtime`, on a semafore context."""

    ctx: sf.Context
    jobs: dict[str, Callable[..., Any]]
    lost: int = 0

    def publish(self, topic: str, data: dict[str, Any]) -> None:
        try:
            self.ctx.publish(topic, data)
        except Exception as error:
            # A full or closed connection. The device looks again after a reconnection.
            self.lost += 1
            log.warning("an event was not sent: %s", type(error).__name__)

    def replace_intent(self, intent: dict[str, Any]) -> None:
        self._unless_ended(lambda: self.ctx.commit(INTENT, intent))

    def start_work(self, turn: int) -> None:
        self._start("work", "responsive", turn=turn)

    def start_check(self, turn: int) -> None:
        self._start("check", "background", turn=turn)

    def start_tidy(self) -> None:
        self._unless_ended(lambda: self.ctx.spawn(self.jobs["tidy"], lane="perception", survives="interrupt"))

    def _start(self, job: str, lane: Literal["responsive", "background"], *, turn: int) -> None:
        self._unless_ended(
            lambda: self.ctx.spawn(self.jobs[job], reads=[INTENT], lane=lane, survives="interrupt", turn=turn)
        )

    def _unless_ended(self, do: Callable[[], Any]) -> None:
        """A last message can be handled just after its connection closed."""
        try:
            do()
        except RuntimeError as error:
            self.lost += 1
            log.info("not started, the connection is gone: %s", type(error).__name__)


class MaximusAgent(sf.Agent):
    """The agent, and which sessions it serves. The door has to know both."""

    guests: Guests
    #: What runs here, as ``maximus.ready`` and the log say it.
    revisions: revisions.Revisions
    #: Whether a session has an open request, by its name at the runtime. For a host that counts that time.
    is_open: Callable[[str], bool]


class Connections:
    """The live sessions of one server, and those whose connection was just lost."""

    def __init__(
        self,
        model: ActionModel,
        checker: Checker | None,
        options: Options | None,
        guests: Guests,
        *,
        voice: Callable[[], bool],
        hosted: str | None = None,
        told: dict[str, Any] | None = None,
        thin: bool = False,
        reviewer: Reviewers | None = None,
        minds: MindsOf | None = None,
    ) -> None:
        self._thin, self._reviewer, self._minds = thin, reviewer, minds
        self._voice, self._hosted = voice, hosted
        self._told = told  #: ``revisions`` in ``maximus.ready``.
        self._guests = guests
        self._model = model
        self._checker = checker
        self._options = options
        self._traffic = Traffic()
        self._open: dict[str, _Connection] = {}
        self._lost: dict[str, tuple[Session, asyncio.TimerHandle]] = {}
        self.jobs: dict[str, Callable[..., Any]] = {}

    def is_open(self, session_id: str) -> bool:
        """Whether this session has an open request, or uses the model for another reason."""
        found = self._open.get(session_id)
        return found is not None and found.live.is_open

    def _session(self, runtime: Runtime) -> Session:
        model = self._model.for_session() if isinstance(self._model, PerSession) else self._model
        if self._thin:
            reviewer = self._reviewer(model) if self._reviewer is not None else None
            minds = self._minds(model) if self._minds is not None else None
            return ThinSession(model, runtime, reviewer=reviewer, options=self._options, minds=minds)
        return LiveSession(
            model, runtime, checker=self._checker, options=self._options, traffic=self._traffic
        )

    def find(self, session_id: str) -> _Connection | None:
        """The connection of a runtime session, if it is still open."""
        return self._open.get(session_id)

    def get(self, ctx: sf.Context) -> _Connection | None:
        """The connection of a runtime session, or ``None`` if it went around the door.

        The first session with a name gets a mark. One that has the name without the mark is another one.
        """
        found = self._open.get(ctx.session_id)
        if found is not None and found.marked and ctx.get(MARK) != found.mark:
            return None
        if found is None:
            if not self._guests.knows(ctx.session_id):
                return None
            # First, because it fails if the session has just ended. Then nothing may be kept.
            ctx.spawn(self.jobs["watch"], lane="perception", survives="detach")
            runtime = _SdkRuntime(ctx, self.jobs)
            live = self._session(runtime)
            found = _Connection(live)
            if not self._guests.has_place(ctx.session_id):
                found.early = AfterHello(patience=None)
            self._open[ctx.session_id] = found
            ctx.commit(MARK, found.mark)
        return found

    async def wait_for_mark(self, ctx: sf.Context) -> None:
        """The runtime shows the mark a moment after it was set. Only then can it be asked for."""
        connection = self._open[ctx.session_id]
        for _ in range(int(MARK_SECONDS / MARK_LOOK)):
            if ctx.get(MARK) == connection.mark:
                break
            await asyncio.sleep(MARK_LOOK)
        connection.marked = True

    def hello(self, ctx: sf.Context, connection: _Connection, hello: m.Hello) -> None:
        """Starts afresh, or continues the session whose connection was lost."""
        before = self._still_open(hello.resume) if hello.resume else None
        if not self._guests.may_stay(ctx.session_id, instead_of=before):
            log.warning("ended a session, because there was no place for it")
            return
        earlier = self._take(hello.resume) if hello.resume else None
        if earlier is not None:
            connection.live = earlier
            earlier.reconnected(_SdkRuntime(ctx, self.jobs), hello)
        else:
            connection.live.adopt_epoch(hello.epoch)
        if isinstance(connection.live, ThinSession):
            connection.live.takes(untargeted_type=hello.untargeted_type)
        connection.token = secrets.token_urlsafe(24)
        ready = m.ready_message(
            connection.live.epoch, connection.token, earlier is not None,
            voice=self._voice(), rate=newer.RATE, hosted=self._hosted, runtime=newer.runtime().told(),
            revisions=self._told,
        )  # fmt: skip
        connection.live.runtime.publish(m.READY, ready)
        connection.voice = ready["voice"]

    def tell_voice(self, session_id: str) -> None:
        """Tells the device if the server can hear people again, or no longer."""
        connection, voice = self._open.get(session_id), self._voice()
        if connection is None or connection.voice in (None, voice):
            return
        connection.voice = voice
        connection.live.runtime.publish(m.VOICE, m.voice_message(connection.live.epoch, voice))

    def _still_open(self, token: str) -> str | None:
        """The name of the open session that a device calls its own."""
        for name, connection in self._open.items():
            if connection.token is not None and secrets.compare_digest(
                connection.token.encode(), token.encode()
            ):
                return name
        return None

    def _take(self, token: str) -> Session | None:
        if token in self._lost:
            live, timer = self._lost.pop(token)
            timer.cancel()
            return live
        # The new connection can be faster than the news that the old one is gone.
        name = self._still_open(token)
        if name is None:
            return None
        connection = self._open[name]
        connection.token = None
        live = connection.live
        connection.assembler.close()  # its pictures are from before the new connection
        connection.assembler = Assembler()
        live.disconnected()
        connection.live = self._session(live.runtime)
        return live

    def ended(self, session_id: str) -> None:
        """The runtime ended a session. It is kept for a while only if the device can ask for it."""
        connection = self._open.pop(session_id, None)
        if connection is None:
            return
        connection.assembler.close()
        connection.live.disconnected()
        log.info("session ended: %s. %s", connection.live.speeds(), dict(connection.live.counters))
        log.info("session waited: %s", connection.live.waits())
        if connection.token is None:
            return
        while len(self._lost) >= KEEP_SESSIONS:
            _, timer = self._lost.pop(next(iter(self._lost)))
            timer.cancel()
        token = connection.token
        timer = asyncio.get_running_loop().call_later(KEEP_SECONDS, self._lost.pop, token, None)
        self._lost[token] = (connection.live, timer)


def _control(connection: _Connection, version: int, value: Any) -> None:
    control = m.parse_control(value)
    if control.event in ("takeover", "resume") and not (
        connection.newest.setdefault("who uses it", Newest()).is_new(version)
    ):
        return  # it came after one that followed it. Only the last one says who uses the computer
    if control.event == "clear_memory":
        connection.token = None  # what is forgotten cannot be continued
    connection.live.control(control)


def _handlers(connection: _Connection) -> dict[str, Callable[[Any], None]]:
    """What to do with each message that must be handled in order, but for the controls."""

    def live() -> Session:
        return connection.live  # a resumed session takes the place of a new one

    return {
        m.RESULT_TRACK: lambda v: live().result(m.parse_result(v)),
        m.TYPED_TRACK: lambda v: live().typed(m.parse_typed(v)),
        m.WORDS_TRACK: lambda v: live().heard(m.parse_words(v)),
        m.VIEW_TRACK: lambda v: live().view(m.parse_view(v)),
        m.NAMES_TRACK: lambda v: live().controls(m.parse_names(v)),
        m.INSTRUCTIONS_TRACK: lambda v: live().instructions(m.parse_instructions(v)),
        m.SCREEN_INFO_TRACK: lambda v: live().screen_info(m.parse_screen(v)),
        m.DETAIL_TRACK: lambda v: live().detail(m.parse_detail(v)),
    }


#: Each message on these says something of its own, however late it comes.
LATE_COUNTS = frozenset({m.RESULT_TRACK, m.TYPED_TRACK, m.NAMES_TRACK, m.DETAIL_TRACK})


def _in_order(connection: _Connection, track: str) -> InOrder | None:
    """Handles the messages of one track in order. ``None`` if nobody knows this track."""
    if track == m.CONTROL_TRACK:
        # Each one says something of its own, so a late one is not thrown away.
        return InOrder(lambda c: _safely(connection, partial(_control, connection, c.version), c), late=True)
    handle = _handlers(connection).get(track)
    if handle is None:
        return None
    # The others are worth nothing once a newer one came.
    return InOrder(partial(_safely, connection, handle), late=track in LATE_COUNTS)


def build_agent(
    model: ActionModel,
    *,
    check_model: ActionModel | None = None,
    speech: SpeechSource | None = None,
    options: Options | None = None,
    hosted: str | None = None,
    served: revisions.Served | None = None,
    check_served: revisions.Served | None = None,
    thin: bool = False,
    reviewer: Reviewers | None = None,
    minds: MindsOf | None = None,
) -> MaximusAgent:
    """The agent that ``semafore`` serves. ``hosted`` names the service that gets the pictures, if any.

    ``served`` and ``check_served`` say who serves the two models, for whoever asks which revisions run.
    ``thin`` takes the loop in ``thin/``, and ``reviewer`` makes what tells there whether it is finished.
    ``minds`` makes what thinks there about a hard step, and says for whom words were.
    """
    guests = Guests()
    newer.runtime().tell()
    running = revisions.here(
        served or revisions.of_model(model),
        (check_served or revisions.of_model(check_model)) if check_model is not None else None,
        revisions.of_speech(speech),
    )
    running.tell()
    checker = Checker(check_model) if check_model is not None else None
    if speech is not None and not speech.live:
        # Without words while the person speaks, a long sentence must not be taken for a noise.
        options = replace(options or Options(), no_words=60.0)
    connections = Connections(
        model, checker, options, guests, voice=lambda: speech is not None and speech.works, hosted=hosted,
        told=running.told(), thin=thin, reviewer=reviewer, minds=minds,
    )  # fmt: skip

    def heard(ctx: sf.Context, part: Part) -> None:
        try:
            connection = connections.get(ctx)
        except RuntimeError:
            return  # the end of speech that the end of its session cut off
        if connection is not None:
            connection.early.run(lambda: connection.live.spoken(part))

    def began(session_id: str, number: int, ago: float) -> bool:
        connection = connections.find(session_id)
        if connection is not None:
            connection.early.run(lambda: connection.live.sound_began(session_id, number, ago=ago))
        return guests.knows(session_id)

    extra = {**newer.picture_options(), **(speech.options(heard, began) if speech is not None else {})}
    agent = MaximusAgent("maximus", PythonModel(_NoChat()), **extra)
    agent.guests = guests
    agent.revisions = running
    agent.is_open = connections.is_open

    async def work(ctx: sf.TaskContext, turn: int) -> None:
        if found := connections.find(ctx.session_id):
            await found.live.work(turn, ctx.publish)

    async def check(ctx: sf.TaskContext, turn: int) -> None:
        if found := connections.find(ctx.session_id):
            await found.live.check(turn, ctx.publish)

    async def tidy(ctx: sf.TaskContext) -> None:
        if found := connections.find(ctx.session_id):
            await found.live.tidy()

    async def watch(ctx: sf.TaskContext) -> None:
        # The runtime does not say when a session ends, but it cancels the session's tasks.
        try:
            await connections.wait_for_mark(ctx)
            while True:
                await asyncio.sleep(VOICE_LOOK)
                connections.tell_voice(ctx.session_id)
        finally:
            connections.ended(ctx.session_id)

    connections.jobs = {"work": work, "check": check, "tidy": tidy, "watch": watch}

    @newer.on(agent, "obs.maximus.*", keep="all")
    async def on_message(ctx: sf.Context, change: sf.Change) -> None:
        connection = connections.get(ctx)
        track = change.key.removeprefix("obs.")
        if connection is None:
            if track == m.HELLO_TRACK:
                log.warning("did not answer a session that did not come through the door")
            return
        if track == m.HELLO_TRACK:
            _safely(connection, lambda v: connections.hello(ctx, connection, m.parse_hello(v)), change)
            if guests.has_place(ctx.session_id):
                connection.early.open()
            return
        connection.early.run(partial(in_turn, connection, track, change))

    def in_turn(connection: _Connection, track: str, change: sf.Change) -> None:
        if track == m.POINTER_TRACK:
            if connection.newest.setdefault(track, Newest()).is_new(change.version):
                _safely(connection, partial(_point, connection.live), change)
            return
        if track == m.CONTROL_TRACK:
            _safely(connection, partial(_stop_now, connection.live), change)
        if track not in connection.tracks:
            handled = _in_order(connection, track)
            if handled is None:
                connection.refused += 1
                return
            connection.tracks[track] = handled
        connection.tracks[track].put(change.version, change)

    @newer.on(agent, f"obs.{m.SCREEN_TRACK}", keep="all")
    async def on_picture(ctx: sf.Context, change: sf.Change) -> None:
        connection = connections.get(ctx)
        if connection is None:
            return
        image = newer.whole_picture(ctx, m.SCREEN_TRACK)
        picture = newer.picture_in_parts(ctx, m.SCREEN_TRACK) if image is None else None
        found = image or picture
        if found is None or not connection.newest.setdefault(m.SCREEN_TRACK, Newest()).is_new(found.seq):
            return
        if image is not None:
            frame = Frame(image.seq, image.captured_at_ms, 1, image.media_type, image.data)
            connection.early.run(lambda: connection.live.picture(frame))
        else:
            connection.early.run(lambda: connection.assembler.take(picture, connection.live))

    if speech is not None:
        speech.attach(agent, heard, began)
    return agent


def _stop_now(live: Session, value: Any) -> None:
    """Stop does not wait for its place in the order. Its ``epoch`` makes a second look harmless."""
    control = m.parse_control(value)
    if control.event == "stop":
        live.control(control)


def _safely(connection: _Connection, handle: Callable[[Any], None], change: sf.Change) -> None:
    try:
        handle(change.observation)
    except m.BadMessage as bad:
        connection.refused += 1
        log.warning("refused %s: %s", change.key, bad)


def _point(live: Session, value: Any) -> None:
    live.pointer(m.parse_pointer(value))
