"""Whether words show by themselves that they ask for something.

After words whose end is missing, the work goes on only with such words. Everything else keeps it waiting, in
any language: no list could name every "ähm", cough and "wow". So this asks for proof, not for a reason to
wait: two words that are not fillers in one part of a sentence, or a single command. For writing without
spaces, a length takes the place of the two words. The price is that somebody has to say a short sentence once
more. The lists of fillers may be too long, but the one of commands may not.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

from .hearing import gives_up
from .noises import MARK, MARKS, SAYS_NOTHING, says_nothing_yet, split_sounds
from .rules import limits, plain, wanted, without_limits


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


#: These ask for something all by themselves. Not "go" or "continue": they agree to what was cut off.
_COMMANDS = _words(
    """open close click press save send delete undo redo copy paste scroll select search type print reload
    refresh play minimize maximize rename zoom mute unmute"""
)
#: Short, but whole: "go back", "please go to Safari", "quit Safari".
_SHORT = re.compile(
    r"(?:(?:now|please|then|and|ok|okay) )*(?:go (?:back|home|forward|up|down|to (?:the |my )?\w{2,})\b|"
    r"quit (?!(?:it|this|that|now|please)\b)(?:the )?\w{3,}(?: please| now)?$)"
)
_YES = _words(
    """yes ya sure right good great fine nice cool perfect exactly correct absolutely definitely certainly
    totally indeed true okey very done agreed deal understood gotcha"""
)
_GO_ON = _words("go ahead on carry continue proceed keep going course got")
_EXCLAIMS = _words(
    """wow whoa yay oops ouch ugh ooh gosh god goodness gee man boy dear lord jeez damn hell haha hehe hihi
    lol welcome morning evening night everyone everybody guys folks all sorry pardon excuse cheers congrats
    congratulations music noise background silence applause laughter laughs coughing inaudible static"""
)
#: Words that only hold a sentence together.
_SMALL = _words(
    """he she we they me my your his her its our their him us them this that these those are was were be been
    am i'm it's that's there's there here what who how why when where which do does did has have had can could
    would should will shall may might must in at by for from with as or if than too also just really quite
    again now know see mean think guess say said oh maybe perhaps let's let i'll we'll i've you're anyway
    actually basically"""
)
#: The commonest of the same in other languages. What is missing here still needs a second word beside it.
_ELSEWHERE = _words(
    """ja nein doch gut genau danke bitte und oder ich si sí bueno vale gracias claro pues por favor oui non
    merci bien alors voilà bon ben grazie prego bene allora sim não obrigado obrigada tá então да нет спасибо
    хорошо ладно ну так вот tak nie dobrze evet hayır tamam teşekkürler hai haan nahi achha 네 예 아니요 응
    그래 감사합니다 고맙습니다"""
)
_FILLERS = (SAYS_NOTHING | _YES | _GO_ON | _EXCLAIMS | _SMALL | _ELSEWHERE) - _COMMANDS
#: "ähm", "euh", "öh", "eeeh": vowels, and perhaps a hum.
_HUM = re.compile(r"[aeiouyàâäåãæèéêëìíîïòóôõöøœùúûüаеёиоуыэюя]+[hmnrхм]*|[hmnszхм]+")
_THEN = re.compile(r"\b(?:now|please|then)\b")  # "thanks now show my inbox"
_THANKS = re.compile(r"^(?:\w+ )?(?:thanks|thank|gracias|merci|danke|grazie|obrigad[oa]|спасибо)\b")
_PARTS = re.compile(r"\.(?!\w)|[,;:!?…。、，！？；：·\n]+|\s[-–—]+\s")

#: What is left of "hold on", "not yet" and "stop it".
_LEFT_OVER = _words("on yet it that this")

#: Said without asking for anything, in writing without spaces.
_UNSPACED = re.compile(
    "ご視聴|ありがとう|ございま(?:す|した)|どうも|すみません|ごめんなさい|お願いします|わかりました|分かりました|"
    "そうですね|そうです|なるほど|はい|いいえ|ええと|えーと|えっと|あの|大丈夫です|お疲れ様でした|"
    "谢谢|謝謝|大家|观看|觀看|收看|好的|是的|对的|對的|没错|沒錯|知道了|没问题|沒問題|不客气|不客氣|"
    "ขอบคุณ|ครับ|ค่ะ|คะ|สวัสดี|โอเค|ใช่"
)
#: How much one letter says, in quarters of a request.
_SAYS = {"CJK": 1.0, "HIRAGANA": 0.5, "KATAKANA": 0.5, "THAI": 0.5, "LAO": 0.5, "KHMER": 0.5, "MYANMAR": 0.5}
_ENOUGH = 4.0
#: Scripts whose shortest words say little: "S", "on", "ну".
_LETTERS = ("LATIN", "CYRILLIC", "GREEK")


def _script(letter: str) -> str:
    return unicodedata.name(letter, "").split(" ")[0]


def _weight(text: str) -> float:
    """How much writing without spaces says. A letter that is only repeated, as in a laugh, counts once."""
    rest = re.sub(r"(.)\1+", r"\1", _UNSPACED.sub(" ", text))
    letters = (letter for letter in rest if unicodedata.category(letter) in ("Lo", "Mn", "Mc"))
    return sum(_SAYS.get(_script(letter), 0.0) for letter in letters)


def _counts(word: str) -> bool:
    """Whether this may be one of the two words. Those without spaces are weighed instead."""
    if word in _FILLERS or _HUM.fullmatch(word):
        return False
    script = _script(word[0])
    return script not in _SAYS and len(word) >= (3 if script in _LETTERS or word.isdigit() else 2)


def _asks(part: str) -> bool:
    """The same for one part of a sentence."""
    part = wanted(part)  # "don't press anything" asks for nothing
    if _COMMANDS & set(part.split()) or _SHORT.match(part):
        return True
    if _THANKS.match(part):  # "thank you so much for joining us"
        part = " ".join(_THEN.split(part, maxsplit=1)[1:])
    # "Hold on" and "one second" ask for nothing but to wait.
    return len(set(filter(_counts, without_limits(part).split()))) >= 2 or _weight(part) >= _ENOUGH


def _is_said(part: str) -> bool:
    """Whether typed words are more than a yes, or a word that may stop the work."""
    return bool(set(without_limits(wanted(part)).split()) - SAYS_NOTHING - _YES - _LEFT_OVER)


def asks_for_something(text: str, *, typed: bool = False) -> bool:
    """Whether these words are more than a noise, a yes, thanks, or a word that nobody can place.

    What was ``typed`` is no noise, so there one word is enough, or "carry on".
    """
    if says_nothing_yet(text, final=True):
        return False
    parts = [plain(part) for part in _PARTS.split(MARK.sub(" . ", MARKS.sub(" . ", text)))]
    if typed:
        return any(_COMMANDS & set(wanted(part).split()) or _is_said(part) for part in parts)
    return any(map(_asks, parts))


def _same_word(known: str, word: str) -> bool:
    """Whether a word is one that we know, perhaps spelled differently, or not yet written to its end."""
    if word.startswith(known):
        return True
    return not (known + word).isdigit() and SequenceMatcher(None, known, word).ratio() >= 0.7


def says_the_same(known: str, text: str) -> bool:
    """Whether these are the words that are ``known``, or fewer. Some may be spelled differently now."""
    (was, _), (words, _) = split_sounds(known), split_sounds(text)
    return not _warns(known, text) and len(words) <= len(was) and all(map(_same_word, was, words))


def _warns(known: str, text: str) -> bool:
    """Whether there is a new word that may stop, limit or change the work, or one of those once more."""
    said = " ".join(split_sounds(text)[0])  # "I'm sorry" at the end is nothing
    return bool(Counter(limits(said)) - Counter(limits(known)))


def _added(known: str, text: str) -> str:
    """What ``text`` says beyond the words that are ``known``."""
    pieces = text.split()
    count = len(plain(known).split())
    at = next((n for n in range(len(pieces) + 1) if len(plain(" ".join(pieces[:n])).split()) >= count), None)
    if at is not None and says_the_same(known, " ".join(pieces[:at])):
        return " ".join(pieces[at:])
    was = plain(known).split()
    return " ".join(piece for piece in pieces if not any(_same_word(old, plain(piece)) for old in was))


def only_warns(known: str, text: str) -> bool:
    """Whether the new words may limit the work, but ask for nothing: "hold on", "but do not".

    A plain "stop" or "never mind" is not meant: that ends the work.
    """
    new = _added(known, text) if known else text
    return _warns(known, text) and not gives_up(new) and not asks_for_something(new)


def adds_nothing(known: str, text: str, *, final: bool) -> bool:
    """Whether speech whose end is missing asks for no more now than the words that are ``known`` of it.

    Words that are not finished let nothing go on, whatever they are. So of those, only the listed noises
    are nothing.

    A word that may stop the work is never nothing. Nor is the real end of the same sentence: that repeats
    all of its words, and adds no sound.
    """
    if _warns(known, text):
        return False
    if not (known and says_the_same(known, text)):
        new = _added(known, text) if known else text
        return not asks_for_something(new) if final else says_nothing_yet(new, final=True)
    (was, sounds), (words, after) = split_sounds(known), split_sounds(text)
    whole = len(words) == len(was) and sounds[: len(after)] == after and not MARK.search(text)
    return not (final and whole)
