"""A host counts the time in which requests are open, so the server has to know it."""

from maximus_server.asks import Asks


def test_a_number_is_open_until_it_is_settled_or_too_old():
    asks = Asks()
    assert not asks.is_any_open(0)
    asks.opened(1, 100.0)
    assert asks.is_any_open(99)
    assert not asks.is_any_open(100)  # the device has given up by itself
    asks.ignored(1)
    assert not asks.is_any_open(0)
    asks.opened(2, 200.0)
    asks.words("u2", 200.1)
    asks.finished("u2")
    asks.accept(("u2",))
    asks.sent(2)
    assert asks.is_any_open(0)
    asks.ended(2)
    assert not asks.is_any_open(0)
    asks.opened(3, 300.0)
    asks.close()
    assert not asks.is_any_open(0)
