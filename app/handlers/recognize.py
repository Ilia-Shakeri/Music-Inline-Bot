"""'What song is this?' -- Shazam recognition from a voice note, audio or video.

Replies with the title and artist as plain text and nothing else. The bot never
sends a file in a private chat; music is delivered exclusively through inline
mode. The recognised name is also queued for prefetching, so by the time the
user searches for it inline it is usually already cached.
"""

from __future__ import annotations

import logging
import uuid
from html import escape
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.types import Message

from app.db import repo
from app.db.engine import Database
from app.i18n import t
from app.services.catalog import find_best_match
from app.services.deezer import DeezerClient
from app.services.prefetch import PrefetchService
from app.services.shazam import ShazamService

logger = logging.getLogger(__name__)

router = Router(name="recognize")

#: getFile caps bot downloads at 20 MB regardless of what the user can send.
#: Checked up front so we fail with a useful message instead of a raw API error.
MAX_DOWNLOAD_BYTES = 20 * 1024 * 1024


@router.message(
    F.chat.type == ChatType.PRIVATE,
    F.voice | F.audio | F.video | F.video_note | F.document,
)
async def handle_recognize(
    message: Message,
    bot: Bot,
    db: Database,
    deezer: DeezerClient,
    shazam: ShazamService,
    prefetch: PrefetchService,
    work_dir: Path,
    lang: str,
) -> None:
    media = (
        message.voice or message.audio or message.video
        or message.video_note or message.document
    )
    if media is None:
        await message.answer(t("recognize.unsupported", lang))
        return

    # A document might be anything; only bother if it looks like media.
    if message.document is not None and not _looks_like_media(message.document.mime_type):
        await message.answer(t("recognize.unsupported", lang))
        return

    size = getattr(media, "file_size", None) or 0
    if size > MAX_DOWNLOAD_BYTES:
        await message.answer(
            t("recognize.too_large", lang, mb=MAX_DOWNLOAD_BYTES // 1024 // 1024)
        )
        return

    await repo.log_event(
        db, message.from_user.id if message.from_user else None, "recognize"
    )

    status = await message.answer(t("recognize.identifying", lang))
    source = work_dir / f"rec_{uuid.uuid4().hex}"

    try:
        await bot.download(media, destination=source)
    except Exception:
        logger.exception("failed to download media for recognition")
        await status.edit_text(t("recognize.failed", lang))
        source.unlink(missing_ok=True)
        return

    try:
        result = await shazam.recognize(source)
    except Exception:
        logger.exception("recognition raised")
        await status.edit_text(t("recognize.failed", lang))
        return
    finally:
        source.unlink(missing_ok=True)

    if result is None:
        await status.edit_text(t("recognize.not_found", lang))
        return

    logger.info("recognised %r by %r via %s", result.title, result.artist, result.source)

    # Prefer the catalogue's spelling when we can match it -- it is what the
    # user will get if they search that name inline.
    track = await find_best_match(deezer, result.title, result.artist)
    title = track.title if track else result.title
    artist = track.artist if track else result.artist

    if track is not None:
        # Warm the cache for the song they just asked about.
        await prefetch.enqueue([track])

    await status.edit_text(
        t("recognize.result", lang, title=escape(title), artist=escape(artist or "—")),
        parse_mode="HTML",
    )


def _looks_like_media(mime: str | None) -> bool:
    mime = (mime or "").lower()
    return mime.startswith("audio") or mime.startswith("video")
