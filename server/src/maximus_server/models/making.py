"""Makes the client for a model from its file."""

from __future__ import annotations

import math
from dataclasses import replace

import httpx

from ..runtime import Options
from ..settings import Hosted
from ..spending import Limits, Spending
from .hosted import HostedModel, Service, Times
from .openrouter import rules_from
from .places import InPixels, InPixelsHeld
from .profile import PIXELS, Profile
from .vllm import VllmModel


def model_from(
    profile: Profile,
    name: str,
    base_url: str,
    *,
    api_key: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> VllmModel | InPixelsHeld:
    """A model that is asked as its profile says, and that gives places in thousandths."""
    model = VllmModel(name, base_url, api_key=api_key, profile=profile, transport=transport)
    return InPixelsHeld(model) if profile.places == PIXELS else model


def sparing(options: Options) -> Options:
    """The same options for a model that is paid for each question.

    While somebody waits for something on a screen that always changes, it is asked again and again.
    """
    return replace(options, watch_often=10.0, watch_seldom=30.0)


class HostedInPixels(InPixels):
    """A hosted model that gives places in pixels."""

    def __init__(self, model: HostedModel) -> None:
        super().__init__(model)
        self.hosted = model

    def for_session(self) -> HostedInPixels:
        """See :class:`~maximus_server.models.PerSession`."""
        return HostedInPixels(self.hosted.for_session())

    def for_checks(self) -> HostedInPixels:
        """See :class:`~maximus_server.models.PerSession`."""
        return HostedInPixels(self.hosted.for_checks())

    def for_reviews(self, thinking: str) -> HostedModel:
        """See :class:`~maximus_server.models.ForReviews`. A review has no places, so nothing is converted."""
        return self.hosted.for_reviews(thinking)

    def for_thinking(self, thinking: str) -> HostedInPixels:
        """See :class:`~maximus_server.models.ForThinking`. A step has places, so they are converted."""
        return HostedInPixels(self.hosted.for_thinking(thinking))

    async def check(self) -> None:
        """See :meth:`~maximus_server.models.hosted.Service.check`."""
        await self.hosted.check()

    async def close(self) -> None:
        """Closes the connections."""
        await self.hosted.close()


def hosted_from(
    profile: Profile,
    hosted: Hosted,
    url: str,
    key: str,
    *,
    reads_ahead: bool = False,
    times: Times | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> HostedModel | HostedInPixels:
    """The same model at a hosted service, within its limits. Options of vLLM are not sent there."""
    in_all = math.inf if hosted.usd_in_all is None else hosted.usd_in_all
    spending = Spending(Limits(hosted.usd_per_day, hosted.usd_per_session, in_all), hosted.spent_file)
    # The key may be used for other things too. With a file, this server knows by itself what it has spent.
    forgets = spending if hosted.spent_file is None else None
    rules = rules_from(profile, hosted)
    needed = hosted.key_needs_limit
    service = Service(
        url, key, rules, times=times, transport=transport, counted_by=forgets, needs_limit=needed
    )
    model = HostedModel(service, spending, reads_ahead=reads_ahead)
    return HostedInPixels(model) if profile.places == PIXELS else model
