"""All SQL lives here. Handlers never write SQL themselves."""

from __future__ import annotations

from dataclasses import dataclass

from app.db.engine import Database

PROVIDER_DEEZER = "deezer"


# ---------------------------------------------------------------------------
# users
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class User:
    id: int
    first_name: str
    username: str | None
    lang: str | None
    is_banned: bool
    is_blocked: bool
    joined_at: str
    last_seen: str


def _to_user(row) -> User:
    return User(
        id=row["id"],
        first_name=row["first_name"],
        username=row["username"],
        lang=row["lang"],
        is_banned=bool(row["is_banned"]),
        is_blocked=bool(row["is_blocked"]),
        joined_at=row["joined_at"],
        last_seen=row["last_seen"],
    )


async def upsert_user(
    db: Database, user_id: int, first_name: str, username: str | None
) -> User:
    """Insert on first contact, refresh name/last_seen thereafter.

    Deliberately does not touch `lang`, `is_banned` or `is_blocked` -- those are
    owned by the user's own choice and by admin actions, not by every update.
    Seeing the user again does clear `is_blocked`: they evidently unblocked us.
    """
    await db.execute(
        """
        INSERT INTO users (id, first_name, username)
        VALUES (?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            first_name = excluded.first_name,
            username   = excluded.username,
            is_blocked = 0,
            last_seen  = datetime('now')
        """,
        (user_id, first_name or "", username),
    )
    row = await db.fetch_one("SELECT * FROM users WHERE id = ?", (user_id,))
    assert row is not None
    return _to_user(row)


async def get_user(db: Database, user_id: int) -> User | None:
    row = await db.fetch_one("SELECT * FROM users WHERE id = ?", (user_id,))
    return _to_user(row) if row else None


async def set_lang(db: Database, user_id: int, lang: str) -> None:
    await db.execute("UPDATE users SET lang = ? WHERE id = ?", (lang, user_id))


async def set_banned(db: Database, user_id: int, banned: bool) -> None:
    await db.execute(
        "UPDATE users SET is_banned = ? WHERE id = ?", (1 if banned else 0, user_id)
    )


async def mark_blocked(db: Database, user_id: int) -> None:
    await db.execute("UPDATE users SET is_blocked = 1 WHERE id = ?", (user_id,))


async def broadcast_targets(db: Database, lang: str | None = None) -> list[int]:
    """Users eligible for a broadcast: not banned, not known-blocked."""
    if lang:
        rows = await db.fetch_all(
            "SELECT id FROM users WHERE is_banned = 0 AND is_blocked = 0 AND lang = ?",
            (lang,),
        )
    else:
        rows = await db.fetch_all(
            "SELECT id FROM users WHERE is_banned = 0 AND is_blocked = 0"
        )
    return [r["id"] for r in rows]


# ---------------------------------------------------------------------------
# track cache
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class CachedTrack:
    provider: str
    track_id: str
    file_id: str
    title: str
    performer: str
    duration: int


def _to_cached(row) -> CachedTrack:
    return CachedTrack(
        provider=row["provider"],
        track_id=row["track_id"],
        file_id=row["file_id"],
        title=row["title"],
        performer=row["performer"],
        duration=row["duration"],
    )


async def get_cached(
    db: Database, track_id: str, provider: str = PROVIDER_DEEZER
) -> CachedTrack | None:
    row = await db.fetch_one(
        "SELECT * FROM track_cache WHERE provider = ? AND track_id = ?",
        (provider, str(track_id)),
    )
    return _to_cached(row) if row else None


async def get_cached_many(
    db: Database, track_ids: list[str], provider: str = PROVIDER_DEEZER
) -> dict[str, CachedTrack]:
    """Bulk lookup: one query per inline request instead of one per result."""
    if not track_ids:
        return {}
    placeholders = ",".join("?" * len(track_ids))
    rows = await db.fetch_all(
        f"SELECT * FROM track_cache WHERE provider = ? AND track_id IN ({placeholders})",
        (provider, *[str(t) for t in track_ids]),
    )
    return {row["track_id"]: _to_cached(row) for row in rows}


