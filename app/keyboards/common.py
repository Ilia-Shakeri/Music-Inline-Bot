"""Inline keyboards shared by the user-facing handlers."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.db.repo import ForceChannel
from app.i18n import LANG_NAMES, t

# Callback data prefixes. Kept short: callback_data is capped at 64 bytes.
CB_LANG = "lang"
CB_DOWNLOAD = "dl"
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


def track_actions(
    track_id: str, lang: str, *, cached: bool = False
) -> InlineKeyboardMarkup:
    """Buttons under a track card.

    When the track is already cached the full version is a single instant
    send, so the button is offered either way -- the handler decides whether
    that means a cache read or a relay job.
    """
    kb = InlineKeyboardBuilder()
    label = t("btn.full_track", lang)
    if cached:
        label = f"⚡️ {label}"
    kb.row(InlineKeyboardButton(text=label, callback_data=f"{CB_DOWNLOAD}:{track_id}"))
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


def search_results(tracks, lang: str, query: str) -> InlineKeyboardMarkup:
    """One button per hit in a private-chat search.

    Callback data is `dl:<deezer id>` -- numeric and short, so it stays far
    inside Telegram's 64-byte limit no matter how long the title is.
    """
    kb = InlineKeyboardBuilder()
    for i, tr in enumerate(tracks, 1):
        title = tr.title if len(tr.title) <= 28 else tr.title[:27] + "…"
        artist = tr.artist if len(tr.artist) <= 20 else tr.artist[:19] + "…"
        kb.row(
            InlineKeyboardButton(
                text=f"{i}. {artist} — {title}", callback_data=f"{CB_DOWNLOAD}:{tr.id}"
            )
        )
    kb.row(
        InlineKeyboardButton(
            text=t("btn.inline_search", lang), switch_inline_query=query
        )
    )
    return kb.as_markup()
