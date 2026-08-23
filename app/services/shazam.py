"""Song recognition: shazamio first, RapidAPI as an optional fallback.

shazamio talks to Shazam's own (undocumented) endpoint and needs no key or
quota, which makes it the right default.  Being unofficial, it can break without
notice -- so when `RAPIDAPI_KEY` is set we fall back to the paid RapidAPI
wrapper rather than simply failing.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from app.config import ShazamConfig
from app.services import audio as audio_svc

logger = logging.getLogger(__name__)

_RAPIDAPI_URL = "https://shazam.p.rapidapi.com/songs/v2/detect"
_RAPIDAPI_MAX_B64 = 500_000  # bytes; the endpoint rejects anything larger
_RECOGNIZE_TIMEOUT = 45


@dataclass(frozen=True, slots=True)
class Recognition:
    title: str
    artist: str
    cover: str = ""
    url: str = ""
    source: str = "shazamio"

    @property
    def query(self) -> str:
        return f"{self.artist} {self.title}".strip()


class ShazamService:
    def __init__(self, config: ShazamConfig, work_dir: Path) -> None:
        self._config = config
        self._work_dir = work_dir
        self._shazam = None
        self._import_failed = False

    def _get_shazam(self):
        """Import shazamio lazily.

        It pulls in numpy and a compiled Rust extension, which is a slow and
        memory-hungry import; deferring it keeps bot start-up fast and means an
        environment where the wheel does not load still runs everything else.
        """
        if self._shazam is not None or self._import_failed:
            return self._shazam
        try:
            from shazamio import Shazam

            self._shazam = Shazam()
        except Exception:
            logger.exception("shazamio unavailable; recognition will use RapidAPI only")
            self._import_failed = True
        return self._shazam

    async def recognize(self, source: Path) -> Recognition | None:
        """Identify the track in `source`. Returns None if nothing matched."""
        result = await self._try_shazamio(source)
        if result is not None:
            return result

        if self._config.fallback_enabled:
            logger.info("falling back to RapidAPI for recognition")
            return await self._try_rapidapi(source)
        return None

    # -- shazamio ----------------------------------------------------------

    async def _try_shazamio(self, source: Path) -> Recognition | None:
        shazam = self._get_shazam()
        if shazam is None:
            return None

        wav = self._work_dir / f"{source.stem}.shazam.wav"
        try:
            await audio_svc.to_wav(source, wav)
        except audio_svc.AudioError:
            logger.warning("could not transcode %s for shazamio", source, exc_info=True)
            return None

        try:
            raw = await asyncio.wait_for(
                shazam.recognize(str(wav)), timeout=_RECOGNIZE_TIMEOUT
            )
        except asyncio.TimeoutError:
            logger.warning("shazamio timed out")
            return None
        except Exception:
            logger.warning("shazamio recognition failed", exc_info=True)
            return None
        finally:
            wav.unlink(missing_ok=True)

        return _parse_shazam_payload(raw, source_name="shazamio")

    # -- RapidAPI ----------------------------------------------------------

    async def _try_rapidapi(self, source: Path) -> Recognition | None:
        pcm = self._work_dir / f"{source.stem}.raw"
        try:
            await audio_svc.to_raw_pcm(source, pcm)
            payload = base64.b64encode(pcm.read_bytes())
        except (audio_svc.AudioError, OSError):
            logger.warning("could not prepare PCM for RapidAPI", exc_info=True)
            return None
        finally:
            pcm.unlink(missing_ok=True)

        if len(payload) > _RAPIDAPI_MAX_B64:
            # Trim on a 4-byte boundary so the base64 stays decodable.
            payload = payload[: (_RAPIDAPI_MAX_B64 // 4) * 4]

        headers = {
            "content-type": "text/plain",
            "X-RapidAPI-Key": self._config.rapidapi_key,
            "X-RapidAPI-Host": self._config.rapidapi_host,
        }
        try:
            timeout = aiohttp.ClientTimeout(total=_RECOGNIZE_TIMEOUT)
            async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
                async with session.post(
                    _RAPIDAPI_URL, data=payload, headers=headers
                ) as response:
                    if response.status != 200:
                        logger.warning("RapidAPI detect returned %s", response.status)
                        return None
                    raw = await response.json(content_type=None)
        except Exception:
            logger.warning("RapidAPI detect failed", exc_info=True)
            return None

        return _parse_shazam_payload(raw, source_name="rapidapi")


def _parse_shazam_payload(raw, *, source_name: str) -> Recognition | None:
    """Pull title/artist out of a Shazam response.

    shazamio returns a plain dict; RapidAPI returns the same broad shape.  Both
    put the match under `track`, and an unmatched clip yields either no `track`
    key or an empty one.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raw = getattr(raw, "to_dict", lambda: {})() or {}

    track = raw.get("track") or {}
    if not isinstance(track, dict) or not track:
        return None

    title = (track.get("title") or "").strip()
    artist = (track.get("subtitle") or "").strip()
    if not title:
        return None

    cover = ""
    images = track.get("images")
    if isinstance(images, dict):
        cover = images.get("coverarthq") or images.get("coverart") or ""

    return Recognition(
        title=title,
        artist=artist,
        cover=cover or "",
        url=track.get("url") or "",
        source=source_name,
    )
