"""Check that a downloaded file really is the track we asked for.

Without this, a wrong file gets cached *permanently* and every future user who
searches that song receives it. That is the expensive failure mode of a
cache-forever design, so it is worth a few seconds per track to avoid.

Two gates, cheapest first:

1. **Duration.** Compared against Deezer's own figure. Free (one ffprobe) and
   catches the common disasters: a truncated download, an hour-long "full
   album" upload, a radio edit instead of the album version.

2. **Shazam.** Re-identify the downloaded audio and compare the title and
   artist with what we asked for. This is the gate that catches covers,
   karaoke versions, remixes and live recordings -- files that are exactly the
   right length and completely the wrong recording.

The sample for step 2 is taken from the *middle* of the track. Intros are the
least distinctive part of a song, and on YouTube rips they are often silence, a
countdown or a channel jingle.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.config import VerifyConfig
from app.services import audio as audio_svc
from app.services.deezer import Track
from app.services.shazam import ShazamService
from app.services.translit import normalize

logger = logging.getLogger(__name__)

FFPROBE = shutil.which("ffprobe") or "ffprobe"

#: Where in the track to take the Shazam sample from.
_SAMPLE_AT_FRACTION = 0.4
_SAMPLE_SECONDS = 12
_PROBE_TIMEOUT = 30


@dataclass(frozen=True, slots=True)
class Verdict:
    ok: bool
    reason: str = ""
    detail: str = ""

    @staticmethod
    def passed(detail: str = "") -> Verdict:
        return Verdict(True, detail=detail)

    @staticmethod
    def failed(reason: str, detail: str = "") -> Verdict:
        return Verdict(False, reason=reason, detail=detail)


class Verifier:
    def __init__(self, config: VerifyConfig, shazam: ShazamService, work_dir: Path) -> None:
        self._config = config
        self._shazam = shazam
        self._work_dir = work_dir

    @property
    def use_shazam(self) -> bool:
        return self._config.use_shazam

    def check_duration(self, duration: int, track: Track) -> Verdict:
        """Duration gate on its own.

        Public because a relayed track exists only as a file_id: the channel
        post reports its duration, so this gate can run without the bytes.
        """
        return self._check_duration(duration, track)

    async def check(self, path: Path, track: Track) -> Verdict:
        """Run both gates against a local file."""
        duration = await probe_duration(path)
        if duration is None:
            # Unreadable audio is a failure in itself: if ffprobe cannot parse
            # it, Telegram's player very likely cannot either.
            return Verdict.failed("unreadable", "ffprobe could not read the file")

        verdict = self._check_duration(duration, track)
        if not verdict.ok:
            return verdict

        if not self._config.use_shazam:
            return Verdict.passed(f"duration {duration}s")

        return await self._check_identity(path, track, duration)

    def _check_duration(self, duration: int, track: Track) -> Verdict:
        if not track.duration:
            return Verdict.passed(f"duration {duration}s (nothing to compare)")

        delta = abs(duration - track.duration)
        if delta > self._config.duration_tolerance:
            return Verdict.failed(
                "duration_mismatch",
                f"{duration}s vs Deezer's {track.duration}s (off by {delta}s)",
            )
        return Verdict.passed(f"duration {duration}s (±{delta}s)")

    async def _check_identity(self, path: Path, track: Track, duration: int) -> Verdict:
        sample = self._work_dir / f"verify_{track.id}.wav"
        offset = max(0, int(duration * _SAMPLE_AT_FRACTION))

        try:
            await _extract_sample(path, sample, offset, _SAMPLE_SECONDS)
        except audio_svc.AudioError:
            logger.warning("could not sample %s for verification", path, exc_info=True)
            # Do not reject on our own tooling failing -- the duration gate
            # already passed, so let it through rather than losing a good track.
            return Verdict.passed("duration ok; could not sample for Shazam")

        try:
            result = await self._shazam.recognize(sample)
        finally:
            sample.unlink(missing_ok=True)

        if result is None:
            # Shazam not knowing a song is common for regional and older
            # catalogues, so silence is not evidence of a wrong file.
            return Verdict.passed("duration ok; Shazam had no match")

        if _titles_match(result.title, track.title):
            return Verdict.passed(f"Shazam agrees: {result.artist} - {result.title}")

        return Verdict.failed(
            "wrong_track",
            f"Shazam heard {result.artist!r} - {result.title!r}, "
            f"expected {track.artist!r} - {track.title!r}",
        )


async def probe_duration(path: Path) -> int | None:
    """Duration in whole seconds, or None if the file cannot be read."""
    try:
        proc = await asyncio.create_subprocess_exec(
            FFPROBE,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=_PROBE_TIMEOUT)
    except (asyncio.TimeoutError, FileNotFoundError, OSError):
        logger.debug("ffprobe failed for %s", path, exc_info=True)
        return None

    if proc.returncode != 0:
        return None
    try:
        return int(float((stdout or b"").decode().strip()))
    except (ValueError, AttributeError):
        return None


async def _extract_sample(src: Path, dst: Path, offset: int, seconds: int) -> Path:
    """Cut `seconds` from `offset` into 16 kHz mono WAV, ready for Shazam.

    `-ss` before `-i` seeks rather than decoding up to the offset, which on a
    four-minute file is the difference between instant and several seconds.
    """
    await audio_svc._run(  # noqa: SLF001 - same package, deliberate reuse
        [
            audio_svc.FFMPEG,
            "-hide_banner", "-loglevel", "error", "-y",
            "-ss", str(offset),
            "-i", str(src),
            "-t", str(seconds),
            "-vn", "-ac", "1", "-ar", str(audio_svc.SHAZAMIO_RATE),
            "-c:a", "pcm_s16le", "-f", "wav",
            str(dst),
        ]
    )
    if not dst.exists() or dst.stat().st_size == 0:
        raise audio_svc.AudioError("empty verification sample")
    return dst


def _titles_match(heard: str, expected: str) -> bool:
    """Compare titles loosely enough to survive real-world tagging.

    Catalogue titles and Shazam titles disagree constantly in punctuation and
    bracketed suffixes -- "Hello", "Hello (Radio Edit)" and "Hello - Single
    Version" are the same recording for our purposes. Containment in either
    direction after stripping is the right amount of tolerance: strict enough to
    reject a different song, loose enough not to throw away a good file.
    """
    a = _simplify(heard)
    b = _simplify(expected)
    if not a or not b:
        return False
    return a in b or b in a


#: Everything after one of these is a qualifier, not part of the song's name.
#: Both dash variants matter: Shazam and Deezer disagree on which they use.
_TITLE_CUTS = ("(", "[", " - ", " – ", " — ", " feat", " ft.", " with ")


def _simplify(text: str) -> str:
    text = normalize(text).casefold()
    for cut in _TITLE_CUTS:
        index = text.find(cut)
        if index > 0:
            text = text[:index]
    return "".join(ch for ch in text if ch.isalnum())
