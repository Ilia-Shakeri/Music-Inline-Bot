"""Hand-off between the Telethon userbot and the Bot-API bot.

The two halves of the relay cannot pass a file to each other directly: MTProto
file references and Bot-API `file_id`s are different namespaces.  The cache
channel bridges them --

    userbot posts the audio into the cache channel
        -> Telegram delivers a `channel_post` update to our bot (it is an admin
           there, and `channel_post` is in allowed_updates)
        -> that update carries a Bot-API file_id we can send and cache forever

...but the update can arrive *before* the userbot call that produced it has even
returned.  That is why a waiter is opened **before** the relay is triggered
rather than after: by the time any post can exist, something is already
listening for it.

Relay jobs are serialised (a single worker), so at most one waiter is open at a
time and an unexpected message id is still safely attributable to the job in
flight.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class IngestedAudio:
    """The useful parts of an audio `channel_post`."""

    file_id: str
    file_unique_id: str
    title: str
    performer: str
    duration: int
    file_size: int | None
    message_id: int


class ChannelIngest:
    def __init__(self) -> None:
        self._waiter: asyncio.Future[IngestedAudio] | None = None
        self._expected_ids: set[int] = set()

    def begin(self) -> asyncio.Future[IngestedAudio]:
        """Open the waiter. Call this *before* asking the userbot for anything."""
        loop = asyncio.get_running_loop()
        self._cancel_stale()
        self._expected_ids = set()
        self._waiter = loop.create_future()
        return self._waiter

    def expect(self, message_id: int) -> None:
        """Narrow the waiter to a known message id, once the userbot reports one.

        Optional: if the post already arrived, the waiter is resolved and this
        is a no-op.
        """
        self._expected_ids.add(message_id)

    def feed(self, audio: IngestedAudio) -> bool:
        """Offer an incoming channel audio post to the open waiter.

        Returns True if it was consumed.  An empty `_expected_ids` means the
        userbot has not reported its message id yet -- since jobs are
        serialised, the post can only belong to the job in flight, so we take it.
        """
        waiter = self._waiter
        if waiter is None or waiter.done():
            return False
        if self._expected_ids and audio.message_id not in self._expected_ids:
            logger.debug(
                "ignoring channel post %s; waiting for %s",
                audio.message_id,
                self._expected_ids,
            )
            return False
        waiter.set_result(audio)
        return True

    def end(self) -> None:
        self._cancel_stale()
        self._waiter = None
        self._expected_ids = set()

    def _cancel_stale(self) -> None:
        if self._waiter is not None and not self._waiter.done():
            self._waiter.cancel()
