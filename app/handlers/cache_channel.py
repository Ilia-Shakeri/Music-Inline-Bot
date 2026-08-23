"""Ingest audio posted into the cache channel.

This is the Bot-API half of the relay bridge.  The bot must be an **admin** in
`CACHE_CHANNEL_ID` and `channel_post` must be in `allowed_updates` (both are set
up in `__main__.py` / the README) for these updates to arrive at all.

Posts are never deleted: the channel is the durable backing store for every
`file_id` in `track_cache`.
"""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import Message

from app.config import Config
from app.services.ingest import ChannelIngest, IngestedAudio

logger = logging.getLogger(__name__)

router = Router(name="cache_channel")


@router.channel_post(F.audio | F.document | F.voice)
async def on_cache_channel_post(
    message: Message, config: Config, ingest: ChannelIngest
) -> None:
    if config.cache_channel_id is None or message.chat.id != config.cache_channel_id:
        return

    payload = _extract(message)
    if payload is None:
        return

    consumed = ingest.feed(payload)
    logger.info(
        "cache channel post %s (%s) -> %s",
        message.message_id,
        payload.title or payload.file_unique_id,
        "matched a waiting request" if consumed else "no waiter; ignored",
    )


def _extract(message: Message) -> IngestedAudio | None:
    """Normalise whatever the relay bot sent into one shape.

    Relay bots are inconsistent: some send a proper audio message, others attach
    the MP3 as a document. Both carry a usable file_id.
    """
    audio = message.audio
    if audio is not None:
        return IngestedAudio(
            file_id=audio.file_id,
            file_unique_id=audio.file_unique_id,
            title=audio.title or "",
            performer=audio.performer or "",
            duration=audio.duration or 0,
            file_size=audio.file_size,
            message_id=message.message_id,
        )

    document = message.document
    if document is not None and (document.mime_type or "").startswith("audio"):
        return IngestedAudio(
            file_id=document.file_id,
            file_unique_id=document.file_unique_id,
            title=document.file_name or "",
            performer="",
            duration=0,
            file_size=document.file_size,
            message_id=message.message_id,
        )

    voice = message.voice
    if voice is not None:
        return IngestedAudio(
            file_id=voice.file_id,
            file_unique_id=voice.file_unique_id,
            title="",
            performer="",
            duration=voice.duration or 0,
            file_size=voice.file_size,
            message_id=message.message_id,
        )

    return None
