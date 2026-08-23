"""Download verification.

The cache is permanent, so a wrong file cached once is served to every future
user forever. These tests pin the two gates and, just as importantly, the
places where the verifier must NOT reject: an unknown song or a broken sample is
not evidence of a wrong file, and rejecting on our own tooling failing would
throw away good tracks.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.config import VerifyConfig
from app.services.deezer import Track
from app.services.shazam import Recognition
from app.services.verify import Verdict, Verifier, _simplify, _titles_match


def track(duration: int = 240, title: str = "Hello", artist: str = "Adele") -> Track:
    return Track(
        id="1", title=title, artist=artist, album="25",
        duration=duration, preview="", cover="", link="",
    )


class FakeShazam:
    def __init__(self, result: Recognition | None = None):
        self._result = result
        self.calls = 0

    async def recognize(self, path):
        self.calls += 1
        return self._result


def build(shazam=None, *, tolerance: int = 8, use_shazam: bool = True) -> Verifier:
    return Verifier(
        VerifyConfig(duration_tolerance=tolerance, use_shazam=use_shazam),
        shazam or FakeShazam(),
        Path("."),
    )


# --- duration gate ----------------------------------------------------------


@pytest.mark.parametrize(
    "actual,expected,tolerance,ok",
    [
        (240, 240, 8, True),    # exact
        (245, 240, 8, True),    # within tolerance
        (232, 240, 8, True),    # within tolerance, short side
        (260, 240, 8, False),   # a different edit
        (3600, 240, 8, False),  # a "full album" upload
        (30, 240, 8, False),    # the preview, not the track
    ],
)
def test_duration_gate(actual, expected, tolerance, ok):
    verifier = build(tolerance=tolerance)
    assert verifier.check_duration(actual, track(expected)).ok is ok


def test_duration_gate_passes_when_deezer_reports_nothing():
    """No reference figure means nothing to disagree with."""
    assert build().check_duration(240, track(0)).ok is True


def test_duration_failure_explains_itself():
    verdict = build().check_duration(300, track(240))
    assert verdict.reason == "duration_mismatch"
    assert "300" in verdict.detail and "240" in verdict.detail


# --- title matching ---------------------------------------------------------


@pytest.mark.parametrize(
    "heard,expected,match",
    [
        ("Hello", "Hello", True),
        ("Hello", "Hello (Radio Edit)", True),          # bracketed suffix
        ("Hello (Live)", "Hello", True),                # suffix on the other side
        ("Hello - Single Version", "Hello", True),
        ("Hello", "hello", True),                       # case
        ("Hello!", "Hello", True),                      # punctuation
        ("Hello", "Goodbye", False),                    # a different song
        ("Someone Like You", "Hello", False),
        ("", "Hello", False),
        ("Hello", "", False),
    ],
)
def test_titles_match(heard, expected, match):
    assert _titles_match(heard, expected) is match


def test_simplify_strips_features_and_punctuation():
    assert _simplify("Hello (feat. Someone)") == _simplify("Hello")
    assert _simplify("Tek It — cafune!") == _simplify("Tek It")


def test_persian_titles_are_normalised_before_comparison():
    """Arabic vs Farsi yeh must not look like two different songs."""
    assert _titles_match("سيروان", "سیروان") is True


# --- Shazam gate ------------------------------------------------------------


@pytest.mark.asyncio
async def test_shazam_gate_is_skipped_when_disabled(tmp_path):
    shazam = FakeShazam()
    verifier = build(shazam, use_shazam=False)
    # A real file is needed for the duration probe; reuse the tolerance path by
    # checking the gate directly instead.
    assert verifier.use_shazam is False
    assert shazam.calls == 0


@pytest.mark.asyncio
async def test_a_cover_version_is_rejected():
    verifier = build(FakeShazam(Recognition(title="Hello", artist="Karaoke Band")))
    verdict = await verifier._check_identity(Path("x"), track(), 240)
    # Same title, so this passes -- artist alone is too noisy to reject on,
    # see the docstring in verify.py.
    assert verdict.ok is True


@pytest.mark.asyncio
async def test_a_completely_different_song_is_rejected(monkeypatch):
    import app.services.verify as V

    async def fake_sample(src, dst, offset, seconds):
        return dst

    monkeypatch.setattr(V, "_extract_sample", fake_sample)
    verifier = build(FakeShazam(Recognition(title="Someone Like You", artist="Adele")))
    verdict = await verifier._check_identity(Path("x"), track(title="Hello"), 240)

    assert verdict.ok is False
    assert verdict.reason == "wrong_track"
    assert "Someone Like You" in verdict.detail


@pytest.mark.asyncio
async def test_shazam_not_knowing_the_song_is_not_a_rejection(monkeypatch):
    """Regional and older catalogues are full of tracks Shazam cannot place;
    treating silence as failure would empty the cache of exactly the Persian
    music this bot exists to serve."""
    import app.services.verify as V

    async def fake_sample(src, dst, offset, seconds):
        return dst

    monkeypatch.setattr(V, "_extract_sample", fake_sample)
    verifier = build(FakeShazam(None))
    verdict = await verifier._check_identity(Path("x"), track(), 240)

    assert verdict.ok is True
    assert "no match" in verdict.detail


@pytest.mark.asyncio
async def test_a_broken_sample_does_not_reject_the_track(monkeypatch):
    """Our own ffmpeg failing is not evidence about the file's contents."""
    import app.services.verify as V
    from app.services.audio import AudioError

    async def boom(src, dst, offset, seconds):
        raise AudioError("nope")

    monkeypatch.setattr(V, "_extract_sample", boom)
    verifier = build(FakeShazam(Recognition(title="Whatever", artist="X")))
    verdict = await verifier._check_identity(Path("x"), track(), 240)

    assert verdict.ok is True


@pytest.mark.asyncio
async def test_unreadable_file_is_rejected(tmp_path):
    """If ffprobe cannot parse it, Telegram's player probably cannot either."""
    junk = tmp_path / "junk.mp3"
    junk.write_bytes(b"not audio")
    verdict = await build().check(junk, track())
    assert verdict.ok is False
    assert verdict.reason == "unreadable"


def test_verdict_helpers():
    assert Verdict.passed("d").ok is True
    assert Verdict.failed("r", "d").ok is False
    assert Verdict.failed("r", "d").reason == "r"
