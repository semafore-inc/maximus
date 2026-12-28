"""What two texts of the same sound have in common, whichever way they are written.

One model writes "Q three twenty twenty six", another one "Q3 2026". Both are the same words here.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Sequence

from ..rules import plain

_ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")  # fmt: skip
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_SMALL = {word: n for n, word in enumerate(_ONES)} | {word: 10 * n for n, word in enumerate(_TENS, 2)}
_LARGE = {"hundred": 100, "thousand": 1000, "million": 10**6, "billion": 10**9}
#: "First" and "second" are mostly no numbers, so they only count after "twenty" and the like.
_AFTER_TENS = {"first": 1, "second": 2, "third": 3}
_ORDINAL = {"fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    "eleventh": 11, "twelfth": 12, "twentieth": 20, "thirtieth": 30}  # fmt: skip
_ORDINAL |= {f"{word}th": n for word, n in _SMALL.items() if 13 <= n <= 19}
_SAME = {"cannot": "can not", "can't": "can not", "won't": "will not", "dont": "do not", "i'll": "i will",
    "i'm": "i am", "it's": "it is", "that's": "that is", "let's": "let us", "ok": "okay"}  # fmt: skip
_DIGITS = re.compile(r"(\d+(?:\.\d+)?)(?:(?:st|nd|rd|th)\b)?")
_BREAKS, _BREAK = re.compile(r"[,;:.!?]+"), ","  #: Numbers on both sides of these are two numbers.
_MONEY = re.compile(r"([$€£])\s?(\d+(?:\.\d+)?)")
_COINS = {"$": "dollars", "€": "euros", "£": "pounds"}


def tokens(text: str) -> tuple[str, ...]:
    """The words in lower case, without punctuation, with every number in digits."""
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = _MONEY.sub(lambda found: f"{found[2]} {_COINS[found[1]]}", text).replace("%", " percent ")
    text = re.sub(r"(?<=[a-z])\.(?=[a-z]{2,})", " dot ", text)
    text = re.sub(r"(?<=\d)/(?=\d)", " slash ", re.sub(r"(?<![\w.])-(?=[\d.])", " minus ", text))
    text = re.sub(r"(?<!\d)\.(?=\d)", " point ", text)
    return tuple(word for word in _joined(_numbers(list(_words(text)))) if word != _BREAK)


def _words(text: str) -> Iterator[str]:
    for n, part in enumerate(_DIGITS.split(text)):
        if n % 2:
            yield part
            continue
        for k, clause in enumerate(_BREAKS.split(part)):
            if k:
                yield _BREAK
            for word in plain(clause).split():
                spelled = _SAME.get(word) or (f"{word[:-3]} not" if word.endswith("n't") else word)
                yield from spelled.split()


def _numbers(words: Sequence[str]) -> Iterator[str]:
    """The same words, with each spoken number in digits. Numbers that follow each other stay apart."""
    at = 0
    while at < len(words):
        value, end = _cardinal(words, at)
        if value is None:
            yield words[at]
            at += 1
            continue
        after, stop = _after_point(words, end)
        yield f"{value}.{after}" if after else str(value)
        at = stop


def _cardinal(words: Sequence[str], at: int) -> tuple[int | None, int]:
    """The number that begins there, and where it ends."""
    if words[at] in _ORDINAL:
        return _ORDINAL[words[at]], at + 1
    whole, part, begun = 0, 0, False
    while at < len(words):
        word = words[at]
        after_tens = part % 100 >= 20 and part % 10 == 0
        if (word in _SMALL or word in _ORDINAL or word in _AFTER_TENS) and begun and not _fits(word, part):
            break
        if word in _SMALL:
            part += _SMALL[word]
        elif begun and word in _ORDINAL:
            return whole + part + _ORDINAL[word], at + 1
        elif begun and after_tens and word in _AFTER_TENS:
            return whole + part + _AFTER_TENS[word], at + 1
        elif word == "hundred" and part < 100:
            part = max(part, 1) * 100
        elif word in _LARGE and word != "hundred" and begun:
            whole, part = whole + max(part, 1) * _LARGE[word], 0
        elif not (word == "and" and part and part % 100 == 0 and _goes_on(words, at + 1)):
            break
        begun, at = True, at + 1
    return (whole + part if begun else None), at


def _fits(word: str, part: int) -> bool:
    """Whether a small number can go on with what was said: "twenty" with "six", but not with "ten"."""
    size = _SMALL.get(word) or _ORDINAL.get(word) or _AFTER_TENS.get(word) or 0
    return size > 0 and (part % 100 == 0 or (part % 100 >= 20 and part % 10 == 0 and size < 10)) and (
        part > 0 or word in _SMALL
    )  # fmt: skip


def _goes_on(words: Sequence[str], at: int) -> bool:
    return at < len(words) and (words[at] in _SMALL or words[at] in _ORDINAL)


def _after_point(words: Sequence[str], at: int) -> tuple[str, int]:
    """The digits after "point", and where they end."""
    if at + 1 >= len(words) or words[at] != "point" or words[at + 1] not in _SMALL:
        return "", at
    first, end = _cardinal(words, at + 1)
    digits = str(first)
    while len(digits) == 1 + end - (at + 2) and end < len(words) and _SMALL.get(words[end], 10) < 10:
        digits, end = digits + str(_SMALL[words[end]]), end + 1
    return digits, end


def _joined(words: Iterator[str]) -> Iterator[str]:
    """Years and numbers that were said in two halves, or digit by digit, in one."""
    waiting: list[str] = []
    for word in (*words, ""):
        if word.isascii() and word.isdigit() and len(word) <= 2:
            waiting.append(word)
            continue
        yield from _in_one(waiting)
        waiting = []
        if word:
            yield word


def _in_one(few: Sequence[str]) -> Iterator[str]:
    if len(few) >= 3 and all(len(one) == 1 for one in few):
        yield "".join(few)
        return
    at = 0
    while at < len(few):
        pair = few[at : at + 2]
        if len(pair) == 2 and all(len(one) == 2 for one in pair):
            yield "".join(pair)
            at += 2
        else:
            yield few[at]
            at += 1


def where(said: Sequence[str], heard: Sequence[str]) -> tuple[int | None, ...]:
    """For each word of ``said``, where the same word is in ``heard``, with the fewest changes in between."""
    rows = [list(range(len(heard) + 1))]
    for n, one in enumerate(said, 1):
        row = [n]
        for k, two in enumerate(heard, 1):
            row.append(min(rows[-1][k - 1] + (one != two), rows[-1][k] + 1, row[-1] + 1))
        rows.append(row)
    found: list[int | None] = [None] * len(said)
    n, k = len(said), len(heard)
    while n and k:
        same = said[n - 1] == heard[k - 1]
        if rows[n][k] == rows[n - 1][k - 1] + (not same):
            if same:
                found[n - 1] = k - 1
            n, k = n - 1, k - 1
        elif rows[n][k] == rows[n - 1][k] + 1:
            n -= 1
        else:
            k -= 1
    return tuple(found)
