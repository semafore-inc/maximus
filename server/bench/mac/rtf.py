"""The lines of a small RTF document, and which of their letters are bold. Enough for what TextEdit saves."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, replace

#: Groups that hold no text of the document.
_NO_TEXT = frozenset({"colortbl", "stylesheet", "info", "pict", "listtable", "listoverridetable", "*"})
_PART = re.compile(
    r"\\(?P<word>[a-z]+)(?P<number>-?\d+)? ?"
    r"|\\'(?P<byte>[0-9a-f]{2})"
    r"|\\(?P<sign>[^a-z])"
    r"|(?P<brace>[{}])"
    r"|(?P<text>[^\\{}\r\n]+)",
    re.DOTALL,
)
_LOOKS = frozenset({"i", "ul", "uld", "uldb", "ulth", "ulw", "ulnone", "strike", "striked", "fs"})
_HEAVY = ("bold", "heavy", "black")
_SIGNS = {"~": "\u00a0", "_": "\u2011", "\n": "\n", "\r": "\n"}


@dataclass(frozen=True)
class Look:
    """What else can be seen of a letter. Its font and color are not compared: bold is another font."""

    italic: bool = False
    underlined: bool = False
    struck: bool = False
    size: int = 24  #: In half points.


@dataclass(frozen=True)
class Letter:
    text: str
    bold: bool
    look: Look


@dataclass(frozen=True)
class _Style:
    bold: bool = False
    look: Look = Look()
    font: int = 0
    group: str = ""  #: "fonts", "none" for a group without text, or "".
    skip: int = 1  #: How many letters stand in for one written as a number.


def lines(content: bytes) -> tuple[tuple[Letter, ...], ...]:
    """Every line of the document. The last one is what comes after the last line break."""
    if not content.startswith(b"{\\rtf"):
        raise ValueError("this is no RTF document")
    found: list[tuple[Letter, ...]] = [()]
    for letter in _letters(content.decode("cp1252", "replace")):
        if letter.text == "\n":
            found.append(())
        else:
            found[-1] = (*found[-1], letter)
    return tuple(found)


def text(line: tuple[Letter, ...]) -> str:
    return "".join(letter.text for letter in line)


def _letters(source: str) -> Iterator[Letter]:
    style, outer, names = _Style(), [], dict[int, str]()
    leave_out = 0
    for part in _PART.finditer(source):
        if part["brace"] == "{":
            outer.append(style)
            continue
        if part["brace"] == "}":
            style = outer.pop() if outer else _Style()
            continue
        shown = ""
        if part["word"]:
            shown, style = _word(part["word"], part["number"], style)
            if part["word"] == "u":
                leave_out = style.skip
        elif part["byte"]:
            shown = bytes.fromhex(part["byte"]).decode("cp1252", "replace")
        elif part["sign"]:
            if part["sign"] == "*":
                style = replace(style, group="none")
            shown = _SIGNS.get(part["sign"], part["sign"] if part["sign"] in "\\{}" else "")
        else:
            shown = part["text"]
        if style.group == "fonts":
            names[style.font] = names.get(style.font, "") + shown.lower()
        if style.group:
            continue
        bold = style.bold or any(heavy in names.get(style.font, "") for heavy in _HEAVY)
        for one in shown:
            if leave_out and part["word"] != "u":
                leave_out -= 1
            else:
                yield Letter(one, bold, style.look)


def _word(word: str, number: str | None, style: _Style) -> tuple[str, _Style]:
    """What a control word shows, and the style after it."""
    value = int(number) if number else None
    if word == "fonttbl":
        return "", replace(style, group="fonts")
    if word in _NO_TEXT:
        return "", replace(style, group="none")
    if word == "b":
        return "", replace(style, bold=value != 0)
    if word == "plain":
        return "", replace(style, bold=False, look=Look())
    if word in _LOOKS:
        return "", replace(style, look=_changed(style.look, word, value))
    if word == "f":
        return "", replace(style, font=value or 0)
    if word == "uc":
        return "", replace(style, skip=value or 0)
    if word == "u":
        return chr((value or 0) % 65536), style
    return {"par": "\n", "line": "\n", "tab": "\t"}.get(word, ""), style


def _changed(look: Look, word: str, value: int | None) -> Look:
    if word == "fs":
        return replace(look, size=value or Look.size)
    if word == "i":
        return replace(look, italic=value != 0)
    if word.startswith("strike"):
        return replace(look, struck=value != 0)
    return replace(look, underlined=word != "ulnone" and value != 0)
