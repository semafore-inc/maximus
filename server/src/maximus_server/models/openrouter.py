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
from ..spending import SILENT
from . import ModelError
from .profile import MARKS, SESSION, Profile

#: More room for an answer if a model thinks and its file does not say how much.
THINK_TOKENS = 4000
#: Tokens. No model should count more for a picture of ours. Only for the limits, see :class:`Reads`.
PICTURE_MOST = 6000
#: The same for what the service puts around the messages, for each question and for each message.
AROUND, AROUND_EACH = 500, 20
#: No answer can raise those two above this, so a number that makes no sense locks nobody out.
LEARNED_MOST = 60_000
#: Of the usual price for tokens that a model knows already, if the service does not name one.
KNOWN_SHARE = 0.1
#: Longer than this, nobody waits for a next try.
MOST_REST_S = 20.0
#: These say no before a model has done anything. After any other fault, the question may have been charged.
FREE = frozenset({400, 401, 402, 403, 404, 413, 422, 429, 503, 529})
_KIND = re.compile(r"[a-z_]{1,40}")

#: For a failure without output, until its cost is known. The service promises not to charge for those.
FAILED_USD = 0.0001

BUSY = "The model service has too much to do right now. Please try again in a minute."
_FINAL: Mapping[int, str] = {
    401: "The model service does not accept the key. Please check it.",
    402: "The model account has no credit left. Add credit at your model provider.",
    403: "The model service does not allow this question. Please check the key and the account there.",
    404: "Nobody at the model service runs this model and promises to keep nothing. So it was not asked.",
}


class NoCredit(ModelError):
    """The account is empty. Each new request asks again, so it works once somebody has added credit."""

    def __init__(self, why: str) -> None:
        super().__init__(why, tell=_FINAL[402], again=False)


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
    hints: tuple[str, ...] = ()  #: See :data:`~maximus_server.models.profile.HINTS`.

    @property
    def marked(self) -> bool:
        """Whether a question says up to where it can be remembered."""
        return MARKS in self.hints

    def that_think(self, thinking: str) -> Rules:
        """The same model at the same providers, but it thinks that much. That needs more room for an answer,
        because the service counts thinking as a part of it."""
        room = 0 if thinking == "none" else self.think_tokens or THINK_TOKENS
        return replace(self, thinking=thinking, think_tokens=room)

    def body(self, max_tokens: int, provider: str, session: str = "") -> dict[str, Any]:
        """The question without its messages. It has only fields of the service, and none of vLLM."""
        named = {"session_id": session} if session and SESSION in self.hints else {}
        return {
            **named,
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
    return Rules(model, providers, thinking, room, profile.temperature, profile.hints)


@dataclass(frozen=True)
class Size:
    """How much a question holds, without what it holds."""

    text: int  #: Tokens at most.
    pictures: int

    @classmethod
    def of(cls, conversation: Conversation) -> Size:
        """Counts it."""
        text = pictures = 0
        for message in conversation.messages:
            text += AROUND_EACH
            for part in message.parts:
                if isinstance(part, Picture):
                    pictures += 1
                else:  # a token has at least one byte
                    text += len(
                        (part.text if isinstance(part, Controls) else part).encode("utf-8", "replace")
                    )
        return cls(text, pictures)


@dataclass(frozen=True)
class Reads:
    """How many tokens a model counts at most for what it is sent."""

    picture: int = PICTURE_MOST
    around: int = AROUND

    def most(self, size: Size) -> int:
        """For a whole question."""
        return self.around + size.text + size.pictures * self.picture

    def after(self, size: Size, tokens: int) -> Reads:
        """The same once a question of that size took so many tokens, with some room."""
        if tokens <= self.most(size):
            return self
        if size.pictures:
            each = math.ceil(1.2 * (tokens - self.around - size.text) / size.pictures)
            return replace(self, picture=max(self.picture, min(each, LEARNED_MOST)))
        return replace(
            self, around=max(self.around, min(math.ceil(1.2 * (tokens - size.text)), LEARNED_MOST))
        )


@dataclass(frozen=True)
class Offer:
    """What one provider takes for this model."""

    provider: str
    named: str | None  #: How answers name this provider.
    prices: Mapping[str, float]  #: USD for one token, one picture or one question.

    def most(self, size: Size, max_tokens: int, reads: Reads | None = None) -> float:
        """The most that a question can cost."""
        price = self.prices
        return (
            (reads or Reads()).most(size) * max(price["prompt"], price.get("input_cache_write", 0))
            + max_tokens * max(price["completion"], price.get("internal_reasoning", 0))
            + price.get("request", 0)
            + size.pictures * price.get("image", 0)
        )

    def cost_in(
        self, usage: Mapping[str, Any], most: float, *, name: str = "cost", failed: bool = False
    ) -> float | None:
        """What a question did cost, or ``None`` if nobody can tell.

        Far less than its tokens cost is not believed. Then those count at their price, up to ``most``.
        After a failure it is: the service does not charge for that.
        """
        told = cost_in(usage, name=name)
        if told is None or failed or not any(self.prices.values()):
            return told
        read = _count(usage, "prompt_tokens", "native_tokens_prompt")
        written = _count(usage, "completion_tokens", "native_tokens_completion")
        prompt, completion = self.prices["prompt"], self.prices["completion"]
        known = min(prompt, self.prices.get("input_cache_read", prompt * KNOWN_SHARE))
        if told > 0 and told >= (read * known + written * completion) / 2:
            return told
        return min(most, read * prompt + written * completion + self.prices.get("request", 0)) or None


def _count(usage: Mapping[str, Any], *names: str) -> int:
    """A number of tokens under the first of these names that has one."""
    found = (usage.get(name) for name in names)
    return next((n for n in found if type(n) is int and 0 <= n < 10**9), 0)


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


def spent_today(key: Mapping[str, Any]) -> float | None:
    """What the service has counted for this key since midnight, UTC, also on other servers."""
    usage = _amount(key.get("usage_daily"))
    return None if usage is None else usage + (_amount(key.get("byok_usage_daily")) or 0.0)


def limit_lasts(key: Mapping[str, Any]) -> bool:
    """Whether the key has a limit that never begins again. If the service leaves that out, nobody knows."""
    return _amount(key.get("limit")) is not None and key.get("limit_reset", "unknown") is None


def key_left(key: Mapping[str, Any]) -> float | None:
    """What the key may still spend, or ``None`` if the service does not say. An overdrawn one has nothing."""
    left = key.get("limit_remaining")
    is_below = isinstance(left, int | float) and -math.inf < left < 0
    return 0.0 if is_below else _amount(left)


def account_left(content: object) -> float | None:
    """The same for the account that pays for the key. Many keys may not see that."""
    data = content.get("data") if isinstance(content, Mapping) else None
    if not isinstance(data, Mapping):
        return None
    bought, used = _amount(data.get("total_credits")), _amount(data.get("total_usage"))
    return None if bought is None or used is None else max(0.0, bought - used)


def refusal(status: int, headers: Mapping[str, str], content: object) -> ModelError:
    """What an error of the service means. Its own words are left out: they can repeat the question."""
    why = f"the model service answered {status}{_kind(content)}"
    rest = _amount(headers.get("retry-after"))
    if status == 404:
        return Fault(why, tell=_FINAL[status], again=False, lasts=True)
    if status == 402:
        return NoCredit(why)  # even if it names a time: nobody adds credit within seconds
    if status in _FINAL:
        return ModelError(why, tell=_FINAL[status], again=False)
    tell = BUSY if status in (429, 503, 529) else SILENT if status == 408 or status >= 500 else ""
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
