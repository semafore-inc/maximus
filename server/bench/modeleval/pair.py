"""A small model first, and a stronger one only where a stated rule says so: what that would cost and save.

Nothing more is asked for this. Both models have answered every question already, so the pair is put together
from their answers: where the rule fires, the stronger model's answer counts, after the small one's. The
person waits for both then, and both are paid for.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace

from .run import Asked, Checked, ModelRun

#: Each rule, as the report states it.
RULES: Mapping[str, str] = {
    "unsure": (
        "The stronger model is asked when the small one's answer shows doubt by itself: it has no step and "
        "does not end the request or show something (only wait, ask or fail, or nothing), it has a line that "
        "is not in the format, it was cut off, or the model failed. A check goes on when any verdict is "
        "unsure. A server can apply this rule as it is."
    ),
    "wrong": (
        "The stronger model is asked whenever the small one's answer is not the accepted one. No server can "
        "know that. It is the most that any rule for passing on could reach with these two models."
    ),
}


def _goes_on(rule: str, one: Asked) -> bool:
    if rule == "unsure":
        return bool(one.error) or one.judged.unsure
    return bool(one.error) or not one.judged.right


def _check_goes_on(rule: str, one: Checked) -> bool:
    if rule == "unsure":
        return bool(one.error) or one.unsure > 0
    return bool(one.error) or one.right < one.items


def _sum(one: float | None, other: float | None) -> float | None:
    return None if one is None and other is None else (one or 0.0) + (other or 0.0)


def _after(wait: float, time: float | None) -> float | None:
    return None if time is None else wait + time


def _both(fast: Asked, deep: Asked) -> Asked:
    return replace(
        deep,
        ttft_s=_after(fast.total_s, deep.ttft_s),
        first_step_s=_after(fast.total_s, deep.first_step_s),
        total_s=fast.total_s + deep.total_s,
        prompt_tokens=fast.prompt_tokens + deep.prompt_tokens,
        cached_tokens=fast.cached_tokens + deep.cached_tokens,
        output_tokens=fast.output_tokens + deep.output_tokens,
        estimated=fast.estimated or deep.estimated,
        usd=_sum(fast.usd, deep.usd),
        second=True,
    )


def _both_checked(fast: Checked, deep: Checked) -> Checked:
    return replace(
        deep,
        total_s=fast.total_s + deep.total_s,
        prompt_tokens=fast.prompt_tokens + deep.prompt_tokens,
        output_tokens=fast.output_tokens + deep.output_tokens,
        estimated=fast.estimated or deep.estimated,
        usd=_sum(fast.usd, deep.usd),
        second=True,
    )


def name_of(fast: str, deep: str, rule: str) -> str:
    """What a pair is called in the report."""
    return f"{fast}, then {deep} if {rule}"


def together(fast: ModelRun, deep: ModelRun, rule: str) -> ModelRun:
    """The run that the two would have made as a pair. What the stronger one was not asked stays as it is."""
    if rule not in RULES:
        raise ValueError(f"the rule can only be one of: {', '.join(RULES)}")
    answers = {(one.case, one.index): one for one in deep.asked}
    checks = {one.case: one for one in deep.checked}
    asked = tuple(
        _both(one, answers[one.case, one.index])
        if _goes_on(rule, one) and (one.case, one.index) in answers
        else one
        for one in fast.asked
    )
    checked = tuple(
        _both_checked(one, checks[one.case]) if _check_goes_on(rule, one) and one.case in checks else one
        for one in fast.checked
    )
    return ModelRun(name_of(fast.name, deep.name, rule), asked, checked, fast.no_audio)


__all__ = ["RULES", "name_of", "together"]
