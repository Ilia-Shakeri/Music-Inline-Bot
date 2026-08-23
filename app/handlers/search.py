"""Plain-text search in a private chat.

Anything that is not a command and not media is treated as a search query, which
is how most people expect a music bot to behave -- no /search prefix to learn.
"""

from __future__ import annotations

import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.types import Message

from app.config import Config
from app.db import repo
from app.db.engine import Database
from app.i18n import t
from app.keyboards.common import search_results
from app.services.catalog import search_tracks
from app.services.deezer import DeezerClient

logger = logging.getLogger(__name__)

router = Router(name="search")

MIN_QUERY_LEN = 2


@router.message(F.chat.type == ChatType.PRIVATE, F.text, ~F.text.startswith("/"))
async def handle_text_search(
    message: Message,
    bot: Bot,
    db: Database,
    config: Config,
    deezer: DeezerClient,
    lang: str,
) -> None:
    query = (message.text or "").strip()
    if len(query) < MIN_QUERY_LEN:
        await message.answer(t("search.too_short", lang))
        return

    await repo.log_event(
        db, message.from_user.id if message.from_user else None, "search", query
    )

    # parse_mode is HTML globally, so the raw query must be escaped before it
    # goes anywhere near a message body -- a search for "<3" would otherwise
    # fail the send outright.
    safe_query = escape(query)
    status = await message.answer(t("search.searching", lang, query=safe_query))

    try:
        tracks = await search_tracks(deezer, query, limit=min(config.search_limit, 10))
    except Exception:
        logger.exception("search failed for %r", query)
        await status.edit_text(t("search.failed", lang))
        return

    if not tracks:
        await status.edit_text(t("search.no_results", lang, query=safe_query))
        return

    await status.edit_text(
        t("search.results_header", lang, query=safe_query),
        reply_markup=search_results(tracks, lang, query),
    )
