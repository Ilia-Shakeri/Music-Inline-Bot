"""The relay hand-off registry.

The race this guards against is real: the `channel_post` update can reach the
bot before the Telethon call that produced it has returned, so the waiter is
opened before the relay is triggered and must accept a post whose message id we
do not know yet.
"""

from __future__ import annotations

import asyncio

import pytest

from app.services.ingest import ChannelIngest, IngestedAudio


def audio(message_id: int = 1) -> IngestedAudio:
    return IngestedAudio(
        file_id=f"FILE{message_id}",
        file_unique_id=f"UNIQ{message_id}",
        title="Song",
        performer="Artist",
        duration=200,
        file_size=1234,
        message_id=message_id,
    )


@pytest.mark.asyncio
async def test_feed_resolves_the_waiter():
    ingest = ChannelIngest()
    waiter = ingest.begin()
    ingest.expect(10)

    assert ingest.feed(audio(10)) is True
    assert (await waiter).file_id == "FILE10"
    ingest.end()


@pytest.mark.asyncio
async def test_post_arriving_before_the_id_is_known_is_accepted():
    """The whole reason begin() precedes the relay call."""
    ingest = ChannelIngest()
    waiter = ingest.begin()

    # No expect() yet -- jobs are serialised, so this can only be ours.
    assert ingest.feed(audio(77)) is True
    assert (await waiter).message_id == 77
    ingest.end()


@pytest.mark.asyncio
async def test_unrelated_message_id_is_rejected_once_known():
    ingest = ChannelIngest()
    waiter = ingest.begin()
    ingest.expect(10)

    assert ingest.feed(audio(999)) is False
    assert not waiter.done()

    assert ingest.feed(audio(10)) is True
    assert (await waiter).message_id == 10
    ingest.end()


def test_feed_without_a_waiter_is_ignored():
    ingest = ChannelIngest()
    assert ingest.feed(audio(1)) is False


@pytest.mark.asyncio
async def test_second_feed_does_not_overwrite_a_resolved_waiter():
    ingest = ChannelIngest()
    waiter = ingest.begin()
    ingest.feed(audio(1))
    assert ingest.feed(audio(2)) is False
    assert (await waiter).message_id == 1
    ingest.end()


@pytest.mark.asyncio
async def test_begin_cancels_a_stale_waiter():
    """A previous job that timed out must not leak a pending future."""
    ingest = ChannelIngest()
    first = ingest.begin()
    second = ingest.begin()

    assert first.cancelled()
    assert not second.done()
    ingest.end()


@pytest.mark.asyncio
async def test_end_cancels_an_unresolved_waiter():
    ingest = ChannelIngest()
    waiter = ingest.begin()
    ingest.end()
    assert waiter.cancelled()


@pytest.mark.asyncio
async def test_timeout_path_leaves_registry_reusable():
    ingest = ChannelIngest()
    waiter = ingest.begin()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(waiter, timeout=0.01)
    ingest.end()

    # A later job must still work.
    second = ingest.begin()
    ingest.feed(audio(5))
    assert (await second).message_id == 5
    ingest.end()
