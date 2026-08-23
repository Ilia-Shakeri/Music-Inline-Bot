"""Admin: look a user up, ban or unban them."""

from __future__ import annotations

import logging
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.config import Config
from app.db import repo
from app.db.engine import Database
from app.filters import IsAdmin
from app.i18n import t
from app.keyboards import admin as kb

logger = logging.getLogger(__name__)

router = Router(name="admin.users")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


class UserLookup(StatesGroup):
    waiting_id = State()


@router.callback_query(F.data == "admin:users")
async def cb_users(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    await callback.answer()
    await state.set_state(UserLookup.waiting_id)
    if callback.message:
        await callback.message.edit_text(
            t("admin.users.ask_id", lang), reply_markup=kb.back(lang)
        )


@router.message(UserLookup.waiting_id)
async def got_id(
    message: Message, state: FSMContext, db: Database, lang: str
) -> None:
    raw = (message.text or "").strip()
    if raw == "/cancel":
        await state.clear()
        await message.answer(t("common.cancelled", lang))
        return

    if not raw.lstrip("-").isdigit():
        await message.answer(t("admin.users.bad_id", lang))
        return

    await state.clear()
    user = await repo.get_user(db, int(raw))
    if user is None:
        await message.answer(
            t("admin.users.not_found", lang, id=escape(raw)),
            parse_mode="HTML",
            reply_markup=kb.back(lang),
        )
        return

    await message.answer(
        _card(user, lang), parse_mode="HTML", reply_markup=kb.user_card(user, lang)
    )


@router.callback_query(F.data.startswith("admin:ban:") | F.data.startswith("admin:unban:"))
async def cb_ban_toggle(
    callback: CallbackQuery, db: Database, config: Config, lang: str
) -> None:
    parts = (callback.data or "").split(":")
    action, raw_id = parts[1], parts[-1]
    if not raw_id.lstrip("-").isdigit():
        await callback.answer()
        return

    target_id = int(raw_id)
    ban = action == "ban"

    # An admin locking themselves or a colleague out would be unrecoverable
    # from inside the bot -- ADMIN_IDS lives in .env, not the database.
    if ban and config.is_admin(target_id):
        await callback.answer(t("admin.users.cannot_ban_admin", lang), show_alert=True)
        return

    await repo.set_banned(db, target_id, ban)
    key = "admin.users.banned" if ban else "admin.users.unbanned"
    await callback.answer()

    user = await repo.get_user(db, target_id)
    if callback.message and user:
        await callback.message.edit_text(
            f"{t(key, lang, id=target_id)}\n\n{_card(user, lang)}",
            parse_mode="HTML",
            reply_markup=kb.user_card(user, lang),
        )


def _card(user: repo.User, lang: str) -> str:
    if user.is_banned:
        status = t("admin.users.status_banned", lang)
    elif user.is_blocked:
        status = t("admin.users.status_blocked", lang)
    else:
        status = t("admin.users.status_ok", lang)

    return t(
        "admin.users.card",
        lang,
        id=user.id,
        name=escape(user.first_name or "—"),
        username=f"@{escape(user.username)}" if user.username else "—",
        lang=user.lang or "—",
        joined=user.joined_at,
        last_seen=user.last_seen,
        status=status,
    )
