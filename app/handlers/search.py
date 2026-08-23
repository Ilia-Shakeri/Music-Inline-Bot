"""Plain text in a private chat.

There is no search here on purpose. This bot delivers music only through inline
mode, so a PM search would either have to send a file (which it must not) or
show a list that cannot be acted on. Instead any stray text gets a short nudge
with a button that opens inline mode already filled in with what they typed --
which turns a wrong guess into a working search in one tap.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.types import Message

from app.i18n import t
from app.keyboards.common import try_inline

logger = logging.getLogger(__name__)

router = Router(name="search")

MIN_QUERY_LEN = 2


@router.message(F.chat.type == ChatType.PRIVATE, F.text, ~F.text.startswith("/"))
async def nudge_to_inline(message: Message, lang: str) -> None:
    query = (message.text or "").strip()
    me = await message.bot.me()
    await message.answer(
        t("search.use_inline", lang, bot=me.username or "bot"),
        reply_markup=try_inline(lang, query if len(query) >= MIN_QUERY_LEN else ""),
    )
