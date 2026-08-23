"""Per-update context: identity, language and the ban gate.

Registered as a single *outer* middleware on the Dispatcher so it runs once per
Update and covers messages, callback queries and inline queries alike.  Doing
identity + locale + ban in one place means one DB round trip per update rather
than three, and guarantees no handler can ever run without `lang` in scope.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import (
    CallbackQuery,
    InlineQuery,
    InlineQueryResultsButton,
    Message,
    TelegramObject,
    Update,
    User as TgUser,
)

from app.config import Config
from app.db import repo
from app.db.engine import Database
from app.i18n import resolve_lang, t

logger = logging.getLogger(__name__)


class ContextMiddleware(BaseMiddleware):
    def __init__(self, db: Database, config: Config) -> None:
        self.db = db
        self.config = config

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        data["db"] = self.db
        data["config"] = self.config

        tg_user: TgUser | None = data.get("event_from_user")

        # Channel posts and other user-less updates (the cache-channel ingest
        # path) legitimately have no user -- let them straight through.
        if tg_user is None or tg_user.is_bot:
            data.setdefault("lang", self.config.default_lang)
            return await handler(event, data)

        try:
            user = await repo.upsert_user(
                self.db, tg_user.id, tg_user.first_name or "", tg_user.username
            )
        except Exception:
            # A DB hiccup must not make the bot go silent; fall back to a
            # transient identity so the update still gets served.
            logger.exception("upsert_user failed for %s", tg_user.id)
            data["user"] = None
            data["lang"] = resolve_lang(
                None, tg_user.language_code, self.config.default_lang
            )
            data["is_admin"] = self.config.is_admin(tg_user.id)
            return await handler(event, data)

        lang = resolve_lang(user.lang, tg_user.language_code, self.config.default_lang)
        data["user"] = user
        data["lang"] = lang
        data["is_admin"] = self.config.is_admin(tg_user.id)

        if user.is_banned:
            await self._reject_banned(_inner_event(event), lang)
            return None

        return await handler(event, data)

    async def _reject_banned(self, event: TelegramObject, lang: str) -> None:
        """Tell the user once, quietly, and stop. Never raise."""
        message = t("ban.blocked", lang)
        try:
            if isinstance(event, Message):
                await event.answer(message)
            elif isinstance(event, CallbackQuery):
                await event.answer(message, show_alert=True)
            elif isinstance(event, InlineQuery):
                # An inline query cannot show an alert; an empty result set with
                # a labelled button is the only way to surface anything at all.
                # `button` is the modern form -- switch_pm_* is deprecated.
                await event.answer(
                    results=[],
                    cache_time=300,
                    is_personal=True,
                    button=InlineQueryResultsButton(text=message, start_parameter="banned"),
                )
        except Exception:
            logger.debug("could not notify banned user", exc_info=True)


def _inner_event(event: TelegramObject) -> TelegramObject:
    """Unwrap an Update to the Message / CallbackQuery / InlineQuery inside it.

    Outer middlewares are registered on `Dispatcher.update`, so they are handed
    the raw Update -- not the event a handler would see. Without this the
    isinstance checks below silently match nothing and the user is stopped with
    no explanation at all.
    """
    if isinstance(event, Update):
        return event.event
    return event
