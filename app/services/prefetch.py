"""Background fetching that fills the inline cache.

Inline mode must answer within a couple of seconds; fetching a full track takes
tens of seconds. The two cannot share a request, so the inline handler serves
only what is already cached and hands everything else to this queue.

For each track a chain of providers is tried in order:

    1. the relay bot  -- fast when it has the song, and already tagged
    2. yt-dlp         -- slower, but does not depend on anyone else's bot

Whatever comes back is **verified** before it is cached (see `verify.py`).
That check is the point of the whole design: this cache is permanent, so one
wrong file becomes every future user's wrong file. A failed verification drops
the result and moves to the next provider rather than poisoning the cache.

Several workers run at once, because downloading is pure network wait and doing
it one track at a time is what made a search take minutes to become playable.

But everything that *touches the cache channel* is serialised behind one lock.
That is not tidiness, it is correctness: the relay identifies its result by
watching for the next audio post in that channel, so a yt-dlp upload landing at
the same moment would be mistaken for the relay's track. Downloads happen
outside the lock; channel operations happen inside it, one at a time.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from aiogram import Bot
from aiogram.types import FSInputFile

from app.db import repo
from app.db.engine import Database
from app.services.deezer import Track
from app.services.relay import RelayService
from app.services.verify import Verdict, Verifier, probe_duration
from app.services.ytdlp import YtdlpDownloader

logger = logging.getLogger(__name__)

#: Cap the backlog. Every keystroke in inline mode produces search hits, so an
#: unbounded queue would grow far faster than one worker can drain it and end up
#: fetching tracks nobody is waiting for any more.
_MAX_QUEUE = 300

#: Give up on a track after this many attempts, so a title no provider has
#: cannot be retried forever.
_MAX_ATTEMPTS = 2

#: The Bot API refuses uploads above 50 MB.
_MAX_UPLOAD_BYTES = 50 * 1024 * 1024

#: getFile caps bot downloads at 20 MB, which limits what we can pull back out
#: of the cache channel to Shazam-verify.
_MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024


class PrefetchService:
    def __init__(
        self,
        db: Database,
        relay: RelayService,
        ytdlp: YtdlpDownloader,
        verifier: Verifier,
        cache_channel_id: int | None,
        work_dir: Path,
        bot: Bot | None = None,
        workers: int = 1,
    ) -> None:
        self._db = db
        self._relay = relay
        self._ytdlp = ytdlp
        self._verifier = verifier
        self._cache_channel_id = cache_channel_id
        self._work_dir = work_dir
        self._bot = bot
        self._queue: asyncio.Queue[Track] = asyncio.Queue(maxsize=_MAX_QUEUE)
        self._worker_count = max(1, workers)
        self._workers: list[asyncio.Task] = []
        #: Guards every interaction with the cache channel -- see module docstring.
        self._channel_lock = asyncio.Lock()
        #: Track ids queued or in flight, so the same song is not fetched five
        #: times while the user is still typing its name.
        self._pending: set[str] = set()
        self._attempts: dict[str, int] = {}
        self._fetched = 0
        self._rejected = 0

    def set_bot(self, bot: Bot) -> None:
        self._bot = bot

    @property
    def enabled(self) -> bool:
        """True when at least one provider could actually deliver a track."""
        if self._cache_channel_id is None:
            return False
        return self._relay.configured or self._ytdlp.enabled

    @property
    def stats(self) -> dict[str, int]:
        return {
            "queued": self._queue.qsize(),
            "fetched": self._fetched,
            "rejected": self._rejected,
            "failed": sum(1 for n in self._attempts.values() if n >= _MAX_ATTEMPTS),
        }

    async def start(self) -> None:
        if self._workers:
            return
        self._workers = [
            asyncio.create_task(self._run(i), name=f"prefetch-{i}")
            for i in range(self._worker_count)
        ]
        logger.info("prefetch: %d worker(s) started", self._worker_count)

    async def stop(self) -> None:
        for task in self._workers:
            task.cancel()
        for task in self._workers:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._workers = []

    async def enqueue(self, tracks: list[Track]) -> int:
        """Queue whatever is not cached yet. Returns how many were newly queued."""
        if not self.enabled:
            return 0

        added = 0
        for track in tracks:
            if track.id in self._pending:
                continue
            if self._attempts.get(track.id, 0) >= _MAX_ATTEMPTS:
                continue
            if await repo.get_cached(self._db, track.id) is not None:
                continue
            try:
                self._queue.put_nowait(track)
            except asyncio.QueueFull:
                # Correct to drop: the backlog already exceeds what the worker
                # can serve, and these get re-queued next time someone searches.
                logger.debug("prefetch queue full; dropping %s", track.label)
                break
            self._pending.add(track.id)
            added += 1

        if added:
            logger.info(
                "prefetch: queued %d track(s), backlog now %d", added, self._queue.qsize()
            )
        return added

    # -- worker -------------------------------------------------------------

    async def _run(self, index: int) -> None:
        while True:
            track = await self._queue.get()
            try:
                await self._process(track)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("prefetch failed for %s", track.label)
            finally:
                self._pending.discard(track.id)
                self._queue.task_done()

    async def _process(self, track: Track) -> None:
        if await repo.get_cached(self._db, track.id) is not None:
            return  # somebody else got there first
        self._attempts[track.id] = self._attempts.get(track.id, 0) + 1

        if await self._try_relay(track):
            return
        if await self._try_ytdlp(track):
            return
        logger.info("prefetch: no provider could deliver %s", track.label)

    # -- provider 1: the relay bot -----------------------------------------

    async def _try_relay(self, track: Track) -> bool:
        if not self._relay.available:
            return False

        logger.info("prefetch: asking the relay for %s", track.label)
        # Serialised: the relay attributes its result by watching the cache
        # channel, so nothing else may post there while it waits.
        async with self._channel_lock:
            result = await self._relay.fetch(track.label)

        if result.ingested is not None:
            audio = result.ingested
            verdict = await self._verify_ingested(audio, track)
            if not verdict.ok:
                logger.info(
                    "prefetch: relay result for %s rejected (%s: %s)",
                    track.label, verdict.reason, verdict.detail,
                )
                self._rejected += 1
                await self._delete_from_channel(audio.message_id)
                return False

            await self._store(track, audio.file_id, audio.file_unique_id,
                              audio.duration or track.duration, audio.file_size)
            logger.info("prefetch: cached %s from relay (%s)", track.label, verdict.detail)
            return True

        if result.local_path is not None:
            return await self._verify_and_upload(result.local_path, track, "relay")

        return False

    # -- provider 2: yt-dlp -------------------------------------------------

    async def _try_ytdlp(self, track: Track) -> bool:
        if not self._ytdlp.enabled:
            return False

        logger.info("prefetch: falling back to yt-dlp for %s", track.label)
        # Deliberately outside the channel lock: this is the slow part and is
        # pure network wait, so several may run at once.
        result = await self._ytdlp.fetch(track)
        if result is None:
            return False
        return await self._verify_and_upload(result.path, track, "yt-dlp")

    # -- shared tail --------------------------------------------------------

    async def _verify_and_upload(self, path: Path, track: Track, source: str) -> bool:
        try:
            verdict = await self._verifier.check(path, track)
            if not verdict.ok:
                logger.info(
                    "prefetch: %s result for %s rejected (%s: %s)",
                    source, track.label, verdict.reason, verdict.detail,
                )
                self._rejected += 1
                return False

            size = path.stat().st_size
            if size > _MAX_UPLOAD_BYTES:
                logger.info(
                    "prefetch: %s is %.1f MB, over the %d MB Bot API upload limit",
                    track.label, size / 1024 / 1024, _MAX_UPLOAD_BYTES // 1024 // 1024,
                )
                return False

            file_id = await self._upload(path, track)
            if file_id is None:
                return False

            logger.info(
                "prefetch: cached %s from %s (%s)", track.label, source, verdict.detail
            )
            return True
        finally:
            path.unlink(missing_ok=True)

    async def _upload(self, path: Path, track: Track) -> str | None:
        """Put the file in the cache channel; the reply carries its file_id."""
        if self._bot is None or self._cache_channel_id is None:
            return None

        duration = await probe_duration(path) or track.duration
        try:
            async with self._channel_lock:
                sent = await self._bot.send_audio(
                    chat_id=self._cache_channel_id,
                    audio=FSInputFile(path),
                    title=track.title[:64],
                    performer=(track.artist or "")[:64],
                    duration=duration or None,
                    disable_notification=True,
                )
        except Exception:
            logger.exception("prefetch: uploading %s to the cache channel failed", track.label)
            return None

        if sent.audio is None:
            return None

        await self._store(
            track, sent.audio.file_id, sent.audio.file_unique_id,
            sent.audio.duration or duration, sent.audio.file_size,
        )
        return sent.audio.file_id

    async def _store(
        self, track: Track, file_id: str, unique_id: str | None,
        duration: int, size: int | None,
    ) -> None:
        await repo.put_cached(
            self._db, track.id, file_id,
            file_unique_id=unique_id,
            title=track.title,
            performer=track.artist,
            duration=duration,
            file_size=size,
        )
        self._fetched += 1
        self._attempts.pop(track.id, None)

    async def _verify_ingested(self, audio, track: Track) -> Verdict:
        """Verify a relayed track that only exists as a file_id.

        The duration gate is free -- the channel post reports it. The Shazam
        gate needs the bytes, so the file is pulled back down when it is small
        enough for getFile's 20 MB limit; otherwise we accept on duration alone
        rather than reject a track we simply cannot inspect.
        """
        if audio.duration:
            verdict = self._verifier.check_duration(audio.duration, track)
            if not verdict.ok:
                return verdict

        if not self._verifier.use_shazam:
            return Verdict.passed(f"duration {audio.duration}s")
        if self._bot is None:
            return Verdict.passed("duration ok; no bot to download with")
        if (audio.file_size or 0) > _MAX_DOWNLOAD_BYTES:
            return Verdict.passed("duration ok; too large to Shazam-verify")

        local = self._work_dir / f"verify_{track.id}_{audio.file_unique_id}"
        try:
            await self._bot.download(audio.file_id, destination=local)
        except Exception:
            logger.debug("could not download relayed file to verify", exc_info=True)
            return Verdict.passed("duration ok; download for verification failed")

        try:
            return await self._verifier.check(local, track)
        finally:
            local.unlink(missing_ok=True)

    async def _delete_from_channel(self, message_id: int) -> None:
        """Keep rejected files out of the cache channel.

        Best-effort: it needs can_delete_messages, and the message was posted by
        the userbot rather than us.
        """
        if self._bot is None or self._cache_channel_id is None:
            return
        try:
            await self._bot.delete_message(self._cache_channel_id, message_id)
        except Exception:
            logger.debug("could not delete rejected message %s", message_id, exc_info=True)
