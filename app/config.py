"""Typed configuration loaded from the environment / .env file.

Deliberately plain dataclasses + os.environ rather than pydantic-settings:
aiogram pins ``pydantic<2.14`` and newer pydantic-settings releases can demand a
newer pydantic, which would make the image build fail to resolve.  Config is
simple enough that hand-parsing costs us nothing and removes that whole risk.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


class ConfigError(RuntimeError):
    """Raised when the environment is missing something the bot cannot run without."""


def _str(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def _int(key: str, default: int | None = None) -> int | None:
    raw = _str(key)
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be an integer, got {raw!r}") from exc


def _float(key: str, default: float) -> float:
    raw = _str(key)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from exc


def _bool(key: str, default: bool = False) -> bool:
    raw = _str(key).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "y", "on"}


def _id_list(key: str) -> tuple[int, ...]:
    """Parse ``ADMIN_IDS=1,2 3;4`` leniently -- any of , ; or whitespace separates."""
    raw = _str(key)
    if not raw:
        return ()
    parts = raw.replace(";", ",").replace(" ", ",").split(",")
    out: list[int] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError as exc:
            raise ConfigError(
                f"{key} must be a comma-separated list of numeric Telegram IDs; "
                f"{part!r} is not a number"
            ) from exc
    return tuple(dict.fromkeys(out))  # de-duplicate, keep order


@dataclass(frozen=True, slots=True)
class RelayConfig:
    """Settings for the optional Deezer-bot relay (see README)."""

    enabled: bool
    api_id: int | None
    api_hash: str
    session_string: str
    bot_username: str
    mode: str
    timeout: int
    #: Some relay bots want a command word before the query in inline mode --
    #: @DeezLoad2bot needs ".trk " or it returns nothing at all.
    inline_prefix: str

    @property
    def usable(self) -> bool:
        """True only when every piece the relay needs is actually present.

        The relay is opt-in *and* self-disabling: a half-filled .env degrades to
        previews with a warning at startup rather than crashing at request time.
        """
        return bool(
            self.enabled
            and self.api_id
            and self.api_hash
            and self.session_string
            and self.bot_username
        )

    def missing(self) -> list[str]:
        names = {
            "TG_API_ID": self.api_id,
            "TG_API_HASH": self.api_hash,
            "TG_SESSION_STRING": self.session_string,
            "DEEZER_BOT_USERNAME": self.bot_username,
        }
        return [k for k, v in names.items() if not v]


@dataclass(frozen=True, slots=True)
class YtdlpConfig:
    """Fallback downloader, used when the relay bot has nothing."""

    enabled: bool
    proxy: str
    #: Refuse anything longer than this; a 40-minute "full album" upload is not
    #: the track we asked for and would blow past the Bot API upload limit.
    max_duration: int
    #: Simultaneous downloads. Downloading is the slow part (20-40s each) and is
    #: pure network wait, so running a few at once is what makes a search become
    #: playable in under a minute instead of several.
    concurrency: int
    #: Path to a Netscape-format cookies.txt from a logged-in YouTube session.
    #: On a datacenter IP this is usually the difference between working and
    #: being refused on every single video.
    cookies: str
    #: Which YouTube player client(s) yt-dlp should use. Which ones work changes
    #: every few months; empty means yt-dlp's own defaults, which is right
    #: unless you are chasing a specific breakage.
    player_client: str


@dataclass(frozen=True, slots=True)
class VerifyConfig:
    """How hard to check that a downloaded file is the song we asked for."""

    #: Seconds a file's length may differ from Deezer's before it is rejected.
    duration_tolerance: int
    #: Re-identify the downloaded audio with Shazam and compare title/artist.
    #: Catches covers, remixes and live versions that pass the duration check.
    use_shazam: bool


@dataclass(frozen=True, slots=True)
class PrefetchConfig:
    """How hard to chase the tracks behind a search."""

    #: Only fetch the top N hits of a search. A query returns up to 25 results
    #: and nobody scrolls to the bottom; queueing all of them just means the
    #: track the user actually wants sits behind 24 they do not.
    top_n: int
    #: Worker tasks pulling from the queue.
    workers: int


@dataclass(frozen=True, slots=True)
class ShazamConfig:
    rapidapi_key: str
    rapidapi_host: str

    @property
    def fallback_enabled(self) -> bool:
        return bool(self.rapidapi_key)


@dataclass(frozen=True, slots=True)
class Config:
    bot_token: str
    admin_ids: tuple[int, ...]
    cache_channel_id: int | None
    log_channel_id: int | None
    default_lang: str
    db_path: Path
    search_limit: int
    throttle_seconds: float
    proxy: str
    relay: RelayConfig
    shazam: ShazamConfig
    ytdlp: YtdlpConfig
    verify: VerifyConfig
    prefetch: PrefetchConfig

    def is_admin(self, user_id: int | None) -> bool:
        return user_id is not None and user_id in self.admin_ids

    @property
    def caching_enabled(self) -> bool:
        return self.cache_channel_id is not None


def load_config() -> Config:
    token = _str("BOT_TOKEN")
    if not token:
        raise ConfigError(
            "BOT_TOKEN is not set. Copy .env.example to .env and paste the token "
            "@BotFather gave you."
        )

    admin_ids = _id_list("ADMIN_IDS")

    default_lang = _str("DEFAULT_LANG", "en").lower()
    if default_lang not in {"en", "fa"}:
        raise ConfigError(f"DEFAULT_LANG must be 'en' or 'fa', got {default_lang!r}")

    mode = _str("DEEZER_BOT_MODE", "inline").lower()
    if mode not in {"inline", "chat"}:
        raise ConfigError(f"DEEZER_BOT_MODE must be 'inline' or 'chat', got {mode!r}")

    # answerInlineQuery accepts at most 50 results; clamp rather than let Telegram
    # reject the whole response at runtime.
    # `or 25` would be wrong here: 0 is falsy, so an explicit SEARCH_LIMIT=0
    # would silently become 25 instead of being clamped.
    search_limit = max(1, min(_int("SEARCH_LIMIT", 25), 50))

    return Config(
        bot_token=token,
        admin_ids=admin_ids,
        cache_channel_id=_int("CACHE_CHANNEL_ID"),
        log_channel_id=_int("LOG_CHANNEL_ID"),
        default_lang=default_lang,
        db_path=Path(_str("DB_PATH", "data/bot.sqlite3")),
        search_limit=search_limit,
        throttle_seconds=_float("THROTTLE_SECONDS", 0.4),
        # Applied to Telethon (MTProto). Deezer/Shazam pick their proxy up from
        # the standard HTTPS_PROXY env var via aiohttp's trust_env.
        proxy=_str("TG_PROXY"),
        relay=RelayConfig(
            enabled=_bool("RELAY_ENABLED", False),
            api_id=_int("TG_API_ID"),
            api_hash=_str("TG_API_HASH"),
            session_string=_str("TG_SESSION_STRING"),
            bot_username=_str("DEEZER_BOT_USERNAME").lstrip("@"),
            mode=mode,
            timeout=max(5, _int("RELAY_TIMEOUT", 90)),
            inline_prefix=os.getenv("DEEZER_BOT_INLINE_PREFIX", ""),
        ),
        shazam=ShazamConfig(
            rapidapi_key=_str("RAPIDAPI_KEY"),
            rapidapi_host=_str("RAPIDAPI_SHAZAM_HOST", "shazam.p.rapidapi.com"),
        ),
        ytdlp=YtdlpConfig(
            enabled=_bool("YTDLP_ENABLED", True),
            proxy=_str("YTDLP_PROXY"),
            max_duration=max(60, _int("YTDLP_MAX_DURATION", 900)),
            concurrency=max(1, min(_int("YTDLP_CONCURRENCY", 3), 8)),
            cookies=_str("YTDLP_COOKIES"),
            player_client=_str("YTDLP_PLAYER_CLIENT"),
        ),
        verify=VerifyConfig(
            duration_tolerance=max(0, _int("VERIFY_DURATION_TOLERANCE", 8)),
            use_shazam=_bool("VERIFY_WITH_SHAZAM", True),
        ),
        prefetch=PrefetchConfig(
            top_n=max(1, min(_int("PREFETCH_TOP_N", 6), 25)),
            workers=max(1, min(_int("PREFETCH_WORKERS", 3), 10)),
        ),
    )
