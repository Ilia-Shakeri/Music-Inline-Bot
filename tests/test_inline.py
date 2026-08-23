"""Inline result construction.

The bot delivers music *only* through inline, so these are the rules that decide
whether a user gets a real song or nothing:

* a track is shown only if it is already cached as a full file
* uncached tracks are never shown (they go to the prefetch queue instead)
* previews appear only in the no-relay fallback, where nothing can ever be cached
"""

from __future__ import annotations

from aiogram.types import InlineQueryResultAudio, InlineQueryResultCachedAudio

from app.db.repo import CachedTrack
from app.handlers.inline import (
    MAX_RESULTS,
    PREVIEW_SECONDS,
    _cached_results,
    _preview_results,
)
from app.services.deezer import Track


def make_track(i: int, *, preview: bool = True) -> Track:
    return Track(
        id=str(i),
        title=f"Song {i}",
        artist=f"Artist {i}",
        album=f"Album {i}",
        duration=240,
        preview=f"https://cdn.example/{i}.mp3" if preview else "",
        cover="https://cdn.example/cover.jpg",
        link=f"https://deezer.com/track/{i}",
    )


def make_cached(i: int) -> CachedTrack:
    return CachedTrack(
        provider="deezer",
        track_id=str(i),
        file_id=f"FILEID{i}",
        title=f"Song {i}",
        performer=f"Artist {i}",
        duration=240,
    )


# --- cached path: what users normally see -----------------------------------


def test_cached_track_becomes_a_full_audio_result():
    results = _cached_results([make_track(1)], {"1": make_cached(1)}, "en", "mybot")
    assert len(results) == 1
    assert isinstance(results[0], InlineQueryResultCachedAudio)
    assert results[0].audio_file_id == "FILEID1"


def test_uncached_tracks_are_omitted_entirely():
    """They are handed to the prefetch queue, not shown as previews."""
    tracks = [make_track(i) for i in range(1, 5)]
    results = _cached_results(tracks, {"2": make_cached(2)}, "en", "mybot")
    assert [r.audio_file_id for r in results] == ["FILEID2"]


def test_nothing_cached_means_no_results():
    results = _cached_results([make_track(1), make_track(2)], {}, "en", "mybot")
    assert results == []


def test_a_cached_track_needs_no_preview_url():
    """The file_id is the whole payload; Deezer's preview is irrelevant here."""
    results = _cached_results(
        [make_track(1, preview=False)], {"1": make_cached(1)}, "en", "mybot"
    )
    assert len(results) == 1


def test_cached_results_respect_the_telegram_cap():
    tracks = [make_track(i) for i in range(1, 80)]
    cached = {str(i): make_cached(i) for i in range(1, 80)}
    assert len(_cached_results(tracks, cached, "en", "mybot")) == MAX_RESULTS == 50


def test_result_ids_are_unique_and_within_the_64_byte_limit():
    tracks = [make_track(i) for i in range(1, 30)]
    cached = {str(i): make_cached(i) for i in range(1, 30)}
    ids = [r.id for r in _cached_results(tracks, cached, "en", "mybot")]
    assert len(ids) == len(set(ids))
    assert all(len(i.encode()) <= 64 for i in ids)


def test_cached_results_carry_no_reply_markup():
    """Nothing to tap: the result *is* the full track."""
    results = _cached_results([make_track(1)], {"1": make_cached(1)}, "en", "mybot")
    assert results[0].reply_markup is None


def test_captions_differ_by_language():
    cached = {"1": make_cached(1)}
    en = _cached_results([make_track(1)], cached, "en", "mybot")[0].caption
    fa = _cached_results([make_track(1)], cached, "fa", "mybot")[0].caption
    assert en != fa


# --- preview fallback: only when no relay is configured ---------------------


def test_preview_fallback_reports_thirty_seconds():
    """Claiming the full duration would draw a 4-minute scrubber over a 30s file."""
    results = _preview_results([make_track(1)], "en", "mybot")
    assert len(results) == 1
    assert isinstance(results[0], InlineQueryResultAudio)
    assert results[0].audio_duration == PREVIEW_SECONDS
    assert results[0].audio_url == "https://cdn.example/1.mp3"


def test_preview_fallback_skips_tracks_without_a_preview():
    results = _preview_results([make_track(1, preview=False), make_track(2)], "en", "mybot")
    assert [r.id for r in results] == ["p2"]


def test_preview_fallback_respects_the_cap():
    tracks = [make_track(i) for i in range(1, 80)]
    assert len(_preview_results(tracks, "en", "mybot")) == MAX_RESULTS


def test_preview_titles_are_truncated_to_telegram_limits():
    long = Track(
        id="9", title="T" * 200, artist="A" * 200, album="x",
        duration=100, preview="https://cdn.example/9.mp3", cover="", link="",
    )
    result = _preview_results([long], "en", "mybot")[0]
    assert len(result.title) <= 64
    assert len(result.performer) <= 64
