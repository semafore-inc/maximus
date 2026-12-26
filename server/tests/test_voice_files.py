"""How ``voice-on-mac.sh`` gets its files. Nothing is downloaded: a made-up ``curl`` comes first on the path."""

import hashlib
import subprocess
from pathlib import Path

import pytest

FILES = Path(__file__).parents[1] / "voice-on-mac" / "files.sh"
WHOLE = b"a speech model"
#: Goes on after what is there, and fails like the real one if that is already everything or more.
CURL = """#!/bin/sh
echo asked >> "{folder}/asked"
while [ "$1" != -o ]; do shift; done
if [ "$(wc -c < "$2" 2> /dev/null || echo 0)" -ge {size} ]; then printf 416; exit 22; fi
tail -c "+$(($(wc -c < "$2" 2> /dev/null || echo 0) + 1))" "{folder}/source" >> "$2"
printf 206
"""


@pytest.fixture
def get(tmp_path):
    folder = tmp_path / "with a space"
    folder.mkdir()
    (folder / "source").write_bytes(WHOLE)
    (folder / "curl").write_text(CURL.format(folder=folder, size=len(WHOLE)))
    (folder / "curl").chmod(0o755)

    def download(part=None):
        if part is not None:
            (folder / "model.part").write_bytes(part)
        script = 'set -eu; PATH="$2:$PATH"; folder=$2; . "$1"; download made-up://x model "$3"'
        wanted = hashlib.sha256(WHOLE).hexdigest()
        done = subprocess.run(["/bin/sh", "-c", script, "sh", FILES, folder, wanted], capture_output=True)
        asked = (folder / "asked").read_text().count("asked") if (folder / "asked").exists() else 0
        return done.returncode, asked, folder

    return download


@pytest.mark.parametrize("part", [None, WHOLE[:5]])
def test_a_file_is_downloaded_or_goes_on(get, part):
    code, asked, folder = get(part)
    assert (code, asked) == (0, 1)
    assert (folder / "model").read_bytes() == WHOLE
    assert not (folder / "model.part").exists()


def test_one_that_only_lacks_its_name_is_used(get):
    """The script was stopped after the last byte."""
    code, asked, folder = get(WHOLE)
    assert (code, asked) == (0, 0)
    assert (folder / "model").read_bytes() == WHOLE


@pytest.mark.parametrize("part", [b"x" * len(WHOLE), b"xxxxx"])
def test_a_wrong_one_does_not_stay_in_the_way(get, part):
    code, _, folder = get(part)
    assert code != 0
    assert not (folder / "model").exists()
    assert get()[0] == 0
