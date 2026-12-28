"""Puts the parts together: the models, the live server behind the front, and an orderly end."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
import signal
from collections.abc import AsyncIterator, Callable, Coroutine, Iterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import semafore as sf

from maximus_server.app import MaximusAgent, build_agent
from maximus_server.conversation import Conversation
from maximus_server.demo import demo_model
from maximus_server.models import ActionModel, ModelError
from maximus_server.models.hosted import HostedModel
from maximus_server.models.making import HostedInPixels, hosted_from, sparing
from maximus_server.revisions import Served, served
from maximus_server.runtime import Options
from maximus_server.settings import BadSettings
from maximus_server.speech import SpeechSource

from .config import DEMO, Hosting
from .engines import Engine, EngineGone
from .entry import Entry, GrantEntry, SemaforeEntry, TokenEntry
from .front import HEAD_BYTES, Front
from .meter import Meter
from .shared import Places, SharedModel, salted
from .stopping import Grace, stop

log = logging.getLogger("maximus.hosting")


def entry_for(hosting: Hosting) -> Entry:
    """Who may open a session here."""
    if hosting.token is not None:
        return TokenEntry(hosting.token)
    return GrantEntry(hosting.grant_key) if hosting.grant_key is not None else SemaforeEntry()


def speech_from(name: str | None, engines: Mapping[str, Engine]) -> SpeechSource | None:
    """Calls the ``module:function`` that makes the source of words. It is told where its engine listens."""
    if name is None:
        return None
    module, _, function = name.partition(":")
    try:
        make = getattr(importlib.import_module(module), function)
    except (ImportError, AttributeError, ValueError):
        raise BadSettings("MAXIMUS_SPEECH must name a function, as module:function") from None
    beside = engines.get("speech")
    source: SpeechSource = make(beside.url if beside else None, beside.key if beside else None)
    return source


@contextlib.contextmanager
def phase(name: str) -> Iterator[None]:
    """Tells the platform which part of the start takes how long."""
    print(f"SEMAPHORE_PHASE {name} start", flush=True)
    try:
        yield
    finally:
        print(f"SEMAPHORE_PHASE {name} end", flush=True)


def _options(hosting: Hosting) -> Options:
    options = Options(
        # At a service, every picture that is read ahead would be paid for.
        read_ahead=hosting.service is None or hosting.service.reads_ahead,
        ask_about_intent=hosting.ask_about_intent,
    )
    return options if hosting.service is None else sparing(options)


async def run(
    hosting: Hosting,
    env: Mapping[str, str],
    stopped: asyncio.Event,
    *,
    ready: Callable[[int], None] | None = None,
) -> None:
    """Serves until ``stopped`` is set or a part fails. ``ready`` is told the port once sessions can begin."""
    engines = {command.name: Engine(command, env) for command in hosting.engines}
    made = _model(hosting, engines)
    model = SharedModel(made)
    places = Places(hosting.places, slow=hosting.slow, model=model)
    agent = build_agent(
        model,
        speech=speech_from(hosting.speech, engines),
        options=_options(hosting),
        hosted=hosting.service.pictures_go_to if hosting.service is not None else None,
        served=_served(hosting, made, engines),
    )
    try:
        async with _live(agent) as (inside, serving):
            entry = entry_for(hosting)
            meter = Meter(getattr(agent, "is_open", None))
            front = Front(entry, places, agent.guests, meter, port=inside, idle=hosting.idle, rest=hosting.rest)
            outside = await asyncio.start_server(front.answer, hosting.host, hosting.port, limit=HEAD_BYTES)
            # Behind a gateway nobody can ask us, so the report goes to the output.
            metering = asyncio.create_task(meter.run(front.make_room, tell=entry.behind_gateway))
            grace = Grace(1.0)  # when a part has failed, there is nothing to wait for
            try:
                if await _until(stopped, serving, _start(engines, made, hosting.ready)):
                    front.serving = True
                    log.info("ready for %d sessions", hosting.places)
                    if ready is not None:
                        ready(outside.sockets[0].getsockname()[1])
                    await _until(stopped, serving, _watch(engines, metering))
                grace = Grace(hosting.stop)
            finally:
                await stop(front, model, grace)
                metering.cancel()
                if entry.behind_gateway:
                    meter.tell()
                outside.close()
    finally:
        if isinstance(made, HostedModel | HostedInPixels):
            await made.close()
        await asyncio.gather(*(engine.stop(0.4) for engine in engines.values()))


async def _until(stopped: asyncio.Event, serving: asyncio.Task[None], job: Coroutine[Any, Any, None]) -> bool:
    """Does the job. Returns ``False`` if the server was asked to stop first, and raises if a part failed."""
    doing, asked = asyncio.create_task(job), asyncio.create_task(stopped.wait())
    try:
        await asyncio.wait((doing, asked, serving), return_when=asyncio.FIRST_COMPLETED)
        if asked.done():
            return False
        await (doing if doing.done() else serving)
        if serving.done():
            raise RuntimeError("the live server ended")
        return True
    finally:
        doing.cancel()
        asked.cancel()
        await asyncio.gather(doing, asked, return_exceptions=True)


def _model(hosting: Hosting, engines: Mapping[str, Engine]) -> ActionModel:
    if hosting.model == DEMO:
        return demo_model()
    if (service := hosting.service) is not None:
        log.info("pictures of the screen go to a hosted service: %s", service.hosted.service)
        return hosted_from(hosting.profile, service.hosted, service.url, service.key, reads_ahead=service.reads_ahead)
    vision = engines["vision"]
    return salted(hosting.profile, hosting.model, f"{vision.url}/v1", api_key=vision.key)


def _served(hosting: Hosting, model: ActionModel, engines: Mapping[str, Engine]) -> Served:
    """Who serves the model, for whoever asks which revisions run. Of an address, only the name of the host."""
    if (service := hosting.service) is not None:
        asked = model.hosted if isinstance(model, HostedInPixels) else model
        rules = asked.service.rules if isinstance(asked, HostedModel) else None
        name = rules.model if rules is not None else hosting.model
        return served(name, "", service=service.hosted.service, providers=rules.providers if rules else ())
    if hosting.model == DEMO:
        return Served(DEMO, "a stand-in, no model")
    return served(hosting.model, engines["vision"].url)


async def _start(engines: Mapping[str, Engine], model: ActionModel, seconds: float) -> None:
    """Loads the models, and has one answer a question: the first is slower than all that follow."""
    with phase("engines"):
        async with asyncio.TaskGroup() as together:
            for engine in engines.values():
                together.create_task(engine.start(seconds))
    if isinstance(model, HostedModel | HostedInPixels):
        with phase("service"):
            await _look_at_service(model)
        return
    with phase("first_answer"):
        try:
            await model.warm(Conversation().add("user", "hello"))
        except ModelError as error:
            raise EngineGone(f"the model does not answer: {error}") from None


async def _look_at_service(model: HostedModel | HostedInPixels) -> None:
    """Whether the key and the prices are good. Nothing is asked before a person asks something."""
    try:
        await model.check()
    except ModelError as error:
        if not error.again:
            raise EngineGone(error.tell or str(error)) from None
        log.warning("the model service does not answer yet: %s", error)


async def _watch(engines: Mapping[str, Engine], metering: asyncio.Task[None]) -> None:
    async with asyncio.TaskGroup() as together:
        for engine in engines.values():
            together.create_task(engine.watch())
        together.create_task(_forever(metering))


async def _forever(task: asyncio.Task[None]) -> None:
    await asyncio.wait((task,))
    raise RuntimeError("the clock for open requests has stopped")


@asynccontextmanager
async def _live(agent: MaximusAgent) -> AsyncIterator[tuple[int, asyncio.Task[None]]]:
    """The live server, where only this computer can reach it, and only through the front."""
    agent.guests.only_through_the_door()
    port: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    serving = asyncio.create_task(sf.serve(agent, host="127.0.0.1", port=0, ready=lambda s: port.set_result(s.port)))
    try:
        await asyncio.wait((port, serving), return_when=asyncio.FIRST_COMPLETED)
        if serving.done():
            await serving  # says why it could not start
            raise RuntimeError("the live server ended at once")
        yield port.result(), serving
    finally:
        serving.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await serving


def listen_for_the_end(stopped: asyncio.Event) -> None:
    """A platform sends SIGTERM, and a person at a keyboard SIGINT."""
    loop = asyncio.get_running_loop()
    for number in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(number, stopped.set)
