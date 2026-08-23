"""Global error handler.

Two jobs: keep an unhandled exception in one update from being invisible, and
mirror it to LOG_CHANNEL_ID so an admin sees breakage without SSH-ing into the
server to read `docker compose logs`.
"""

from __future__ import annotations

import html
import logging
from collections import deque

from aiogram import Bot, Router
from aiogram.types import ErrorEvent

from app.config import Config
from app.i18n import t

logger = logging.getLogger(__name__)

router = Router(name="errors")

#: Fingerprints of errors already reported. A failing dependency tends to break
#: *every* update, and a bot that floods its own log channel is worse than one
#: that stays quiet.
_reported: deque[str] = deque(maxlen=64)


@router.errors()
async def on_error(event: ErrorEvent, bot: Bot, config: Config) -> bool:
    exception = event.exception
    logger.exception(
        "Unhandled error while processing update %s",
        getattr(event.update, "update_id", "?"),
        exc_info=exception,
    )

    # Tell the user something went wrong rather than leaving them staring at a
    # message that never arrives.
    await _notify_user(event, bot)

    if config.log_channel_id is not None:
        await _notify_log_channel(event, bot, config.log_channel_id)

    # True = handled; stops aiogram re-raising and killing the polling loop.
    return True


async def _notify_user(event: ErrorEvent, bot: Bot) -> None:
    update = event.update
    lang = "en"
    chat_id = None

    if update.message is not None:
        chat_id = update.message.chat.id
        if update.message.from_user:
            lang = _guess_lang(update.message.from_user.language_code)
    elif update.callback_query is not None:
        try:
            await update.callback_query.answer(
                t("common.error", _guess_lang(update.callback_query.from_user.language_code)),
                show_alert=True,
            )
        except Exception:
            logger.debug("could not answer failing callback", exc_info=True)
        return

    if chat_id is None:
        return
    try:
        await bot.send_message(chat_id, t("common.error", lang))
    except Exception:
        logger.debug("could not deliver the error notice", exc_info=True)


async def _notify_log_channel(event: ErrorEvent, bot: Bot, channel_id: int) -> None:
    exception = event.exception
    fingerprint = f"{type(exception).__name__}:{exception}"[:200]
    if fingerprint in _reported:
        return
    _reported.append(fingerprint)

    update_id = getattr(event.update, "update_id", "?")
    text = (
        "⚠️ <b>Unhandled error</b>\n\n"
        f"<b>{html.escape(type(exception).__name__)}</b>\n"
        f"<code>{html.escape(str(exception)[:500])}</code>\n\n"
        f"update_id: <code>{update_id}</code>"
    )
    try:
        await bot.send_message(channel_id, text)
    except Exception:
        # Most likely the bot is not an admin in LOG_CHANNEL_ID. Say so once,
        # in the container log, instead of failing silently forever.
        logger.warning(
            "Could not write to LOG_CHANNEL_ID=%s. Is the bot an admin there?",
            channel_id,
            exc_info=True,
        )


def _guess_lang(code: str | None) -> str:
    return "fa" if (code or "").lower().startswith("fa") else "en"
