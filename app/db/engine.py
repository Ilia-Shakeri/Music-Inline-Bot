"""Single shared aiosqlite connection.

SQLite in WAL mode comfortably handles a bot of this shape: writes are small and
infrequent (a row per event), reads are point lookups on indexed keys.  One
connection avoids `database is locked` entirely, since aiosqlite serialises all
statements onto its own worker thread.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path

import aiosqlite

logger = logging.getLogger(__name__)

_SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class DatabaseUnavailable(RuntimeError):
    """The database file could not be opened -- almost always a permissions issue."""


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database.connect() has not been awaited yet")
        return self._conn

    async def connect(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = await aiosqlite.connect(self._path)
        except (sqlite3.OperationalError, OSError) as exc:
            raise DatabaseUnavailable(self._describe_failure(exc)) from exc

        self._conn.row_factory = aiosqlite.Row
        # WAL lets reads proceed during a write; NORMAL sync is the right
        # durability/speed trade-off for data we can afford to lose a second of.
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA synchronous=NORMAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._apply_schema()
        logger.info("SQLite ready at %s", self._path)

    def _describe_failure(self, exc: Exception) -> str:
        """Turn "unable to open database file" into something actionable.

        SQLite reports the same opaque message whether the directory is missing,
        read-only, or owned by another user -- and in a container it is nearly
        always the last of those, because a bind mount replaces the directory
        the image chowned with a host directory owned by root.
        """
        directory = self._path.parent
        lines = [
            f"Cannot open the database at {self._path}",
            f"  SQLite says: {exc}",
        ]

        uid = os.getuid() if hasattr(os, "getuid") else None
        if uid is not None:
            lines.append(f"  This process runs as uid {uid}.")

        if not directory.exists():
            lines.append(f"  The directory {directory} does not exist.")
        elif not os.access(directory, os.W_OK):
            lines.append(f"  The directory {directory} is not writable by uid {uid}.")
            lines.append(
                "  If you swapped the named volume for a bind mount, run once:\n"
                "      mkdir -p data && sudo chown -R 10001:10001 data\n"
                "  Otherwise `docker compose down -v` and up again to recreate "
                "the volume."
            )
        return "\n".join(lines)

    async def _apply_schema(self) -> None:
        sql = _SCHEMA_PATH.read_text(encoding="utf-8")
        await self.conn.executescript(sql)
        await self.conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    # -- thin helpers so repo functions stay one-liners ----------------------

    async def execute(self, sql: str, params: tuple = ()) -> None:
        await self.conn.execute(sql, params)
        await self.conn.commit()

    async def fetch_one(self, sql: str, params: tuple = ()) -> aiosqlite.Row | None:
        async with self.conn.execute(sql, params) as cur:
            return await cur.fetchone()

    async def fetch_all(self, sql: str, params: tuple = ()) -> list[aiosqlite.Row]:
        async with self.conn.execute(sql, params) as cur:
            return list(await cur.fetchall())

    async def scalar(self, sql: str, params: tuple = ()) -> object:
        row = await self.fetch_one(sql, params)
        return row[0] if row else None
