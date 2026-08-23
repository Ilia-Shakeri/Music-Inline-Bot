"""The background prefetch queue.

This is what makes cached-only inline results viable: the inline handler serves
what exists and hands the rest here. If this queue misbehaves -- refetching the
same track, retrying a hopeless one forever, or growing without bound -- inline
either stays empty or hammers the third-party relay bot.
"""

from __future__ import annotations

import asyncio

import pytest
import pytest_asyncio

from app.db import repo
from app.db.engine import Database
from app.services.deezer import Track
from app.services.ingest import IngestedAudio
from app.services.prefetch import PrefetchService
from app.services.relay import RelayResult


def track(i: int) -> Track:
    return Track(
        id=str(i), title=f"Song {i}", artist="Artist", album="Album",
        duration=200, preview=f"https://cdn.example/{i}.mp3", cover="", link="",
    )


def ingested(i: int) -> IngestedAudio:
    return IngestedAudio(
        file_id=f"FILE{i}", file_unique_id=f"UNIQ{i}", title=f"Song {i}",
        performer="Artist", duration=200, file_size=123, message_id=i,
    )


class FakeRelay:
    """Records what it was asked for and answers from a script."""

    def __init__(self, *, available=True, configured=True, fail=False, delay=0.0):
        self.available = available
        self.configured = configured
        self.fail = fail
        self.delay = delay
        self.requested: list[str] = []

    async def fetch(self, query: str) -> RelayResult:
        self.requested.append(query)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            return RelayResult(error="no_result")
        index = int(query.split()[-1])
        return RelayResult(ingested=ingested(index))


@pytest_asyncio.fixture
async def db(tmp_path):
    database = Database(tmp_path / "p.sqlite3")
    await database.connect()
    yield database
    await database.close()


async def drain(service: PrefetchService, timeout: float = 2.0) -> None:
    """Wait for the worker to empty the queue."""
    await asyncio.wait_for(service._queue.join(), timeout=timeout)


@pytest.mark.asyncio
async def test_fetches_and_caches(db):
    relay = FakeRelay()
    service = PrefetchService(db, relay, -100123)
    await service.start()
    try:
        assert await service.enqueue([track(1), track(2)]) == 2
        await drain(service)

        assert (await repo.get_cached(db, "1")).file_id == "FILE1"
        assert (await repo.get_cached(db, "2")).file_id == "FILE2"
        assert service.stats["fetched"] == 2
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_already_cached_tracks_are_not_refetched(db):
    await repo.put_cached(db, "1", "EXISTING")
    relay = FakeRelay()
    service = PrefetchService(db, relay, -100123)
    await service.start()
    try:
        assert await service.enqueue([track(1)]) == 0
        assert relay.requested == []
        assert (await repo.get_cached(db, "1")).file_id == "EXISTING"
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_the_same_track_is_not_queued_twice_while_in_flight(db):
    """Every keystroke re-runs the search; without dedupe the queue would fill
    with copies of the song the user is still typing."""
    relay = FakeRelay(delay=0.2)
    service = PrefetchService(db, relay, -100123)
    await service.start()
    try:
        first = await service.enqueue([track(1), track(2)])
        second = await service.enqueue([track(1), track(2)])
        assert (first, second) == (2, 0)
        await drain(service)
        assert sorted(relay.requested) == ["Artist - Song 1", "Artist - Song 2"]
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_a_track_the_relay_cannot_find_is_eventually_given_up_on(db):
    relay = FakeRelay(fail=True)
    service = PrefetchService(db, relay, -100123)
    await service.start()
    try:
        for _ in range(5):
            await service.enqueue([track(1)])
            await drain(service)
        # _MAX_ATTEMPTS is 2, so it must stop asking after that.
        assert len(relay.requested) == 2
        assert service.stats["failed"] == 1
        assert await repo.get_cached(db, "1") is None
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_queue_is_bounded(db):
    """An unbounded queue would outgrow one worker within minutes of real use."""
    relay = FakeRelay(delay=5)
    service = PrefetchService(db, relay, -100123)
    await service.start()
    try:
        added = await service.enqueue([track(i) for i in range(1, 1000)])
        assert added < 999
        assert service.stats["queued"] <= 300
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_nothing_is_queued_when_the_relay_is_unavailable(db):
    relay = FakeRelay(available=False)
    service = PrefetchService(db, relay, -100123)
    await service.start()
    try:
        assert await service.enqueue([track(1)]) == 0
        assert relay.requested == []
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_enabled_requires_both_a_relay_and_a_cache_channel(db):
    """Either one missing means nothing can ever be cached, and the inline
    handler must fall back to previews rather than show an empty panel."""
    assert PrefetchService(db, FakeRelay(), -100123).enabled is True
    assert PrefetchService(db, FakeRelay(), None).enabled is False
    assert PrefetchService(db, FakeRelay(configured=False), -100123).enabled is False


@pytest.mark.asyncio
async def test_worker_survives_a_failing_fetch(db):
    """One bad track must not kill the worker and stall every later one."""

    class Exploding(FakeRelay):
        async def fetch(self, query):
            self.requested.append(query)
            if query.endswith("1"):
                raise RuntimeError("boom")
            return RelayResult(ingested=ingested(2))

    service = PrefetchService(db, Exploding(), -100123)
    await service.start()
    try:
        await service.enqueue([track(1), track(2)])
        await drain(service)
        assert await repo.get_cached(db, "2") is not None
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_stop_is_idempotent(db):
    service = PrefetchService(db, FakeRelay(), -100123)
    await service.start()
    await service.stop()
    await service.stop()
