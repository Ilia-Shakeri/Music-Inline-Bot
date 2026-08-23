"""Admin panel keyboards."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.repo import ForceChannel, User
from app.i18n import t

CB_ADMIN = "admin"


def panel(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text=t("admin.btn.stats", lang), callback_data=f"{CB_ADMIN}:stats"),
        InlineKeyboardButton(text=t("admin.btn.broadcast", lang), callback_data=f"{CB_ADMIN}:bc"),
    )
    kb.row(
        InlineKeyboardButton(text=t("admin.btn.users", lang), callback_data=f"{CB_ADMIN}:users"),
        InlineKeyboardButton(text=t("admin.btn.channels", lang), callback_data=f"{CB_ADMIN}:ch"),
    )
    kb.row(InlineKeyboardButton(text=t("btn.back", lang), callback_data="menu"))
    return kb.as_markup()


def back(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text=t("btn.back", lang), callback_data=f"{CB_ADMIN}:panel"))
    return kb.as_markup()


def broadcast_audience(lang: str, counts: dict[str, int]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t("admin.broadcast.audience_all", lang, n=counts.get("all", 0)),
            callback_data=f"{CB_ADMIN}:bc:go:all",
        )
    )
    kb.row(
        InlineKeyboardButton(
            text=t("admin.broadcast.audience_en", lang, n=counts.get("en", 0)),
            callback_data=f"{CB_ADMIN}:bc:go:en",
        ),
        InlineKeyboardButton(
            text=t("admin.broadcast.audience_fa", lang, n=counts.get("fa", 0)),
            callback_data=f"{CB_ADMIN}:bc:go:fa",
        ),
    )
    kb.row(InlineKeyboardButton(text=t("btn.cancel", lang), callback_data=f"{CB_ADMIN}:panel"))
    return kb.as_markup()


def broadcast_confirm(lang: str, audience: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t("btn.confirm", lang), callback_data=f"{CB_ADMIN}:bc:send:{audience}"
        ),
        InlineKeyboardButton(text=t("btn.cancel", lang), callback_data=f"{CB_ADMIN}:panel"),
    )
    return kb.as_markup()


def user_card(user: User, lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if user.is_banned:
        kb.row(
            InlineKeyboardButton(
                text=t("admin.users.btn_unban", lang),
                callback_data=f"{CB_ADMIN}:unban:{user.id}",
            )
        )
    else:
        kb.row(
            InlineKeyboardButton(
                text=t("admin.users.btn_ban", lang),
                callback_data=f"{CB_ADMIN}:ban:{user.id}",
            )
        )
    kb.row(InlineKeyboardButton(text=t("btn.back", lang), callback_data=f"{CB_ADMIN}:panel"))
    return kb.as_markup()


def channels(items: list[ForceChannel], lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for ch in items:
        kb.row(
            InlineKeyboardButton(
                text=f"🗑 {ch.title or ch.chat_id}",
                callback_data=f"{CB_ADMIN}:ch:del:{ch.chat_id}",
            )
        )
    kb.row(
        InlineKeyboardButton(
            text=t("admin.channels.btn_add", lang), callback_data=f"{CB_ADMIN}:ch:add"
        )
    )
    kb.row(InlineKeyboardButton(text=t("btn.back", lang), callback_data=f"{CB_ADMIN}:panel"))
    return kb.as_markup()
