"""Require channel membership before the bot will answer.

Membership is checked with getChatMember, which needs the bot to be an admin in
each channel.  Results are cached briefly per (user, channel): without that,
every keystroke in inline mode would cost one API call per configured channel
and we would hit Telegram's rate limits long before Deezer's.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    CallbackQuery,
    InlineQuery,
    InlineQueryResultsButton,
    Message,
    TelegramObject,
)

from app.db import repo
from app.db.engine import Database
from app.i18n import t
from app.keyboards.common import CB_JOINED, force_join as force_join_kb
from app.middlewares.context import _inner_event

logger = logging.getLogger(__name__)

_OK_STATUSES = {"member", "administrator", "creator"}
_MEMBERSHIP_TTL = 300.0  # seconds


class ForceJoinMiddleware(BaseMiddleware):
    def __init__(self, db: Database) -> None:
        self.db = db
        self._cache: dict[tuple[int, int], tuple[float, bool]] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None or data.get("is_admin"):
            return await handler(event, data)

        channels = await repo.list_force_channels(self.db)
        if not channels:
            return await handler(event, data)

        bot: Bot = data["bot"]
        missing = [
            ch
            for ch in channels
            if not await self._is_member(bot, ch.chat_id, tg_user.id)
        ]
        if not missing:
            return await handler(event, data)

        lang = data.get("lang", "en")
        # Outer middleware receives the Update, not the inner event.
        await self._prompt(_inner_event(event), missing, lang)
        return None

    async def _is_member(self, bot: Bot, chat_id: int, user_id: int) -> bool:
        key = (user_id, chat_id)
        hit = self._cache.get(key)
        now = time.monotonic()
        if hit and hit[0] > now:
            return hit[1]

        try:
            member = await bot.get_chat_member(chat_id=chat_id, user_id=user_id)
            ok = member.status in _OK_STATUSES or getattr(member, "is_member", False)
        except TelegramAPIError:
            # If we cannot check -- bot demoted, channel deleted -- fail OPEN.
            # Locking every user out of the bot because of a misconfigured
            # channel is a far worse outcome than letting a non-member through.
            logger.warning(
                "force-join check failed for chat %s; allowing user through",
                chat_id,
                exc_info=True,
            )
            ok = True

        # Cache positives for the full TTL; re-check negatives sooner so the
        # "I've joined" button feels responsive.
        ttl = _MEMBERSHIP_TTL if ok else 5.0
        self._cache[key] = (now + ttl, ok)
        return ok

    def invalidate(self, user_id: int) -> None:
        """Drop a user's cached membership, used by the 'I've joined' button."""
        for key in [k for k in self._cache if k[0] == user_id]:
            self._cache.pop(key, None)

    async def _prompt(self, event: TelegramObject, missing: list, lang: str) -> None:
        plural = "s" if len(missing) > 1 else ""
        text = t("force_join.message", lang, plural=plural)
        try:
            if isinstance(event, Message):
                await event.answer(text, reply_markup=force_join_kb(missing, lang))
            elif isinstance(event, CallbackQuery):
                if event.data == CB_JOINED:
                    # They pressed "I've joined" but are still missing one.
                    await event.answer(t("force_join.still_missing", lang), show_alert=True)
                    return
                await event.answer(t("force_join.still_missing", lang), show_alert=True)
                if event.message:
                    await event.message.answer(
                        text, reply_markup=force_join_kb(missing, lang)
                    )
            elif isinstance(event, InlineQuery):
                await event.answer(
                    results=[],
                    cache_time=5,
                    is_personal=True,
                    button=InlineQueryResultsButton(
                        text=t("force_join.message", lang, plural=plural),
                        start_parameter="join",
                    ),
                )
        except Exception:
            logger.debug("could not deliver force-join prompt", exc_info=True)
