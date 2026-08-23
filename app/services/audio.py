"""ffmpeg transcoding for the recognition pipeline.

ffmpeg is a hard requirement, not a nice-to-have.  Telegram voice messages are
Opus-in-OGG, and the Rust decoder behind `shazamio-core` (symphonia) does not
decode Opus -- so without a transcode step the single most common way people ask
"what song is this?" would always fail.

Clips are trimmed aggressively.  Shazam fingerprints a few seconds of audio;
sending a four-minute file just costs upload time and CPU for no better result.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"

#: shazamio/shazamio-core is happiest with plain 16 kHz mono PCM.
SHAZAMIO_RATE = 16_000
SHAZAMIO_SECONDS = 15

#: RapidAPI's /songs/v2/detect demands exactly this: 44.1 kHz, mono, signed
#: 16-bit little-endian raw PCM, base64-encoded, under 500 KB. 4 seconds of it
#: is ~353 KB raw / ~470 KB base64, which clears the limit with room to spare.
RAPIDAPI_RATE = 44_100
RAPIDAPI_SECONDS = 4

_FFMPEG_TIMEOUT = 60


class AudioError(RuntimeError):
    pass


async def ffmpeg_available() -> bool:
    try:
        proc = await asyncio.create_subprocess_exec(
            FFMPEG,
            "-version",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()
        return proc.returncode == 0
    except (FileNotFoundError, OSError):
        return False


async def _run(args: list[str]) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=_FFMPEG_TIMEOUT)
    except asyncio.TimeoutError as exc:
        proc.kill()
        raise AudioError("ffmpeg timed out") from exc

    if proc.returncode != 0:
        detail = (stderr or b"").decode("utf-8", "replace").strip()[-400:]
        raise AudioError(f"ffmpeg failed ({proc.returncode}): {detail}")


async def to_wav(src: Path, dst: Path, *, seconds: int = SHAZAMIO_SECONDS) -> Path:
    """Transcode any input to 16 kHz mono WAV, trimmed to `seconds`.

    `-t` is placed *after* `-i` so it trims the output rather than seeking the
    input, which keeps the first (usually cleanest) seconds of the clip.
    """
    await _run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel", "error",
            "-y",
            "-i", str(src),
            "-t", str(seconds),
            "-vn",                      # ignore any video stream
            "-ac", "1",
            "-ar", str(SHAZAMIO_RATE),
            "-c:a", "pcm_s16le",
            "-f", "wav",
            str(dst),
        ]
    )
    if not dst.exists() or dst.stat().st_size == 0:
        raise AudioError("ffmpeg produced no output")
    return dst


async def to_raw_pcm(src: Path, dst: Path, *, seconds: int = RAPIDAPI_SECONDS) -> Path:
    """Transcode to headerless 44.1 kHz mono s16le PCM for the RapidAPI fallback."""
    await _run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel", "error",
            "-y",
            "-i", str(src),
            "-t", str(seconds),
            "-vn",
            "-ac", "1",
            "-ar", str(RAPIDAPI_RATE),
            "-f", "s16le",
            "-acodec", "pcm_s16le",
            str(dst),
        ]
    )
    if not dst.exists() or dst.stat().st_size == 0:
        raise AudioError("ffmpeg produced no output")
    return dst
