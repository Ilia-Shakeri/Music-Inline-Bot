"""Full-track relay through a third-party Deezer bot.

Deezer's public API only serves 30-second previews.  To deliver a full track the
bot signs in as a Telegram *user account* (MTProto, via Telethon), asks a
third-party Deezer bot for the song, and drops the result into our cache
channel, where the Bot-API side picks it up as a `file_id` (see `ingest.py`).

    !! This automates a user account, which is against Telegram's ToS and can
    !! get the account limited or banned.  It is opt-in (RELAY_ENABLED) and the
    !! bot is fully functional without it -- previews keep working.  Use a
    !! secondary number.

It is also inherently fragile: it depends on a bot we do not control continuing
to exist and continuing to answer in the same shape.  Every failure path here
therefore degrades to "user still has the preview" rather than raising.

Jobs are serialised behind a lock.  That is partly politeness towards the
upstream bot and partly what makes `ChannelIngest`'s attribution sound.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path

from app.config import RelayConfig
from app.services.ingest import ChannelIngest, IngestedAudio

logger = logging.getLogger(__name__)

#: Audio mime types a relay bot might answer with, when it sends a document
#: rather than a proper audio message.
_AUDIO_MIMES = ("audio/", "application/octet-stream")


@dataclass(slots=True)
class RelayResult:
    """Outcome of one relay job.

    `ingested` is the happy path (the bot saw the channel post and has a
    file_id).  `local_path` is the fallback: the userbot downloaded the file
    itself and the Bot API must upload it.
    """

    ingested: IngestedAudio | None = None
    local_path: Path | None = None
    error: str | None = None


class RelayService:
    def __init__(
        self,
        config: RelayConfig,
        cache_channel_id: int | None,
        ingest: ChannelIngest,
        download_dir: Path,
        proxy: str = "",
    ) -> None:
        self._config = config
        self._cache_channel_id = cache_channel_id
        self._ingest = ingest
        self._download_dir = download_dir
        self._proxy = proxy
        self._client = None  # telethon.TelegramClient, imported lazily
        self._lock = asyncio.Lock()
        self._queue_depth = 0
        self._started = False

    # -- lifecycle ----------------------------------------------------------

    @property
    def available(self) -> bool:
        return self._started and self._client is not None

    @property
    def configured(self) -> bool:
        return self._config.usable and self._cache_channel_id is not None

    @property
    def queue_depth(self) -> int:
        return self._queue_depth

    async def start(self) -> None:
        """Connect the userbot. Never raises -- a broken relay must not stop the bot."""
        if not self._config.usable:
            missing = self._config.missing()
            if self._config.enabled and missing:
                logger.warning(
                    "RELAY_ENABLED=true but %s not set; running on previews only",
                    ", ".join(missing),
                )
            return
        if self._cache_channel_id is None:
            logger.warning(
                "Relay is configured but CACHE_CHANNEL_ID is not set; "
                "there is nowhere to deposit tracks. Running on previews only."
            )
            return

        try:
            from telethon import TelegramClient
            from telethon.sessions import StringSession

            self._client = TelegramClient(
                StringSession(self._config.session_string),
                self._config.api_id,
                self._config.api_hash,
                proxy=_parse_proxy(self._proxy),
                # Long file transfers over a flaky link recover better with
                # retries than with a hard failure.
                connection_retries=5,
                request_retries=3,
            )
            await self._client.connect()
            if not await self._client.is_user_authorized():
                logger.error(
                    "TG_SESSION_STRING is not authorised (expired or revoked). "
                    "Re-run scripts/gen_session.py. Running on previews only."
                )
                await self._client.disconnect()
                self._client = None
                return

            me = await self._client.get_me()
            self._started = True
            logger.info(
                "Relay userbot connected as %s (id=%s), relaying via @%s in %s mode",
                getattr(me, "username", None) or getattr(me, "first_name", "?"),
                getattr(me, "id", "?"),
                self._config.bot_username,
                self._config.mode,
            )
        except Exception:
            logger.exception("Relay userbot failed to start; running on previews only")
            self._client = None
            self._started = False

    async def stop(self) -> None:
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                logger.debug("relay disconnect failed", exc_info=True)
        self._client = None
        self._started = False

    # -- the job ------------------------------------------------------------

    async def fetch(self, query: str) -> RelayResult:
        """Ask the relay bot for `query` and return whatever we managed to get."""
        if not self.available:
            return RelayResult(error="relay_unavailable")

        self._queue_depth += 1
        try:
            async with self._lock:
                return await self._run_job(query)
        finally:
            self._queue_depth -= 1

    async def _run_job(self, query: str) -> RelayResult:
        # Open the waiter BEFORE touching the relay bot: the channel_post can
        # reach us before the Telethon call that caused it has returned.
        waiter = self._ingest.begin()
        try:
            if self._config.mode == "inline":
                sent = await self._via_inline(query)
            else:
                sent = await self._via_chat(query)

            if sent is None:
                return RelayResult(error="no_result")

            self._ingest.expect(sent.id)

            try:
                audio = await asyncio.wait_for(waiter, timeout=self._config.timeout)
                return RelayResult(ingested=audio)
            except asyncio.TimeoutError:
                logger.warning(
                    "no channel_post seen for %r within %ss; falling back to download",
                    query,
                    self._config.timeout,
                )
            except asyncio.CancelledError:
                return RelayResult(error="cancelled")

            # Fallback: the bot never saw the post (most often because it is not
            # an admin in the cache channel). Download it with the userbot and
            # let the Bot API upload it instead.
            path = await self._download(sent)
            return RelayResult(local_path=path) if path else RelayResult(error="timeout")

        except Exception:
            logger.exception("relay job failed for %r", query)
            return RelayResult(error="exception")
        finally:
            self._ingest.end()

    async def _via_inline(self, query: str):
        """Query the relay bot in inline mode and post the best hit to the channel.

        Preferred over chat mode: `.click()` returns the message it created, so
        the channel post can be attributed exactly, and no conversation parsing
        or button-guessing is involved.
        """
        assert self._client is not None
        # Relay bots often expect a command word before the search terms.
        # @DeezLoad2bot, for instance, answers ".trk <query>" and returns
        # nothing at all for a bare query -- which looks exactly like "the bot
        # has no results" unless you know to look for it.
        full_query = f"{self._config.inline_prefix}{query}"
        try:
            results = await self._client.inline_query(
                self._config.bot_username, full_query
            )
        except Exception:
            logger.exception("inline_query to @%s failed", self._config.bot_username)
            return None

        if not results:
            logger.info(
                "relay bot @%s returned no inline results for %r. If it expects a "
                "command word (e.g. '.trk '), set DEEZER_BOT_INLINE_PREFIX.",
                self._config.bot_username,
                full_query,
            )
            return None

        index = _best_inline_index(results, query)
        try:
            return await results[index].click(
                self._cache_channel_id, hide_via=True, silent=True
            )
        except Exception:
            logger.exception("clicking inline result failed")
            return None

    async def _via_chat(self, query: str):
        """DM the relay bot, wait for an audio reply, forward it to the channel.

        Fragile by nature -- every bot answers differently.  We wait for the
        first audio message, and if a reply carries buttons but no audio we
        press the first one, which covers the common "pick a quality" prompt.
        """
        assert self._client is not None
        try:
            async with self._client.conversation(
                self._config.bot_username, timeout=self._config.timeout, exclusive=True
            ) as conv:
                await conv.send_message(f"{self._config.inline_prefix}{query}")

                deadline = asyncio.get_running_loop().time() + self._config.timeout
                while asyncio.get_running_loop().time() < deadline:
                    response = await conv.get_response()
                    if _has_audio(response):
                        forwarded = await self._client.forward_messages(
                            self._cache_channel_id, response
                        )
                        # forward_messages returns a Message or a list of them.
                        return forwarded[0] if isinstance(forwarded, list) else forwarded
                    if getattr(response, "buttons", None):
                        try:
                            await response.click(0)
                            continue
                        except Exception:
                            logger.debug("could not click relay bot button", exc_info=True)
                logger.info("relay chat conversation timed out for %r", query)
                return None
        except Exception:
            logger.exception("chat-mode relay failed for %r", query)
            return None

    async def _download(self, message) -> Path | None:
        """Last-resort: pull the file down through the userbot."""
        assert self._client is not None
        try:
            self._download_dir.mkdir(parents=True, exist_ok=True)
            target = self._download_dir / f"relay_{message.id}"
            path = await self._client.download_media(message, file=str(target))
            return Path(path) if path else None
        except Exception:
            logger.exception("relay fallback download failed")
            return None


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _has_audio(message) -> bool:
    if getattr(message, "audio", None) or getattr(message, "voice", None):
        return True
    document = getattr(message, "document", None)
    if document is not None:
        mime = (getattr(document, "mime_type", "") or "").lower()
        return mime.startswith(_AUDIO_MIMES)
    return False


def _best_inline_index(results, query: str) -> int:
    """Pick the inline result that best matches what we asked for.

    Relay bots commonly put the exact hit first but not always; matching on the
    title words we searched for is a cheap way to avoid grabbing a remix or a
    "download all" entry.
    """
    wanted = {w for w in query.casefold().split() if len(w) > 2}
    if not wanted:
        return 0

    best_index, best_score = 0, -1
    for i, result in enumerate(results):
        text = " ".join(
            str(getattr(result, attr, "") or "") for attr in ("title", "description")
        ).casefold()
        score = sum(1 for w in wanted if w in text)
        if score > best_score:
            best_index, best_score = i, score
    return best_index


def _parse_proxy(url: str):
    """Turn `socks5://host:port` (or http://) into Telethon's proxy dict.

    Returns None when unset or unparseable -- a bad proxy string should not
    prevent a direct connection from being attempted.
    """
    url = (url or "").strip()
    if not url:
        return None
    try:
        from urllib.parse import urlparse

        parts = urlparse(url)
        scheme = (parts.scheme or "").lower()
        kind = {
            "socks5": "socks5",
            "socks4": "socks4",
            "http": "http",
            "https": "http",
        }.get(scheme)
        if not kind or not parts.hostname or not parts.port:
            logger.warning("TG_PROXY %r is not understood; connecting directly", url)
            return None
        proxy: dict[str, object] = {
            "proxy_type": kind,
            "addr": parts.hostname,
            "port": parts.port,
        }
        if parts.username:
            proxy["username"] = parts.username
        if parts.password:
            proxy["password"] = parts.password
        return proxy
    except Exception:
        logger.warning("could not parse TG_PROXY %r; connecting directly", url)
        return None
