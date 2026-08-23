"""Delivering a track to a user, and the deep link that starts that flow.

Three tiers, tried in order:

1. **Cache hit** -- send the stored `file_id`. Instant, free, full length.
2. **Relay** -- ask the userbot to fetch the full track (see `relay.py`), cache
   whatever comes back, then send it.
3. **Preview** -- send Deezer's 30-second MP3.

Tier 3 is always reachable, so a user never leaves empty-handed even when the
relay is disabled, misconfigured, or simply having a bad day.
"""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, Message

from app.config import Config
from app.db import repo
from app.db.engine import Database
from app.i18n import t
from app.keyboards.common import CB_DOWNLOAD
from app.services.deezer import DeezerClient, Track
from app.services.relay import RelayService
from app.views import audio_performer, audio_title, track_card

logger = logging.getLogger(__name__)

router = Router(name="download")

#: The Bot API refuses uploads above 50 MB (2 GB only via a self-hosted Bot API
#: server, which this project deliberately does not require).
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

PREVIEW_SECONDS = 30


@router.message(CommandStart(deep_link=True), F.text.regexp(r"^/start dl_\d+$"))
async def deep_link_download(
    message: Message,
    command: CommandObject,
    bot: Bot,
    db: Database,
    config: Config,
    deezer: DeezerClient,
    relay: RelayService,
    lang: str,
) -> None:
    """`t.me/<bot>?start=dl_<id>` -- the button attached to inline previews.

    Registered before the generic /start handler so the payload is not
    swallowed by the welcome message.
    """
    track_id = (command.args or "").removeprefix("dl_")
    if not track_id.isdigit():
        return
    await deliver_track(
        bot=bot,
        db=db,
        config=config,
        deezer=deezer,
        relay=relay,
        chat_id=message.chat.id,
        user_id=message.from_user.id if message.from_user else 0,
        track_id=track_id,
        lang=lang,
    )


@router.callback_query(F.data.startswith(f"{CB_DOWNLOAD}:"))
async def cb_download(
    callback: CallbackQuery,
    bot: Bot,
    db: Database,
    config: Config,
    deezer: DeezerClient,
    relay: RelayService,
    lang: str,
) -> None:
    track_id = (callback.data or "").split(":", 1)[-1]
    if not track_id.isdigit() or callback.message is None:
        await callback.answer()
        return

    await callback.answer()
    await deliver_track(
        bot=bot,
        db=db,
        config=config,
        deezer=deezer,
        relay=relay,
        chat_id=callback.message.chat.id,
        user_id=callback.from_user.id if callback.from_user else 0,
        track_id=track_id,
        lang=lang,
    )


async def deliver_track(
    *,
    bot: Bot,
    db: Database,
    config: Config,
    deezer: DeezerClient,
    relay: RelayService,
    chat_id: int,
    user_id: int,
    track_id: str,
    lang: str,
) -> None:
    await repo.log_event(db, user_id, "download", track_id)

    # -- tier 1: already cached -------------------------------------------
    cached = await repo.get_cached(db, track_id)
    if cached:
        try:
            await bot.send_audio(
                chat_id=chat_id,
                audio=cached.file_id,
                title=cached.title or None,
                performer=cached.performer or None,
                duration=cached.duration or None,
            )
            return
        except Exception:
            # A stale file_id (channel wiped, file expired) should not be fatal:
            # drop through and re-fetch as if it had never been cached.
            logger.warning("cached file_id failed for %s; refetching", track_id, exc_info=True)

    track = await deezer.get_track(track_id)
    if track is None:
        await bot.send_message(chat_id, t("common.error", lang))
        return

    # -- tier 2: relay -----------------------------------------------------
    if relay.available:
        status = await bot.send_message(chat_id, t("download.preparing", lang))
        try:
            delivered = await _deliver_via_relay(
                bot=bot, db=db, relay=relay, chat_id=chat_id, track=track, lang=lang
            )
        finally:
            try:
                await status.delete()
            except Exception:
                logger.debug("could not delete status message", exc_info=True)
        if delivered:
            return
        # Relay failed -- fall through to the preview rather than give up.

    # -- tier 3: preview ---------------------------------------------------
    await _send_preview(bot, chat_id, track, lang, relay_enabled=relay.available)


async def _deliver_via_relay(
    *,
    bot: Bot,
    db: Database,
    relay: RelayService,
    chat_id: int,
    track: Track,
    lang: str,
) -> bool:
    result = await relay.fetch(track.label)

    if result.ingested is not None:
        audio = result.ingested
        await repo.put_cached(
            db,
            track.id,
            audio.file_id,
            file_unique_id=audio.file_unique_id,
            title=track.title,
            performer=track.artist,
            duration=audio.duration or track.duration,
            file_size=audio.file_size,
        )
        await bot.send_audio(
            chat_id=chat_id,
            audio=audio.file_id,
            caption=track_card(track, lang, note=t("track.full_note", lang)),
            parse_mode="HTML",
            title=audio_title(track),
            performer=audio_performer(track),
            duration=audio.duration or track.duration or None,
        )
        return True

    if result.local_path is not None:
        path = result.local_path
        try:
            size = path.stat().st_size
            if size > MAX_UPLOAD_BYTES:
                await bot.send_message(
                    chat_id,
                    t("download.too_large", lang, mb=round(size / 1024 / 1024, 1)),
                )
                return True  # handled: telling them why is a real answer

            sent = await bot.send_audio(
                chat_id=chat_id,
                audio=FSInputFile(path),
                caption=track_card(track, lang, note=t("track.full_note", lang)),
                parse_mode="HTML",
                title=audio_title(track),
                performer=audio_performer(track),
                duration=track.duration or None,
            )
            # Uploading produced a file_id of our own -- cache it so this
            # expensive path is never taken for this track again.
            if sent.audio:
                await repo.put_cached(
                    db,
                    track.id,
                    sent.audio.file_id,
                    file_unique_id=sent.audio.file_unique_id,
                    title=track.title,
                    performer=track.artist,
                    duration=sent.audio.duration or track.duration,
                    file_size=sent.audio.file_size,
                )
            return True
        except Exception:
            logger.exception("uploading relayed file failed")
            return False
        finally:
            path.unlink(missing_ok=True)

    logger.info("relay returned nothing for %r (%s)", track.label, result.error)
    return False


async def _send_preview(
    bot: Bot, chat_id: int, track: Track, lang: str, *, relay_enabled: bool
) -> None:
    """Send Deezer's 30-second preview straight from its URL.

    Telegram fetches the MP3 itself, so this costs us no bandwidth and no disk.
    """
    note = t("track.preview_note", lang)
    if not relay_enabled:
        note = f"{note}\n{t('download.disabled', lang)}"

    try:
        await bot.send_audio(
            chat_id=chat_id,
            audio=track.preview,
            caption=track_card(track, lang, note=note),
            parse_mode="HTML",
            title=audio_title(track),
            performer=audio_performer(track),
            duration=PREVIEW_SECONDS,
        )
    except Exception:
        logger.exception("sending preview failed for %s", track.id)
        await bot.send_message(chat_id, t("download.failed", lang))
