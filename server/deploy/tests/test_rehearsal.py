"""The whole day, and that the search for what was left behind would find it."""

from base64 import b64encode

import pytest

from rehearsal.__main__ import rehearse
from rehearsal.copies import Copies, Used
from rehearsal.needs import words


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


def test_what_a_container_uses_is_read_and_said():
    before = Used.read(b"52428800\n104857600\nusage_usec 1500000\nuser_usec 1000000\n")
    assert before == Used(now=50, most=100, cpu=1.5)
    line = words("a live view", before, Used(now=60, most=110, cpu=3.5), seconds=40)
    assert " ".join(line.split()) == "a live view 60 MiB now, 110 at most, 5.0 % of a processor"
    with pytest.raises(ValueError, match="kernel"):
        Used.read(b"1\n2\nsomething else\n")
