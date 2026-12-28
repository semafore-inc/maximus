"""Made-up words in made-up situations, for trying how well a model understands what they mean for the work.

None of them stands in the rules that the model is given. ``right`` holds the first words of every answer
that would be fine, because people themselves would not always agree.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from .addressed import Scene

TRIP = Scene(
    "", "find a train to Porto on Friday and put the times into my notes",
    goal="trains to Porto, into the notes",
    done='6 steps, in "Safari", the last one: click "Search"',
    talk=('The person: "find a train to Porto on Friday and put the times into my notes"',),
)  # fmt: skip
TABLE = Scene(
    "", "make a table of the ten longest rivers in this spreadsheet", goal="table of the ten longest rivers",
    done='14 steps, in "Numbers", the last one: type "Yangtze" into "B4"',
    talk=('The person: "make a table of the ten longest rivers in this spreadsheet"',),
)  # fmt: skip
LETTER = Scene(
    "", "write a mail to Dana that the meeting is moved to Tuesday", goal="mail to Dana, meeting on Tuesday",
    done='4 steps, in "Mail", the last one: type "The meeting is moved" into "Body"',
    talk=('The person: "write a mail to Dana that the meeting is moved to Tuesday"',),
)  # fmt: skip
STUCK = replace(
    TABLE, said="I tried several things, and nothing changes on the screen. What should I do?",
    talk=(
        *TABLE.talk,
        'Maximus: "I tried several things, and nothing changes on the screen. What should I do?"',
    ),
)  # fmt: skip
SEND = replace(
    LETTER, said="The mail is ready. Shall I send it?",
    talk=(*LETTER.talk, 'Maximus: "The mail is ready. Shall I send it?"'),
)  # fmt: skip
SECOND = replace(LETTER, others=("trains to Porto, into the notes", "table of the ten longest rivers"))
IDLE = Scene("", others=("trains to Porto, into the notes", "table of the ten longest rivers"))

_ALL: tuple[tuple[str, Scene, str, dict[str, str]], ...] = (
    ("another task", TABLE, "new", {
        "can you open my calendar": "", "how much money is left on my hosting account": "",
        "play something quiet": "", "okay that's fine what about the newsletter": "",
        "turn on dark mode": "", "uh can you check if Lena has written back": "",
        "let's do the invoices first": "", "I need the parking app for a second": "",
        "actually I'd rather clean up my downloads now": "", "and can you open the weather": "",
        "good enough, now reply to the landlord": "", "wait can you look up when the pharmacy closes": "",
        "forget the rivers let's plan the party": "", "hey open the design file from yesterday": "",
    }),
    ("another task while it waits for an answer", STUCK, "new", {
        "never mind that just open the calendar": "", "open my inbox": "",
        "show me the photos from Sunday": "", "I'll do it later, can you find the lease": "",
    }),
    ("another task instead of sending", SEND, "new", {
        "hold on, first open the budget": "me add", "what's the weather in Porto": "",
    }),
    ("part of the task", TABLE, "add", {
        "with the length in kilometers": "", "and the country next to it": "", "only until row six": "me fix",
        "stop after the Congo": "me fix", "then sort it by length": "",
        "you can take the numbers from Wikipedia": "",
        "is it nearly finished": "", "use the second sheet for that": "me fix",
        "and make the header bold": "",
        "don't delete what is already there": "me fix", "the file is called geography": "",
        "when that's done send it to Dana": "me new", "also the Danube": "me fix",
        "there's a tab with the lengths open already": "",
    }),
    ("part of the trip", TRIP, "add", {
        "in the morning if possible": "me fix", "and the price too": "", "from the main station": "me fix",
        "it asks for a login, use the one that is saved": "",
        "and look for a hotel near the station": "me new",
        "two people": "me fix", "you may have to accept the cookies": "", "the cheapest one": "me fix",
    }),
    ("an answer", STUCK, "add", {
        "try it with the keyboard": "me fix", "click into the cell first": "me fix",
        "just try again": "me fix",
        "it is protected, the password is not needed, click unlock": "me fix",
    }),
    ("an answer about sending", SEND, "add", {
        "yes but change Tuesday to Wednesday": "me fix", "not yet, add a greeting": "me fix",
        "let me read it first": "", "keep it as a draft": "me fix",
    }),
    ("a mistake", TABLE, "fix", {
        "no that's the wrong column": "", "I said rivers not lakes": "", "you skipped the Nile": "me add",
        "that is not what I meant, the names go on the left": "", "undo that, it was right before": "",
        "you are typing into the wrong file": "", "hmm the other sheet": "me add",
    }),
    ("a mistake in the mail", LETTER, "fix", {
        "it's Dana Weber not Dana Klein": "", "not Tuesday, Thursday": "", "that sounds too formal": "me add",
        "the other account please": "me add",
    }),
    ("back to an earlier one", SECOND, "back 1", {
        "okay back to the trains": "", "let's go on with Porto": "",
        "did you find a train? go on with that": "",
        "now finish the thing with the train times": "",
    }),
    ("back to the table", SECOND, "back 2", {
        "let's continue with the rivers": "", "go back to the spreadsheet": "",
        "alright, where were we with the table, go on": "",
    }),
    ("back when nothing goes on", IDLE, "back 2", {
        "you can finish the rivers now": "", "please go on with the table": "",
    }),
    ("something new when nothing goes on", IDLE, "new", {
        "open the notes": "", "write to my sister that I am late": "", "how do I turn off notifications": "",
    }),
    ("not wanted any more", LETTER, "drop", {
        "ah leave it, I'll call Dana": "", "you know what, no mail": "", "I don't need that any more": "",
        "it's fine, I have written it myself": "", "that's enough, thank you": "",
    }),
    ("one of the earlier ones is not wanted", SECOND, "drop 1", {
        "you can forget about the trains, I'm driving": "", "I don't need Porto any more": "",
    }),
    ("for somebody else", TABLE, "other", {
        "did you take the dog out": "me unsure", "yeah I'll be there in ten minutes mom": "",
        "and that was the goal in the ninetieth minute": "", "Jonas can you close the window please": "",
        "no no I told him we would pay on Monday": "", "subscribe to the channel if you liked it": "",
        "pass me the salt": "", "she said the river was completely dry": "unsure",
        "so what do you want for dinner": "", "thanks everybody, let's go on to the next slide": "unsure",
        "open wide, very good": "unsure", "stop it Emma, leave your brother alone": "",
        "mm-hm yeah totally": "unsure",
    }),
    ("for somebody else, during the mail", LETTER, "other", {
        "Dana just walked in, hi Dana": "", "are you coming to the meeting as well": "unsure",
        "the train leaves at nine, hurry up": "",
    }),
)  # fmt: skip


@dataclass(frozen=True)
class Sample:
    """Words in a situation, and which answers are right. ``best`` is the one that is expected."""

    group: str
    scene: Scene
    best: str
    right: frozenset[str]


def _whole(answer: str) -> str:
    alone = answer in ("other", "unsure") or answer.startswith("me ")
    return answer if alone else f"me {answer}"


def samples() -> Iterator[Sample]:
    """All of them."""
    for group, scene, best, all_words in _ALL:
        for words, also in all_words.items():
            fine = frozenset({_whole(best), *([also.replace("me unsure", "unsure")] if also else [])})
            yield Sample(group, replace(scene, words=words), _whole(best), fine)
