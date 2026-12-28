"""Records the sentences with the microphone, through ffmpeg. Only the person at the keyboard starts it."""

from __future__ import annotations

import subprocess
import tempfile
from array import array
from collections.abc import Callable, Sequence
from pathlib import Path

from ..speech import sound
from . import folder
from .sentences import Line

QUIET = 0.001  #: Softer than this is a microphone that is off, or that macOS keeps from the terminal.
SHORTEST_MS = 300
STOP_SECONDS = 10.0


def all_lines(
    lines: Sequence[Line],
    where: Path,
    *,
    ask: Callable[[str], str] = input,
    tell: Callable[[str], None] = print,
    program: str = "ffmpeg",
    device: str = "default",
    again: bool = False,
) -> int:
    """Goes through them one by one. The answer is how many were kept."""
    left = [line for line in lines if again or not (where / f"{line.name}.wav").exists()]
    if len(left) < len(lines):
        tell(f"{len(lines) - len(left)} are there already. --again records them anew.")
    kept = 0
    for number, line in enumerate(left, 1):
        while True:
            tell(f"\n{number} of {len(left)}. Say this as you would say it to Maximus:\n\n    {line.text}\n")
            answer = ask("Enter starts, s skips, q ends: ").strip().lower()
            if answer == "q":
                return kept
            if answer == "s":
                break
            try:
                said = _one(program, device, lambda: ask("Speak now. Enter stops: "))
            except ValueError as fault:
                tell(f"That did not work: {fault}")
                continue
            folder.save(where, line.name, line.text, said)
            kept += 1
            break
    return kept


def _one(program: str, device: str, wait: Callable[[], object]) -> array[int]:
    """One recording. It ends when ``wait`` returns."""
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "said.wav"
        command = [program, "-hide_banner", "-loglevel", "error", "-f", "avfoundation", "-i", f":{device}"]
        # As the app does: one channel, 16,000 a second, and no change of the loudness.
        command += ["-ac", "1", "-ar", str(sound.RATE), "-c:a", "pcm_s16le", str(path)]
        try:
            running = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)  # noqa: S603
        except OSError:
            raise ValueError("ffmpeg is not installed. brew install ffmpeg does that") from None
        try:
            wait()
            _, told = running.communicate(b"q", timeout=STOP_SECONDS)
        except subprocess.TimeoutExpired:
            raise ValueError("ffmpeg did not stop") from None
        finally:
            if running.poll() is None:
                running.kill()
                running.communicate()
        if running.returncode or not path.exists():
            raise ValueError(
                f"ffmpeg ended with {running.returncode}. {told.decode(errors='replace').strip()}"
            )
        said, rate = sound.read(path)
    if len(said) < sound.samples(SHORTEST_MS):
        raise ValueError("the recording is too short")
    if sound.loudness(said) < QUIET * sound.LOUD:
        raise ValueError(
            "the recording is silent. System Settings, Privacy & Security, Microphone must allow it"
        )
    return sound.resampled(said, rate)
