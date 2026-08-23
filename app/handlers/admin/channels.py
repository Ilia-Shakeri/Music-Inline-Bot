"""Admin: manage the force-join channel list."""

from __future__ import annotations

import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.db import repo
from app.db.engine import Database
from app.filters import IsAdmin
from app.i18n import t
from app.keyboards import admin as kb

logger = logging.getLogger(__name__)

router = Router(name="admin.channels")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


class ChannelAdd(StatesGroup):
    waiting_channel = State()


@router.callback_query(F.data == "admin:ch")
async def cb_list(callback: CallbackQuery, state: FSMContext, db: Database, lang: str) -> None:
    await state.clear()
    await callback.answer()
    await _show_list(callback, db, lang)


async def _show_list(callback: CallbackQuery, db: Database, lang: str) -> None:
    items = await repo.list_force_channels(db)
    body = t("admin.channels.title", lang)
    if not items:
        body = f"{body}\n\n{t('admin.channels.empty', lang)}"
    if callback.message:
        await callback.message.edit_text(
            body, parse_mode="HTML", reply_markup=kb.channels(items, lang)
        )


@router.callback_query(F.data == "admin:ch:add")
async def cb_add(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    await callback.answer()
    await state.set_state(ChannelAdd.waiting_channel)
    if callback.message:
        await callback.message.edit_text(
            t("admin.channels.ask", lang), parse_mode="HTML", reply_markup=kb.back(lang)
        )


@router.message(ChannelAdd.waiting_channel)
async def got_channel(
    message: Message, state: FSMContext, bot: Bot, db: Database, lang: str
) -> None:
    raw = (message.text or "").strip()
    if raw == "/cancel":
        await state.clear()
        await message.answer(t("common.cancelled", lang))
        return

    # A forwarded post identifies the channel unambiguously and saves the admin
    # from having to know whether it has a public username at all.
    identifier: str | int | None = None
    origin = message.forward_from_chat
    if origin is not None:
        identifier = origin.id
    elif raw:
        identifier = raw if raw.startswith("@") else f"@{raw.lstrip('@')}"

    if identifier is None:
        await message.answer(t("admin.channels.bad", lang), parse_mode="HTML")
        return

    try:
        chat = await bot.get_chat(identifier)
    except TelegramAPIError:
        logger.info("could not resolve channel %r", identifier, exc_info=True)
        await message.answer(t("admin.channels.bad", lang), parse_mode="HTML")
        return

    title = chat.title or str(chat.id)

    # Verify admin rights now rather than discovering at check time that every
    # membership test silently fails open.
    try:
        me = await bot.get_me()
        member = await bot.get_chat_member(chat_id=chat.id, user_id=me.id)
        if member.status not in {"administrator", "creator"}:
            await message.answer(
                t("admin.channels.not_admin", lang, title=escape(title)),
                parse_mode="HTML",
            )
            return
    except TelegramAPIError:
        await message.answer(
            t("admin.channels.not_admin", lang, title=escape(title)), parse_mode="HTML"
        )
        return

    invite_link = None
    if not chat.username:
        try:
            invite_link = await bot.export_chat_invite_link(chat.id)
        except TelegramAPIError:
            logger.info("no invite link for %s", chat.id, exc_info=True)

    await repo.add_force_channel(db, chat.id, title, chat.username, invite_link)
    await state.clear()

    items = await repo.list_force_channels(db)
    await message.answer(
        t("admin.channels.added", lang, title=escape(title)),
        parse_mode="HTML",
        reply_markup=kb.channels(items, lang),
    )


@router.callback_query(F.data.startswith("admin:ch:del:"))
async def cb_delete(callback: CallbackQuery, db: Database, lang: str) -> None:
    raw = (callback.data or "").rsplit(":", 1)[-1]
    if not raw.lstrip("-").isdigit():
        await callback.answer()
        return

    chat_id = int(raw)
    existing = {c.chat_id: c for c in await repo.list_force_channels(db)}
    title = existing[chat_id].title if chat_id in existing else str(chat_id)

    await repo.remove_force_channel(db, chat_id)
    await callback.answer(t("admin.channels.removed", lang, title=title).replace("<b>", "").replace("</b>", ""))
    await _show_list(callback, db, lang)
