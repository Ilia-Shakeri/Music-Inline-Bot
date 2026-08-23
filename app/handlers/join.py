"""The "✅ I've joined" button under a force-join prompt.

If the user really has joined, ForceJoinMiddleware lets the callback through and
this handler runs. If they have not, the middleware answers with
`force_join.still_missing` and this never fires -- so reaching here is itself the
proof that the check passed.
"""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery

from app.i18n import t
from app.keyboards.common import CB_JOINED, main_menu

logger = logging.getLogger(__name__)

router = Router(name="join")


@router.callback_query(F.data == CB_JOINED)
async def cb_joined(callback: CallbackQuery, bot: Bot, lang: str, is_admin: bool) -> None:
    await callback.answer(t("force_join.ok", lang))
    if not callback.message:
        return

    me = await bot.me()
    username = me.username or "bot"
    name = callback.from_user.first_name if callback.from_user else ""

    # Replace the join prompt with the real menu rather than leaving a dead
    # "please join" message sitting in the chat.
    try:
        await callback.message.edit_text(
            t("start.greeting", lang, name=name, bot=username),
            reply_markup=main_menu(lang, username, is_admin),
        )
    except Exception:
        logger.debug("could not replace the force-join prompt", exc_info=True)
