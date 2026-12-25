"""The whole day, and that the search for what was left behind would find it."""

from base64 import b64encode

import pytest

from rehearsal.__main__ import rehearse
from rehearsal.copies import Copies


def test_a_day_with_the_hosted_server(run, capsys):
    run(rehearse(None, 0), 60)
    said = capsys.readouterr().out
    assert "The rehearsal went well." in said
    assert "WRONG" not in said


@pytest.mark.parametrize("shift", range(3))
def test_what_is_left_behind_is_found(run, shift):
    async def scene():
        copies = Copies(None)
        try:
            copy = await copies.start(MAXIMUS_HOSTED_MODEL="demo")
            await copy.ready()
            assert copies.traces((b"private words here",)) == []
            (copy.folder / "log").write_bytes(b"x" * 9 + b64encode(b"y" * shift + b"private words here!"))
            copy.said += b"heard: private words here"
            assert copies.traces((b"private words here",)) == ["output of copy 0", str(copy.folder / "log")]
        finally:
            await copies.close()

    run(scene())
