"""Broadcast a message to every user.

Uses `copyMessage` rather than `forwardMessage` so the result looks like a
message from the bot itself, with no "Forwarded from" header, and works for any
content type (text, photo, audio, video) without the admin having to say which.
"""

from __future__ import annotations

import asyncio
import logging
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.db import repo
from app.db.engine import Database
from app.filters import IsAdmin
from app.i18n import t
from app.keyboards import admin as kb

logger = logging.getLogger(__name__)

router = Router(name="admin.broadcast")
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())

#: Telegram's documented ceiling for bulk sends is ~30 messages/second. Sitting
#: just under it keeps us out of 429s without dragging the send out.
_SEND_RATE = 25
_SEND_DELAY = 1 / _SEND_RATE

#: Editing the progress message on every send would itself get rate-limited.
_PROGRESS_EVERY = 5.0


class BroadcastFlow(StatesGroup):
    waiting_message = State()


@router.callback_query(F.data == "admin:bc")
async def cb_start(callback: CallbackQuery, state: FSMContext, lang: str) -> None:
    await callback.answer()
    await state.set_state(BroadcastFlow.waiting_message)
    if callback.message:
        await callback.message.edit_text(
            t("admin.broadcast.ask", lang), reply_markup=kb.back(lang)
        )


@router.message(BroadcastFlow.waiting_message)
async def got_message(
    message: Message, state: FSMContext, db: Database, lang: str
) -> None:
    if (message.text or "").strip() == "/cancel":
        await state.clear()
        await message.answer(t("common.cancelled", lang))
        return

    # Remember *where* the source message lives; copy_message re-reads it at
    # send time, so nothing has to be serialised into FSM storage.
    await state.update_data(
        src_chat_id=message.chat.id, src_message_id=message.message_id
    )
    await state.set_state(None)

    counts = {
        "all": len(await repo.broadcast_targets(db)),
        "en": len(await repo.broadcast_targets(db, "en")),
        "fa": len(await repo.broadcast_targets(db, "fa")),
    }
    await message.answer(
        t("admin.broadcast.choose_audience", lang),
        reply_markup=kb.broadcast_audience(lang, counts),
    )


@router.callback_query(F.data.startswith("admin:bc:go:"))
async def cb_choose(
    callback: CallbackQuery, state: FSMContext, db: Database, lang: str
) -> None:
    audience = (callback.data or "").rsplit(":", 1)[-1]
    targets = await repo.broadcast_targets(db, None if audience == "all" else audience)
    await callback.answer()

    if not targets:
        if callback.message:
            await callback.message.edit_text(
                t("admin.broadcast.empty", lang), reply_markup=kb.back(lang)
            )
        return

    if callback.message:
        await callback.message.edit_text(
            t("admin.broadcast.confirm", lang, n=len(targets)),
            parse_mode="HTML",
            reply_markup=kb.broadcast_confirm(lang, audience),
        )


@router.callback_query(F.data.startswith("admin:bc:send:"))
async def cb_send(
    callback: CallbackQuery, state: FSMContext, bot: Bot, db: Database, lang: str
) -> None:
    audience = (callback.data or "").rsplit(":", 1)[-1]
    data = await state.get_data()
    src_chat_id = data.get("src_chat_id")
    src_message_id = data.get("src_message_id")
    await state.clear()

    if not src_chat_id or not src_message_id:
        await callback.answer(t("common.error", lang), show_alert=True)
        return

    targets = await repo.broadcast_targets(db, None if audience == "all" else audience)
    await callback.answer()

    if not callback.message:
        return
    status = await callback.message.edit_text(
        t("admin.broadcast.started", lang, n=len(targets))
    )

    # Detached so the admin's UI stays responsive and Telegram does not time the
    # callback out on a send that can take minutes.
    asyncio.create_task(
        _run(bot, db, status, targets, src_chat_id, src_message_id, lang)
    )


async def _run(
    bot: Bot,
    db: Database,
    status: Message,
    targets: list[int],
    src_chat_id: int,
    src_message_id: int,
    lang: str,
) -> None:
    sent = failed = 0
    started = time.monotonic()
    last_progress = started

    for user_id in targets:
        try:
            await bot.copy_message(
                chat_id=user_id, from_chat_id=src_chat_id, message_id=src_message_id
            )
            sent += 1
        except TelegramRetryAfter as exc:
            # Respect Telegram's own back-off, then retry this user once.
            logger.warning("broadcast throttled, sleeping %ss", exc.retry_after)
            await asyncio.sleep(exc.retry_after + 1)
            try:
                await bot.copy_message(
                    chat_id=user_id, from_chat_id=src_chat_id, message_id=src_message_id
                )
                sent += 1
            except Exception:
                failed += 1
        except TelegramForbiddenError:
            # Blocked us or deleted their account: stop wasting sends on them.
            failed += 1
            await repo.mark_blocked(db, user_id)
        except TelegramBadRequest:
            failed += 1
        except Exception:
            logger.exception("broadcast to %s failed", user_id)
            failed += 1

        now = time.monotonic()
        if now - last_progress >= _PROGRESS_EVERY:
            last_progress = now
            try:
                await status.edit_text(
                    t(
                        "admin.broadcast.progress",
                        lang,
                        sent=sent,
                        total=len(targets),
                        failed=failed,
                    ),
                    parse_mode="HTML",
                )
            except Exception:
                logger.debug("progress edit failed", exc_info=True)

        await asyncio.sleep(_SEND_DELAY)

    try:
        await status.edit_text(
            t(
                "admin.broadcast.done",
                lang,
                sent=sent,
                failed=failed,
                seconds=int(time.monotonic() - started),
            ),
            parse_mode="HTML",
            reply_markup=kb.back(lang),
        )
    except Exception:
        logger.debug("final broadcast edit failed", exc_info=True)

    logger.info("broadcast finished: %d sent, %d failed", sent, failed)
