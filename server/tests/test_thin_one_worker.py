"""Never do two of the thin loop work at once. All words are invented."""

import asyncio

from maximus_server.runtime import Options
from maximus_server.testing.direct import DirectRuntime
from maximus_server.testing.virtual import run_virtual
from maximus_server.thin.desk import Desk


def test_a_cancelled_wait_ends_even_if_its_news_comes_at_the_same_moment():
    """With ``asyncio.wait_for``, Python 3.11 loses the cancellation then, and old work goes on beside the new."""

    async def main():
        desk, news = Desk(DirectRuntime(lambda *_: None), Options(), 0), []
        waits = asyncio.create_task(desk.until(lambda: bool(news), 5.0))
        await asyncio.sleep(0.1)
        news.append(1)
        desk.stir()
        waits.cancel()
        await asyncio.wait([waits])
        return waits.cancelled()

    assert run_virtual(main(), start=1000.0)
