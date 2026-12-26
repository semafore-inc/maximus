"""How OpenRouter wants to be asked, what it charges, and what its refusals mean.

Each question goes to one provider, or to nobody. That provider may keep nothing and learn nothing from it.
The service refuses a question for which it cannot promise that.
"""

from __future__ import annotations

import math
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ..controls import Controls
from ..conversation import Conversation, Picture
from ..settings import MOST_USD, THINKING, BadSettings, Hosted
from . import ModelError
from .profile import Profile

#: More room for an answer if a model thinks and its file does not say how much.
THINK_TOKENS = 4000
#: Tokens. No model should count more for a picture of ours. Only for the limits.
PICTURE_MOST = 6000
#: The same for what the service puts around the messages, for each question and for each message.
AROUND, AROUND_EACH = 500, 20
#: Longer than this, nobody waits for a next try.
MOST_REST_S = 20.0
#: These say no before a model has done anything. After any other fault, the question may have been charged.
FREE = frozenset({400, 401, 402, 403, 404, 413, 422, 429, 503, 529})
_KIND = re.compile(r"[a-z_]{1,40}")

BUSY = "The model service has too much to do right now. Please try again in a minute."
_FINAL: Mapping[int, str] = {
    401: "The model service does not accept the key. Please check it.",
    402: "The account at the model service has no money left, or its key has reached its limit.",
    403: "The model service does not allow this question. Please check the key and the account there.",
    404: "Nobody at the model service runs this model and promises to keep nothing. So it was not asked.",
}


class Fault(ModelError):
    """A fault of the provider that was asked. Another one may do better.

    ``lasts`` if this one stays unfit.
    """

    def __init__(self, why: str, *, tell: str = "", again: bool = True, after: float = 0.0,
                 lasts: bool = False) -> None:  # fmt: skip
        super().__init__(why, tell=tell, again=again, after=after)
        self.lasts = lasts


@dataclass(frozen=True)
class Rules:
    """How this model is asked, always."""

    model: str
    providers: tuple[str, ...]  #: The first choice first.
    thinking: str
    think_tokens: int = 0
    temperature: float = 0

    def body(self, max_tokens: int, provider: str) -> dict[str, Any]:
        """The question without its messages. It has only fields of the service, and none of vLLM."""
        return {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": self.temperature,
            "stream": True,
            "reasoning": {"effort": self.thinking},
            "provider": {
                "only": [provider],
                "allow_fallbacks": False,
                "require_parameters": True,
                "data_collection": "deny",
                "zdr": True,
            },
        }


def rules_from(profile: Profile, hosted: Hosted) -> Rules:
    """The settings first, and then what the model's file says about the service it was tested at."""
    tested = profile.tested_with
    model = hosted.model or tested.get("model")
    providers = hosted.providers or profile.providers or tuple(filter(None, (tested.get("provider"),)))
    thinking = hosted.thinking or tested.get("thinking")
    if not model or not providers or not thinking:
        raise BadSettings(
            "the model's file does not say where it was tested, so set MAXIMUS_MODEL, MAXIMUS_MODEL_PROVIDER "
            "and MAXIMUS_MODEL_THINKING"
        )
    if thinking not in THINKING:
        raise BadSettings(f"the model's file must name one of these for thinking: {', '.join(THINKING)}")
    if not re.fullmatch(r"\w[\w.:-]*/\w[\w.:-]*", model):  # it becomes part of an address
        raise BadSettings("the name of the model at the service must look like maker/model")
    if len(set(providers)) < len(providers) or not all(re.fullmatch(r"\w[\w./-]*", p) for p in providers):
        raise BadSettings(
            "the providers must be names such as maker/fp8, each only once, with commas between"
        )
    room = 0 if thinking == "none" else profile.think_tokens or THINK_TOKENS
    return Rules(model, providers, thinking, room, profile.temperature)


@dataclass(frozen=True)
class Offer:
    """What one provider takes for this model."""

    provider: str
    named: str | None  #: How answers name this provider.
    prices: Mapping[str, float]  #: USD for one token, one picture or one question.

    @property
    def is_free(self) -> bool:
        """Whether the service asks for nothing at all."""
        return not any(self.prices.values())

    def most(self, conversation: Conversation, max_tokens: int) -> float:
        """The most that a question can cost."""
        price = self.prices
        pictures = sum(isinstance(part, Picture) for m in conversation.messages for part in m.parts)
        return (
            most_read(conversation) * max(price["prompt"], price.get("input_cache_write", 0))
            + max_tokens * max(price["completion"], price.get("internal_reasoning", 0))
            + price.get("request", 0)
            + pictures * price.get("image", 0)
        )

    def cost_in(self, usage: Mapping[str, Any], *, name: str = "cost") -> float | None:
        """What a question did cost. Nothing at all is no answer to that, if there is a price."""
        cost = cost_in(usage, name=name)
        return None if cost == 0 and not self.is_free else cost


