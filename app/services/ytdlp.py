"""YouTube fallback downloader.

Used when the relay bot has nothing. Deezer supplies the *metadata* (that is
what the catalogue search returned), YouTube supplies the *audio*, and the two
are stitched together here.

Two details matter more than they look:

* The Deezer cover art is embedded into the MP3, not YouTube's thumbnail.
  YouTube thumbnails are video stills -- letterboxed, branded, sometimes a face
  cam. Telegram renders an inline audio result's thumbnail from the file's
  embedded artwork, so this is the difference between a panel that looks like a
  music app and one that looks like a YouTube rip.
* Correct ID3 tags are written from the Deezer entry, so the title and artist
  shown in Telegram's player are the catalogue's, not whatever the uploader
  typed.

yt-dlp is invoked as a subprocess rather than imported. It is a large library
that reconfigures logging and signal handling when embedded, and a crash in an
extractor should not be able to take the bot's event loop with it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

import aiohttp

from app.config import YtdlpConfig
from app.services.audio import FFMPEG
from app.services.deezer import Track

logger = logging.getLogger(__name__)

YTDLP = shutil.which("yt-dlp") or "yt-dlp"

_SEARCH_TIMEOUT = 45
_DOWNLOAD_TIMEOUT = 300

#: Fragments of YouTube's anti-bot refusal. Datacenter IP ranges get the
#: strictest treatment and no yt-dlp flag fixes it: it needs cookies from a
#: logged-in session, a residential proxy, or both.
_BOT_CHECK_MARKERS = ("not a bot", "sign in to confirm")

#: After this many consecutive refusals, stop trying. Continuing only fills the
#: log, wastes the queue, and makes the IP look worse to YouTube.
_BLOCK_AFTER = 5

#: Words in a YouTube title that mean "this is not the studio track we asked
#: for". Checked before downloading, which is far cheaper than checking after.
_BAD_WORDS = (
    "live", "concert", "cover", "karaoke", "instrumental", "remix",
    "reaction", "lyrics video", "sped up", "slowed", "nightcore",
    "8d audio", "bass boosted", "full album", "mix ",
)


class YtdlpError(RuntimeError):
    pass


@dataclass(slots=True)
class YtdlpResult:
    path: Path
    duration: int
    source_url: str


class YtdlpDownloader:
    def __init__(self, config: YtdlpConfig, work_dir: Path) -> None:
        self._config = config
        self._work_dir = work_dir
        # Downloading is slow (20-40s) and almost entirely network wait, so a
        # few at once is the difference between a search being playable in
        # under a minute and in several. Bounded, not unlimited: YouTube
        # throttles a host that opens too many streams at once.
        self._slots = asyncio.Semaphore(max(1, config.concurrency))
        self._bot_checks = 0
        self._blocked = False

    @property
    def enabled(self) -> bool:
        return self._config.enabled and not self._blocked

    @property
    def blocked(self) -> bool:
        """True once YouTube has repeatedly refused this IP."""
        return self._blocked

    def _auth_args(self) -> list[str]:
        args: list[str] = []
        if self._config.cookies:
            args += ["--cookies", self._config.cookies]
        if self._config.player_client:
            args += [
                "--extractor-args",
                f"youtube:player_client={self._config.player_client}",
            ]
        return args

    async def available(self) -> bool:
        try:
            proc = await asyncio.create_subprocess_exec(
                YTDLP, "--version",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await proc.wait()
            return proc.returncode == 0
        except (FileNotFoundError, OSError):
            return False

    async def probe(self) -> tuple[bool, str]:
        """Check whether YouTube will actually serve this host.

        `--simulate` runs the full extraction, including the player request that
        triggers the anti-bot challenge, without downloading any audio. That
        makes it a cheap way to learn at start-up what would otherwise only show
        up as a wall of failures once users start searching.
        """
        if not await self.available():
            return False, "yt-dlp binary not found"

        try:
            await self._run(
                [
                    YTDLP,
                    "ytsearch1:lofi hip hop",
                    "--simulate",
                    "--no-warnings",
                    "--no-playlist",
                    *self._proxy_args(),
                    *self._auth_args(),
                ],
                timeout=_SEARCH_TIMEOUT,
            )
        except YtdlpError as exc:
            lowered = str(exc).lower()
            if any(marker in lowered for marker in _BOT_CHECK_MARKERS):
                return False, "YouTube is refusing this IP (anti-bot check)"
            return False, f"probe failed: {str(exc)[:120]}"

        detail = "reachable"
        if self._config.cookies:
            detail += " (using cookies)"
        if self._config.proxy:
            detail += " (via proxy)"
        return True, detail

    async def fetch(self, track: Track) -> YtdlpResult | None:
        """Find and download `track` from YouTube. Returns None on any failure."""
        if not self.enabled:
            return None
        async with self._slots:
            try:
                result = await self._fetch(track)
                if result is not None:
                    self._bot_checks = 0  # a success clears the streak
                return result
            except YtdlpError as exc:
                self._note_failure(track, exc)
                return None
            except Exception:
                logger.exception("yt-dlp fetch failed for %s", track.label)
                return None

    def _note_failure(self, track: Track, exc: YtdlpError) -> None:
        """Log expected failures as a single line.

        A traceback per track buried the one message that mattered under
        hundreds of identical stack dumps.
        """
        message = str(exc)
        lowered = message.lower()

        if any(marker in lowered for marker in _BOT_CHECK_MARKERS):
            self._bot_checks += 1
            if self._bot_checks == 1:
                logger.error(
                    "YouTube is refusing this server's IP with its anti-bot "
                    "check. Datacenter IPs get the strictest treatment and no "
                    "yt-dlp flag fixes it. Set YTDLP_COOKIES to a cookies.txt "
                    "exported from a logged-in session, or YTDLP_PROXY to a "
                    "residential proxy. The relay provider is not affected by "
                    "this at all."
                )
            else:
                logger.warning("yt-dlp: refused by YouTube for %s", track.label)

            if self._bot_checks >= _BLOCK_AFTER and not self._blocked:
                self._blocked = True
                logger.error(
                    "Disabling yt-dlp after %d consecutive refusals. Fix the "
                    "cookies or proxy and restart to re-enable it.",
                    self._bot_checks,
                )
            return

        # Everything else is per-track and unremarkable: a video pulled down,
        # region-locked, or age-gated.
        logger.info("yt-dlp: could not download %s (%s)", track.label, message[:200])

    async def _fetch(self, track: Track) -> YtdlpResult | None:
        candidate = await self._pick(track)
        if candidate is None:
            return None

        video_id, duration = candidate
        target = self._work_dir / f"yt_{track.id}.mp3"
        await self._download(video_id, target)
        if not target.exists() or target.stat().st_size == 0:
            return None

        # Re-tag with the catalogue's metadata and cover; see module docstring.
        tagged = await self._retag(target, track)
        return YtdlpResult(
            path=tagged,
            duration=duration,
            source_url=f"https://www.youtube.com/watch?v={video_id}",
        )

    async def _pick(self, track: Track) -> tuple[str, int] | None:
        """Search YouTube and choose the entry closest to the Deezer track.

        Picking on duration is what stops the classic failure of this approach:
        the top hit for a song title is very often a lyric video, an hour-long
        mix, or a live version.
        """
        query = f"{track.artist} {track.title}".strip()
        raw = await self._run(
            [
                YTDLP,
                f"ytsearch5:{query}",
                "--dump-json",
                "--flat-playlist",
                "--no-warnings",
                "--skip-download",
                *self._proxy_args(),
                *self._auth_args(),
            ],
            timeout=_SEARCH_TIMEOUT,
        )

        best: tuple[str, int] | None = None
        best_delta = 10**9
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            video_id = entry.get("id")
            duration = int(entry.get("duration") or 0)
            title = (entry.get("title") or "").lower()
            if not video_id or not duration:
                continue
            if duration > self._config.max_duration:
                continue
            # Only reject a "bad word" when the Deezer title does not contain it
            # too -- a track genuinely called "Live Forever" must stay eligible.
            if any(w in title and w not in track.title.lower() for w in _BAD_WORDS):
                logger.debug("yt-dlp: skipping %r (looks like a %s)", title, "variant")
                continue

            delta = abs(duration - track.duration) if track.duration else 0
            if delta < best_delta:
                best, best_delta = (video_id, duration), delta

        if best is None:
            logger.info("yt-dlp: no usable candidate for %r", query)
            return None

        logger.info(
            "yt-dlp: picked %s for %r (%ss vs Deezer %ss)",
            best[0], query, best[1], track.duration,
        )
        return best

    async def _download(self, video_id: str, target: Path) -> None:
        await self._run(
            [
                YTDLP,
                f"https://www.youtube.com/watch?v={video_id}",
                "-f", "bestaudio/best",
                "-x", "--audio-format", "mp3", "--audio-quality", "0",
                "--no-playlist",
                "--no-warnings",
                "--no-progress",
                "--ffmpeg-location", FFMPEG,
                "-o", str(target.with_suffix("")) + ".%(ext)s",
                *self._proxy_args(),
                *self._auth_args(),
            ],
            timeout=_DOWNLOAD_TIMEOUT,
        )

    async def _retag(self, path: Path, track: Track) -> Path:
        """Write Deezer's tags and cover art into the file with ffmpeg."""
        cover = await self._cover(track)
        out = path.with_name(path.stem + ".tagged.mp3")

        args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(path)]
        if cover is not None:
            args += ["-i", str(cover), "-map", "0:a", "-map", "1:v",
                     "-disposition:v", "attached_pic", "-c:v", "mjpeg"]
        else:
            args += ["-map", "0:a"]
        args += [
            "-c:a", "copy",
            "-metadata", f"title={track.title}",
            "-metadata", f"artist={track.artist}",
            "-metadata", f"album={track.album}",
            "-id3v2_version", "3",
            str(out),
        ]

        try:
            await self._run(args, timeout=120)
        except YtdlpError:
            logger.warning("re-tagging failed for %s; using the raw file", track.label)
            return path
        finally:
            if cover is not None:
                cover.unlink(missing_ok=True)

        if out.exists() and out.stat().st_size > 0:
            path.unlink(missing_ok=True)
            return out
        return path

    async def _cover(self, track: Track) -> Path | None:
        if not track.cover:
            return None
        target = self._work_dir / f"cover_{track.id}.jpg"
        try:
            timeout = aiohttp.ClientTimeout(total=20)
            async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
                async with session.get(track.cover) as response:
                    if response.status != 200:
                        return None
                    target.write_bytes(await response.read())
            return target if target.stat().st_size else None
        except Exception:
            logger.debug("cover download failed for %s", track.id, exc_info=True)
            return None

    def _proxy_args(self) -> list[str]:
        # YouTube blocks datacenter IPs aggressively; a proxy is often the only
        # way this path works at all from a VPS.
        return ["--proxy", self._config.proxy] if self._config.proxy else []

    async def _run(self, args: list[str], *, timeout: int) -> str:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            proc.kill()
            raise YtdlpError(f"timed out after {timeout}s") from exc

        if proc.returncode != 0:
            detail = (stderr or b"").decode("utf-8", "replace").strip()[-400:]
            raise YtdlpError(f"exit {proc.returncode}: {detail}")
        return (stdout or b"").decode("utf-8", "replace")
