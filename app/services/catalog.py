"""Search policy on top of the raw Deezer client.

Keeps `deezer.py` a pure transport client while this module owns the "what do we
actually ask Deezer, and in what order" decisions -- chiefly the Persian
fallback described in `translit.py`.
"""

from __future__ import annotations

import logging
import time

from app.services.deezer import DeezerClient, DeezerError, Track
from app.services.translit import is_persian, latin_variants, normalize

logger = logging.getLogger(__name__)

_CACHE_TTL = 300.0  # seconds
_CACHE_MAX = 512  # entries


class _SearchCache:
    """Tiny TTL cache keyed on the normalised query.

    Inline mode fires a fresh inline_query on *every keystroke*, so typing
    "adele" is six searches for five prefixes of the same word, multiplied by
    every user.  Caching turns that into one Deezer call per distinct prefix and
    keeps us comfortably inside the 50-req/5s budget.
    """

    def __init__(self) -> None:
        self._data: dict[tuple[str, int, int], tuple[float, list[Track]]] = {}

    def get(self, key: tuple[str, int, int]) -> list[Track] | None:
        hit = self._data.get(key)
        if hit is None:
            return None
        expires, value = hit
        if expires < time.monotonic():
            self._data.pop(key, None)
            return None
        return value

    def put(self, key: tuple[str, int, int], value: list[Track]) -> None:
        if len(self._data) >= _CACHE_MAX:
            # Cheap eviction: drop whatever is already expired, and if that
            # frees nothing, drop the oldest-inserted entry.
            now = time.monotonic()
            for k in [k for k, (exp, _) in self._data.items() if exp < now]:
                self._data.pop(k, None)
            if len(self._data) >= _CACHE_MAX:
                self._data.pop(next(iter(self._data)), None)
        self._data[key] = (time.monotonic() + _CACHE_TTL, value)

    def clear(self) -> None:
        self._data.clear()


_cache = _SearchCache()


async def search_tracks(
    client: DeezerClient, query: str, limit: int = 25, index: int = 0
) -> list[Track]:
    """Search the catalogue, transparently handling Persian queries.

    When the query is Persian *and* matches a curated artist alias, the Latin
    results are placed first.  That ordering is deliberate: Deezer answers
    "شجریان" with unrelated Arabic-language tracks ("شجرتنا" by Anwar Makdour)
    rather than nothing at all, so a purely count-based fallback would never
    fire.  A curated alias hit is a much stronger signal of intent than
    Deezer's own ranking of a script it barely indexes.
    """
    query = query.strip()
    if not query:
        return []

    key = (normalize(query).casefold(), limit, index)
    cached = _cache.get(key)
    if cached is not None:
        return cached

    async def _search(q: str) -> list[Track]:
        try:
            return await client.search(q, limit=limit, index=index)
        except DeezerError:
            logger.warning("search failed for %r", q, exc_info=True)
            return []

    primary = await _search(query)
    variants = latin_variants(query) if is_persian(query) else []

    if not variants:
        _cache.put(key, primary)
        return primary

    ordered: list[Track] = []
    seen: set[str] = set()
    for group in (*[await _search(v) for v in variants], primary):
        for track in group:
            if track.id not in seen:
                seen.add(track.id)
                ordered.append(track)

    logger.info(
        "persian alias search %r via %s -> %d results", query, variants, len(ordered)
    )
    result = ordered[:limit]
    _cache.put(key, result)
    return result


async def top_tracks(client: DeezerClient, limit: int = 25) -> list[Track]:
    """Charts, used to fill the inline panel before the user types anything."""
    try:
        return await client.chart(limit=limit)
    except DeezerError:
        logger.warning("chart fetch failed", exc_info=True)
        return []


async def find_best_match(client: DeezerClient, title: str, artist: str) -> Track | None:
    """Locate the catalogue entry for a Shazam hit.

    Tried narrowest-first: Deezer's field-scoped syntax, then a plain
    "artist title" phrase, then the title alone.
    """
    title = (title or "").strip()
    artist = (artist or "").strip()
    if not title:
        return None

    attempts = []
    if artist:
        attempts.append(f'artist:"{artist}" track:"{title}"')
        attempts.append(f"{artist} {title}")
    attempts.append(title)

    for attempt in attempts:
        try:
            hits = await client.search(attempt, limit=5)
        except DeezerError:
            continue
        if hits:
            return _closest(hits, title, artist)
    return None


def _closest(tracks: list[Track], title: str, artist: str) -> Track:
    """Prefer an exact-ish title/artist match over Deezer's own ranking.

    Deezer's top hit for a title is often a cover, a live version or a remix;
    when the Shazam artist matches one of the lower hits exactly, that one is
    almost certainly the recording the user actually heard.
    """
    want_title = normalize(title).casefold()
    want_artist = normalize(artist).casefold()

    def score(t: Track) -> tuple[int, int]:
        t_title = normalize(t.title).casefold()
        t_artist = normalize(t.artist).casefold()
        title_score = 2 if t_title == want_title else (1 if want_title in t_title else 0)
        artist_score = (
            2 if t_artist == want_artist else (1 if want_artist and want_artist in t_artist else 0)
        )
        return (artist_score, title_score)

    return max(tracks, key=score)
