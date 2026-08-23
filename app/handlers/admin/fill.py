"""Admin: seed the cache on demand.

The cache fills organically as people search, but a brand-new bot starts empty
and the first user of every artist gets nothing. `/fill <artist>` queues that
artist's catalogue immediately, which is how you make the bot useful on day one
rather than waiting for traffic to warm it up.
"""

from __future__ import annotations

import logging
from html import escape

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from app.config import Config
from app.filters import IsAdmin
from app.services.catalog import search_tracks, top_tracks
from app.services.deezer import DeezerClient
from app.services.prefetch import PrefetchService

logger = logging.getLogger(__name__)

router = Router(name="admin.fill")
router.message.filter(IsAdmin())

#: Per command, not per search. Enough to cover an artist's well-known tracks
#: without one command monopolising the queue for an hour.
MAX_PER_FILL = 25


@router.message(Command("fill"))
async def cmd_fill(
    message: Message,
    command: CommandObject,
    config: Config,
    deezer: DeezerClient,
    prefetch: PrefetchService,
) -> None:
    if not prefetch.enabled:
        await message.answer(
            "⚠️ No download provider is configured, so nothing can be cached.\n"
            "Check the start-up self-test in the logs."
        )
        return

    query = (command.args or "").strip()

    if query:
        tracks = await search_tracks(deezer, query, limit=MAX_PER_FILL)
        label = f"“{escape(query)}”"
    else:
        # No argument: warm the charts, which is the sensible default for a
        # fresh install.
        tracks = await top_tracks(deezer, limit=MAX_PER_FILL)
        label = "the global charts"

    if not tracks:
        await message.answer(f"Nothing found for {label}.")
        return

    queued = await prefetch.enqueue(tracks)
    stats = prefetch.stats

    await message.answer(
        f"📥 Queued <b>{queued}</b> of {len(tracks)} tracks from {label}.\n"
        f"({len(tracks) - queued} already cached or already queued)\n\n"
        f"Backlog: <b>{stats['queued']}</b> · cached so far: <b>{stats['fetched']}</b>\n"
        f"Watch progress with /admin → Statistics.",
        parse_mode="HTML",
    )
    logger.info("admin fill: %s -> queued %d/%d", label, queued, len(tracks))
