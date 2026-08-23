"""Persian normalisation and the Latin alias fallback.

These behaviours are load-bearing: without them a Persian user searching
"محسن یگانه" gets zero results from Deezer (verified against the live API).
"""

from __future__ import annotations

import pytest

from app.services.translit import (
    SEARCH_ALIASES,
    is_persian,
    latin_variants,
    normalize,
)


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("سيروان خسروي", "سیروان خسروی"),   # Arabic yeh -> Farsi yeh
        ("كوروش", "کوروش"),                  # Arabic kaf -> keheh
        ("شهرام شب‌پره", "شهرام شبپره"),      # ZWNJ stripped
        ("آرش", "ارش"),                      # alef with madda folded
        ("۱۲۳", "123"),                      # Persian digits -> ASCII
        ("٤٥٦", "456"),                      # Arabic-Indic digits -> ASCII
        ("  دو   فاصله  ", "دو فاصله"),       # whitespace collapsed
        ("", ""),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_normalize_is_idempotent():
    for key in SEARCH_ALIASES:
        assert normalize(normalize(key)) == normalize(key)


@pytest.mark.parametrize(
    "text,expected",
    [("Adele", False), ("محسن", True), ("Adele محسن", True), ("", False), ("123", False)],
)
def test_is_persian(text, expected):
    assert is_persian(text) is expected


def test_exact_alias():
    assert latin_variants("محسن یگانه") == ["Mohsen Yeganeh"]


def test_alias_survives_arabic_spelling():
    """Users type with an Arabic keyboard constantly; it must still resolve."""
    assert latin_variants("سيروان خسروي") == ["Sirvan Khosravi"]


def test_artist_plus_song_keeps_both_and_falls_back_to_artist():
    variants = latin_variants("محسن یگانه بهت قول میدم")
    assert variants[-1] == "Mohsen Yeganeh"
    assert variants[0].startswith("Mohsen Yeganeh")
    assert len(variants) == 2


def test_longest_alias_wins():
    """'همایون شجریان' must not resolve to his father via the shorter key."""
    assert latin_variants("همایون شجریان") == ["Homayoun Shajarian"]
    assert latin_variants("شجریان") == ["Mohammadreza Shajarian"]


def test_latin_query_has_no_variants():
    assert latin_variants("Adele") == []
    assert latin_variants("") == []


def test_unknown_persian_has_no_variants():
    assert latin_variants("یک عبارت کاملا ناشناخته") == []


def test_no_conflicting_aliases():
    """Two spellings may normalise together, but must not disagree on the artist.

    e.g. "آرش" and "ارش" both fold to "ارش" -- harmless. Two different artists
    folding together would silently make one of them unreachable.
    """
    import collections

    groups = collections.defaultdict(set)
    for key, value in SEARCH_ALIASES.items():
        groups[normalize(key)].add(value)

    conflicts = {k: v for k, v in groups.items() if len(v) > 1}
    assert not conflicts, f"aliases normalise together but disagree: {conflicts}"


def test_alias_values_are_latin():
    for key, value in SEARCH_ALIASES.items():
        assert not is_persian(value), f"{key} maps to non-Latin {value!r}"
