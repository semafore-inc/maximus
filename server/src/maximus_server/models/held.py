"""The line format as a pattern, for model servers that can hold a model to one while it writes."""

from __future__ import annotations

_THOUSANDTHS = r"(0|[1-9][0-9]{0,2}|1000)"
_PIXELS = r"(0|[1-9][0-9]{0,3})"
_T = r'"([^"\\\r\n\t]|\\["\\/n])+"'
_ROLE = r"[a-z][a-z_]{0,31}"
_REF = r"[A-Z]{1,2}[1-9]"  #: Stands for a control in the list of them, if that list gives any.
_KEY = (
    r"((cmd|ctrl|alt|shift|fn)\+){0,3}"
    r"(enter|tab|space|esc|delete|backspace|up|down|left|right|home|end|pageup|pagedown|plus|f[1-9]|f1[0-2]|"
    r"[a-z0-9,./;=-])"
)


def _answer(n: str) -> str:
    """Lines of ``LINE_FORMAT.md``. All that fits is in the format; the rarest forms are left out."""
    line = "|".join(
        (
            rf"(click|double|right) {n} {n} {_ROLE} {_T}",
            rf"drag {n} {n} {n} {n} {_ROLE} {_T}",
            rf"scroll {n} {n} -?{n} -?{n}",
            rf"type {_ROLE} {_T} {_T}",
            rf"key {_KEY}",
            rf"(open|say|title|ask|change|fail|plan) {_T}",
            rf"(point|highlight|circle) {n} {n}( {n} {n})?( {_T})?",
            rf"arrow {n} {n} {n} {n}( {_T})?",
            rf"note( {n} {n})? {_T}",
            rf"(click|double|right) {_REF}",
            rf"drag {_REF} {_REF}",
            rf"type {_REF} {_T}",
            rf"(point|highlight|circle) {_REF}( {_T})?",
            rf"arrow {_REF} {_REF}( {_T})?",
            rf"note {_REF} {_T}",
            rf"mode (do|show|help|watch)|remember {_T}",
            rf"clear|ignore|checkpoint|(wait|done)( {_T})?",
        )
    )
    return rf"({line})(\n({line}))*\n?"


IN_THOUSANDTHS = _answer(_THOUSANDTHS)
IN_PIXELS = _answer(_PIXELS)
