"""A model at a hosted service, which is paid for each question.

Nothing is asked before the most that it can cost was set aside, see :mod:`maximus_server.spending`. An answer
that nobody needs any more is read on for a moment, because what it did cost comes at its very end.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import secrets
import time
from collections.abc import AsyncGenerator, AsyncIterator, Mapping
from contextlib import aclosing, suppress
from dataclasses import dataclass
from typing import Any

import httpx

from ..conversation import Conversation
from ..spending import NO_COUNT, SILENT, Account, Hold, Spending
from . import End, ModelError
from .openrouter import (
    FAILED_USD,
    FREE,
    Fault,
    NoCredit,
    Offer,
    Reads,
    Rules,
    Size,
    account_left,
    key_left,
    limit_lasts,
    offers_from,
    refusal,
    spent_today,
)
from .posting import posted, sent

log = logging.getLogger("maximus.hosted")

_MOST_BYTES = 4_000_000  #: Of one line, or of an answer without lines.
_HOUR = 3600.0
#: How an answer can end. The log names nothing else that the service writes.
REASONS = frozenset({"stop", "length", "error", "content_filter", "tool_calls"})
NEEDS_LIMIT = (
    "The key for the model service needs a credit limit that never resets, so I do not ask it. "
    "Please set one there and try again."
)


class NeedsLimit(ModelError):
    """Nothing here lasts, and the key has no limit that does."""

    def __init__(self) -> None:
        super().__init__("the key has no limit that never resets", tell=NEEDS_LIMIT, again=False)


class Stopped(ModelError):
    """Nothing more is asked until the server starts again."""

    def __init__(self, why: str, tell: str) -> None:
        super().__init__(why, tell=tell, again=False)


@dataclass(frozen=True)
class Times:
    """In seconds. The service writes comments while it waits, so a silent connection says nothing."""

    connect: float = 5.0
    first: float = 20.0  #: Until the model thinks or writes.
    think: float = 35.0  #: Until it writes, even if it goes on thinking. A session waits 40.
    between: float = 10.0  #: Between two signs of that.
    read_on: float = 1.5  #: For what comes after the part of an answer that was needed.
    #: For the name of a question that nobody waits for any more. Only with it can its cost be asked for.
    name: float = 20.0
    #: When to ask what a question did cost. Until then, the most may count, so this goes on for long.
    ask_cost: tuple[float, ...] = (1.0, 3.0, 10.0, 30.0, 120.0, 600.0, 1800.0, *(_HOUR,) * 8)
    offer: float = _HOUR  #: How long the prices of the service are taken as known.
    credit: float = 5.0  #: For what the account has left. Nobody needs that to begin.
    rest: float = 60.0  #: How long a provider with a fault is passed over, if there is another one.


class Service:
    """The connection to the service, which all sessions share."""

    def __init__(
        self,
        url: str,
        key: str,
        rules: Rules,
        *,
        times: Times | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        counted_by: Spending | None = None,
        needs_limit: bool = True,
    ) -> None:
        """``counted_by`` is a count that does not outlive the server. Then the service has to help: it says
        what the key has spent today, and the key must have a limit there that lasts. Whoever runs the server
        can do without that limit (``needs_limit``). Then only the limits for a day and a session hold."""
        self.rules, self.times = rules, times or Times()
        self._counted_by, self._needs_limit = counted_by, needs_limit
        self.reads = Reads()  #: Corrected by what questions really take.
        self._url, self._key, self._transport = url.rstrip("/"), key, transport
        self.stopped: Stopped | None = None  #: Why nothing more is asked until the server starts again.
        self._http: httpx.AsyncClient | None = None
        self._offers: dict[str, Offer] = {}  #: Of each provider that can be asked.
        self._resting: dict[str, float] = {}  #: Until when a provider is passed over.
        self._looked = 0.0
        self._limited = False
        self._key_left: float | None = None
        self._looking: asyncio.Task[None] | None = None
        self._tasks: set[asyncio.Task[Any]] = set()

    def __repr__(self) -> str:
        return f"Service({self.rules!r})"

    def client(self) -> httpx.AsyncClient:
        """Made on first use, because it belongs to the loop that uses it. It follows no redirects."""
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(self.times.first + 10, connect=self.times.connect),
                headers={"Authorization": f"Bearer {self._key}"},
                transport=self._transport,
                trust_env=False,  # a proxy set for something else must not get the pictures or the key
                follow_redirects=False,
            )
        return self._http

    def address(self, path: str) -> str:
        """The whole address of a part of the interface."""
        return f"{self._url}{path}"

    def keep(self, task: asyncio.Task[Any]) -> None:
        """Holds on to a task that nobody waits for."""
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def look(self, path: str) -> Any:
        """Reads something about the service. That is free and holds nothing of a person."""
        try:
            async with self.client().stream("GET", self.address(path)) as response:
                content = _json(await _body(response))
        except httpx.HTTPError as error:
            raise ModelError(f"the model service failed: {type(error).__name__}") from None
        if response.status_code != 200:
            raise refusal(response.status_code, response.headers, content)
        return content

    async def check(self) -> None:
        """Whether the key and the model are good. Asks no question and costs nothing."""
        try:
            await self.offers()
        except (
            NeedsLimit,
            NoCredit,
        ) as error:  # the server starts all the same, so that the person can be told
            log.error("%s. %s", error, error.tell)
            return
        if not self._limited:
            log.warning(
                "the key has no limit at the service that never resets. One there holds whatever happens here"
            )

    async def compare_credit(self, needed: float) -> None:
        """Says so if the key or the account has less than that. The limits here cannot know it."""
        account = None
        with suppress(ModelError, TimeoutError):
            async with asyncio.timeout(self.times.credit):
                account = account_left(await self.look("/credits"))
        for who, left in (("key", self._key_left), ("account", account)):
            if left is not None and left < needed:
                log.warning(
                    "the %s at the model service has %.2f USD left. That is less than the %.2f USD that may "
                    "be spent here in a day. When it is used up, every question is refused",
                    who, math.floor(left * 100) / 100, needed,
                )  # fmt: skip
        if account is None:
            log.info("the service does not tell this key what the account has left. Its website does")

    async def offers(self) -> Mapping[str, Offer]:
        """The prices. When they are old, the next question still goes by them, and they are read again."""
        old = not self._offers or time.monotonic() - self._looked > self.times.offer
        if old and self._looking is None:
            self._looking = asyncio.create_task(self._look_at_prices())
            self._looking.add_done_callback(self._looked_at_prices)
        if not self._offers and self._looking is not None:
            await asyncio.shield(self._looking)
        return self._offers

    async def offer(self, stay: str = "") -> Offer:
        """Of the provider for the next question: ``stay``, or else the first one that does not rest."""
        offers = await self.offers()
        if stay in offers:
            return offers[stay]
        now = asyncio.get_running_loop().time()
        order = [name for name in self.rules.providers if name in offers]
        return offers[min(order, key=lambda name: max(now, self._resting.get(name, 0.0)))]

    def fault_of(self, provider: str, fault: Fault) -> bool:
        """Passes over this provider for a while. ``True`` if another one can be asked now."""
        now = asyncio.get_running_loop().time()
        rest = self.times.offer if fault.lasts else self.times.rest
        self._resting = {**self._resting, provider: now + rest}
        return any(self._resting.get(name, 0.0) <= now for name in self._offers)

    async def _look_at_prices(self) -> None:
        """Also reads what the key has spent today, because another copy of the server may have used it."""
        day = self._counted_by.day() if self._counted_by is not None else ""
        content = await self.look("/key")
        key = content["data"] if _is_about(content) else {}
        self._limited, self._key_left = limit_lasts(key), key_left(key)
        if self._counted_by is not None:
            if (spent := spent_today(key)) is None:
                raise ModelError("the service does not say what the key has spent", tell=NO_COUNT)
            if self._needs_limit and not self._limited:
                self._offers = {}  # so each question looks again, and the first one after a change is asked
                raise NeedsLimit
            self._counted_by.at_least(spent, day)
        self._offers = offers_from(await self.look(f"/models/{self.rules.model}/endpoints"), self.rules)
        self._looked = time.monotonic()
        if missing := [name for name in self.rules.providers if name not in self._offers]:
            log.warning("not offered, so never asked: %s", ", ".join(missing))

    def _looked_at_prices(self, task: asyncio.Task[None]) -> None:
        self._looking = None
        if not task.cancelled() and (error := task.exception()) is not None:
            log.warning(
                "the prices could not be read: %s", error if isinstance(error, ModelError) else "a fault"
            )

    def learn(self, size: Size, tokens: int) -> None:
        """A question took more tokens than anybody expected. The next ones set aside more."""
        self.reads = self.reads.after(size, tokens)
        log.warning("a question took %d tokens. From now on, %s at most are expected", tokens, self.reads)

    def look_again(self) -> None:
        """The prices that are known are too low, so they are read again."""
        self._looked = -math.inf

    async def cost_of(self, name: str, offer: Offer, most: float, *, failed: bool = False) -> float | None:
        """What a question did cost whose answer broke off. The service knows it a little later."""
        for wait in self.times.ask_cost:
            await asyncio.sleep(wait)
            try:
                about = await self.look(f"/generation?id={name}")
            except ModelError:
                continue
            if _is_about(about):
                cost = offer.cost_in(about["data"], most, name="total_cost", failed=failed)
                if cost is not None:
                    return cost
        return None

    def stop(self, why: str, tell: str) -> Stopped:
        """Nothing more is asked until the server starts again."""
        log.error("%s. Nothing more is asked", why)
        self.stopped = Stopped(why, tell)
        return self.stopped

    async def close(self) -> None:
        """Ends what is still open. Costs that are not known by then count in full."""
        for task in (*self._tasks, *filter(None, (self._looking,))):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._http is not None:
            await self._http.aclose()
            self._http = None


async def _body(response: httpx.Response) -> bytes:
    """All of a short answer. What is longer than any that makes sense is not kept in memory."""
    body = b""
    async for piece in response.aiter_bytes():
        body += piece
        if len(body) > _MOST_BYTES:
            raise ModelError("the model service sent too much")
    return body


async def _lines(response: httpx.Response) -> AsyncIterator[bytes]:
    """The same for each line of an answer."""
    rest = b""
    async for piece in response.aiter_bytes():
        *whole, rest = (rest + piece).split(b"\n")
        if len(rest) > _MOST_BYTES:
            raise ModelError("the model service sent too much")
        for line in whole:
            yield line
    if rest:
        yield rest


def _is_about(content: object) -> bool:
    return isinstance(content, dict) and isinstance(content.get("data"), dict)


def _json(content: bytes) -> Any:
    try:
        return json.loads(content)
    except ValueError:
        return None


class HostedModel:
    """An :class:`~maximus_server.models.ActionModel` for one session."""

    def __init__(
        self,
        service: Service,
        spending: Spending,
        *,
        reads_ahead: bool = False,
        account: Account | None = None,
        rules: Rules | None = None,
    ) -> None:
        """``rules`` are for this one alone, instead of those of the service."""
        self.rules = rules or service.rules
        self.name = self.rules.model
        self.service, self.spending = service, spending
        self._reads_ahead = reads_ahead
        self.account = account or spending.session()
        self._stay = ""  #: Who is asked next, whatever happens.
        self._secret = secrets.token_bytes(16)

    def for_session(self) -> HostedModel:
        """See :class:`~maximus_server.models.PerSession`. Each session has a limit of its own."""
        return HostedModel(self.service, self.spending, reads_ahead=self._reads_ahead)

    def for_checks(self) -> HostedModel:
        """The same session and its limit, for questions that never go on from a step."""
        return HostedModel(self.service, self.spending, account=self.account)

    def for_reviews(self, thinking: str) -> HostedModel:
        """See :class:`~maximus_server.models.ForReviews`. They count for the limit of the same session."""
        rules = self.service.rules.that_think(thinking)
        return HostedModel(self.service, self.spending, account=self.account, rules=rules)

    def for_thinking(self, thinking: str) -> HostedModel:
        """See :class:`~maximus_server.models.ForThinking`."""
        return self.for_reviews(thinking)

    async def stream(self, conversation: Conversation, *, max_tokens: int) -> AsyncGenerator[str | End, None]:
        """See :class:`~maximus_server.models.ActionModel`."""
        async with aclosing(self._answer(conversation, max_tokens + self.rules.think_tokens)) as pieces:
            async for piece in pieces:
                yield piece

    async def _answer(
        self, conversation: Conversation, room: int, *, warming: bool = False
    ) -> AsyncGenerator[str | End, None]:
        if self.service.stopped is not None:
            raise self.service.stopped
        stay, self._stay = self._stay, ""
        offer = await self.service.offer(stay)
        hold = self.account.set_aside(offer.most(Size.of(conversation), room, self.service.reads))
        question = _Question(
            self.service, offer, hold, conversation, room,
            rules=self.rules, session=self._named(conversation), warming=warming,
        )  # fmt: skip
        begun = False
        try:
            while True:
                piece = await question.next()
                begun = begun or (isinstance(piece, str) and bool(piece.strip()))
                yield piece
                if isinstance(piece, End):
                    return
        except Fault as fault:
            others = self.service.fault_of(offer.provider, fault)
            if begun:  # a step of it may have run, so the question that goes on from there does not move
                self._stay = offer.provider
            elif others:
                log.warning("%s. The next question goes to another provider", fault)
                raise ModelError(str(fault), tell=fault.tell) from None
            raise
        finally:
            question.leave()

    def _named(self, conversation: Conversation) -> str:
        """What the service may call this session. After everything was forgotten, it is another name."""
        return hashlib.sha256(self._secret + conversation.key.encode()).hexdigest()[:32]

    async def warm(self, conversation: Conversation) -> None:
        """Does nothing, unless somebody chose to pay for reading ahead."""
        if self._reads_ahead:
            async with aclosing(self._answer(conversation, 1, warming=True)) as pieces:
                async for _ in pieces:
                    pass

    async def check(self) -> None:
        """See :meth:`Service.check`. Also compares what is left there with what may be spent here."""
        await self.service.check()
        await self.service.compare_credit(self.spending.most_in_a_day)

    async def close(self) -> None:
        """Closes the connections."""
        await self.service.close()


class _Question:
    """One question. It has a task of its own, so that its cost becomes known also when nobody waits."""

    def __init__(
        self,
        service: Service,
        offer: Offer,
        hold: Hold,
        conversation: Conversation,
        max_tokens: int,
        *,
        rules: Rules | None = None,  #: How this one is asked. Without them, as the service always is.
        session: str = "",
        warming: bool = False,  #: Then nobody needs an answer.
    ) -> None:
        self._service, self._offer, self._hold = service, offer, hold
        rules = rules or service.rules
        body = rules.body(max_tokens, offer.provider, session)
        self._post = posted(body, conversation, marked=rules.marked)
        self._sent = sent(self._post, conversation.pictures)
        self._empty = not warming  #: Whether it is a fault that nothing was written so far.
        self._failed = False  #: The service says so itself, or says that an empty answer is whole.
        self._wrote = False  #: Whether the model wrote or thought anything.
        self._unheard = False  #: Whether text came after everybody had left.
        self._found: asyncio.Queue[str | End | ModelError] = asyncio.Queue()
        self._limit: asyncio.Timeout | None = None
        self._left = self._done = False
        self._name = ""
        self._cost: float | None = None
        self._size = Size.of(conversation)
        self._most_read = service.reads.most(self._size)
        self._ending: End | None = None  #: From when the service has said that the answer is whole.
        self._asked = time.monotonic()
        self._began: float | None = None
        self._think_until = asyncio.get_running_loop().time() + service.times.think
        self._task = asyncio.create_task(self._run())
        service.keep(self._task)

    async def next(self) -> str | End:
        """The next piece of the answer."""
        found = await self._found.get()
        if isinstance(found, ModelError):
            raise found
        return found

    def leave(self) -> None:
        """Nobody waits for more. What is still written is read for a moment, for the sake of its cost.

        Without a name, the most would count for good. So that is waited for, and longer.
        """
        self._left = True
        if self._limit is None and not self._done:  # it has not even begun
            self._task.cancel()
            self._hold.settle(0.0)
            return
        if not self._done:
            self._hold.doubt()
        self._wait(self._service.times.read_on if self._name else self._service.times.name)

    def _is_named(self, name: str) -> None:
        if self._name or not name:
            return
        self._name = name
        if self._left:
            self._wait(self._service.times.read_on)

    def _wait(self, seconds: float) -> None:
        if self._limit is not None and not self._limit.expired() and not self._done:
            self._limit.reschedule(asyncio.get_running_loop().time() + seconds)

    async def _run(self) -> None:
        try:
            async with asyncio.timeout(self._service.times.first) as self._limit:
                self._found.put_nowait(await self._ask())
        except ModelError as error:  # after a whole answer, only one matters: that somebody else gave it
            stops = isinstance(error, Stopped)
            self._found.put_nowait(error if stops else self._ending or error)
        except TimeoutError:
            self._found.put_nowait(self._ending or Fault("the model service was too slow", tell=SILENT))
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            self._cost = 0.0
            why = f"the model service failed: {type(error).__name__}"
            self._found.put_nowait(ModelError(why, tell=SILENT))
        except httpx.HTTPError as error:
            fault = Fault(f"the model service failed: {type(error).__name__}", tell=SILENT)
            self._found.put_nowait(self._ending or fault)
        except Exception as error:  # its text could hold what the person said
            log.error("the client of the model service broke: %s", type(error).__name__)
            self._found.put_nowait(ModelError("the client of the model service broke"))
        self._done = True
        self._post = {}
        if self._cost is None:
            self._cost = await self._ask_cost()
        if self._cost > self._hold.most:
            log.warning("a question did cost %.6f USD, more than was set aside for it", self._cost)
            self._service.look_again()
        self._hold.settle(self._cost)

    async def _ask_cost(self) -> float:
        """Until it is known, the most counts, because the model may have worked on it.

        Only if the service itself says that it failed, and nothing was written, next to nothing does.
        """
        failed = self._failed and not self._wrote
        if failed:
            self._hold.count(min(FAILED_USD, self._hold.most))
        else:
            self._hold.doubt()
        cost = None
        if self._name:
            cost = await self._service.cost_of(
                self._name, self._offer, self._hold.most, failed=not self._wrote
            )
        if cost is not None:
            return cost
        log.warning(
            "nobody says what a question did cost%s",
            "" if failed else ", so the most that it can cost counts",
        )
        return min(FAILED_USD, self._hold.most) if failed else self._hold.most

    async def _ask(self) -> End:
        service = self._service
        async with service.client().stream(
            "POST", service.address("/chat/completions"), **self._post
        ) as response:
            self._post = {}  # the pictures are not needed any more
            self._is_named(_name(response.headers.get("x-generation-id")))
            if response.status_code != 200:
                self._failed = True
                self._cost = 0.0 if response.status_code in FREE else None
                raise refusal(response.status_code, response.headers, _json(await _body(response)))
            return await self._read(response)

    async def _read(self, response: httpx.Response) -> End:
        reason: str | None = None
        usage: Mapping[str, Any] = {}
        thought = False
        async for event in _events(response):
            self._check(event)
            for choice in event.get("choices") or ():
                delta = choice.get("delta") or {}
                reason = choice.get("finish_reason") or reason
                thinks = bool(delta.get("reasoning") or delta.get("reasoning_details"))
                thought |= thinks
                self._wrote |= thinks or bool(delta.get("content"))
                self._pass_on(delta.get("content"), thinks=thinks)
            if reason is None:
                continue  # until then, usage is only what it has come to so far
            if isinstance(event.get("usage"), dict):
                usage = event["usage"]
                self._cost = self._offer.cost_in(usage, self._hold.most, failed=not self._wrote)
            if not self._empty:
                self._ending = _end(reason, usage, thought=thought)
        end = _end(reason, usage, thought=thought)
        self._tell(end)
        if (end.prompt_tokens or 0) > self._most_read:
            self._service.learn(self._size, end.prompt_tokens or 0)
        if self._empty and self._unheard:  # it had text, but the session had asked anew before it came
            self._tell_unheard(usage)
            return end
        if self._empty:  # some providers do that with 200, or put all of it into the thoughts
            self._tell_empty(reason, usage)
            self._failed = reason in ("stop", "error")  # with ``length``, it has used all its room
            raise Fault("the model service sent an empty answer")
        return end

    def _check(self, event: Mapping[str, Any]) -> None:
        """Errors that come after the answer has begun, and answers of somebody else."""
        self._is_named(_name(event.get("id")))
        choices = event.get("choices") or ()
        failed = event.get("error") or next((c["error"] for c in choices if c.get("error")), None)
        if failed or any(c.get("finish_reason") == "error" for c in choices):
            self._failed = True
            code = failed.get("code") if isinstance(failed, dict) else None
            raise refusal(code if isinstance(code, int) else 502, {}, {"error": failed})
        by, named = event.get("provider"), self._offer.named
        if isinstance(by, str) and named and by.casefold() != named.casefold():
            raise self._service.stop(
                "another provider answered than the one that is set",
                "Another provider answered than the one that was chosen, so I stopped.",
            )

    def _pass_on(self, text: object, *, thinks: bool) -> None:
        if not (text or thinks) or self._left:
            self._unheard = self._unheard or (isinstance(text, str) and bool(text.strip()))
            return
        waits = self._service.times.between
        if self._began is None and not text:
            waits = min(waits, self._think_until - asyncio.get_running_loop().time())
        self._wait(max(0.0, waits))
        if isinstance(text, str) and text:
            self._began = self._began or time.monotonic()
            self._empty = self._empty and not text.strip()
            self._found.put_nowait(text)

    @staticmethod
    def _tell_empty(reason: str | None, usage: Mapping[str, Any]) -> None:
        """Why there may have been no text: how it ended, and how much was thinking. Only known words."""
        known = reason if reason in REASONS else "none" if reason is None else "other"
        more = usage.get("completion_tokens_details")
        thinking = _tokens(more.get("reasoning_tokens")) if isinstance(more, dict) else None
        written = _tokens(usage.get("completion_tokens"))
        log.warning(
            "an answer without text: finish reason %s, %s tokens written, %s of them thinking",
            known, written, thinking,
        )  # fmt: skip

    @staticmethod
    def _tell_unheard(usage: Mapping[str, Any]) -> None:
        """A question that was taken back before its first word. Its text came, and nobody read it."""
        more = usage.get("completion_tokens_details")
        thinking = _tokens(more.get("reasoning_tokens")) if isinstance(more, dict) else None
        log.info(
            "an answer that nobody waited for: %s tokens written, %s of them thinking",
            _tokens(usage.get("completion_tokens")), thinking,
        )  # fmt: skip

    def _tell(self, end: End) -> None:
        """How fast it was and what it did cost, without a word of it."""
        first = "none" if self._began is None else f"{(self._began - self._asked) * 1000:.0f} ms"
        cost = "unknown" if self._cost is None else f"{self._cost:.6f} USD"
        log.info(
            "an answer of %s: first token %s, whole %.0f ms, cost %s, "
            "%s tokens read (%s known, %d at most), %s more%s, %s",
            self._offer.provider, first, (time.monotonic() - self._asked) * 1000, cost,
            end.prompt_tokens, end.cached_tokens, self._most_read, end.output_tokens,
            " with thinking" if end.thought else "", self._sent,
        )  # fmt: skip


def _end(reason: str | None, usage: Mapping[str, Any], *, thought: bool) -> End:
    read, written = usage.get("prompt_tokens_details"), usage.get("completion_tokens_details")
    return End(
        reason == "stop",
        _tokens(usage.get("prompt_tokens")),
        _tokens(read.get("cached_tokens")) if isinstance(read, dict) else None,
        _tokens(usage.get("completion_tokens")),
        thought or bool(isinstance(written, dict) and written.get("reasoning_tokens")),
    )


def _tokens(count: object) -> int | None:
    """Only a number. It gets into the log, where no text of the service belongs."""
    return count if type(count) is int and 0 <= count < 10**9 else None


def _name(text: object) -> str:
    """The service's name for a question. It becomes part of an address, so it may hold nothing special."""
    fine = isinstance(text, str) and len(text) < 100 and text.replace("-", "").replace("_", "").isalnum()
    return text if fine and isinstance(text, str) and text.isascii() else ""


async def _events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in _lines(response):
        if not line.startswith(b"data:"):
            continue  # a comment, which says only that the service is still there
        data = line[5:].strip()
        if data == b"[DONE]":
            return
        event = _json(data)
        if not isinstance(event, dict):
            raise Fault("the model service sent something unreadable")
        yield event


__all__ = ["HostedModel", "Service", "Times"]
