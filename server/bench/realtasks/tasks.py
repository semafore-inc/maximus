"""The tasks, from easy to hard. All are harmless, and each begins from a state that is easy to set up."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Task:
    """What a person sets up, types and looks for."""

    name: str
    start: str  #: How the screen has to look before.
    say: str  #: Exactly these words, on both servers.
    finished: str  #: What has to be true for a yes. Everything else is a no.
    reset: str


TASKS = (
    Task(
        "open an app",
        "Calculator is not running. One browser window is open and in front.",
        "open the calculator",
        "Calculator is in front.",
        "Quit Calculator.",
    ),
    Task(
        "search the web",
        "One browser window with one empty tab is in front.",
        "search the web for the height of the Matterhorn",
        "A page of results for these words shows. The words stand in the search once, not twice.",
        "Close the tab and open an empty one.",
    ),
    Task(
        "write a note",
        "Notes is open with the list of notes. No note is being edited. The browser is in front.",
        "make a new note and write buy two lemons",
        "There is one new note, with these three words once. No other note has changed.",
        "Delete the new note.",
    ),
    Task(
        "three rows",
        "Numbers is not running. The browser is in front.",
        "make a new empty spreadsheet and write apples, pears and plums below each other in the first column",
        "Three cells below each other in the first column hold one of the words each, in this order.",
        "Close the spreadsheet without saving, and quit Numbers.",
    ),
    Task(
        "look up and write down",
        "TextEdit has one new empty document. The browser with one empty tab is in front of it.",
        "look up how long the river Rhine is and write the length into the open TextEdit document",
        "The document holds the length once: about 1,230 km, or about 765 miles.",
        "Close the document without saving, and open a new one. Close the tab and open an empty one.",
    ),
)
