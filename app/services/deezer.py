"""Deezer public API client.

The public endpoints (`/search`, `/track`, `/chart`) need no key and no OAuth --
only the catalogue is exposed, and audio is limited to a 30-second `preview` MP3.
That preview URL is a plain https .mp3, which is exactly what
`InlineQueryResultAudio.audio_url` wants, so inline search works with zero
downloading on our side.

Documented rate limit is 50 requests / 5 seconds per IP.  We hold ourselves well
under it with a sliding-window limiter, because one inline keystroke from many
users at once is precisely the burst pattern that would trip it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

import aiohttp

logger = logging.getLogger(__name__)

API_BASE = "https://api.deezer.com"

_RATE_LIMIT = 40  # requests ...
_RATE_WINDOW = 5.0  # ... per this many seconds (Deezer allows 50; leave headroom)
_TIMEOUT = aiohttp.ClientTimeout(total=10)


class DeezerError(RuntimeError):
    """Deezer refused or failed to answer."""


@dataclass(frozen=True, slots=True)
class Track:
    id: str
    title: str
    artist: str
    album: str
    duration: int
    preview: str
    cover: str
    link: str

    @property
    def label(self) -> str:
        """`Artist - Title`, the form the relay bot and Shazam both understand."""
        return f"{self.artist} - {self.title}" if self.artist else self.title

    @property
    def has_preview(self) -> bool:
        return bool(self.preview)


def _parse_track(raw: dict[str, Any]) -> Track | None:
    """Map a Deezer payload to a Track, tolerating the several shapes it comes in.

    `/search` nests artist/album objects; `/chart` sometimes flattens them; and
    some catalogue rows have no preview at all (regional licensing).  Returning
    None for unusable rows keeps the branching out of the callers.
    """
    try:
        track_id = raw.get("id")
        title = raw.get("title_short") or raw.get("title")
        if not track_id or not title:
            return None

        artist_obj = raw.get("artist") or {}
        album_obj = raw.get("album") or {}
        artist = artist_obj.get("name", "") if isinstance(artist_obj, dict) else str(artist_obj)
        album = album_obj.get("title", "") if isinstance(album_obj, dict) else str(album_obj)
        cover = ""
        if isinstance(album_obj, dict):
            # Prefer the 500x500 art. It gets embedded into downloaded files and
            # Telegram renders that as the inline result's thumbnail, so the
            # 250x250 `cover_medium` visibly under-resolves on modern screens.
            # `cover_xl` (1000x1000) is not worth the extra bytes in every MP3.
            cover = (
                album_obj.get("cover_big")
                or album_obj.get("cover_medium")
                or album_obj.get("cover_xl")
                or album_obj.get("cover")
                or ""
            )

        return Track(
            id=str(track_id),
            title=str(title).strip(),
            artist=str(artist).strip(),
            album=str(album).strip(),
            duration=int(raw.get("duration") or 0),
            preview=str(raw.get("preview") or ""),
            cover=cover,
            link=str(raw.get("link") or f"https://www.deezer.com/track/{track_id}"),
        )
    except (TypeError, ValueError):
        logger.debug("Skipping unparsable Deezer row: %r", raw, exc_info=True)
        return None


class _SlidingWindowLimiter:
    """Allows at most `limit` acquisitions in any `window` seconds."""

    def __init__(self, limit: int, window: float) -> None:
        self._limit = limit
        self._window = window
        self._hits: list[float] = []
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = time.monotonic()
                self._hits = [t for t in self._hits if now - t < self._window]
                if len(self._hits) < self._limit:
                    self._hits.append(now)
                    return
                await asyncio.sleep(self._window - (now - self._hits[0]) + 0.01)


class DeezerClient:
    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None
        self._limiter = _SlidingWindowLimiter(_RATE_LIMIT, _RATE_WINDOW)

    async def start(self) -> None:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=_TIMEOUT,
                headers={"User-Agent": "MusicInlineBot/1.0 (+telegram bot)"},
                # Honour HTTP_PROXY / HTTPS_PROXY / NO_PROXY from the environment.
                # aiohttp ignores them by default (unlike curl or requests), and
                # this bot is very likely to be run behind a proxy.
                trust_env=True,
            )

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        await self.start()
        assert self._session is not None
        await self._limiter.acquire()
        url = f"{API_BASE}{path}"
        try:
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    raise DeezerError(f"{path} returned HTTP {resp.status}")
                # Deezer answers application/json but has been seen with
                # text/html on errors, so do not let aiohttp enforce the type.
                data = await resp.json(content_type=None)
        except asyncio.TimeoutError as exc:
            raise DeezerError(f"{path} timed out") from exc
        except aiohttp.ClientError as exc:
            raise DeezerError(f"{path} failed: {exc}") from exc

        if isinstance(data, dict) and "error" in data and data["error"]:
            raise DeezerError(f"{path} error: {data['error']}")
        return data if isinstance(data, dict) else {"data": data}

    async def search(self, query: str, limit: int = 25, index: int = 0) -> list[Track]:
        """Full-text catalogue search. Rows without a preview are dropped."""
        query = query.strip()
        if not query:
            return []
        data = await self._get(
            "/search",
            {"q": query, "limit": limit, "index": index, "order": "RANKING"},
        )
        rows = data.get("data") or []
        tracks = [t for t in (_parse_track(r) for r in rows) if t and t.has_preview]
        logger.debug("deezer search %r -> %d usable tracks", query, len(tracks))
        return tracks

    async def chart(self, limit: int = 25) -> list[Track]:
        """Global top tracks -- used to fill the inline panel on an empty query."""
        data = await self._get("/chart/0/tracks", {"limit": limit})
        rows = data.get("data") or []
        return [t for t in (_parse_track(r) for r in rows) if t and t.has_preview]

    async def get_track(self, track_id: str) -> Track | None:
        try:
            data = await self._get(f"/track/{track_id}")
        except DeezerError:
            logger.warning("deezer track %s lookup failed", track_id, exc_info=True)
            return None
        return _parse_track(data)
