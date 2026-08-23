"""Background fetching that fills the inline cache.

Inline mode has a hard constraint: Telegram expects `answerInlineQuery` within a
few seconds, while pulling a full track through the relay takes tens of seconds.
The two cannot happen in the same request.

So the inline handler only ever *serves* what is already cached, and hands
everything it could not serve to this queue. A single worker walks that queue,
fetches each track through the relay, and stores the resulting `file_id`. By the
time the user finishes typing -- or searches the same artist again -- the tracks
are there.

The worker is deliberately single: the relay serialises its own jobs anyway, and
one queue keeps the load on the third-party relay bot polite and predictable.
"""

from __future__ import annotations

import asyncio
import logging

from app.db import repo
from app.db.engine import Database
from app.services.deezer import Track
from app.services.relay import RelayService

logger = logging.getLogger(__name__)

#: Cap the backlog. Every keystroke in inline mode produces search hits, so an
#: unbounded queue would grow far faster than one worker can drain it and would
#: end up fetching tracks nobody is waiting for any more.
_MAX_QUEUE = 300

#: Give up on a track after this many consecutive failures so a title the relay
#: bot simply does not have cannot be retried forever.
_MAX_ATTEMPTS = 2


class PrefetchService:
    def __init__(self, db: Database, relay: RelayService, cache_channel_id: int | None) -> None:
        self._db = db
        self._relay = relay
        self._cache_channel_id = cache_channel_id
        self._queue: asyncio.Queue[Track] = asyncio.Queue(maxsize=_MAX_QUEUE)
        self._worker: asyncio.Task | None = None
        #: Track ids currently queued or in flight, so the same song is not
        #: fetched five times while the user is still typing its name.
        self._pending: set[str] = set()
        self._failures: dict[str, int] = {}
        self._fetched = 0

    @property
    def enabled(self) -> bool:
        return self._relay.configured and self._cache_channel_id is not None

    @property
    def stats(self) -> dict[str, int]:
        return {
            "queued": self._queue.qsize(),
            "fetched": self._fetched,
            "failed": len(self._failures),
        }

    async def start(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._run(), name="prefetch-worker")

    async def stop(self) -> None:
        if self._worker is not None and not self._worker.done():
            self._worker.cancel()
            try:
                await self._worker
            except asyncio.CancelledError:
                pass
        self._worker = None

    async def enqueue(self, tracks: list[Track]) -> int:
        """Queue whatever is not cached yet. Returns how many were newly queued."""
        if not self._relay.available:
            return 0

        added = 0
        for track in tracks:
            if track.id in self._pending:
                continue
            if self._failures.get(track.id, 0) >= _MAX_ATTEMPTS:
                continue
            if await repo.get_cached(self._db, track.id) is not None:
                continue
            try:
                self._queue.put_nowait(track)
            except asyncio.QueueFull:
                # Dropping is correct here: the backlog is already longer than
                # the worker can serve, and these will be re-queued the next
                # time somebody searches for them.
                logger.debug("prefetch queue full; dropping %s", track.label)
                break
            self._pending.add(track.id)
            added += 1

        if added:
            logger.info("prefetch: queued %d track(s), backlog now %d", added, self._queue.qsize())
        return added

    async def _run(self) -> None:
        logger.info("prefetch worker started")
        while True:
            track = await self._queue.get()
            try:
                await self._fetch_one(track)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("prefetch failed for %s", track.label)
            finally:
                self._pending.discard(track.id)
                self._queue.task_done()

    async def _fetch_one(self, track: Track) -> None:
        if not self._relay.available:
            return
        if await repo.get_cached(self._db, track.id) is not None:
            return  # somebody else got there first

        logger.info("prefetch: fetching %s", track.label)
        result = await self._relay.fetch(track.label)

        if result.ingested is None:
            self._failures[track.id] = self._failures.get(track.id, 0) + 1
            logger.info(
                "prefetch: no result for %s (%s, attempt %d)",
                track.label,
                result.error,
                self._failures[track.id],
            )
            # A file downloaded to disk is useless to us here: caching requires a
            # Bot-API file_id, which only the cache channel can produce.
            if result.local_path is not None:
                result.local_path.unlink(missing_ok=True)
            return

        audio = result.ingested
        await repo.put_cached(
            self._db,
            track.id,
            audio.file_id,
            file_unique_id=audio.file_unique_id,
            title=track.title,
            performer=track.artist,
            duration=audio.duration or track.duration,
            file_size=audio.file_size,
        )
        self._fetched += 1
        self._failures.pop(track.id, None)
        logger.info("prefetch: cached %s (%d total)", track.label, self._fetched)
