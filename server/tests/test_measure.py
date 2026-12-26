"""``voice-on-mac/measure.py`` with a made-up recogniser. Its times mean nothing here."""

import importlib.util
import sys
import wave
from pathlib import Path

import pytest
from test_live_speech import needs_live
from test_recogniser_peer import SHARES

SCRIPT = Path(__file__).parents[1] / "voice-on-mac" / "measure.py"


@pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="nobody can tell there who answers")
@pytest.mark.parametrize("rounds", [0, pytest.param(1, marks=needs_live)])
def test_it_runs(tmp_path, monkeypatch, capsys, rounds):
    spec = importlib.util.spec_from_file_location("measure", SCRIPT)
    measure = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(measure)
    program, clip = tmp_path / "recogniser", tmp_path / "tone.wav"
    program.write_text(SHARES.format(python=sys.executable, tests=str(Path(__file__).parent)))
    program.chmod(0o755)
    with wave.open(str(clip), "wb") as file:
        file.setparams((1, 2, 16_000, 0, "NONE", ""))
        file.writeframes(b"\x00\x20\x00\xe0" * 8_000)  # one second
    monkeypatch.setattr(measure, "PROGRAM", program)
    monkeypatch.setattr(sys, "argv", ["measure.py", "--rounds", str(rounds), str(clip)])
    assert measure.main() == 0
    said = capsys.readouterr().out
    assert "the recogniser was ready after" in said
    assert ("Mine." in said) == (rounds > 0)
