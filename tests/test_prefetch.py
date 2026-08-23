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
from pathlib import Path

from app.services.deezer import Track
from app.services.ingest import IngestedAudio
from app.services.prefetch import PrefetchService
from app.services.relay import RelayResult
from app.services.verify import Verdict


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


class FakeYtdlp:
    """Fallback provider. `enabled=False` means the chain stops at the relay."""

    def __init__(self, *, enabled=False, result=None):
        self.enabled = enabled
        self._result = result
        self.requested: list[str] = []

    async def fetch(self, track):
        self.requested.append(track.label)
        return self._result


class FakeVerifier:
    """Accepts everything unless told otherwise."""

    def __init__(self, *, ok=True, use_shazam=False):
        self.ok = ok
        self.use_shazam = use_shazam
        self.checked: list = []

    def check_duration(self, duration, track):
        return Verdict.passed() if self.ok else Verdict.failed("duration_mismatch")

    async def check(self, path, track):
        self.checked.append(track.id)
        return Verdict.passed() if self.ok else Verdict.failed("wrong_track")


def build(db, relay=None, ytdlp=None, verifier=None, channel=-100123, bot=None):
    service = PrefetchService(
        db,
        relay or FakeRelay(),
        ytdlp or FakeYtdlp(),
        verifier or FakeVerifier(),
        channel,
        Path("."),
    )
    if bot is not None:
        service.set_bot(bot)
    return service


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
    service = build(db, relay)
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
    service = build(db, relay)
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
    service = build(db, relay)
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
    service = build(db, relay)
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
    service = build(db, relay)
    await service.start()
    try:
        added = await service.enqueue([track(i) for i in range(1, 1000)])
        assert added < 999
        assert service.stats["queued"] <= 300
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_a_disconnected_relay_does_not_stop_queueing(db):
    """Queueing follows what is *configured*, not what is momentarily up: the
    relay may reconnect, and yt-dlp may cover for it in the meantime."""
    relay = FakeRelay(available=False)
    service = build(db, relay, FakeYtdlp(enabled=True))
    await service.start()
    try:
        assert await service.enqueue([track(1)]) == 1
        await drain(service)
        assert relay.requested == []  # never asked, it was down
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_nothing_is_queued_when_no_provider_is_configured(db):
    service = build(db, FakeRelay(configured=False), FakeYtdlp(enabled=False))
    await service.start()
    try:
        assert await service.enqueue([track(1)]) == 0
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_enabled_requires_a_cache_channel_and_some_provider(db):
    """Either one missing means nothing can ever be cached, and the inline
    handler must fall back to previews rather than show an empty panel."""
    assert build(db, FakeRelay()).enabled is True
    assert build(db, FakeRelay(), channel=None).enabled is False
    # Relay off but yt-dlp on is still a working chain.
    assert build(db, FakeRelay(configured=False), FakeYtdlp(enabled=True)).enabled is True
    # Neither provider means nothing can ever be cached.
    assert build(db, FakeRelay(configured=False), FakeYtdlp(enabled=False)).enabled is False


@pytest.mark.asyncio
async def test_worker_survives_a_failing_fetch(db):
    """One bad track must not kill the worker and stall every later one."""

    class Exploding(FakeRelay):
        async def fetch(self, query):
            self.requested.append(query)
            if query.endswith("1"):
                raise RuntimeError("boom")
            return RelayResult(ingested=ingested(2))

    service = build(db, Exploding())
    await service.start()
    try:
        await service.enqueue([track(1), track(2)])
        await drain(service)
        assert await repo.get_cached(db, "2") is not None
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_stop_is_idempotent(db):
    service = build(db)
    await service.start()
    await service.stop()
    await service.stop()


# --- provider chain ---------------------------------------------------------


class FakeBot:
    """Captures the cache-channel upload and hands back a file_id."""

    def __init__(self):
        self.uploads: list = []

    async def send_audio(self, chat_id, audio, **kwargs):
        self.uploads.append((chat_id, kwargs.get("title")))

        class _Audio:
            file_id = "UPLOADED_ID"
            file_unique_id = "UPLOADED_UNIQ"
            duration = 200
            file_size = 4096

        class _Msg:
            audio = _Audio()

        return _Msg()

    async def delete_message(self, chat_id, message_id):
        return True


@pytest.mark.asyncio
async def test_ytdlp_takes_over_when_the_relay_has_nothing(db, tmp_path):
    from app.services.ytdlp import YtdlpResult

    downloaded = tmp_path / "song.mp3"
    downloaded.write_bytes(b"x" * 4096)

    relay = FakeRelay(fail=True)
    ytdlp = FakeYtdlp(
        enabled=True, result=YtdlpResult(path=downloaded, duration=200, source_url="u")
    )
    bot = FakeBot()
    service = build(db, relay, ytdlp, bot=bot)
    await service.start()
    try:
        await service.enqueue([track(1)])
        await drain(service)

        assert relay.requested == ["Artist - Song 1"], "relay must be tried first"
        assert ytdlp.requested == ["Artist - Song 1"], "yt-dlp must be the fallback"
        assert (await repo.get_cached(db, "1")).file_id == "UPLOADED_ID"
        assert bot.uploads and bot.uploads[0][0] == -100123
        assert not downloaded.exists(), "the temp file must be cleaned up"
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_ytdlp_is_not_used_when_the_relay_succeeds(db):
    ytdlp = FakeYtdlp(enabled=True)
    service = build(db, FakeRelay(), ytdlp)
    await service.start()
    try:
        await service.enqueue([track(1)])
        await drain(service)
        assert ytdlp.requested == []
        assert (await repo.get_cached(db, "1")).file_id == "FILE1"
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_a_file_that_fails_verification_is_never_cached(db, tmp_path):
    """The whole point of verifying: a wrong file here would be served to every
    future user forever."""
    from app.services.ytdlp import YtdlpResult

    downloaded = tmp_path / "wrong.mp3"
    downloaded.write_bytes(b"x" * 4096)

    ytdlp = FakeYtdlp(
        enabled=True, result=YtdlpResult(path=downloaded, duration=200, source_url="u")
    )
    bot = FakeBot()
    service = build(
        db, FakeRelay(fail=True), ytdlp, FakeVerifier(ok=False), bot=bot
    )
    await service.start()
    try:
        await service.enqueue([track(1)])
        await drain(service)

        assert await repo.get_cached(db, "1") is None
        assert bot.uploads == [], "a rejected file must not reach the cache channel"
        assert service.stats["rejected"] == 1
        assert not downloaded.exists()
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_a_rejected_relay_result_is_removed_from_the_channel(db):
    bot = FakeBot()
    service = build(db, FakeRelay(), verifier=FakeVerifier(ok=False), bot=bot)
    await service.start()
    try:
        await service.enqueue([track(1)])
        await drain(service)
        assert await repo.get_cached(db, "1") is None
        assert service.stats["rejected"] == 1
    finally:
        await service.stop()
