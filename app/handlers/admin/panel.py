"""Admin panel entry point and the statistics screen."""

from __future__ import annotations

import logging
from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.db import repo
from app.db.engine import Database
from app.filters import IsAdmin
from app.i18n import t
from app.keyboards import admin as kb
from app.services.prefetch import PrefetchService
from app.services.relay import RelayService

logger = logging.getLogger(__name__)

router = Router(name="admin.panel")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


@router.message(Command("admin", "panel"))
async def cmd_admin(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t("admin.panel.title", lang), reply_markup=kb.panel(lang))


@router.callback_query(F.data == "admin:panel")
async def cb_panel(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    await state.clear()
    await callback.answer()
    if callback.message:
        await callback.message.edit_text(
            t("admin.panel.title", lang), reply_markup=kb.panel(lang)
        )


@router.callback_query(F.data == "admin:stats")
async def cb_stats(
    callback: CallbackQuery,
    db: Database,
    relay: RelayService,
    prefetch: PrefetchService,
    lang: str,
) -> None:
    await callback.answer()
    stats = await repo.gather_stats(db)
    if callback.message:
        await callback.message.edit_text(
            _render(stats, relay, prefetch, lang),
            parse_mode="HTML",
            reply_markup=kb.back(lang),
        )


def _render(stats: dict, relay: RelayService, prefetch: PrefetchService, lang: str) -> str:
    by_kind: dict[str, int] = stats["by_kind"]  # type: ignore[assignment]
    top: list[tuple[str, int]] = stats["top_queries"]  # type: ignore[assignment]
    langs: dict[str, int] = stats["langs"]  # type: ignore[assignment]

    if top:
        top_text = "\n".join(
            f"{i}. <code>{escape(q or '')}</code> — {n}" for i, (q, n) in enumerate(top, 1)
        )
    else:
        top_text = t("admin.stats.no_queries", lang)

    lang_text = " · ".join(f"{escape(k)}: {v}" for k, v in sorted(langs.items())) or "—"

    body = t(
        "admin.stats.body",
        lang,
        users_total=stats["users_total"],
        users_today=stats["users_today"],
        users_week=stats["users_week"],
        users_active_today=stats["users_active_today"],
        users_banned=stats["users_banned"],
        users_blocked=stats["users_blocked"],
        inline=by_kind.get("inline", 0),
        search=by_kind.get("search", 0),
        recognize=by_kind.get("recognize", 0),
        download=by_kind.get("download", 0),
        cached_tracks=stats["cached_tracks"],
        langs=lang_text,
        top_queries=top_text,
    )

    # Operational state matters more to an admin than any of the counters --
    # "why is nobody getting full tracks?" is answered right here.
    relay_line = (
        "🟢 relay: connected"
        if relay.available
        else ("🟡 relay: configured but not connected" if relay.configured else "⚪️ relay: off")
    )

    # The prefetch backlog is the most useful operational number here: a queue
    # that never drains means inline results are not appearing for users.
    q = prefetch.stats
    prefetch_line = (
        f"📥 prefetch: {q['fetched']} cached · {q['queued']} queued · "
        f"{q['rejected']} rejected · {q['failed']} failed"
        if prefetch.enabled
        else "❌ prefetch: OFF — inline returns nothing. Check the start-up self-test."
    )

    return (
        f"{t('admin.stats.title', lang)}\n\n{body}\n\n{relay_line}\n{prefetch_line}"
    )
