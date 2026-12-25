import asyncio

from maximus_server.ordering import InOrder, Newest
from maximus_server.testing.virtual import run_virtual


def test_shuffled_updates_are_delivered_in_order():
    async def main():
        got = []
        track = InOrder(got.append, patience=0.05)
        for version in (1, 3, 9, 8, 2, 4, 6, 5, 7):
            track.put(version, version)
        return got

    assert run_virtual(main()) == list(range(1, 10))


def test_a_first_update_that_is_not_the_first_waits_briefly():
    async def main():
        got = []
        track = InOrder(got.append, patience=0.05)
        track.put(2, "b")
        assert got == []
        track.put(1, "a")
        return got

    assert run_virtual(main()) == ["a", "b"]


def test_a_missing_update_holds_the_rest_only_for_a_moment():
    async def main():
        got = []
        track = InOrder(got.append, patience=0.05)
        track.put(1, 1)
        track.put(3, 3)
        track.put(4, 4)
        await asyncio.sleep(0.04)
        assert got == [1]
        await asyncio.sleep(0.02)
        assert got == [1, 3, 4]
        track.put(2, 2)  # too late: out of order would be worse than missing
        track.put(5, 5)
        return got

    assert run_virtual(main()) == [1, 3, 4, 5]


def test_one_bad_update_does_not_stop_the_track():
    async def main():
        got = []

        def deliver(value):
            if value == 1:
                raise ValueError
            got.append(value)

        track = InOrder(deliver, patience=0.05)
        track.put(1, 1)
        track.put(2, 2)
        return got

    assert run_virtual(main()) == [2]


def test_newest_skips_what_is_older():
    newest = Newest()
    assert [newest.is_new(v) for v in (1, 3, 2, 3, 4)] == [True, True, False, False, True]
