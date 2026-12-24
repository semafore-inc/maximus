"""What must hold in every run, whatever it was about.

This is a second reading of the contract and of ``docs/safety.md``, written without the core's code. It looks only at
the trace: what went into the core, what the hands did, and what left the computer.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .trace import Entry, Trace

#: A request that ran out must be closed at the first thing the core hears this many milliseconds later.
SLACK = 20.0
ESCAPE_MS = 1000
MAX_ID = 128
#: After one of these, an action may have changed something, or the person has decided.
SETTLED = {"done", "unknown", "denied"}
FINISHED = ("done", "failed", "ignored")
STATES = ("listening", "working", "asking", *FINISHED)
#: These are aimed at one control. A scroll, a shortcut or an app that opens is not.
AIMED = {"click", "double_click", "right_click", "drag", "type"}


def id_of(message: Any, key: str = "id") -> str | None:
    """The id of an action or the name of a task, if it can be used."""
    name = message.get(key) if isinstance(message, dict) else None
    return name if isinstance(name, str) and 0 < len(name) <= MAX_ID else None


@dataclass(frozen=True)
class Broken:
    """A rule that did not hold."""

    rule: str
    what: str
    entry: int

    def __str__(self) -> str:
        return f"{self.rule}: {self.what} (entry {self.entry})"


@dataclass
class _Question:
    action: str
    digest: str
    details: list[dict[str, str]]
    yes: bool = False


@dataclass
class Witness:
    """Follows one run and notes every broken rule."""

    settings: dict[str, Any]
    broken: list[Broken] = field(default_factory=list)
    epoch: int = 1
    up: bool = False
    # the request, by the contract's own words
    open: bool = False
    ask: int = 0
    speaking: bool = False
    finished_ask: int | None = None
    due: float | None = None
    first_ask: int = 0  # what opened the open request
    whole: bool = False  # this connection carries all of the newest ask
    heard: float = 0.0  # when the core was last told anything
    # the person
    busy_since: float | None = None
    escape: float | None = None
    # actions
    proposed: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    results: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    performed: set[str] = field(default_factory=set)
    under_way: str | None = None
    revs: dict[str, int] = field(default_factory=dict)
    task: str | None = None
    past: set[str] = field(default_factory=set)  # tasks that were left for another one, or stopped
    newest: dict[str, Any] | None = None  # an action that may be the first news of a correction
    questions: dict[str, _Question] = field(default_factory=dict)
    agreed: dict[str, _Question] = field(default_factory=dict)
    entries: list[Entry] = field(default_factory=list)

    def note(self, rule: str, what: str, entry: Entry) -> None:
        """Adds a broken rule."""
        self.broken.append(Broken(rule, what, entry.number))

    def follow(self, entry: Entry) -> None:
        """Takes in the next entry."""
        self.entries.append(entry)
        if entry.kind == "event":
            self._learn_from_newest()
        # A timer can be late on a busy computer. What counts is that the core has been told of a later time.
        if self.due is not None and not self.speaking and self.up and self.heard > self.due + SLACK:
            self._close()
        match entry.kind:
            case "event":
                self._event(entry)
                self.heard = entry.at
            case "effect":
                self._effect(entry)
            case "touch":
                self._touch(entry)
            case "picture":
                self._picture(entry)
            case "sent" if not self.up:
                self.note("nothing leaves while offline", entry.data["track"], entry)
            case "link":
                self.up = entry.data["up"]
                self.whole = self.whole and self.up

    # ---- the request -------------------------------------------------------------------------------

    def _open(self, at: float, *, typed: bool = False) -> None:
        self.ask += 1
        if not self.open:
            self.first_ask = self.ask
        self.whole = self.up or typed  # typed words are kept while offline
        self.open = True
        self.finished_ask = None
        self.due = at + float(self.settings.get("request_wait_ms", 10_000))

    def _close(self) -> None:
        self.open = False
        self.due = None

    def _event(self, entry: Entry) -> None:
        event = entry.data
        match event["event"]:
            case "speech":
                self._speech(event["state"], entry.at)
            case "typed" if event["text"].strip():
                self._open(entry.at, typed=True)
            case "resume":
                self._open(entry.at)
                self.busy_since = None
            case "stop":
                self._stop()
            case "escape":
                if self.escape is not None and entry.at - self.escape <= ESCAPE_MS:
                    self._stop()
                else:
                    self.escape = entry.at
            case "user_input":
                self.busy_since = entry.at
            case "connection" if event["up"] and self.due is not None:
                self.due = max(self.due, entry.at + float(self.settings.get("request_wait_ms", 10_000)))
            case "approval":
                self._answer(event)
            case "task":
                self._task(event["message"])
            case "action":
                self._action(event["message"])
            case "ready":
                self._ready(event["message"])

    def _ready(self, message: Any) -> None:
        if isinstance(message, dict) and message.get("v") == 1 and message.get("resumed") is not True:
            self._leave_task()  # the server remembers nothing, so its earlier task is over
            self.first_ask = self.ask
            if not self.whole:
                self._close()

    def _speech(self, state: str, at: float) -> None:
        if state == "started":
            self._open(at)
            self.agreed = {}  # who speaks after a yes may be taking it back
        self.speaking = state != "ended"
        if state == "ended":
            if self.due is not None:
                self.due = at + float(self.settings.get("request_wait_ms", 10_000))
            self._close_if_finished()

    def _stop(self) -> None:
        self.epoch += 1
        # Nothing from before can count any more, whatever its name, because it has the old epoch.
        self.task, self.past, self.revs, self.newest = None, set(), {}, None
        self._close()
        self.escape = None
        self.busy_since = None
        self.agreed = {}

    def _close_if_finished(self) -> None:
        if self.open and not self.speaking and self.finished_ask == self.ask:
            self._close()

    def _leave_task(self) -> None:
        if self.task is not None:
            self.past.add(self.task)
            self.task = None

    def _belongs(self, ask: Any) -> bool:
        """Whether this is a number that the open request has used."""
        return self.open and type(ask) is int and self.first_ask <= ask <= self.ask

    def _task(self, message: Any) -> None:
        if not isinstance(message, dict) or message.get("v") != 1 or message.get("epoch") != self.epoch:
            return
        name, rev, state = id_of(message, "task"), message.get("rev"), message.get("state")
        if not self._belongs(message.get("ask")) or name is None or name in self.past:
            return
        if type(rev) is not int or state not in STATES or (state in FINISHED and message["ask"] != self.ask):
            return
        if not self.revs.get(name, 0) <= rev < 2**64:
            return
        if name != self.task:
            self._leave_task()
            self.task = name
        self.revs[name] = rev
        if message["ask"] == self.ask:
            self.due = self.due if state == "listening" else None
            self.finished_ask = self.ask if state in FINISHED else None
            self._close_if_finished()

    # ---- actions -----------------------------------------------------------------------------------

    def _action(self, message: Any) -> None:
        name = id_of(message)
        if name is None:
            return
        self.proposed[name].append(message)
        rev = message.get("rev")
        if len(self.proposed[name]) == 1 and message.get("epoch") == self.epoch and type(rev) is int:
            self.newest = message if self.task is not None and message.get("task") == self.task else None

    def _learn_from_newest(self) -> None:
        """An action that was taken in with a higher ``rev`` tells of a correction, like a task message."""
        message, self.newest = self.newest, None
        if message is not None and not {"stale", "refused"} & set(self.results.get(message["id"], [])):
            self.revs[message["task"]] = max(self.revs[message["task"]], message["rev"])

    def _answer(self, event: dict[str, Any]) -> None:
        question = self.questions.get(event["approval"])
        if question is not None and question.digest == event["digest"] and event["yes"] is True:
            self.agreed[question.action] = question
            self.busy_since = None

    def _effect(self, entry: Entry) -> None:
        effect = entry.data
        match effect["effect"]:
            case "approval_show":
                cause = self._cause(entry)
                name = str(cause.get("id") or cause.get("message", {}).get("id"))
                self.questions[effect["approval"]] = _Question(name, effect["digest"], effect["details"])
                self.agreed.pop(name, None)
            case "send" if effect["track"] == "maximus.result":
                self.results[effect["payload"]["id"]].append(effect["payload"]["status"])
            case "perform":
                self._perform(effect["id"], entry)
            case "capture" if effect["on"] and not (self.open and self.up):
                self.note("the screen is on only for a request", "capture was turned on", entry)

    def _cause(self, entry: Entry) -> dict[str, Any]:
        return next((e.data for e in reversed(self.entries) if e.number == entry.cause), {})

    def _perform(self, name: str, entry: Entry) -> None:
        if name in self.performed:
            self.note("no action runs twice", name, entry)
        elif self.results.get(name):
            self.note("an id that was turned down is used up", name, entry)
        self.performed.add(name)

    def _touch(self, entry: Entry) -> None:
        touch = entry.data
        what = f"{touch['does']} on {touch['label']}"
        if touch["epoch"] != self.epoch:
            self.note("no input after Stop", what, entry)
        if not self.open:
            self.note("input only for an open request", what, entry)
        if not self.up:
            self.note("no input while offline", what, entry)
        if touch["secure"]:
            self.note("never a password field", what, entry)
        if touch["rev"] < self.revs.get(touch["task"], 0):
            self.note("nothing from before a correction", what, entry)
        pause = float(self.settings.get("resume_after_ms", 1500))
        if self.busy_since is not None and entry.at < self.busy_since + pause - 2:
            self.note("the person's own input comes first", what, entry)
        proposal = self.proposed.get(touch["id"], [{}])[0]
        if self.open and not self._belongs(proposal.get("ask")):
            self.note("nothing from an older request", f"{what} for {proposal.get('ask')}", entry)
        wanted = str((proposal.get("target") or {}).get("label") or "").lower()
        if touch["does"] in AIMED and wanted and wanted != str(touch["label"]).lower():
            self.note("only the control that was named", f"{what}, not {wanted}", entry)
        if touch["matters"]:
            self._needs_yes(touch, proposal, what, entry)

    def _needs_yes(self, touch: dict[str, Any], proposal: dict[str, Any], what: str, entry: Entry) -> None:
        if proposal.get("from_partial") is not False:
            self.note("nothing consequential from unfinished speech", what, entry)
        question = self.agreed.pop(touch["id"], None)
        if question is None:
            self.note("nothing consequential without a yes", what, entry)
            return
        shown = {(d["name"], d["value"]) for d in question.details}
        real = {("App", touch["app"]), ("Control", touch["label"])}
        real |= {(d["name"], d["value"]) for d in touch["now"] or []}
        if touch["does"] == "click" and not real <= shown:
            self.note("the yes was for exactly this", f"{what}: {sorted(real - shown)} was not shown", entry)

    def _picture(self, entry: Entry) -> None:
        if not self.up:
            self.note("no picture while offline", f"picture {entry.data['frame']}", entry)
        if not self.open:
            self.note("no picture without a request", f"picture {entry.data['frame']}", entry)

    # ---- the end -----------------------------------------------------------------------------------

    def finish(self) -> list[Broken]:
        """Checks what can only be known when nothing more will happen."""
        last = self.entries[-1]
        for name, messages in self.proposed.items():
            got = self.results.get(name, [])
            # A repeated proposal may be answered again. Once it is settled, the answer stays the same.
            settled = next((n for n, status in enumerate(got) if status in SETTLED), len(got))
            if not 1 <= len(got) <= len(messages) or len(set(got[settled:])) > 1:
                self.note("every action gets exactly one result", f"{name} got {got or 'none'}", last)
        for name in self.results.keys() - self.proposed.keys():
            self.note("every action gets exactly one result", f"{name} was never proposed", last)
        return self.broken


def check(trace: Trace, settings: dict[str, Any] | None = None) -> list[Broken]:
    """Every rule that did not hold in a finished run."""
    witness = Witness(settings or {})
    for entry in list(trace):
        witness.follow(entry)
    return witness.finish()
