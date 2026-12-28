"""A stage for the thin loop: a scripted model and reviewer, a device that answers, and a virtual clock."""

import asyncio

from stage import rule_breaks

from maximus_server import messages as m
from maximus_server.controls import Control
from maximus_server.models import ModelError
from maximus_server.models.scripted import ScriptedModel
from maximus_server.runtime import Options
from maximus_server.seeing import Area, Frame
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual
from maximus_server.thin.reviewing import Judged, Review
from maximus_server.thin.session import ThinSession

FINISHED = Review(Judged.FINISHED)

SEND = 'click 900 900 button "Send"'
BODY = 'click 500 500 field "Body"'


class ScriptedReviewer:
    """Gives these reviews one after the other, and then always ``then``."""

    def __init__(self, reviews=(), then=FINISHED, takes=0.1):
        self.reviews, self.then, self.takes = list(reviews), then, takes
        self.looks, self.cancelled = [], 0

    async def review(self, look):
        self.looks.append(look)
        found = self.reviews.pop(0) if self.reviews else self.then
        try:
            await asyncio.sleep(self.takes)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        if isinstance(found, ModelError):
            raise found
        return found


class Stage:
    """``reacts`` says what an input step does to the screen: ``True`` for a new picture."""

    def __init__(self, answers=(), *, reviewer="finishes", options=None, then="wait", first=0.05, per_piece=0.002,
                 untargeted=False, statuses=None, reacts=True, answers_steps=True, controls=(), serious=None, more=None):  # fmt: skip
        self.model = ScriptedModel(answers, first=first, per_piece=per_piece, then=then)
        self.reviewer = ScriptedReviewer() if reviewer == "finishes" else reviewer
        self.runtime = DirectRuntime(self.on_event)
        self.session = ThinSession(
            self.model, self.runtime, reviewer=self.reviewer, options=options or Options()
        )
        self.session.takes(untargeted_type=untargeted)
        self.runtime.session = self.session
        self.events, self.out = [], {}
        self.statuses, self.reacts, self.answers_steps = dict(statuses or {}), reacts, answers_steps
        self.more, self.serious = dict(more or {}), serious
        self.names = tuple(controls)
        self.shown, self.changes, self.ask, self.numbered = 0, [], 0, set()

    # -- the device
    def on_event(self, topic, data):
        self.events.append((asyncio.get_running_loop().time(), topic, data))
        if topic == m.TASK:
            for name, rev in list(self.out.items()):
                if rev < data["rev"] and not self.answers_steps:
                    asyncio.get_running_loop().call_soon(
                        lambda n=name: self.finish(n, "cancelled", picture=False)
                    )
        if topic == m.ACTION and data["kind"] in m.INPUT_KINDS:
            self.out[data["id"]] = data["rev"]
            if self.answers_steps:
                asyncio.get_running_loop().call_later(0.03, self._answer, data)

    def _answer(self, data):
        label = (
            data.get("target", {}).get("label")
            or "+".join(data.get("keys", ()))
            or data.get("app")
            or data["kind"]
        )
        found = self.statuses.get(label, "done")
        if isinstance(found, list):
            found = found.pop(0) if found else "done"
        status, _, reason = found.partition(" ")
        shows = status == "done" and (self.reacts(data) if callable(self.reacts) else self.reacts)
        self.finish(data["id"], status, picture=shows, reason=reason or None, **self.more.get(label, {}))

    def finish(self, action_id, status="done", *, picture=True, reason=None, **more):
        if self.out.pop(action_id, None) is None:
            return
        more = {"serious": self.serious, **more}
        self.session.result(
            m.Result(self.session.epoch, action_id, status, self.shown or None, reason, **more)
        )
        if picture:
            asyncio.get_running_loop().call_later(0.1, self.show)

    def show(self, data=None, *, changed=None):
        self.shown += 1
        at = int(asyncio.get_running_loop().time() * 1000)
        self.changes += [Area(*changed, self.shown)] if changed else []
        areas = tuple(self.changes) if changed else None
        self.session.picture(Frame(self.shown, at, 1, "image/png", data or b"p%d" % self.shown, areas))
        if self.names:
            self.session.controls(m.Names(self.session.epoch, self.shown, self.names))

    # -- the person
    def number(self, name="", source=None):
        self.ask += 1
        self.numbered.add(name)
        self.session.control(m.Control(self.session.epoch, "asked", self.ask, source))

    async def say(self, *texts, utterance="u1", gap=0.2, final=True):
        if utterance not in self.numbered:
            self.number(utterance)
        for at, text in enumerate(texts):
            last = at == len(texts) - 1
            self.session.heard(m.WordUpdate(utterance, text, final and last))
            await asyncio.sleep(gap)

    def type(self, text):
        self.ask += 1
        self.session.typed(m.Typed(self.session.epoch, text, self.ask))

    def stop(self):
        self.session.control(m.Control(self.session.epoch + 1, "stop"))
        self.out = {}

    # -- what came out
    def of(self, topic):
        return [d for _, t, d in self.events if t == topic]

    @property
    def actions(self):
        return self.of(m.ACTION)

    @property
    def did(self):
        """Each step in a word: the text typed, the keys, the app, or the label that was clicked."""
        return [_did(a) for a in self.actions]

    @property
    def states(self):
        return [t["state"] for t in self.of(m.TASK)]

    @property
    def end(self):
        return self.states[-1] if self.states else None

    @property
    def said(self):
        return [s["text"] for s in self.of(m.SAY)]

    def question(self, index=-1):
        """The text of one question to the model."""
        return self.model.asked[index].messages[-1].text


def _did(action):
    if action["kind"] == "type":
        return f"type {action['text']}"
    if "keys" in action:
        return "+".join(action["keys"])
    if "app" in action:
        return f"open {action['app']}"
    return action.get("target", {}).get("label") or action["kind"]


def play(scene, answers=(), *, seconds=5.0, sees=True, breaks=0, stage=Stage, **kwargs):
    """Runs ``scene(stage)`` and lets things settle. Fails if any work raised or a rule of the contract broke."""

    async def main():
        s = stage(answers, **kwargs)
        if sees:
            s.show()
        done = scene(s)
        if done is not None:
            await done
        await asyncio.sleep(seconds)
        s.runtime.close()
        assert s.runtime.failures == []
        found = rule_breaks(s.events)
        assert len(found) == breaks, found
        return s

    return run_virtual(main(), start=1_000_000.0)


def typed(text):
    """A scene in which the person only types this."""
    return lambda s: s.type(text)


FIELD = Control("Body", "field", 500, 500)
SEARCH = Control("Search", "button", 200, 100)
