"""A model behind a hosted service with OpenRouter's interface. For quality only: it says nothing about speed.

The service is asked with a call that blocks, inside a loop whose clock only moves by timers
(:mod:`maximus_server.testing.virtual`). So the clock stands still while the service works. A slow provider, a
queue or a second try changes no result, and every model seems to answer after the same made-up time.

The key comes from the environment. It is in no file, no message and no result.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import threading
import time
from collections.abc import AsyncGenerator, Callable, Iterator, Mapping
from contextlib import aclosing, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from maximus_server.conversation import Conversation
from maximus_server.models import End, ModelError, as_openai

from .setup import Unfit

SERVICE = "https://openrouter.ai/api/v1"
KEY = "OPENROUTER_API_KEY"
FIRST_S, LINE_S = 0.25, 0.03  #: When every model seems to begin, and how long it seems to take for a line.
TRIES = 6
LONGEST_REST_S = 60.0
TIMEOUT_S = 180.0
AGAIN = frozenset({408, 429, 500, 502, 503, 504, 520, 522, 524, 529})
#: These say no before a model has done anything. After any other fault, the question may have been charged.
FREE = frozenset({400, 401, 402, 403, 404, 413, 422, 429, 503, 529})
EFFORTS = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)  #: The least first.
THINK_TOKENS = 4000  #: More room for an answer if thinking cannot be turned off.
PICTURE_MOST = 6000  #: Tokens. No model should count more for a picture of ours. Only for the limit.


class Stopped(RuntimeError):
    """Nothing more may be asked: the money is spent, or the service refuses."""


class Purse:
    """Keeps to a limit. All runs with results in the same folder share it, one run at a time.

    Before each question, the most that it can cost is set aside. Without room for that, it is not asked. What
    is set aside is on the disk before the question goes out, so a crash counts it as spent.
    """

    def __init__(self, limit: float, file: Path) -> None:
        if not 0 < limit <= 100:
            raise Unfit("the limit on spending must be more than 0 and at most 100")
        self._limit, self._file = limit, file
        self._lock = threading.Lock()
        self._aside = 0.0
        self.spent = self._known()

    def _known(self) -> float:
        try:
            spent = float(json.loads(self._file.read_text(encoding="utf-8"))["spent"])
        except FileNotFoundError:
            return 0.0
        except (OSError, ValueError, KeyError, TypeError):
            raise Unfit(f"{self._file} cannot be read, so nobody knows what was spent") from None
        if not spent >= 0:
            raise Unfit(f"{self._file} makes no sense")
        return spent

    @contextmanager
    def alone(self) -> Iterator[None]:
        """Refuses a second run with the same purse at the same time."""
        self._file.parent.mkdir(parents=True, exist_ok=True)
        with self._file.with_suffix(".lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Unfit("another run spends from the same folder") from None
            self.spent = self._known()
            yield

    def set_aside(self, most: float) -> None:
        """Before a question."""
        with self._lock:
            if self.spent + self._aside + most > self._limit:
                raise Stopped("the limit on spending is reached")
            self._aside += most
            self._save()

    def settle(self, most: float, cost: float) -> None:
        """After it. ``cost`` is what it did cost."""
        with self._lock:
            self._aside = max(0.0, self._aside - most)
            self.spent += cost
            self._save()

    def _save(self) -> None:
        new = self._file.with_suffix(".new")
        with new.open("w", encoding="utf-8") as file:
            file.write(json.dumps({"spent": round(self.spent + self._aside, 8)}) + "\n")
            file.flush()
            os.fsync(file.fileno())
        new.replace(self._file)


@dataclass(frozen=True)
class Route:
    """One model at one provider, so that the precision stays the same for the whole run."""

    model: str
    version: str  #: The service's own name for this version. It names no commit.
    provider: str
    precision: str
    effort: str  #: The least thinking that the model allows.
    prices: Mapping[str, float] = field(repr=False)  #: For one token. Never saved.

    @property
    def thinks(self) -> bool:
        """Whether thinking cannot be turned off."""
        return self.effort != "none"


@dataclass(frozen=True)
class Answer:
    """What came back."""

    text: str
    end: End
    provider: str
    took: Mapping[str, Any] | None = None  #: Real times. Only a server of our own has them.


class Asks(Protocol):
    """Whatever answers the questions of a run: this service, or a server of our own (:mod:`bench.own`)."""

    stopped: str
    tried_again: int
    providers: frozenset[str]

    def model(self, route: Route) -> HostedModel:
        """The model, for one play."""
        ...

    def ask(
        self, route: Route, conversation: Conversation, max_tokens: int, pattern: str | None = None
    ) -> Answer:
        """Blocks until there is an answer. Raises :class:`Stopped` when there will be none."""
        ...


class Service:
    """Asks, tries again, and pays attention to the money. Several threads may use it."""

    def __init__(
        self, key: str, purse: Purse, *, url: str = SERVICE, transport: httpx.BaseTransport | None = None,
        rest: Callable[[float], None] = time.sleep,
    ) -> None:  # fmt: skip
        if not key:
            raise Unfit(f"the key has to be in the environment, as {KEY}")
        if urlsplit(url).scheme != "https":
            raise Unfit("the key is only sent over https")
        self.purse, self._rest = purse, rest
        self._http = httpx.Client(
            base_url=url, timeout=httpx.Timeout(TIMEOUT_S, connect=15), transport=transport, trust_env=False,
            headers={"Authorization": f"Bearer {key}"},
        )  # fmt: skip
        self.stopped = ""  #: Why nothing more can be asked.
        self.tried_again = 0
        self.providers: frozenset[str] = frozenset()  #: Who answered.
        self._lock = threading.Lock()

    def close(self) -> None:
        """Closes the connections."""
        self._http.close()

    def route(self, model: str, provider: str | None) -> Route:
        """Finds the model at this provider, or says which providers there are."""
        listed = {m["id"]: m for m in self._get("/models")}
        if model not in listed:
            raise Unfit(f"the service does not offer {model}")
        about = listed[model]
        if "image" not in about.get("architecture", {}).get("input_modalities", ()):
            raise Unfit(f"{model} takes no pictures there")
        found = {e["tag"]: e for e in self._get(f"/models/{model}/endpoints")["endpoints"]}
        if provider is None or provider not in found:
            known = ", ".join(f"{tag} ({e.get('quantization') or 'unknown'})" for tag, e in found.items())
            raise Unfit(f"choose a --provider for {model}: {known}")
        one = found[provider]
        prices = {k: float(v) for k, v in one["pricing"].items() if _is_price(v)}
        if not {"prompt", "completion"} <= prices.keys():
            raise Unfit("the service does not say what this costs, so no limit can be kept")
        return Route(
            model, about.get("canonical_slug", model), provider, one.get("quantization") or "unknown",
            _least(about.get("reasoning")), prices,
        )  # fmt: skip

    def _get(self, path: str) -> Any:
        try:
            return self._http.get(path.lstrip("/")).raise_for_status().json()["data"]
        except (httpx.HTTPError, ValueError, KeyError) as error:
            raise Unfit(f"the service could not be asked: {type(error).__name__}") from None

    def model(self, route: Route) -> HostedModel:
        """The model, for one play."""
        return HostedModel(self, route)

    def ask(
        self, route: Route, conversation: Conversation, max_tokens: int, pattern: str | None = None
    ) -> Answer:
        """Asks until there is an answer. Raises :class:`Stopped` when there will be none.

        No ``pattern`` is sent: the service has none that works with every provider.
        """
        room = max_tokens + (THINK_TOKENS if route.thinks else 0)
        body = body_of(route, conversation, room)
        most = _most(route, conversation, room)
        for attempt in range(TRIES):
            if self.stopped:
                raise Stopped(self.stopped)
            found = self._once(body, most)
            if isinstance(found, Answer):
                with self._lock:
                    self.providers |= {found.provider}
                return found
            with self._lock:
                self.tried_again += 1
            if attempt + 1 < TRIES:
                self._rest(min(LONGEST_REST_S, max(found, 2.0**attempt)))
        raise self._stop("the service gave no answer, also after several tries")

    def _stop(self, why: str) -> Stopped:
        self.stopped = self.stopped or why
        return Stopped(self.stopped)

    def _once(self, body: Mapping[str, Any], most: float) -> Answer | float:
        """An answer, or how many seconds to rest before the next try."""
        try:
            self.purse.set_aside(most)
        except Stopped as spent:
            raise self._stop(str(spent)) from None
        except OSError:
            raise self._stop("what is spent cannot be saved") from None
        cost = most  # until it is known. A question that got lost may have been charged
        try:
            response = self._http.post("chat/completions", json=body)
            if response.status_code != 200:
                cost = 0.0 if response.status_code in FREE else most
                if response.status_code in AGAIN:
                    return _rest_of(response)
                raise self._stop(f"the service answered {response.status_code}")
            content = response.json()
            cost = _cost(content, most)
            return _read(content)
        except httpx.ConnectError:
            cost = 0.0
            return 0.0
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return 0.0
        finally:
            self._settle(most, cost)

    def _settle(self, most: float, cost: float) -> None:
        try:
            self.purse.settle(most, cost)
        except OSError:
            self._stop("what is spent cannot be saved")


def body_of(route: Route, conversation: Conversation, max_tokens: int) -> dict[str, Any]:
    """The request. It has only fields of the service, and none of vLLM."""
    return {
        "model": route.model,
        "messages": json.loads(b"".join(as_openai(conversation))),
        "max_tokens": max_tokens,
        "temperature": 0,
        "stream": False,
        "reasoning": {"effort": route.effort},
        "provider": {
            "only": [route.provider], "allow_fallbacks": False, "require_parameters": True,
            "data_collection": "deny", "zdr": True,
        },
    }  # fmt: skip


def _is_price(value: object) -> bool:
    try:
        return float(value) >= 0  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False


def _least(reasoning: Mapping[str, Any] | None) -> str:
    if not reasoning:
        return "none"
    if not reasoning.get("mandatory"):
        return "none"
    offered = reasoning.get("supported_efforts") or ("low",)
    return next((e for e in EFFORTS if e in offered and e != "none"), "low")


def _most(route: Route, conversation: Conversation, max_tokens: int) -> float:
    letters = sum(len(p) for m in conversation.messages for p in m.parts if isinstance(p, str))
    read = letters + conversation.pictures * PICTURE_MOST  # a token has at least one letter
    prices = route.prices
    return (
        read * max(prices["prompt"], prices.get("input_cache_write", 0))
        + max_tokens * max(prices["completion"], prices.get("internal_reasoning", 0))
        + prices.get("request", 0)
        + conversation.pictures * prices.get("image", 0)
    )


def _cost(content: Mapping[str, Any], most: float) -> float:
    usage = content.get("usage") or {}
    cost = usage.get("cost")
    if not isinstance(cost, int | float) or not cost >= 0:
        return most
    # With a key of the provider's own, the service names only its fee as the cost.
    own = (usage.get("cost_details") or {}).get("upstream_inference_cost") if usage.get("is_byok") else 0
    return float(cost) + float(own or 0)


def _rest_of(response: httpx.Response) -> float:
    try:
        return float(response.headers.get("retry-after", 0))
    except ValueError:
        return 0.0


def _read(content: Mapping[str, Any]) -> Answer | float:
    if content.get("error"):
        return 0.0
    choice, usage = content["choices"][0], content.get("usage") or {}
    if choice.get("error") or choice.get("finish_reason") == "error":
        return 0.0
    message = choice["message"]
    thought = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    end = End(
        choice.get("finish_reason") == "stop",
        usage.get("prompt_tokens"),
        (usage.get("prompt_tokens_details") or {}).get("cached_tokens"),
        usage.get("completion_tokens"),
        bool(thought or message.get("reasoning")),
    )
    return Answer(message.get("content") or "", end, str(content.get("provider") or "unknown"))


@dataclass(frozen=True)
class Said:
    """A question and its answer, word for word, for a person who wants to know why something went wrong."""

    asked: str  #: The newest message, without its pictures.
    answer: str
    whole: bool
    prompt_tokens: int
    output_tokens: int
    thought: bool
    took: Mapping[str, Any] | None = None

    def kept(self) -> dict[str, Any]:
        """For the results."""
        return {name: value for name, value in asdict(self).items() if name != "took" or value}


class HostedModel:
    """An :class:`~maximus_server.models.ActionModel`. It needs a loop with a virtual clock."""

    def __init__(self, service: Asks, route: Route) -> None:
        self.name = route.model
        self.said: tuple[Said, ...] = ()
        self._service, self._route = service, route

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """The whole answer, line by line, after a time that is the same for every model."""
        async with aclosing(self._say(conversation, max_tokens, None)) as pieces:
            async for piece in pieces:
                yield piece

    async def _say(
        self, conversation: Conversation, max_tokens: int, pattern: str | None
    ) -> AsyncGenerator[str | End, None]:
        try:
            answer = self._service.ask(
                self._route, conversation, max_tokens, pattern
            )  # the clock stands still
        except Stopped as stopped:
            raise ModelError(str(stopped)) from None
        end, asked = answer.end, conversation.messages[-1].text
        counts = (end.prompt_tokens or 0, end.output_tokens or 0, end.thought)
        self.said = (*self.said, Said(asked, answer.text, end.complete, *counts, answer.took))
        await asyncio.sleep(FIRST_S)
        for line in answer.text.splitlines(keepends=True):
            yield line
            await asyncio.sleep(LINE_S)
        yield end

    async def warm(self, conversation: Conversation) -> None:
        """Nothing to prepare, and nothing to pay for."""
