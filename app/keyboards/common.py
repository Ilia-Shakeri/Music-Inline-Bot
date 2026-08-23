"""Inline keyboards shared by the user-facing handlers."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.repo import ForceChannel
from app.i18n import LANG_NAMES, t

# Callback data prefixes. Kept short: callback_data is capped at 64 bytes.
CB_LANG = "lang"
CB_MENU = "menu"
CB_HELP = "help"
CB_JOINED = "joined"
CB_NOOP = "noop"


def main_menu(lang: str, bot_username: str, is_admin: bool = False) -> InlineKeyboardMarkup:
    """Home screen.

    The first button uses `switch_inline_query` so a tap drops the user straight
    into inline mode in a chat of their choosing -- that is the feature we most
    want people to discover, and explaining it in text never works as well.
    """
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t("btn.inline_search", lang), switch_inline_query=""
        )
    )
    kb.row(
        InlineKeyboardButton(text=t("btn.language", lang), callback_data=f"{CB_LANG}:menu"),
        InlineKeyboardButton(text=t("btn.help", lang), callback_data=CB_HELP),
    )
    if is_admin:
        kb.row(
            InlineKeyboardButton(text=t("btn.admin", lang), callback_data="admin:panel")
        )
    return kb.as_markup()


def language_menu(lang: str | None, with_back: bool = True) -> InlineKeyboardMarkup:
    """Language picker. The active locale is marked so the state is visible."""
    kb = InlineKeyboardBuilder()
    for code, name in LANG_NAMES.items():
        label = f"✓ {name}" if code == lang else name
        kb.row(InlineKeyboardButton(text=label, callback_data=f"{CB_LANG}:set:{code}"))
    if with_back and lang:
        kb.row(InlineKeyboardButton(text=t("btn.back", lang), callback_data=CB_MENU))
    return kb.as_markup()


def force_join(channels: list[ForceChannel], lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for ch in channels:
        url = ch.url
        if url:
            kb.row(InlineKeyboardButton(text=f"📢 {ch.title or ch.chat_id}", url=url))
    kb.row(InlineKeyboardButton(text=t("btn.joined", lang), callback_data=CB_JOINED))
    return kb.as_markup()


def back_to_menu(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text=t("btn.back", lang), callback_data=CB_MENU))
    return kb.as_markup()


def try_inline(lang: str, query: str = "") -> InlineKeyboardMarkup:
    """A button that drops the user into inline mode, pre-filled.

    `switch_inline_query` opens the chat picker with the query already typed, so
    the user goes from "I typed a song name in the wrong place" to a working
    inline search in one tap -- without the bot ever sending a file.
    """
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t("btn.inline_search", lang), switch_inline_query=query
        )
    )
    return kb.as_markup()
