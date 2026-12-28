"""Two texts say the same, whichever way their numbers are written."""

import random

import pytest

from maximus_server.recognisers.alike import tokens


@pytest.mark.parametrize(
    ("spoken", "written"),
    [
        ("Q three twenty twenty six", "Q3 2026"),
        ("pull request one thousand four hundred eighty two", "pull request 1,482"),
        ("pull request fourteen eighty two", "pull request 1482"),
        ("cell B twelve", "cell B12"),
        ("three thousand seven hundred and fifty dollars", "$3,750"),
        ("twelve point five percent", "12.5%"),
        ("version one point three four", "version 1.34"),
        ("the fourteenth of March", "the 14th of March"),
        ("on the twenty first", "on the 21st"),
        ("one four eight two", "1482"),
        ("nineteen ninety nine", "1999"),
        ("two million", "2000000"),
        ("GitHub dot com", "github.com"),
        ("don't send it", "do not send it."),
        ("a hundred files", "a 100 files"),
        ("minus five", "-5"),
        ("point five", ".5"),
    ],
)
def test_the_same_said_and_written(spoken, written):
    assert tokens(spoken) == tokens(written)


@pytest.mark.parametrize(
    ("one", "two"),
    [
        ("twenty five", "twenty six"),
        ("version one thirty four", "version 1.34"),
        ("Q3", "Q4"),
        ("send it", "don't send it"),
        ("five or six", "56"),
        ("rows 10, 20", "rows 1020"),
        ("press 1, 2, 3", "press 123"),
        ("-5", "5"),
        ("minus .5", "minus 5"),
        ("1/2", "1 2"),
    ],
)
def test_other_things_stay_different(one, two):
    assert tokens(one) != tokens(two)


def test_words_without_numbers_stay_as_they_are():
    assert tokens("Open Claude Code, and wait!") == ("open", "claude", "code", "and", "wait")
    assert tokens("इसे लाल कर दो") == ("इसे", "लाल", "कर", "दो")
    assert tokens(" … ") == ()


def test_no_other_word_is_ever_lost():
    """Whatever stands around it. A "not" that vanished here would vanish from the comparison, too."""
    rough, plain_words = random.Random(7), ["not", "stop", "file", "no", "send"]
    numbers = [
        "one",
        "ten",
        "twenty",
        "five",
        "hundred",
        "thousand",
        "point",
        "and",
        "fourth",
        "third",
        "zero",
        "million",
    ]
    for _ in range(3000):
        said = [
            rough.choice(plain_words if rough.random() < 0.3 else numbers) for _ in range(rough.randrange(9))
        ]
        kept = [word for word in tokens(" ".join(said)) if word in plain_words]
        assert kept == [word for word in said if word in plain_words]
