"""A small stage for session tests: a scripted model, a device that answers, and a virtual clock."""

import asyncio

from maximus_server import messages as m
from maximus_server.checker import Checker
from maximus_server.keeping import Judge
from maximus_server.models.scripted import ScriptedModel
from maximus_server.proof import CHECKING
from maximus_server.runtime import Options
from maximus_server.seeing import Area, Frame
from maximus_server.session import LiveSession
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual

#: A check that finds nothing wrong, however many steps there are.
WORKS = "\n".join([*(f"yes a{n}" for n in range(1, 100)), "yes goal"])


class Stage:
    def __init__(self, answers=(), checks=(), *, obey=True, first=0.05, per_piece=0.005, options=None,
                 then="wait", then_check=WORKS, keeps=(), core=None):  # fmt: skip
        self.model = ScriptedModel(answers, first=first, per_piece=per_piece, then=then)
        self.check_model = ScriptedModel(checks, first=0.05, then=then_check)
        self.judge_model = ScriptedModel(keeps, first=0.05, then="none")
        self.core = (
            core or {}
        )  #: What the device answers to a line for the lasting memory: status and reason.
        self.events = []
        self.obey = obey
        self.drops = True  #: Says at once that a change made it drop the steps that it had not begun.
        self.out = {}  #: Steps without a result, and their ``rev``.
        self.runtime = DirectRuntime(self.on_event)
        self.session = LiveSession(
            self.model,
            self.runtime,
            checker=Checker(self.check_model),
            judge=Judge(self.judge_model),
            options=options or Options(),
        )
        self.runtime.session = self.session
        self.shows_again = True  #: Sends a picture on a new connection, as the contract asks.
        reconnected = self.session.reconnected

        def back(runtime, hello):
            reconnected(runtime, hello)
            if self.shows_again:
                self.show()

        self.session.reconnected = back
        self.shown, self.changes = 0, []
        self.ask, self.numbered = 0, set()

    # -- the device
    def on_event(self, topic, data):
        self.events.append((asyncio.get_running_loop().time(), topic, data))
        if topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            self.out[data["id"]] = data["rev"]
        if topic == m.TASK and self.drops and not self.obey:
            for name in [name for name, rev in self.out.items() if rev < data["rev"]]:
                asyncio.get_running_loop().call_soon(self.finish, name, "cancelled", False)
        if topic == m.KEEP and self.core is not None:
            status = "undone" if data.get("undo") else self.core.get("status", "saved")
            if status is not None:
                asyncio.get_running_loop().call_later(0.03, self.kept, data["id"], status)
        if topic == m.ACTION and self.obey and data["kind"] in m.INPUT_KINDS:
            asyncio.get_running_loop().call_later(0.03, self.finish, data["id"])

    def finish(self, action_id, status="done", picture=True, *, serious=None):
        """``serious`` is what the core says of the real control. An older one says nothing."""
        self.out.pop(action_id, None)
        frame = self.shown or None
        self.session.result(m.Result(self.session.epoch, action_id, status, frame, serious=serious))
        if picture:
            self.show()

    def kept(self, line, status="saved"):
        reason = "" if status in ("saved", "undone") else self.core.get("reason", "")
        self.session.kept(m.Kept(self.session.epoch, line, status, reason))

    def show(self, data=None, *, changed=None):
        """``changed`` is the part of the screen that is new, as ``(x, y, width, height)``. The Mac app knows it."""
        self.shown += 1
        at = int(asyncio.get_running_loop().time() * 1000)
        self.changes += [Area(*changed, self.shown)] if changed else []
        areas = tuple(self.changes) if changed else None
        self.session.picture(Frame(self.shown, at, 1, "image/png", data or b"p%d" % self.shown, areas))

    # -- the person
    async def say(self, *texts, utterance="u1", gap=0.2, final=True):
        if utterance not in self.numbered and self.ask is not None:
            self.numbered.add(utterance)
            self.ask += 1
            self.session.control(m.Control(self.session.epoch, "asked", self.ask))
        for i, text in enumerate(texts):
            last = i == len(texts) - 1
            self.session.heard(m.WordUpdate(utterance, text, final and last))
            await asyncio.sleep(gap)

    def type(self, text):
        self.session.typed(m.Typed(self.session.epoch, text))

    # -- what came out
    def of(self, topic):
        return [d for _, t, d in self.events if t == topic]

    @property
    def actions(self):
        return self.of(m.ACTION)

    @property
    def labels(self):
        return [a.get("target", {}).get("label") or a["kind"] for a in self.actions]

    @property
    def states(self):
        return [(t["state"], t["rev"]) for t in self.of(m.TASK)]

    @property
    def every_reply(self):
        return [s["text"] for s in self.of(m.SAY)]

    @property
    def said(self):
        """The same without what is only said while a check is out."""
        return [text for text in self.every_reply if not text.endswith(CHECKING)]

    def heard_by_model(self, index=-1):
        return self.model.asked[index].messages[-1].text


def rule_breaks(events):
    """What a device would refuse. Every number is settled once: by ``ignored``, or by an end with it or a newer one.

    An unfinished task must not be replaced by another one either, because that cancels its steps. The end of a
    newer number spares words that are still being spoken, so ``ignored`` may still answer those.

    A reply is shown only for the task that ``working`` or ``asking`` named last, under an open number.
    """
    answered = set()
    current = None
    breaks, settled, running, last_end, epoch, numbered = [], set(), None, None, 0, False
    for at, topic, data in events:
        ask, state = data.get("ask"), data.get("state")
        numbered = numbered or ask is not None
        if numbered and ask is None and topic in (m.TASK, m.ACTION):
            breaks.append(f"{at:.1f} s: {state or data['kind']} without a number")
        if data.get("epoch", 0) > epoch:
            epoch, running, current = data["epoch"], None, None  # Stop ended it
        if topic == m.SAY and numbered and data["task"] != current:
            breaks.append(f"{at:.1f} s: a reply for {data['task']}, which is not shown")
        if topic not in (m.TASK, m.ACTION) or ask is None or data == last_end:
            continue  # an end is said again after a lost connection
        if (
            last_end
            and state in ("working", "asking")
            and (data["task"], ask) == (last_end["task"], last_end["ask"])
        ):
            continue  # so is the name of its task, in case that was lost too. It changes nothing
        if ask in settled and not (state == "ignored" and ask not in answered):
            breaks.append(f"{at:.1f} s: {state or data['kind']} for {ask}, which is settled")
        elif state == "ignored":
            settled |= {ask}
            answered |= {ask}
        elif state in ("done", "failed"):
            settled |= set(range(ask + 1))
            answered |= {ask}
            running, last_end = None, data
        elif topic == m.TASK and state != "listening":  # which never changes the current task
            if running is not None and running[0] != data["task"] and running[1] not in settled:
                breaks.append(f"{at:.1f} s: {data['task']} replaces {running[0]}")
            running, current = (data["task"], ask), data["task"]
    return breaks


def play(scene, *args, seconds=5.0, breaks=0, stage=None, faults=False, sees=True, **kwargs):
    """Runs ``scene(stage)`` and lets things settle; fails if any background work raised, but for ``faults``."""

    async def main():
        s = (stage or Stage)(*args, **kwargs)
        if sees:
            s.show()
        await scene(s)
        await asyncio.sleep(seconds)
        s.runtime.close()
        assert faults or s.runtime.failures == []
        found = rule_breaks(s.events)
        assert len(found) == breaks, found
        return s

    return run_virtual(main())
