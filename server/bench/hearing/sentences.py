"""Sentences to read out, in the style of real requests. All of them are invented."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Line:
    """One sentence, and the names in it that must be right."""

    name: str
    text: str
    names: tuple[str, ...] = ()


def _line(name: str, text: str, *names: str) -> Line:
    return Line(name, text, names)


LINES = (
    _line(
        "01-earnings",
        "Do some research on Nvidia's Q3 2026 earnings call and put the numbers in a new spreadsheet.",
        "Nvidia",
    ),
    _line(
        "02-claude-code",
        "Open Claude Code and start a new session in the maximus folder.",
        "Claude Code",
        "maximus",
    ),
    _line("03-budget", "Rename the file to budget 2027 final and move it to the invoices folder."),
    _line(
        "04-draft", "Send the draft to Priya Raman, but do not send it to Marcus.", "Priya", "Raman", "Marcus"
    ),
    _line("05-timer", "Set the timer to 25 minutes. No, make it 45."),
    _line("06-pull-request", "Go to github.com and open pull request 1482.", "GitHub"),
    _line("07-cell", "Change cell B12 to 3,750 dollars and make it bold."),
    _line("08-table", "Book a table for 7 people on the 14th of March at half past 6."),
    _line("09-side-by-side", "Open Figma, then Slack, and put them side by side.", "Figma", "Slack"),
    _line("10-hide", "Don't delete the old version, just hide it."),
    _line(
        "11-flights",
        "Search for flights from Zurich to Bengaluru on the 9th of January.",
        "Zurich",
        "Bengaluru",
    ),
    _line(
        "12-upgrade",
        "Write to Siobhan that the Kubernetes upgrade moves to version 1.34.",
        "Siobhan",
        "Kubernetes",
    ),
    _line("13-volume", "Turn the volume down to 30% and pause Spotify.", "Spotify"),
    _line("14-wrong-window", "Stop, that is the wrong window. Go back to Google Chrome.", "Google Chrome"),
    _line(
        "15-growth", "Add a column called year over year growth and fill in 12.5% for Alphabet.", "Alphabet"
    ),
    _line("16-key", "Reply that I will never share the API key, and don't attach the log file.", "API"),
    _line("17-section", "Scroll down to section 4.2 and copy the second paragraph."),
    _line("18-title", "Make the title blue, actually no, leave it black."),
    _line("19-roadmap", "Create a Notion page called Q4 roadmap with 3 headings.", "Notion"),
    _line("20-orders", "Call the PostgreSQL table customer orders, not customer order.", "PostgreSQL"),
)
