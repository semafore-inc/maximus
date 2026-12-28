"""``maximus-server``: runs the live server."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import replace
from functools import partial

from . import door, text_log
from .app import MaximusAgent, build_agent
from .demo import demo_model
from .models import ModelError
from .models.hosted import HostedModel
from .models.making import HostedInPixels, hosted_from, model_from, sparing
from .models.places import InPixelsHeld
from .models.profile import DEFAULT, read_profile
from .models.vllm import VllmModel
from .newer import NeedsNewerSemafore
from .recognisers import recogniser_from
from .recognisers.beside import Beside
from .revisions import Served, served
from .runtime import QUICK_LOOKS, Options
from .settings import BadSettings, Door, Hosted, Settings, SpeechSettings, is_only_here
from .speech import LiveSpeech, SpeechSource, transcriber_of
from .thin.minds import minds_from
from .thin.review import reviewer_from

PORT = 8765
log = logging.getLogger("maximus")


def speech_from(settings: SpeechSettings | None) -> SpeechSource | None:
    """The source of words for the microphone. Without one, the app is told that people can only type."""
    if settings is None:
        log.info("no speech recogniser is set, so people can only type. MAXIMUS_SPEECH_URL sets one")
        return None
    recogniser = recogniser_from(settings)  # first, because it finds mistakes in the settings
    beside = None
    if settings.program is not None:
        beside = Beside(settings.program)
        recogniser = recogniser_from(replace(settings, beside=beside))
    if settings.is_open_to_others:
        log.warning("MAXIMUS_SPEECH_URL has no encryption, so others on the way can hear what people say")
    try:
        works = (lambda: beside.trouble is None) if beside is not None else (lambda: True)
        return LiveSpeech(transcriber_of(recogniser), works=works)
    except NeedsNewerSemafore as older:
        log.warning("the speech recogniser is not used, so people can only type: %s", older)
        if beside is not None:
            beside.close()
        return None


def action_model(settings: Settings) -> VllmModel | InPixelsHeld | HostedModel | HostedInPixels:
    """The model for these settings: on a machine of our own, or at a service."""
    profile = read_profile(settings.model_file) if settings.model_file else DEFAULT
    if settings.hosted is None:
        return model_from(profile, settings.model, settings.model_url, api_key=settings.model_key)
    key = settings.model_key or ""
    return hosted_from(profile, settings.hosted, settings.model_url, key, reads_ahead=settings.read_ahead)


def _ask(what: str) -> str:
    """One line of the input. In a terminal, nothing is shown."""
    try:
        return (getpass.getpass(what) if sys.stdin.isatty() else sys.stdin.readline()).strip()
    except EOFError:  # Control+D
        return ""


def _with_token(env: Mapping[str, str]) -> Mapping[str, str]:
    """Asks for the token of the connections, because other programs can read an environment."""
    token = _ask("The token that each connection has to bring (nothing is shown while you paste it): ")
    if not token:
        raise BadSettings("no token came")  # never open to everybody because of a mistake
    return {**env, "MAXIMUS_TOKEN": token}


def _with_key(env: Mapping[str, str]) -> Mapping[str, str]:
    """Asks for the key of the model server, unless it is set. So no list of programs shows it."""
    if any(env.get(f"MAXIMUS_MODEL_KEY{end}", "").strip() for end in ("", "_FILE")):
        return env
    key = _ask("The key of the service (nothing is shown while you paste it): ")
    return {**env, "MAXIMUS_MODEL_KEY": key}


def _tell_about(hosted: Hosted, model: HostedModel | HostedInPixels) -> None:
    """Who gets the pictures, and what may be spent."""
    asked = model.hosted if isinstance(model, HostedInPixels) else model
    limits = f"{hosted.usd_per_day:g} USD a day, {hosted.usd_per_session:g} a session"
    if hosted.usd_in_all is not None:
        limits += f", {hosted.usd_in_all:g} in all, of which {asked.spending.in_all:.4f} are spent"
    log.warning("pictures of the screen go to a hosted service: %s", hosted.service)
    log.info("asked there: %s. Limits: %s", ", then ".join(asked.service.rules.providers), limits)


async def _look_at_service(settings: Settings) -> None:
    """Before the start: whether the key is good, and what the model costs. Asks no question."""
    model = action_model(settings)
    if settings.hosted is None or not isinstance(model, HostedModel | HostedInPixels):
        return
    _tell_about(settings.hosted, model)
    try:
        await model.check()
    except ModelError as error:
        if not error.again:
            raise BadSettings(error.tell or str(error)) from None
        log.warning("the model service does not answer yet: %s", error)
    finally:
        await model.close()


def _served(settings: Settings, model: object) -> Served:
    """Who serves the action model, for whoever asks which revisions run."""
    if settings.hosted is None:
        return served(settings.model, settings.model_url)
    asked = model.hosted if isinstance(model, HostedInPixels) else model
    rules = asked.service.rules if isinstance(asked, HostedModel) else None
    name = rules.model if rules is not None else settings.model
    return served(name, "", service=settings.hosted.service, providers=rules.providers if rules else ())


def agent_from(settings: Settings, speech: SpeechSource | None = None) -> MaximusAgent:
    """The agent for these settings."""
    model = action_model(settings)
    check = None
    check_served = None
    if settings.check_model and settings.check_model_url:
        special = read_profile(settings.check_model_file) if settings.check_model_file else DEFAULT
        check = model_from(
            special, settings.check_model, settings.check_model_url, api_key=settings.check_model_key
        )
        check_served = served(settings.check_model, settings.check_model_url)
    options = Options(
        read_ahead=settings.read_ahead,
        watch=settings.watch_minutes * 60.0,
        watch_quick=QUICK_LOOKS,
        ask_about_intent=settings.ask_about_intent,
    )
    if settings.hosted is not None:
        options = sparing(options)
    return build_agent(
        model, check_model=check, speech=speech, options=options, hosted=settings.pictures_go_to,
        served=_served(settings, model), check_served=check_served, thin=settings.thin,
        reviewer=partial(reviewer_from, settings), minds=partial(minds_from, settings),
    )  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(prog="maximus-server", description=__doc__)
    parser.add_argument("--demo", action="store_true", help="use a stand-in instead of a model")
    parser.add_argument("--host", help="default: SEMAFORE_HOST, or 127.0.0.1")
    parser.add_argument("--port", type=int, help="default: PORT, or 8765")
    parser.add_argument("--ask-for-token", action="store_true", help="ask for the token of the connections")
    parser.add_argument("--ask-for-key", action="store_true", help="ask for the key of the model server")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    text_log.warn_if_on()
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        host = args.host or os.environ.get("SEMAFORE_HOST", "").strip() or "127.0.0.1"
        port = args.port if args.port is not None else _port(os.environ.get("PORT", ""))
        entry = Door.from_env(_with_token(os.environ) if args.ask_for_token else os.environ)
        door.check(host, entry)
        env = _with_key(os.environ) if args.ask_for_key else os.environ
        settings = None if args.demo else Settings.from_env(env)
        speech = speech_from(SpeechSettings.from_env(os.environ))
        agent = agent_from(settings, speech) if settings else build_agent(demo_model(), speech=speech)
        if settings is not None and settings.hosted is not None:
            asyncio.run(_look_at_service(settings))
    except BadSettings as bad:
        print(f"maximus-server: {bad}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # instead of a key
        return 130
    if entry.allow_everyone and not is_only_here(host):
        log.warning("everybody who can reach this server can use it")
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(door.serve(agent, host, port, entry))
    return 0


def _port(text: str) -> int:
    if not text.strip():
        return PORT
    if not text.strip().isdigit():
        raise BadSettings("PORT must be a number")
    return int(text)


if __name__ == "__main__":
    raise SystemExit(main())
