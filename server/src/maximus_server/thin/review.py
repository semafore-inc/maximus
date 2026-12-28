"""The slow half of the thin loop: a model that thinks looks whether a request is getting anywhere.

The model's answer is not simply believed. Nothing is finished while a part of it is missing or a picture from
after the last step has not come, and no note leads around a refusal or to a second mail. See
``review_safety.py``.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing

from .. import text_log
from ..conversation import Conversation
from ..models import ActionModel, End, ForReviews, ModelError
from ..settings import Settings
from . import review_safety as safety
from .review_facts import question_about
from .review_prompt import FORM
from .review_reading import Answer, Unclear, read
from .review_steps import may_be_off_track, nothing_to_judge, waits_for_picture
from .reviewing import Judged, Look, Review, Reviewer

log = logging.getLogger("maximus.review")

#: Seconds for a review with its second question. With little thinking, an answer takes 2 to 8.
MOST_S = 30.0
#: Longer than this, a review does not wait before its second question.
MOST_REST_S = 5.0
#: Room for the lines of an answer. Thinking gets room of its own, see ``Rules.that_think``.
ANSWER_TOKENS = 400
KEEP_CHARS = 600  #: Of an answer that is shown to the model again.


def reviewer_from(settings: Settings, model: ActionModel) -> Reviewer:
    """A reviewer for one session. ``model`` is the one of that session, so that its limit counts reviews too:
    what ``for_session()`` gave, and not the one that all sessions share."""
    if isinstance(model, ForReviews):
        return ThinkingReviewer(model.for_reviews(settings.review_thinking))
    log.info(
        "reviews ask this model as it is, because nobody can tell it for each question how much to think"
    )
    return ThinkingReviewer(model)


class ThinkingReviewer:
    """A :class:`~maximus_server.thin.reviewing.Reviewer` that asks a model. It keeps nothing."""

    def __init__(
        self, model: ActionModel, *, seconds: float = MOST_S, max_tokens: int = ANSWER_TOKENS
    ) -> None:
        self._model, self._seconds, self._max_tokens = model, seconds, max_tokens

    async def review(self, look: Look) -> Review:
        """See :class:`~maximus_server.thin.reviewing.Reviewer`. Asks at most twice."""
        if nothing_to_judge(look):
            log.info("no review: there is no picture from after a step yet")
            return Review(Judged.GOING_ON)
        talk, clock = question_about(look), asyncio.get_running_loop().time
        began = clock()
        try:
            async with asyncio.timeout(self._seconds):
                review = await self._ask(talk, look)
        except TimeoutError:
            log.warning("no review within %.0f s", self._seconds)
            raise ModelError("the review took too long") from None
        log.info(
            "a review: %s after %.0f ms, with %d pictures and %d steps%s",
            review.judged.value, (clock() - began) * 1000, talk.pictures, len(look.steps),
            ", when the model was done" if look.says_done else "",
        )  # fmt: skip
        return review

    async def _ask(self, talk: Conversation, look: Look) -> Review:
        try:
            return await self._once(talk, look)
        except _Unusable as bad:
            log.warning("a review was not usable: %s", bad.why)
            said = bad.text[:KEEP_CHARS] or "(nothing)"
            again = talk.add("assistant", said).add("user", f"I cannot use that: {bad.why}. {FORM}")
        except ModelError as error:
            if not error.again or error.after > MOST_REST_S:
                raise
            log.warning("a review got no answer: %s", error)
            await asyncio.sleep(error.after)
            again = talk
        try:
            return await self._once(again, look)
        except _Unusable as bad:
            raise ModelError(f"there is no usable review: {bad.why}") from None

    async def _once(self, talk: Conversation, look: Look) -> Review:
        text, complete = "", False
        async with aclosing(self._model.stream(talk, max_tokens=self._max_tokens)) as pieces:
            async for piece in pieces:
                if isinstance(piece, End):
                    complete = piece.complete
                else:
                    text += piece
        for line in text.splitlines():
            text_log.wrote(f"review: {line}")
        try:
            return _settle(read(text, complete=complete), look)
        except Unclear as unclear:
            raise _Unusable(str(unclear), text) from None


class _Unusable(Exception):
    """An answer to be asked for once more. ``why`` holds no word of it."""

    def __init__(self, why: str, text: str) -> None:
        super().__init__(why)
        self.why, self.text = why, text


def _settle(answer: Answer, look: Look) -> Review:
    """What of an answer can be so, going by what the pictures can show at all."""
    if answer.judged is Judged.ASK:
        if safety.is_strange(answer.said, look):
            raise Unclear("the question names an address that the person did not name")
        return Review(Judged.ASK, question=safety.safe_question(answer.said))
    if answer.judged is Judged.OFF_TRACK and not may_be_off_track(look):
        return Review(Judged.GOING_ON)
    if answer.judged is Judged.OFF_TRACK:
        return Review(Judged.OFF_TRACK, note=safety.safe_note(answer.said, look))
    waits, still_open = waits_for_picture(look), (*answer.missing, *answer.unsure)
    if answer.judged is Judged.FINISHED and not waits and not still_open:
        return Review(Judged.FINISHED)
    named = tuple(filter(None, still_open))
    # The loop thinks it could stop. So it has to hear what is open, unless the next picture may show that.
    if waits or not named or not (look.says_done or answer.judged is Judged.FINISHED):
        return Review(Judged.GOING_ON)
    return Review(Judged.GOING_ON, note=safety.safe_note(safety.listed(named), look))


__all__ = ["ANSWER_TOKENS", "MOST_S", "ThinkingReviewer", "reviewer_from"]
