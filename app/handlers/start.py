"""/start, /help, language switching and the main menu."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config import Config
from app.db import repo
from app.db.engine import Database
from app.i18n import LOCALES, t
from app.keyboards.common import CB_HELP, CB_LANG, CB_MENU, back_to_menu, language_menu, main_menu

logger = logging.getLogger(__name__)

router = Router(name="start")


async def _bot_username(message_or_cb) -> str:
    bot = message_or_cb.bot
    me = await bot.me()
    return me.username or "bot"


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    lang: str,
    is_admin: bool,
    user: repo.User | None,
) -> None:
    await state.clear()
    await repo.log_event(db, message.from_user.id if message.from_user else None, "start")

    # First contact and no explicit choice yet: ask, in both languages at once
    # so the prompt is readable whichever one they speak.
    if user is not None and user.lang is None:
        await message.answer(
            t("start.choose_lang", lang), reply_markup=language_menu(None, with_back=False)
        )
        return

    await _send_menu(message, lang, is_admin)


async def _send_menu(message: Message, lang: str, is_admin: bool) -> None:
    username = await _bot_username(message)
    await message.answer(
        t("start.greeting", lang, name=message.from_user.first_name if message.from_user else "", bot=username),
        reply_markup=main_menu(lang, username, is_admin),
    )


@router.message(Command("help"))
async def cmd_help(message: Message, lang: str) -> None:
    username = await _bot_username(message)
    await message.answer(t("help.text", lang, bot=username), reply_markup=back_to_menu(lang))


@router.message(Command("language", "lang"))
async def cmd_language(message: Message, lang: str) -> None:
    await message.answer(t("start.choose_lang", lang), reply_markup=language_menu(lang))


@router.callback_query(F.data == f"{CB_LANG}:menu")
async def cb_language_menu(callback: CallbackQuery, lang: str) -> None:
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            t("start.choose_lang", lang), reply_markup=language_menu(lang)
        )


@router.callback_query(F.data.startswith(f"{CB_LANG}:set:"))
async def cb_language_set(
    callback: CallbackQuery, db: Database, is_admin: bool
) -> None:
    code = (callback.data or "").rsplit(":", 1)[-1]
    if code not in LOCALES:
        await callback.answer()
        return

    if callback.from_user:
        await repo.set_lang(db, callback.from_user.id, code)

    await callback.answer(t("start.lang_set", code))
    if not callback.message:
        return

    username = await _bot_username(callback)
    name = callback.from_user.first_name if callback.from_user else ""
    # Re-render the whole menu in the newly chosen language so the switch is
    # immediately visible rather than taking effect on the next message.
    await callback.message.edit_text(
        t("start.greeting", code, name=name, bot=username),
        reply_markup=main_menu(code, username, is_admin),
    )


@router.callback_query(F.data == CB_HELP)
async def cb_help(callback: CallbackQuery, lang: str) -> None:
    await callback.answer()
    if callback.message:
        username = await _bot_username(callback)
        await callback.message.edit_text(
            t("help.text", lang, bot=username), reply_markup=back_to_menu(lang)
        )


@router.callback_query(F.data == CB_MENU)
async def cb_menu(callback: CallbackQuery, lang: str, is_admin: bool) -> None:
    await callback.answer()
    if callback.message:
        username = await _bot_username(callback)
        name = callback.from_user.first_name if callback.from_user else ""
        await callback.message.edit_text(
            t("start.greeting", lang, name=name, bot=username),
            reply_markup=main_menu(lang, username, is_admin),
        )
