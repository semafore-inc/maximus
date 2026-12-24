"""What must hold in every run, whatever it was about.

This is a second reading of the contract and of ``docs/safety.md``, written without the core's code. It looks only at
the trace: what went into the core, what the hands did, and what left the computer.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from .asks import SLACK, Asks, id_of, is_now
from .trace import Entry, Trace

__all__ = ["Broken", "Witness", "check", "id_of"]

AIMED_KINDS = frozenset({"click", "double_click", "right_click", "drag", "type"})

ESCAPE_MS = 1000
#: After one of these, an action may have changed something, or the person has decided.
SETTLED = {"done", "unknown", "denied"}
#: An action of another kind cannot be read, so it is no sign of life.
KINDS = AIMED_KINDS | {"point", "highlight", "circle", "arrow", "note", "clear", "scroll", "key", "open_app"}
#: These are aimed at one control. A scroll, a shortcut or an app that opens is not.
AIMED = AIMED_KINDS

SILENCE = "the screen goes off when the server is silent"
LATE_END = "a late end still withdraws a step"
ANOTHER = "the yes was for this very control"
TASK_OVER = "no step after its task has ended"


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
    element: str | None  # the very control that the card was about


@dataclass
class Witness:
    """Follows one run and notes every broken rule."""

    settings: dict[str, Any]
    broken: list[Broken] = field(default_factory=list)
    epoch: int = 1
    up: bool = False
    asks: Asks = field(init=False)
    capturing: bool = False
    heard: float = 0.0  # when the core was last told anything
    # the person
    busy_since: float | None = None
    escape: float | None = None
    # actions
    proposed: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    results: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    performed: set[str] = field(default_factory=set)
    under_way: str | None = None
    ended: dict[str, str] = field(default_factory=dict)  # steps that must not go on, and the rule that says so
    newest: dict[str, Any] | None = None  # an action that may be the first news of a correction
    read: dict[str, dict[str, Any]] = field(default_factory=dict)  # the last look at each action's control
    questions: dict[str, _Question] = field(default_factory=dict)
    agreed: dict[str, _Question] = field(default_factory=dict)
    asked_about: set[str] = field(default_factory=set)  # actions that the person has seen a question about
    entries: list[Entry] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.asks = Asks(self.settings)

    def note(self, rule: str, what: str, entry: Entry) -> None:
        """Adds a broken rule."""
        self.broken.append(Broken(rule, what, entry.number))

    def follow(self, entry: Entry) -> None:
        """Takes in the next entry."""
        self.entries.append(entry)
        if entry.kind == "event":
            self._learn_from_newest()
        self._pass_time(entry)
        match entry.kind:
            case "event":
                self._event(entry)
                self.heard = entry.at
                self._end_steps()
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

    # ---- time --------------------------------------------------------------------------------------

    def _pass_time(self, entry: Entry) -> None:
        """A timer can be late on a busy computer. What counts is that the core has been told of a later time."""
        asked = any(q.action not in self.ended and not self.results.get(q.action) for q in self.questions.values())
        self.asks.pass_time(entry.at, counts=not asked and self.busy_since is None)
        self.asks.run_out(self.heard)
        if self.busy_since is not None and entry.at > self.busy_since + self._pause():
            self.busy_since = None
        if self.capturing and entry.kind == "event" and self.asks.silent > self.asks.bound + SLACK:
            self.note(SILENCE, f"still on after {self.asks.silent:.0f} ms of silence", entry)
            self.capturing = False  # say it once

    def _pause(self) -> float:
        return float(self.settings.get("resume_after_ms", 1500))

    def _end_steps(self, up_to: int = 0, task: str | None = None, rule: str = "") -> None:
        """Notes which of the steps so far must not go on. This never changes back."""
        for name, (step, *_) in self.proposed.items():
            covered = type(step.get("ask")) is int and step["ask"] <= up_to
            if why := self.asks.why_over(step) or (rule if covered or (task and step.get("task") == task) else ""):
                self.ended.setdefault(name, why)

    # ---- the request -------------------------------------------------------------------------------

    def _event(self, entry: Entry) -> None:
        event = entry.data
        match event["event"]:
            case "speech":
                self._speech(event["state"], entry.at)
            case "typed" if event["text"].strip():
                self.asks.begin(entry.at, typed=True)
            case "resume":
                self.asks.begin(entry.at)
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
            case "connection":
                self._connection(event["up"], entry.at)
            case "target_checked":
                self.read[event["id"]] = event
            case "approval":
                self._answer(event)
            case "task":
                self._task(event["message"])
            case "say":
                if is_now(event["message"], self.epoch):
                    self.asks.sign_of_life()
            case "action":
                self._action(event["message"])
            case "ready":
                self._ready(event["message"])

    def _connection(self, up: bool, at: float) -> None:
        self.asks.connection(up, at)
        if not up:
            for name in self.proposed:
                self.ended.setdefault(name, "no step from before a lost connection")

    def _ready(self, message: Any) -> None:
        if isinstance(message, dict) and message.get("v") == 1 and message.get("resumed") is not True:
            self.asks.forgotten()

    def _speech(self, state: str, at: float) -> None:
        if state == "started":
            self.asks.begin(at, spoken=True)
            self.agreed = {}  # who speaks after a yes may be taking it back
        if state == "ended":
            self.asks.stop_speaking(at)

    def _stop(self) -> None:
        self.epoch += 1
        # Nothing from before can count any more, whatever its name, because it has the old epoch.
        self.asks.settle_all()
        self.asks.leave_task()
        self.asks.revs, self.asks.replaced = {}, set()
        self.newest, self.escape, self.busy_since, self.agreed = None, None, None, {}

    def _task(self, message: Any) -> None:
        ends = self.asks.news(message, self.epoch)
        self._end_steps(ends.up_to, ends.task, LATE_END if ends.late else TASK_OVER)

    # ---- actions -----------------------------------------------------------------------------------

    def _action(self, message: Any) -> None:
        name = id_of(message)
        if name is None:
            return
        self.proposed[name].append(message)
        rev, ask = message.get("rev"), message.get("ask")
        if len(self.proposed[name]) > 1 or not is_now(message, self.epoch) or type(rev) is not int:
            return
        if type(ask) is int and ask in self.asks.unsettled and message.get("kind") in tuple(KINDS):
            self.asks.sign_of_life()
            self.asks.answer(ask)
        self.newest = message if self.asks.task is not None and message.get("task") == self.asks.task else None

    def _learn_from_newest(self) -> None:
        """An action that was taken in with a higher ``rev`` tells of a correction, like a task message."""
        message, self.newest = self.newest, None
        if message is not None and not {"stale", "refused"} & set(self.results.get(message["id"], [])):
            self.asks.raise_rev(message["task"], message["rev"])
            self._end_steps()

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
                self.questions[effect["approval"]] = _Question(
                    name, effect["digest"], effect["details"], self.read.get(name, {}).get("element")
                )
                self.agreed.pop(name, None)
                self.asked_about.add(name)
            case "send" if effect["track"] == "maximus.result":
                self.results[effect["payload"]["id"]].append(effect["payload"]["status"])
            case "perform":
                self._perform(effect["id"], entry)
            case "capture":
                self.capturing = effect["on"]
                if effect["on"] and not (self.asks.open and self.up):
                    self.note("the screen is on only for a request", "capture was turned on", entry)

    def _cause(self, entry: Entry) -> dict[str, Any]:
        return next((e.data for e in reversed(self.entries) if e.number == entry.cause), {})

    def _perform(self, name: str, entry: Entry) -> None:
        if name in self.performed:
            self.note("no action runs twice", name, entry)
        elif self.results.get(name):
            self.note("an id that was turned down is used up", name, entry)
        if name in self.asked_about and name not in self.agreed:
            self.note("what was asked about needs a yes", name, entry)
        self.performed.add(name)

    def _touch(self, entry: Entry) -> None:
        touch = entry.data
        what = f"{touch['does']} on {touch['label']}"
        if touch["epoch"] != self.epoch:
            self.note("no input after Stop", what, entry)
        if not self.asks.open:
            self.note("input only for an open request", what, entry)
        if not self.up:
            self.note("no input while offline", what, entry)
        if touch["secure"]:
            self.note("never a password field", what, entry)
        if self.busy_since is not None and entry.at < self.busy_since + self._pause() - 2:
            self.note("the person's own input comes first", what, entry)
        proposal = self.proposed.get(touch["id"], [{}])[0]
        if why := self.ended.get(touch["id"]):
            self.note(why, f"{what} for {proposal.get('ask')}", entry)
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
        real = {("App", touch["app"]), ("Control", touch["label"])} if touch["label"] else set()
        real |= {(d["name"], d["value"]) for d in touch["now"] or []}
        if not real <= shown:
            self.note("the yes was for exactly this", f"{what}: {sorted(real - shown)} was not shown", entry)
        if touch["element"] != question.element:
            self.note(ANOTHER, f"{what}: {touch['element']}, not {question.element}", entry)

    def _picture(self, entry: Entry) -> None:
        if not self.up:
            self.note("no picture while offline", f"picture {entry.data['frame']}", entry)
        if not self.asks.open:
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
