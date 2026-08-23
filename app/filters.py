"""Custom aiogram filters."""

from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject


class IsAdmin(BaseFilter):
    """Passes only for user IDs listed in ADMIN_IDS.

    Reads the `is_admin` flag that `ContextMiddleware` puts in the handler data,
    so the admin list is resolved once per update rather than per filter.

    This is the actual security boundary.  Hiding the Admin button in the menu
    is only cosmetic -- a callback_data string is trivial to forge, so every
    admin router applies this filter to both messages and callbacks.
    """

    async def __call__(self, event: TelegramObject, is_admin: bool = False) -> bool:
        return bool(is_admin)
