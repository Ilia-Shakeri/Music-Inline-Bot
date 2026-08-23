"""Database schema and repository round-trips against a real SQLite file."""

from __future__ import annotations

import pytest
import pytest_asyncio

from app.db import repo
from app.db.engine import Database


@pytest_asyncio.fixture
async def db(tmp_path):
    database = Database(tmp_path / "test.sqlite3")
    await database.connect()
    yield database
    await database.close()


@pytest.mark.asyncio
async def test_schema_applies_twice(tmp_path):
    """Boot must be idempotent -- the container restarts on every deploy."""
    path = tmp_path / "twice.sqlite3"
    for _ in range(2):
        database = Database(path)
        await database.connect()
        await database.close()


@pytest.mark.asyncio
async def test_upsert_is_insert_then_update(db):
    created = await repo.upsert_user(db, 1, "Ali", "ali")
    assert created.first_name == "Ali"
    assert created.lang is None
    assert created.is_banned is False

    updated = await repo.upsert_user(db, 1, "Ali Reza", "alireza")
    assert updated.first_name == "Ali Reza"
    assert updated.username == "alireza"
    assert await db.scalar("SELECT COUNT(*) FROM users") == 1


@pytest.mark.asyncio
async def test_upsert_preserves_language_and_ban(db):
    """Every update calls upsert; it must not undo the user's own choices."""
    await repo.upsert_user(db, 1, "Ali", None)
    await repo.set_lang(db, 1, "fa")
    await repo.set_banned(db, 1, True)

    again = await repo.upsert_user(db, 1, "Ali", None)
    assert again.lang == "fa"
    assert again.is_banned is True


@pytest.mark.asyncio
async def test_seeing_a_user_again_clears_blocked(db):
    await repo.upsert_user(db, 1, "Ali", None)
    await repo.mark_blocked(db, 1)
    assert (await repo.get_user(db, 1)).is_blocked is True

    refreshed = await repo.upsert_user(db, 1, "Ali", None)
    assert refreshed.is_blocked is False


@pytest.mark.asyncio
async def test_broadcast_targets_excludes_banned_and_blocked(db):
    await repo.upsert_user(db, 1, "ok", None)
    await repo.upsert_user(db, 2, "banned", None)
    await repo.upsert_user(db, 3, "blocked", None)
    await repo.set_banned(db, 2, True)
    await repo.mark_blocked(db, 3)

    assert await repo.broadcast_targets(db) == [1]


@pytest.mark.asyncio
async def test_broadcast_targets_by_language(db):
    await repo.upsert_user(db, 1, "en", None)
    await repo.upsert_user(db, 2, "fa", None)
    await repo.set_lang(db, 1, "en")
    await repo.set_lang(db, 2, "fa")

    assert await repo.broadcast_targets(db, "fa") == [2]
    assert await repo.broadcast_targets(db, "en") == [1]
    assert sorted(await repo.broadcast_targets(db)) == [1, 2]


@pytest.mark.asyncio
async def test_track_cache_roundtrip_and_upsert(db):
    await repo.put_cached(db, "111", "FILE_A", title="T", performer="P", duration=200)
    hit = await repo.get_cached(db, "111")
    assert hit is not None and hit.file_id == "FILE_A" and hit.duration == 200

    await repo.put_cached(db, "111", "FILE_B", title="T2", performer="P", duration=201)
    hit = await repo.get_cached(db, "111")
    assert hit.file_id == "FILE_B"
    assert await repo.count_cached(db) == 1


@pytest.mark.asyncio
async def test_get_cached_many_is_one_query(db):
    for i in range(5):
        await repo.put_cached(db, str(i), f"FILE{i}")

    found = await repo.get_cached_many(db, ["0", "2", "4", "99"])
    assert set(found) == {"0", "2", "4"}
    assert await repo.get_cached_many(db, []) == {}


@pytest.mark.asyncio
async def test_cached_lookup_accepts_int_ids(db):
    """Deezer ids arrive as ints from JSON and as strings from callback data."""
    await repo.put_cached(db, 555, "FILE_X")
    assert (await repo.get_cached(db, "555")).file_id == "FILE_X"
    assert set(await repo.get_cached_many(db, [555])) == {"555"}


@pytest.mark.asyncio
async def test_force_channels_crud(db):
    await repo.add_force_channel(db, -100123, "News", "newschan", None)
    channels = await repo.list_force_channels(db)
    assert len(channels) == 1
    assert channels[0].url == "https://t.me/newschan"

    await repo.add_force_channel(db, -100123, "Renamed", "newschan", None)
    assert len(await repo.list_force_channels(db)) == 1
    assert (await repo.list_force_channels(db))[0].title == "Renamed"

    await repo.remove_force_channel(db, -100123)
    assert await repo.list_force_channels(db) == []


@pytest.mark.asyncio
async def test_private_channel_falls_back_to_invite_link(db):
    await repo.add_force_channel(db, -100999, "Private", None, "https://t.me/+abc")
    assert (await repo.list_force_channels(db))[0].url == "https://t.me/+abc"


@pytest.mark.asyncio
async def test_stats(db):
    await repo.upsert_user(db, 1, "a", None)
    await repo.set_lang(db, 1, "fa")
    for _ in range(3):
        await repo.log_event(db, 1, "inline", "Adele")
    await repo.log_event(db, 1, "inline", "adele")   # grouped case-insensitively
    await repo.log_event(db, 1, "download", "111")
    await repo.put_cached(db, "111", "FILE")

    stats = await repo.gather_stats(db)
    assert stats["users_total"] == 1
    assert stats["users_today"] == 1
    assert stats["by_kind"]["inline"] == 4
    assert stats["by_kind"]["download"] == 1
    assert stats["cached_tracks"] == 1
    assert stats["top_queries"][0][1] == 4
    assert stats["langs"] == {"fa": 1}


@pytest.mark.asyncio
async def test_long_queries_are_truncated_not_rejected(db):
    await repo.log_event(db, 1, "search", "x" * 5000)
    row = await db.fetch_one("SELECT query FROM stat_events")
    assert len(row["query"]) == 200
