"""An opt-in log of the words a request was heard with and of the lines the model wrote.

Every other log of the server holds no word of the person and nothing of the screen. This one does, so it is
off unless ``MAXIMUS_LOG_TEXT=yes`` is set where the server starts, and it is meant for finding out on one's
own computer why the model's answers go wrong. The lines of a model can hold names of controls on the screen.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("maximus.text")
SWITCH = "MAXIMUS_LOG_TEXT"
MAX_TEXT = 400  #: Of one line or one request, so that a pasted document does not fill the log.


def is_on() -> bool:
    """Whether the person who started the server asked for it."""
    return os.environ.get(SWITCH, "").strip().lower() == "yes"


def heard(words: str) -> None:
    """The words a question is asked with."""
    if is_on() and words:
        log.info("heard: %r", words[:MAX_TEXT])


def wrote(line: str) -> None:
    """One line of the model's answer, as it came."""
    if is_on():
        log.info("wrote: %r", line[:MAX_TEXT])


def warn_if_on() -> None:
    """Says once, where everybody sees it, that words are written down."""
    if is_on():
        log.warning("%s=yes: the words that are heard and the model's lines are written to this log", SWITCH)
