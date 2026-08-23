"""Inline result construction -- the cached-vs-preview decision and the caps.

Getting this wrong is expensive: exceeding 50 results makes Telegram reject the
whole answer, and reporting the wrong duration makes the player look broken.
"""

from __future__ import annotations

from aiogram.types import InlineQueryResultAudio, InlineQueryResultCachedAudio

from app.db.repo import CachedTrack
from app.handlers.inline import MAX_RESULTS, PREVIEW_SECONDS, _build_results, _deep_link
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


def test_uncached_tracks_become_preview_results():
    results = _build_results([make_track(1)], {}, "en", "mybot")
    assert len(results) == 1
    assert isinstance(results[0], InlineQueryResultAudio)
    assert results[0].audio_url == "https://cdn.example/1.mp3"
    # The file really is 30s; claiming 240 would draw a 4-minute scrubber.
    assert results[0].audio_duration == PREVIEW_SECONDS


def test_cached_tracks_become_cached_results():
    results = _build_results([make_track(1)], {"1": make_cached(1)}, "en", "mybot")
    assert len(results) == 1
    assert isinstance(results[0], InlineQueryResultCachedAudio)
    assert results[0].audio_file_id == "FILEID1"


def test_mixed_cache_state():
    tracks = [make_track(i) for i in range(1, 5)]
    cached = {"2": make_cached(2), "4": make_cached(4)}
    results = _build_results(tracks, cached, "en", "mybot")
    kinds = [type(r).__name__ for r in results]
    assert kinds == [
        "InlineQueryResultAudio",
        "InlineQueryResultCachedAudio",
        "InlineQueryResultAudio",
        "InlineQueryResultCachedAudio",
    ]


def test_result_ids_are_unique_and_within_limit():
    tracks = [make_track(i) for i in range(1, 30)]
    cached = {"5": make_cached(5)}
    results = _build_results(tracks, cached, "en", "mybot")
    ids = [r.id for r in results]
    assert len(ids) == len(set(ids))
    assert all(len(i.encode()) <= 64 for i in ids)


def test_never_exceeds_telegram_cap():
    tracks = [make_track(i) for i in range(1, 80)]
    results = _build_results(tracks, {}, "en", "mybot")
    assert len(results) == MAX_RESULTS == 50


def test_tracks_without_preview_are_skipped_when_uncached():
    tracks = [make_track(1, preview=False), make_track(2)]
    results = _build_results(tracks, {}, "en", "mybot")
    assert len(results) == 1
    assert results[0].id == "p2"


def test_track_without_preview_still_offered_when_cached():
    """A cached track needs no preview URL -- the file_id is enough."""
    tracks = [make_track(1, preview=False)]
    results = _build_results(tracks, {"1": make_cached(1)}, "en", "mybot")
    assert len(results) == 1
    assert isinstance(results[0], InlineQueryResultCachedAudio)


def test_preview_results_carry_a_deep_link_button():
    results = _build_results([make_track(7)], {}, "en", "mybot")
    button = results[0].reply_markup.inline_keyboard[0][0]
    assert button.url == "https://t.me/mybot?start=dl_7"
    assert button.callback_data is None  # must be a URL, works for any viewer


def test_title_and_performer_are_truncated_to_telegram_limits():
    long = Track(
        id="9", title="T" * 200, artist="A" * 200, album="x",
        duration=100, preview="https://cdn.example/9.mp3", cover="", link="",
    )
    result = _build_results([long], {}, "en", "mybot")[0]
    assert len(result.title) <= 64
    assert len(result.performer) <= 64


def test_deep_link_format():
    assert _deep_link("MyBot", "12345") == "https://t.me/MyBot?start=dl_12345"


def test_captions_differ_by_language():
    en = _build_results([make_track(1)], {}, "en", "mybot")[0].caption
    fa = _build_results([make_track(1)], {}, "fa", "mybot")[0].caption
    assert en != fa
