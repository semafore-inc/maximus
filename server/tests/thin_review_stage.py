"""A reviewer with a scripted model, and made-up steps for it to look at."""

from maximus_server import messages as m
from maximus_server.conversation import Picture
from maximus_server.models.scripted import ScriptedModel
from maximus_server.seeing import Frame
from maximus_server.testing.virtual import run_virtual
from maximus_server.thin.review import ThinkingReviewer
from maximus_server.thin.reviewing import Look, StepSeen


def frame(number, data=None, display=1):
    return Frame(number, number * 100, display, "image/png", data or f"picture {number}".encode())


def click(label, role="button"):
    return m.Action("click", x=500, y=300, target=m.Target(label, role))


def types(text, label="B2", role="cell"):
    return m.Action("type", text=text, target=m.Target(label, role))


def key(*keys):
    return m.Action("key", keys=keys)


def step(action, status="done", at=1, *, seen=True, reason=""):
    """A step between the pictures ``at`` and ``at + 1``. ``seen=False``: the second one has not come."""
    return StepSeen(action, status, reason, frame(at), frame(at + 1) if seen else None)


def look(*steps, request="put 40 into B2", latest=None, says_done=False):
    newest = max((s.after.number for s in steps if s.after), default=1)
    return Look(request, steps, latest or frame(newest), says_done)


def review(what, *answers, **more):
    """The review, and the model that was asked for it."""
    model = ScriptedModel(list(answers), then="")
    return run_virtual(ThinkingReviewer(model, **more).review(what)), model


def words(model, question=0):
    """All text of a question."""
    return "\n".join(message.text for message in model.asked[question].messages)


def pictures(model, question=0):
    """The pictures of a question, by what they hold."""
    return [p.data for msg in model.asked[question].messages for p in msg.parts if isinstance(p, Picture)]