async def put_cached(
    db: Database,
    track_id: str,
    file_id: str,
    *,
    file_unique_id: str | None = None,
    title: str = "",
    performer: str = "",
    duration: int = 0,
    file_size: int | None = None,
    provider: str = PROVIDER_DEEZER,
) -> None:
    await db.execute(
        """
        INSERT INTO track_cache
            (provider, track_id, file_id, file_unique_id, title, performer,
             duration, file_size)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(provider, track_id) DO UPDATE SET
            file_id        = excluded.file_id,
            file_unique_id = excluded.file_unique_id,
            title          = excluded.title,
            performer      = excluded.performer,
            duration       = excluded.duration,
            file_size      = excluded.file_size,
            cached_at      = datetime('now')
        """,
        (
            provider,
            str(track_id),
            file_id,
            file_unique_id,
            title,
            performer,
            duration,
            file_size,
        ),
    )


async def count_cached(db: Database) -> int:
    return int(await db.scalar("SELECT COUNT(*) FROM track_cache") or 0)


# ---------------------------------------------------------------------------
# force-join channels
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class ForceChannel:
    chat_id: int
    title: str
    username: str | None
    invite_link: str | None

    @property
    def url(self) -> str | None:
        if self.username:
            return f"https://t.me/{self.username}"
        return self.invite_link


async def list_force_channels(db: Database) -> list[ForceChannel]:
    rows = await db.fetch_all("SELECT * FROM force_channels ORDER BY added_at")
    return [
        ForceChannel(
            chat_id=r["chat_id"],
            title=r["title"],
            username=r["username"],
            invite_link=r["invite_link"],
        )
        for r in rows
    ]


async def add_force_channel(
    db: Database,
    chat_id: int,
    title: str,
    username: str | None,
    invite_link: str | None,
) -> None:
    await db.execute(
        """
        INSERT INTO force_channels (chat_id, title, username, invite_link)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(chat_id) DO UPDATE SET
            title       = excluded.title,
            username    = excluded.username,
            invite_link = excluded.invite_link
        """,
        (chat_id, title, username, invite_link),
    )


async def remove_force_channel(db: Database, chat_id: int) -> None:
    await db.execute("DELETE FROM force_channels WHERE chat_id = ?", (chat_id,))


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------


async def log_event(
    db: Database, user_id: int | None, kind: str, query: str | None = None
) -> None:
    await db.execute(
        "INSERT INTO stat_events (user_id, kind, query) VALUES (?, ?, ?)",
        (user_id, kind, (query or "")[:200] or None),
    )


async def gather_stats(db: Database) -> dict[str, object]:
    async def count(sql: str, params: tuple = ()) -> int:
        return int(await db.scalar(sql, params) or 0)

    kinds = ("inline", "search", "recognize", "download", "start")
    by_kind = {
        k: await count("SELECT COUNT(*) FROM stat_events WHERE kind = ?", (k,))
        for k in kinds
    }

    top_rows = await db.fetch_all(
        """
        SELECT query, COUNT(*) AS n
        FROM stat_events
        WHERE query IS NOT NULL AND kind IN ('inline', 'search')
        GROUP BY LOWER(query)
        ORDER BY n DESC
        LIMIT 10
        """
    )
    lang_rows = await db.fetch_all(
        "SELECT COALESCE(lang, 'unset') AS lang, COUNT(*) AS n FROM users GROUP BY lang"
    )

    return {
        "users_total": await count("SELECT COUNT(*) FROM users"),
        "users_today": await count(
            "SELECT COUNT(*) FROM users WHERE joined_at >= date('now')"
        ),
        "users_week": await count(
            "SELECT COUNT(*) FROM users WHERE joined_at >= datetime('now', '-7 days')"
        ),
        "users_active_today": await count(
            "SELECT COUNT(*) FROM users WHERE last_seen >= date('now')"
        ),
        "users_banned": await count("SELECT COUNT(*) FROM users WHERE is_banned = 1"),
        "users_blocked": await count("SELECT COUNT(*) FROM users WHERE is_blocked = 1"),
        "by_kind": by_kind,
        "cached_tracks": await count_cached(db),
        "top_queries": [(r["query"], r["n"]) for r in top_rows],
        "langs": {r["lang"]: r["n"] for r in lang_rows},
    }
