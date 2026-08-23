"""Inline mode -- the only way this bot delivers music.

The bot never sends a file in a private chat. Everything is delivered through
inline results, which means every result must be a full track already sitting in
Telegram's storage as a `file_id`:

    Deezer search  ->  cached?  --yes-->  InlineQueryResultCachedAudio (full track)
                       └────────no───->  handed to the prefetch queue, not shown

Serving only cached tracks is what makes the panel look right: a cached MP3
carries its own embedded cover art, and Telegram renders that as the result's
thumbnail. Neither InlineQueryResultAudio nor InlineQueryResultCachedAudio has a
thumbnail field, so artwork can *only* come from inside the file.

Fallback: if the relay is not configured there is no way to ever cache anything,
and a strictly cached-only panel would be permanently empty. In that case --
and only then -- 30-second Deezer previews are served instead, so the bot still
does something. `__main__` warns loudly about this at start-up.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import (
    ChosenInlineResult,
    InlineQuery,
    InlineQueryResultAudio,
    InlineQueryResultCachedAudio,
    InlineQueryResultsButton,
)

from app.config import Config
from app.db import repo
from app.db.engine import Database
from app.i18n import t
from app.services.catalog import search_tracks, top_tracks
from app.services.deezer import DeezerClient, Track
from app.services.prefetch import PrefetchService
from app.views import inline_caption

logger = logging.getLogger(__name__)

router = Router(name="inline")

#: Deezer previews are always 30 seconds. Only used in the no-relay fallback.
PREVIEW_SECONDS = 30

#: answerInlineQuery hard-caps at 50 results.
MAX_RESULTS = 50

#: Short: the cache changes as the prefetcher works, and a long cache would keep
#: showing an empty panel for a query whose tracks have since been fetched.
CACHE_TIME = 5


def _cached_results(
    tracks: list[Track],
    cached: dict[str, repo.CachedTrack],
    lang: str,
    bot_username: str,
) -> list[InlineQueryResultCachedAudio]:
    """Full tracks, straight from Telegram's storage. Instant, no bandwidth."""
    results: list[InlineQueryResultCachedAudio] = []
    for track in tracks:
        if len(results) >= MAX_RESULTS:
            break
        hit = cached.get(track.id)
        if hit is None:
            continue
        results.append(
            InlineQueryResultCachedAudio(
                id=f"c{track.id}"[:64],
                audio_file_id=hit.file_id,
                caption=inline_caption(track, lang, bot_username),
                parse_mode="HTML",
            )
        )
    return results


def _preview_results(
    tracks: list[Track], lang: str, bot_username: str
) -> list[InlineQueryResultAudio]:
    """No-relay fallback only. 30-second previews, so the bot is not dead."""
    results: list[InlineQueryResultAudio] = []
    for track in tracks:
        if len(results) >= MAX_RESULTS:
            break
        if not track.has_preview:
            continue
        results.append(
            InlineQueryResultAudio(
                id=f"p{track.id}"[:64],
                audio_url=track.preview,
                title=track.title[:64],
                performer=(track.artist or "")[:64],
                audio_duration=PREVIEW_SECONDS,
                caption=inline_caption(track, lang, bot_username),
                parse_mode="HTML",
            )
        )
    return results


@router.inline_query()
async def handle_inline(
    query: InlineQuery,
    db: Database,
    config: Config,
    deezer: DeezerClient,
    prefetch: PrefetchService,
    lang: str,
) -> None:
    text = (query.query or "").strip()
    offset = int(query.offset) if (query.offset or "").isdigit() else 0
    limit = min(config.search_limit, MAX_RESULTS)

    me = await query.bot.me()
    bot_username = me.username or "bot"

    try:
        if text:
            tracks = await search_tracks(deezer, text, limit=limit, index=offset)
        else:
            # Charts, so an empty query still shows something worth tapping.
            tracks = await top_tracks(deezer, limit=limit) if offset == 0 else []
    except Exception:
        logger.exception("inline search failed for %r", text)
        tracks = []

    if prefetch.enabled:
        cached = await repo.get_cached_many(db, [tr.id for tr in tracks])
        results: list = _cached_results(tracks, cached, lang, bot_username)
        # Everything we could not serve becomes work for the prefetcher, so the
        # same search a few seconds later is answered in full.
        await prefetch.enqueue([tr for tr in tracks if tr.id not in cached])
        hint_key = "inline.preparing" if tracks and not results else "inline.switch_pm"
    else:
        results = _preview_results(tracks, lang, bot_username)
        hint_key = "inline.switch_pm"

    button = InlineQueryResultsButton(
        text=t(hint_key, lang) if text else t("inline.chart_hint", lang),
        start_parameter="inline",
    )

    # Only advertise another page when this one came back full; otherwise
    # Telegram keeps asking for pages that will always be empty.
    next_offset = str(offset + len(tracks)) if len(tracks) >= limit else ""

    try:
        await query.answer(
            results=results,
            cache_time=CACHE_TIME,
            is_personal=True,
            next_offset=next_offset,
            button=button,
        )
    except Exception:
        logger.exception("answerInlineQuery failed (%d results)", len(results))
        return

    if text and offset == 0:
        await repo.log_event(
            db, query.from_user.id if query.from_user else None, "inline", text
        )


@router.chosen_inline_result()
async def handle_chosen(chosen: ChosenInlineResult, db: Database) -> None:
    """Fires when a user actually sends one of our results -- the real signal of
    what people want, as opposed to what they merely typed."""
    await repo.log_event(
        db,
        chosen.from_user.id if chosen.from_user else None,
        "inline_pick",
        chosen.query or None,
    )
