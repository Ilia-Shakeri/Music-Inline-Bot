"""Inline mode -- searching music from inside any chat.

Result selection is cache-aware:

* track already in `track_cache`  -> InlineQueryResultCachedAudio (full length,
  sent straight from Telegram's own storage, no bandwidth cost, instant)
* otherwise                       -> InlineQueryResultAudio pointing at Deezer's
  30-second preview MP3

So the bot starts out useful on day one and silently upgrades itself: every
track anyone pulls in full becomes an instant full-length inline result for
everybody afterwards.
"""

from __future__ import annotations

import logging

from aiogram import Router
from aiogram.types import (
    ChosenInlineResult,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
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
from app.views import inline_caption

logger = logging.getLogger(__name__)

router = Router(name="inline")

#: Deezer previews are always 30 seconds. Reporting the *full* track duration
#: here would make Telegram's player show a 4-minute scrubber over a 30-second
#: file, which looks broken.
PREVIEW_SECONDS = 30

#: answerInlineQuery hard-caps at 50 results.
MAX_RESULTS = 50

#: Short, because results depend on the cache, which changes as people use the
#: bot -- a long cache would keep serving previews for tracks already upgraded.
CACHE_TIME = 30


def _deep_link(bot_username: str, track_id: str) -> str:
    """Deep link that hands the full track to whoever taps it, in their own PM.

    Works for every viewer of the message, not just the sender, and needs no
    callback plumbing in group chats.
    """
    return f"https://t.me/{bot_username}?start=dl_{track_id}"


def _build_results(
    tracks: list[Track],
    cached: dict[str, repo.CachedTrack],
    lang: str,
    bot_username: str,
) -> list[InlineQueryResultAudio | InlineQueryResultCachedAudio]:
    results: list[InlineQueryResultAudio | InlineQueryResultCachedAudio] = []

    for track in tracks:
        if len(results) >= MAX_RESULTS:
            break

        hit = cached.get(track.id)
        if hit:
            results.append(
                InlineQueryResultCachedAudio(
                    id=f"c{track.id}"[:64],
                    audio_file_id=hit.file_id,
                    caption=inline_caption(track, lang, bot_username, full=True),
                    parse_mode="HTML",
                )
            )
            continue

        if not track.has_preview:
            continue

        results.append(
            InlineQueryResultAudio(
                id=f"p{track.id}"[:64],
                audio_url=track.preview,
                title=track.title[:64],
                performer=(track.artist or "")[:64],
                audio_duration=PREVIEW_SECONDS,
                caption=inline_caption(track, lang, bot_username, full=False),
                parse_mode="HTML",
                # A URL button rather than a callback: the message may land in a
                # group where the tapper is not the sender, and a deep link
                # delivers the full track to whoever taps it, in their own PM.
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(
                                text=t("btn.full_track", lang),
                                url=_deep_link(bot_username, track.id),
                            )
                        ]
                    ]
                ),
            )
        )

    return results


@router.inline_query()
async def handle_inline(
    query: InlineQuery,
    db: Database,
    config: Config,
    deezer: DeezerClient,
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
            # Never show an empty panel: the charts make the bot feel alive and
            # teach people what inline mode does before they type anything.
            tracks = await top_tracks(deezer, limit=limit) if offset == 0 else []
    except Exception:
        logger.exception("inline search failed for %r", text)
        tracks = []

    cached = await repo.get_cached_many(db, [tr.id for tr in tracks])
    results = _build_results(tracks, cached, lang, bot_username)

    button = InlineQueryResultsButton(
        text=t("inline.switch_pm", lang) if text else t("inline.chart_hint", lang),
        start_parameter="inline",
    )

    # Only advertise another page when this one came back full; otherwise
    # Telegram keeps asking for pages that will always be empty.
    next_offset = str(offset + len(tracks)) if len(tracks) >= limit else ""

    try:
        await query.answer(
            results=results,
            cache_time=CACHE_TIME,
            is_personal=True,  # results depend on this user's language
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
    """Fires when a user actually sends one of our results -- the real signal
    of what people want, as opposed to what they merely typed."""
    await repo.log_event(
        db,
        chosen.from_user.id if chosen.from_user else None,
        "inline_pick",
        chosen.query or None,
    )
