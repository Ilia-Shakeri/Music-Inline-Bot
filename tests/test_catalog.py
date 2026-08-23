"""Search policy: Persian alias ordering, caching, and Shazam->Deezer matching.

Uses a fake client so the tests stay offline and deterministic; the live Deezer
behaviour these encode was verified against the real API during development.
"""

from __future__ import annotations

import pytest

from app.services import catalog
from app.services.catalog import find_best_match, search_tracks, top_tracks
from app.services.deezer import DeezerError, Track


def track(id_: str, title: str, artist: str) -> Track:
    return Track(
        id=id_, title=title, artist=artist, album="Album", duration=200,
        preview=f"https://cdn.example/{id_}.mp3", cover="", link="",
    )


class FakeDeezer:
    """Records every query it is asked, and answers from a fixed table."""

    def __init__(self, table: dict[str, list[Track]] | None = None, fail: bool = False):
        self.table = table or {}
        self.queries: list[str] = []
        self.fail = fail
        self.chart_tracks: list[Track] = []

    async def search(self, query, limit=25, index=0):
        self.queries.append(query)
        if self.fail:
            raise DeezerError("boom")
        return self.table.get(query, [])[:limit]

    async def chart(self, limit=25):
        if self.fail:
            raise DeezerError("boom")
        return self.chart_tracks[:limit]


@pytest.fixture(autouse=True)
def clear_cache():
    catalog._cache.clear()
    yield
    catalog._cache.clear()


@pytest.mark.asyncio
async def test_latin_query_passes_straight_through():
    hits = [track("1", "Hello", "Adele")]
    client = FakeDeezer({"Adele": hits})
    assert await search_tracks(client, "Adele") == hits
    assert client.queries == ["Adele"]


@pytest.mark.asyncio
async def test_persian_alias_results_rank_first():
    """Deezer answers 'شجریان' with unrelated Arabic tracks rather than nothing,
    so the alias hits must be placed above them, not merely appended."""
    junk = [track("9", "شجرتنا", "Anwar Makdour")]
    real = [track("1", "Your Drunken Eyes", "Mohammadreza Shajarian")]
    client = FakeDeezer({"شجریان": junk, "Mohammadreza Shajarian": real})

    results = await search_tracks(client, "شجریان")
    assert [r.id for r in results] == ["1", "9"]


@pytest.mark.asyncio
async def test_persian_query_with_no_alias_uses_raw_results_only():
    hits = [track("1", "X", "Y")]
    client = FakeDeezer({"یک عبارت ناشناخته": hits})
    assert await search_tracks(client, "یک عبارت ناشناخته") == hits
    assert client.queries == ["یک عبارت ناشناخته"]


@pytest.mark.asyncio
async def test_no_duplicates_when_both_queries_return_the_same_track():
    shared = [track("1", "Behet Ghol Midam", "Mohsen Yeganeh")]
    client = FakeDeezer({"محسن یگانه": shared, "Mohsen Yeganeh": shared})
    results = await search_tracks(client, "محسن یگانه")
    assert [r.id for r in results] == ["1"]


@pytest.mark.asyncio
async def test_results_are_capped_at_limit():
    many = [track(str(i), f"S{i}", "A") for i in range(40)]
    client = FakeDeezer({"Mohsen Yeganeh": many})
    results = await search_tracks(client, "محسن یگانه", limit=5)
    assert len(results) == 5


@pytest.mark.asyncio
async def test_search_failure_degrades_to_empty_not_exception():
    client = FakeDeezer(fail=True)
    assert await search_tracks(client, "anything") == []


@pytest.mark.asyncio
async def test_empty_query_short_circuits():
    client = FakeDeezer()
    assert await search_tracks(client, "   ") == []
    assert client.queries == []


@pytest.mark.asyncio
async def test_repeat_query_is_served_from_cache():
    client = FakeDeezer({"Adele": [track("1", "Hello", "Adele")]})
    await search_tracks(client, "Adele")
    await search_tracks(client, "Adele")
    assert client.queries == ["Adele"], "second call should not hit the API"


@pytest.mark.asyncio
async def test_cache_key_ignores_persian_spelling_variants():
    """'سيروان' (Arabic yeh) and 'سیروان' (Farsi yeh) are the same query."""
    client = FakeDeezer({"Sirvan Khosravi": [track("1", "T", "Sirvan Khosravi")]})
    await search_tracks(client, "سيروان خسروي")
    before = len(client.queries)
    await search_tracks(client, "سیروان خسروی")
    assert len(client.queries) == before


@pytest.mark.asyncio
async def test_cache_distinguishes_pages():
    client = FakeDeezer({"Adele": [track("1", "Hello", "Adele")]})
    await search_tracks(client, "Adele", index=0)
    await search_tracks(client, "Adele", index=25)
    assert len(client.queries) == 2


@pytest.mark.asyncio
async def test_top_tracks_survives_failure():
    assert await top_tracks(FakeDeezer(fail=True)) == []


@pytest.mark.asyncio
async def test_find_best_match_prefers_the_right_artist():
    """Deezer's top hit for a title is often a cover; the Shazam artist decides."""
    client = FakeDeezer({
        'artist:"Adele" track:"Hello"': [
            track("9", "Hello", "Karaoke Band"),
            track("1", "Hello", "Adele"),
        ]
    })
    match = await find_best_match(client, "Hello", "Adele")
    assert match.id == "1"


@pytest.mark.asyncio
async def test_find_best_match_falls_back_through_narrower_queries():
    client = FakeDeezer({"Hello": [track("5", "Hello", "Someone")]})
    match = await find_best_match(client, "Hello", "Adele")
    assert match.id == "5"
    # Scoped query tried first, plain phrase second, bare title last.
    assert client.queries == ['artist:"Adele" track:"Hello"', "Adele Hello", "Hello"]


@pytest.mark.asyncio
async def test_find_best_match_returns_none_when_nothing_matches():
    assert await find_best_match(FakeDeezer(), "Nope", "Nobody") is None
    assert await find_best_match(FakeDeezer(), "", "Adele") is None
