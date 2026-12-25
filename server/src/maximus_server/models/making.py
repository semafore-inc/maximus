"""Makes the client for a model from its file."""

from __future__ import annotations

import httpx

from .places import InPixelsHeld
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
