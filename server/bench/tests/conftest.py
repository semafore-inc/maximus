# mypy: ignore-errors
"""A test that hangs fails after a minute and says where."""

import signal

import pytest

LIMIT_S = 60


@pytest.fixture(autouse=True)
def _in_time():
    def late(*_):
        raise TimeoutError(f"this test took more than {LIMIT_S} s")

    before = signal.signal(signal.SIGALRM, late)
    signal.alarm(LIMIT_S)
    yield
    signal.alarm(0)
    signal.signal(signal.SIGALRM, before)
