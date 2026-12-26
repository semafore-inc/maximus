"""What is said to the recognisers. All of it is written for this test and spoken by a computer."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sentence:
    """Something to say. Its parts are spoken one by one, so the end of each is known to the sample."""

    name: str
    lang: str  #: Such as ``en`` or ``pt-BR``.
    parts: tuple[str, ...]
    #: Words that turn the meaning round when they are lost.
    keys: tuple[str, ...] = ()
    noise: str = ""  #: ``hiss`` or ``typing`` behind the voice.
    voice: int = 0  #: Which of a language's voices.
    pause_ms: int = 220  #: Between two parts.

    @property
    def text(self) -> str:
        """All of it."""
        return " ".join(self.parts)


@dataclass(frozen=True)
class Noise:
    """Something without words. Whatever is heard in it was invented."""

    name: str
    kind: str  #: A function of ``sound.py``.
    level: float
    ms: int = 8000


def _en(name: str, *parts: str, keys: tuple[str, ...] = (), voice: int = 0, pause_ms: int = 220) -> Sentence:
    return Sentence(name, "en", parts, keys, voice=voice, pause_ms=pause_ms)


ENGLISH: tuple[Sentence, ...] = (
    _en("chart", "make this", "a bar chart", "please"),
    _en("three", "make it a bar chart", "turn it blue", "and put the legend on the right", voice=1),
    _en("no_pie", "make it a pie chart", "no", "a bar chart", keys=("no",)),
    _en("other_one", "open the first budget", "no", "the other one", keys=("no", "other"), voice=1),
    _en("actually", "put the legend on the left", "actually", "put it on the right", keys=("actually",)),
    _en("wait", "send it", "no wait", "don't send it", keys=("no", "wait", "don't"), voice=1, pause_ms=350),
    _en("not_send", "don't send it", keys=("don't",)),
    _en("not_yet", "don't send it yet", "just save it as a draft", keys=("don't",), voice=1),
    _en("not_close", "make it blue", "but don't close it", keys=("don't",)),
    _en("never", "never share", "this file", keys=("never",), voice=1),
    _en("except", "delete all of them", "except the last one", keys=("except",)),
    _en("stop", "stop", keys=("stop",), voice=1),
    _en("scroll", "scroll down", "a little"),
    _en("reply", "reply to this", "and write", "I will be there on Friday", voice=1),
    _en("rename", "rename the holiday photos", "to beach trip"),
    _en("aside", "Sam", "did you delete", "the old invoice", voice=1),
    _en("long", "go through the list", "from top to bottom", "and tick every box",
        "that says weekly", "but leave the monthly ones alone", keys=("but", "leave")),
)  # fmt: skip

OTHERS: tuple[Sentence, ...] = (
    Sentence("es_chart", "es", ("haz un gráfico de barras", "por favor")),
    Sentence("es_not", "es", ("no lo envíes", "todavía"), keys=("no",)),
    Sentence("fr_chart", "fr", ("mets la légende", "à droite")),
    Sentence("fr_not", "fr", ("ne l'envoie pas", "enregistre le brouillon"), keys=("pas",)),
    Sentence("hi_red", "hi", ("इसे लाल", "रंग का कर दो")),
    Sentence("hi_not", "hi", ("इसे अभी", "मत भेजो"), keys=("मत",)),
    Sentence("it_open", "it", ("apri le note", "della riunione")),
    Sentence("it_not", "it", ("non inviarlo", "salvalo come bozza"), keys=("non",)),
    Sentence("pt_blue", "pt-BR", ("deixa o gráfico azul", "por favor")),
    Sentence("pt_not", "pt-BR", ("não feche", "essa janela"), keys=("não",)),
)


def _with_noise(sentence: Sentence, noise: str) -> Sentence:
    return Sentence(
        f"{sentence.name}_{noise}", sentence.lang, sentence.parts, sentence.keys, noise,
        sentence.voice, sentence.pause_ms,
    )  # fmt: skip


_AGAIN = ("no_pie", "other_one", "not_yet", "not_close", "three", "reply")
SENTENCES: tuple[Sentence, ...] = (
    *ENGLISH,
    *(_with_noise(s, noise) for noise in ("hiss", "typing") for s in ENGLISH if s.name in _AGAIN),
    *OTHERS,
)

NOISES: tuple[Noise, ...] = (
    Noise("silence", "silence", 0.0, ms=20_000),
    Noise("hiss_low", "hiss", 0.005, ms=20_000),
    Noise("hiss_high", "hiss", 0.05, ms=20_000),
    Noise("typing", "typing", 0.03, ms=20_000),
    Noise("hum", "hum", 0.03, ms=20_000),
    Noise("tune", "tune", 0.05, ms=20_000),
)