def most_read(conversation: Conversation) -> int:
    """The most tokens that a model can count for a question."""
    tokens = AROUND
    for message in conversation.messages:
        tokens += AROUND_EACH
        for part in message.parts:
            if isinstance(part, Picture):
                tokens += PICTURE_MOST
            else:  # a token has at least one byte
                text = part.text if isinstance(part, Controls) else part
                tokens += len(text.encode("utf-8", "replace"))
    return tokens


def offers_from(content: object, rules: Rules) -> dict[str, Offer]:
    """Finds the chosen providers in the service's list for this model. At least one, or it is an error."""
    try:
        listed = content["data"]["endpoints"]  # type: ignore[index]
        found = {p: [_offer(p, one) for one in listed if _is_of(one["tag"], p)] for p in rules.providers}
    except (KeyError, TypeError, AttributeError):
        raise ModelError("the service sent something unreadable") from None
    if not any(found.values()):
        raise ModelError(
            f"{' and '.join(rules.providers)} do not offer {rules.model} any more",
            tell="The provider of the model does not offer it any more.",
            again=False,
        )
    offers = {p: _dearest(all_of) for p, all_of in found.items() if all_of}
    priced = {p: offer for p, offer in offers.items() if {"prompt", "completion"} <= offer.prices.keys()}
    if not priced:
        raise ModelError(
            "the service does not say what the model costs, so no limit can be kept", again=False
        )
    return priced


def _is_of(tag: str, provider: str) -> bool:
    """A name without a kind, such as ``maker``, stands for all kinds that this provider runs."""
    return tag == provider or ("/" not in provider and tag.startswith(f"{provider}/"))


def _offer(provider: str, one: Mapping[str, Any]) -> Offer:
    prices = {name: amount for name, text in one["pricing"].items() if (amount := _amount(text)) is not None}
    named = one.get("provider_name")
    return Offer(provider, named if isinstance(named, str) else None, prices)


def _dearest(offers: Sequence[Offer]) -> Offer:
    """The highest of each price, because nobody knows which kind answers. All must name the needed ones."""
    needed = all({"prompt", "completion"} <= offer.prices.keys() for offer in offers)
    names = {name for offer in offers for name in offer.prices}
    prices = {name: max(offer.prices.get(name, 0.0) for offer in offers) for name in names}
    return replace(offers[0], prices=prices if needed else {})


def _amount(value: object) -> float | None:
    try:
        amount = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return amount if 0 <= amount < math.inf and not isinstance(value, bool) else None


def cost_in(usage: Mapping[str, Any], *, name: str = "cost") -> float | None:
    """What a question did cost, or ``None`` if nobody says or it makes no sense."""
    cost = _amount(usage.get(name))
    if cost is None or cost > MOST_USD:
        return None
    if not usage.get("is_byok"):
        return cost
    # With a key of the provider's own, the service names only its fee as the cost.
    details = usage.get("cost_details")
    own = _amount((details if isinstance(details, Mapping) else usage).get("upstream_inference_cost"))
    return None if own is None or own > MOST_USD else cost + own


def spent_today(key: Mapping[str, Any]) -> float:
    """What the service has counted for this key since midnight, UTC, also on other servers."""
    return sum(_amount(key.get(name)) or 0.0 for name in ("usage_daily", "byok_usage_daily"))


def refusal(status: int, headers: Mapping[str, str], content: object) -> ModelError:
    """What an error of the service means. Its own words are left out: they can repeat the question."""
    why = f"the model service answered {status}{_kind(content)}"
    rest = _amount(headers.get("retry-after"))
    if status == 404:
        return Fault(why, tell=_FINAL[status], again=False, lasts=True)
    if status in _FINAL and not (status == 402 and rest is not None):
        return ModelError(why, tell=_FINAL[status], again=False)
    tell = BUSY if status in (402, 429, 503, 529) else ""
    if rest is not None and rest > MOST_REST_S:
        return Fault(why, tell=BUSY, again=False)
    # Without a time, not everybody comes back at once.
    after = rest if rest is not None else random.uniform(1.0, 2.5)  # noqa: S311
    return Fault(why, tell=tell, after=after, lasts=status in (400, 422))


def _kind(content: object) -> str:
    """The service's name for the kind of error, if it is one word and nothing else."""
    try:
        kind = content["error"]["metadata"]["error_type"]  # type: ignore[index]
    except (KeyError, TypeError, IndexError):
        return ""
    return f" ({kind})" if isinstance(kind, str) and _KIND.fullmatch(kind) else ""
