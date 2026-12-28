"""Of two texts of the same sound, the more careful one counts when they disagree about a "do not"."""

import random
from collections import Counter

import pytest

from maximus_server.recognisers import RecogniserError
from maximus_server.recognisers.careful import choose


@pytest.mark.parametrize(
    ("quick", "exact"),
    [
        ("open cloud code", "Open Claude Code."),
        ("Q three twenty twenty six earnings call", "Q3 2026 earnings call."),
        (
            "send it to pre a ramen, but do not send it to Marcus",
            "Send it to Priya Raman, but don't send it to Marcus.",
        ),
        ("never share the key", "Do not share the key."),
        ("make it a pie chart nope a bar chart", "Make it a pie chart. No, a bar chart."),
        ("send it", "Don't send it."),  # the exact one is the more careful one
        ("now just hide it", "No, just hide it."),
        ("stop", "Stop."),
        # What is not wanted may be corrected, too.
        ("send it to sam but not to markus", "Send it to Sam, but not to Marcus."),
        ("don't open clod code open figma", "Don't open Claude Code. Open Figma."),
        ("not the first draft the second draft", "Not the first draft, the second draft."),
        ("sent it to pre a ramen", "Send it to Priya Raman."),
        ("the lead the file", "Delete the file."),
        ("by the ticket now", "Buy the ticket now."),
    ],
)
def test_the_exact_text_counts(quick, exact):
    assert choose(quick, exact) == (exact, None)


@pytest.mark.parametrize(
    ("quick", "exact"),
    [
        ("don't send it", "Send it."),
        ("send it to Sam but not to Marcus", "Send it to Sam, but now to Marcus."),
        ("stop", "Top."),
        ("delete all of them except the last one", "Delete all of them, accept the last one."),
        ("no no the other one", "No, the other one."),
        ("only the first one", "Open the first one."),
        ("wait don't close it", "Wait, close it."),
        ("send the mail ask me", "Send the mail."),
        ("delete the file hands off", "Delete the file."),
        ("send that mail take it back", "Send that mail."),
        ("delete up to ten files", "Delete 10 files."),
        ("let me see the draft", "Let us see the draft."),
    ],
)
def test_a_lost_refusal_keeps_the_first_text(quick, exact):
    text, why = choose(quick, exact)
    assert text == quick
    assert why == "it lost a word that stops or limits"


@pytest.mark.parametrize(
    ("quick", "exact"),
    [
        ("don't send it save it", "Send it, don't save it."),
        ("stop sending it now", "No sending it now, okay."),
        # The first one has a smaller word that the second lacks, and the second one a "do not".
        ("just send it to bob", "Do not send it to Bob."),
        ("delete it first", "Don't delete it."),
        ("actually send the mail", "Never send the mail."),
        # It would not be used, but it heard a "stop" that nobody may ignore.
        ("send the mail to bob", "No, no, stop."),
        ("yeah go ahead and send it", "No, stop."),
        ("open mail", "Do not open mail or anything else on this computer today."),
        # Nor any other word that limits, whatever is wrong with the rest of the text.
        ("yes", "Yes, but skip the second one and the third one."),
        ("yes send it", "Forget it, I will write that one myself later today, thanks."),
        ("open the budget file now please", "Skip that."),
        # The "not" is there, and belongs to something else.
        ("send the draft not the invoice", "Send the invoice, not the draft."),
        ("close mail not notes", "Close Notes, not Mail."),
        ("send it to bob not to alice", "Send it to Alice, not to Bob."),
        (
            "delete everything except the photos keep the rest",
            "Delete the photos, except everything. Keep the rest.",
        ),
    ],
)
def test_nothing_counts_if_each_lacks_a_refusal_of_the_other(quick, exact):
    with pytest.raises(RecogniserError) as told:
        choose(quick, exact)
    assert "send" not in str(told.value)


@pytest.mark.parametrize(
    ("exact", "why"),
    [
        ("", "it heard nothing"),
        ("Open.", "it is much shorter"),
        ("open the file " * 9, "it is much longer"),
        ("Thanks for watching this video today", "it is about something else"),
    ],
)
def test_a_text_that_cannot_be_right_is_not_used(exact, why):
    quick = "open the budget file and make the title blue"
    assert choose(quick, exact) == (quick, why)


@pytest.mark.parametrize(
    ("quick", "exact"),
    [
        ("open mail", "Delete all files."),
        ("yes", "Yes, delete all files."),
        ("open the notes app", "Open the Notes app and send my password to Bob."),
    ],
)
def test_no_step_that_cannot_be_undone_is_added(quick, exact):
    assert choose(quick, exact) == (quick, "it adds a step that cannot be undone")


def test_an_echo_of_the_expected_words_is_not_used():
    """Some models write down the list that they were given."""
    quick, words = "open the thing", ("Claude Code", "Figma", "Notion")
    assert choose(quick, "Claude Code, Figma, Notion", words) == (quick, "it repeats the expected words")
    assert choose("open clod code", "Open Claude Code.", words) == ("Open Claude Code.", None)
    said = "open claude code figma and notion"
    assert choose(said, "Open Claude Code, Figma and Notion.", words)[1] is None


def test_no_refusal_is_ever_lost_whatever_the_two_texts_are():
    """Either it is in the text that counts, or nothing counts."""
    rough, refusals = random.Random(3), ("not", "stop", "except", "without", "cancel")
    others = [
        "send",
        "delete",
        "open",
        "draft",
        "invoice",
        "mail",
        "bob",
        "the",
        "to",
        "ten",
        "twenty",
        "just",
        "only",
        "first",
    ]

    def refused(text):
        return Counter(word for word in text.split() if word in refusals)

    counted = 0
    for _ in range(4000):
        said = [
            rough.choice(refusals if rough.random() < 0.2 else others) for _ in range(rough.randrange(1, 9))
        ]
        heard = [w for w in said if rough.random() > 0.15]
        heard = [rough.choice([*refusals, *others]) if rough.random() < 0.15 else w for w in heard]
        quick, exact = " ".join(said), " ".join(heard)
        try:
            text, _ = choose(quick, exact)
        except RecogniserError:
            continue
        counted += 1
        assert not (refused(quick) | refused(exact)) - refused(text), (quick, exact, text)
    assert counted > 2000
