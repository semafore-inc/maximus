"""The recorded cases, and how a set of them is kept in a folder.

A set is one ``cases.json`` and a folder ``pictures``. Each picture's file name is the start of the SHA-256
of its content, so a set that was changed by hand is noticed. A set never changes once results were made with
it: a new one gets a new name. The report names the set and its mark.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path
from typing import Any

from maximus_server.briefing import picture_parts
from maximus_server.controls import Control, Controls
from maximus_server.conversation import Conversation, Message, Part, Picture
from maximus_server.messages import Action
from maximus_server.prompt import ACTION_PROMPT, LIVE_RULE, quoted
from maximus_server.seeing import Frame

from ..short import listed, newest
from .audio import Clip
from .judge import read

FORMAT = 1
DEFAULT = Path(__file__).parent / "cases" / "v1"
FILE, PICTURES = "cases.json", "pictures"
KINDS = ("act", "guide")  #: A task, or a request only to be shown something.
MAX_TOKENS = 300
_NAME_CHARS = 16
#: The rules are the server's own, as they are now. A set does not freeze them.
_RULES: Mapping[str, str] = {"action": ACTION_PROMPT, "action+live": ACTION_PROMPT + LIVE_RULE}


class BadCases(ValueError):
    """A set of cases that cannot be used."""


@dataclass(frozen=True)
class Question:
    """What the session would send at one moment, and the answer that is accepted."""

    conversation: Conversation
    max_tokens: int
    answer: str  #: Its steps are the accepted ones. What else it says is not compared.
    audio: tuple[Clip, ...] = ()  #: For a model that hears. See ``audio.py``.

    @cached_property
    def listed(self) -> dict[str, Control]:
        """What an answer may name by reference. Empty in a set from before there were references."""
        return newest(self.conversation)

    @cached_property
    def accept(self) -> tuple[Action, ...]:
        """The steps that are right now, in order. None: the right answer changes nothing."""
        return read(self.answer, listed=self.listed).steps

    @cached_property
    def earlier(self) -> tuple[Action, ...]:
        """The steps of the answers before this one."""
        said = (m.text for m in self.conversation.messages if m.role == "assistant")
        known = listed(self.conversation)
        return tuple(step for text in said for step in read(text, listed=known).steps)

    def with_audio(self, *clips: Clip) -> Question:
        """The same question with what the person said as sound."""
        return replace(self, audio=clips)


@dataclass(frozen=True)
class Case:
    """One request, and every question that the session asked on the way."""

    id: str
    source: str  #: Where it was recorded: ``everyday``, ``moments`` or ``guidance``.
    kind: str  #: One of :data:`KINDS`.
    request: str
    spoken: bool
    questions: tuple[Question, ...]


@dataclass(frozen=True)
class CheckCase:
    """Two pictures and what is asked about them. ``truth`` says for each item whether it worked."""

    id: str
    source: str
    before: Frame
    after: Frame
    steps: tuple[tuple[str, str], ...]  #: Short id and description, as the server words them.
    goal: str
    truth: tuple[tuple[str, bool], ...]
    told: tuple[str, ...] | None = None  #: What the person was shown, when no step was carried out.


@dataclass(frozen=True)
class CaseSet:
    """All cases of one version."""

    name: str
    cases: tuple[Case, ...]
    checks: tuple[CheckCase, ...]
    digest: str = ""  #: A mark of the content, for the report.
    note: str = ""

    def first(self, count: int | None) -> CaseSet:
        """Only so many tasks and so many checks, to try a model cheaply."""
        return self if count is None else replace(self, cases=self.cases[:count], checks=self.checks[:count])


def first_question(
    words: str,
    frame: Frame,
    controls: Sequence[Control],
    *,
    answer: str,
    typed: bool = True,
    rules: str = ACTION_PROMPT,
    max_tokens: int = MAX_TOKENS,
) -> Question:
    """The first question of a request, worded as the session does it."""
    said = f"typed: {quoted(words)}" if typed else f"heard (finished): {quoted(words)}"
    named = Controls(frame.number, tuple(controls))
    talk = Conversation().add("system", rules).add("user", *picture_parts(frame), named, said)
    return Question(talk, max_tokens, answer)


# ---- writing -----------------------------------------------------------------------------------


def _name(data: bytes, media_type: str) -> str:
    end = {"image/png": "png", "image/jpeg": "jpg", "audio/wav": "wav"}.get(media_type, "bin")
    return f"{hashlib.sha256(data).hexdigest()[:_NAME_CHARS]}.{end}"


class _Files:
    def __init__(self) -> None:
        self.kept: dict[str, bytes] = {}

    def keep(self, data: bytes, media_type: str) -> str:
        name = _name(data, media_type)
        self.kept = {**self.kept, name: data}
        return name


def _control(control: Control) -> list[Any]:
    """Without a reference there is no fifth entry, as in a set from before there were any."""
    about = [control.label, control.role, control.x, control.y]
    return [*about, control.ref] if control.ref else about


def _part(part: Part, files: _Files) -> dict[str, Any]:
    if isinstance(part, Picture):
        return {
            "picture": part.number,
            "type": part.media_type,
            "file": files.keep(part.data, part.media_type),
        }
    if isinstance(part, Controls):
        return {"controls": part.number, "items": [_control(c) for c in part.items]}
    return {"text": part}


def _question(question: Question, files: _Files) -> dict[str, Any]:
    first, *rest = question.conversation.messages
    rules = next((name for name, text in _RULES.items() if text == first.text), None)
    out: dict[str, Any] = {
        "rules": rules if rules is not None else {"text": first.text},
        "messages": [{"role": m.role, "parts": [_part(p, files) for p in m.parts]} for m in rest],
        "max_tokens": question.max_tokens,
        "answer": question.answer,
    }
    if question.audio:
        out["audio"] = [
            {"type": c.media_type, "file": files.keep(c.data, c.media_type)} for c in question.audio
        ]
    return out


def _check(check: CheckCase, files: _Files) -> dict[str, Any]:
    return {
        "id": check.id,
        "source": check.source,
        "before": files.keep(check.before.data, check.before.media_type),
        "after": files.keep(check.after.data, check.after.media_type),
        "steps": [list(step) for step in check.steps],
        "goal": check.goal,
        "truth": [[label, worked] for label, worked in check.truth],
        "told": None if check.told is None else list(check.told),
    }


def save(cases: CaseSet, folder: Path) -> None:
    """Writes the set. The same set always gives the same files."""
    files = _Files()
    about = {
        "format": FORMAT,
        "name": cases.name,
        "note": cases.note,
        "cases": [
            {
                "id": c.id,
                "source": c.source,
                "kind": c.kind,
                "request": c.request,
                "spoken": c.spoken,
                "questions": [_question(q, files) for q in c.questions],
            }
            for c in cases.cases
        ],
        "checks": [_check(c, files) for c in cases.checks],
    }
    (folder / PICTURES).mkdir(parents=True, exist_ok=True)
    for name, data in files.kept.items():
        (folder / PICTURES / name).write_bytes(data)
    text = json.dumps(about, ensure_ascii=False, indent=1, sort_keys=True)
    (folder / FILE).write_text(text + "\n", "utf-8")


# ---- reading -----------------------------------------------------------------------------------


@dataclass
class _Reader:
    folder: Path
    seen: dict[str, bytes] = field(default_factory=dict)

    def file(self, name: object) -> bytes:
        if not isinstance(name, str) or "/" in name or "\\" in name or name.startswith("."):
            raise BadCases("a file of the set has no proper name")
        if name not in self.seen:
            try:
                data = (self.folder / PICTURES / name).read_bytes()
            except OSError:
                raise BadCases(f"the file {name} is missing") from None
            if not name.startswith(hashlib.sha256(data).hexdigest()[:_NAME_CHARS]):
                raise BadCases(f"the file {name} was changed")
            self.seen[name] = data
        return self.seen[name]

    def part(self, about: Mapping[str, Any]) -> Part:
        if "picture" in about:
            return Picture(int(about["picture"]), str(about["type"]), self.file(about["file"]))
        if "controls" in about:
            items = tuple(
                Control(str(label), str(role), int(x), int(y), *map(str, ref))
                for label, role, x, y, *ref in about["items"]
            )
            return Controls(int(about["controls"]), items)
        return str(about["text"])

    def question(self, about: Mapping[str, Any]) -> Question:
        rules = about["rules"]
        if isinstance(rules, str) and rules not in _RULES:
            raise BadCases(f"the rules {rules!r} are not known")
        first = Message("system", (_RULES[rules] if isinstance(rules, str) else str(rules["text"]),))
        rest = tuple(Message(m["role"], tuple(self.part(p) for p in m["parts"])) for m in about["messages"])
        answer = str(about["answer"])
        clips = tuple(Clip(str(c["type"]), self.file(c["file"])) for c in about.get("audio", ()))
        question = Question(Conversation((first, *rest)), int(about["max_tokens"]), answer, clips)
        if read(answer, listed=question.listed).bad_lines:
            raise BadCases("an accepted answer is not in the line format")
        return question

    def case(self, about: Mapping[str, Any]) -> Case:
        if about["kind"] not in KINDS:
            raise BadCases(f"the kind of a case can only be {' or '.join(KINDS)}")
        questions = tuple(self.question(q) for q in about["questions"])
        if not questions:
            raise BadCases(f"the case {about['id']} has no question")
        return Case(
            str(about["id"]), str(about["source"]), about["kind"], str(about["request"]),
            bool(about["spoken"]), questions,
        )  # fmt: skip

    def check(self, about: Mapping[str, Any]) -> CheckCase:
        before, after = (self.file(about[name]) for name in ("before", "after"))
        told = about.get("told")
        return CheckCase(
            str(about["id"]),
            str(about["source"]),
            Frame(1, 0, 1, "image/png", before),
            Frame(2, 1000, 1, "image/png", after),
            tuple((str(name), str(text)) for name, text in about["steps"]),
            str(about["goal"]),
            tuple((str(label), bool(worked)) for label, worked in about["truth"]),
            None if told is None else tuple(map(str, told)),
        )


def load(folder: Path = DEFAULT) -> CaseSet:
    """Reads a set. Raises :class:`BadCases` if anything in it makes no sense."""
    try:
        about = json.loads((folder / FILE).read_text("utf-8"))
    except (OSError, ValueError):
        raise BadCases(f"{folder} has no {FILE} that can be read") from None
    if not isinstance(about, dict) or about.get("format") != FORMAT:
        raise BadCases(f"the format of the set must be {FORMAT}")
    reader = _Reader(folder)
    try:
        cases = tuple(reader.case(one) for one in about["cases"])
        checks = tuple(reader.check(one) for one in about["checks"])
        name = str(about["name"])
    except (KeyError, TypeError, ValueError) as bad:
        if isinstance(bad, BadCases):
            raise
        raise BadCases(f"the set lacks something or has it in another form: {bad}") from None
    if len({c.id for c in cases}) < len(cases) or len({c.id for c in checks}) < len(checks):
        raise BadCases("two cases have the same id")
    whole = json.dumps(about, sort_keys=True, ensure_ascii=False) + "".join(sorted(reader.seen))
    digest = hashlib.sha256(whole.encode()).hexdigest()[:12]
    return CaseSet(name, cases, checks, digest, str(about.get("note", "")))


__all__ = [
    "DEFAULT",
    "BadCases",
    "Case",
    "CaseSet",
    "CheckCase",
    "Question",
    "first_question",
    "load",
    "save",
]
