"""Per-user flood control.

Inline mode makes this necessary rather than optional: Telegram sends a fresh
inline_query on every keystroke, so one person typing a song title generates a
burst of updates that would otherwise each become a Deezer call.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, InlineQuery, TelegramObject

from app.middlewares.context import _inner_event


class ThrottleMiddleware(BaseMiddleware):
    def __init__(self, rate: float = 0.4, max_entries: int = 10_000) -> None:
        self.rate = rate
        self._seen: dict[int, float] = {}
        self._max_entries = max_entries

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if self.rate <= 0:
            return await handler(event, data)

        tg_user = data.get("event_from_user")
        if tg_user is None:
            return await handler(event, data)

        # Outer middleware receives the Update, so unwrap before type checks.
        inner = _inner_event(event)

        # Inline typing is *expected* to be bursty and is already protected by
        # the search cache, so throttling it would only make the panel feel
        # laggy. Callback taps and messages are what we actually rate-limit.
        if isinstance(inner, InlineQuery):
            return await handler(event, data)

        now = time.monotonic()
        last = self._seen.get(tg_user.id, 0.0)
        if now - last < self.rate:
            # Silently drop, but always ACK a callback so the client stops
            # showing its spinner.
            if isinstance(inner, CallbackQuery):
                try:
                    await inner.answer()
                except Exception:
                    pass
            return None

        if len(self._seen) >= self._max_entries:
            cutoff = now - max(self.rate * 10, 60)
            self._seen = {k: v for k, v in self._seen.items() if v > cutoff}

        self._seen[tg_user.id] = now
        return await handler(event, data)
