"""Entry point: wire everything together and start long polling.

Long polling rather than webhooks is a deployment decision: no domain, no TLS
certificate, no inbound port and no reverse proxy are needed on the server.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import tempfile
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage

from app.config import Config, ConfigError, load_config
from app.db.engine import Database, DatabaseUnavailable
from app.handlers import router as root_router
from app.middlewares.context import ContextMiddleware
from app.middlewares.force_join import ForceJoinMiddleware
from app.middlewares.throttle import ThrottleMiddleware
from app.services.audio import ffmpeg_available
from app.services.catalog import top_tracks
from app.services.deezer import DeezerClient
from app.services.ingest import ChannelIngest
from app.services.prefetch import PrefetchService
from app.services.relay import RelayService
from app.services.verify import Verifier
from app.services.ytdlp import YtdlpDownloader
from app.services.shazam import ShazamService

logger = logging.getLogger("app")


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    # These are chatty at INFO and drown out anything useful.
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("telethon").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)


def _build_session(proxy: str) -> AiohttpSession | None:
    """Bot API session, optionally through TG_PROXY.

    aiogram does not read HTTP_PROXY from the environment the way curl does, so
    without this a proxied host cannot reach api.telegram.org at all. http(s)
    proxies work through aiohttp directly; socks5 needs the aiohttp-socks
    connector, which is a declared dependency.
    """
    proxy = (proxy or "").strip()
    if not proxy:
        return None
    logger.info("Routing Bot API traffic through %s", proxy)
    return AiohttpSession(proxy=proxy)


async def run(config: Config) -> None:
    work_dir = Path(tempfile.gettempdir()) / "music-inline-bot"
    work_dir.mkdir(parents=True, exist_ok=True)

    if not await ffmpeg_available():
        # Not fatal: search and inline still work. Recognition will not.
        logger.warning(
            "ffmpeg was not found on PATH. Song recognition will fail for voice "
            "messages. Install ffmpeg, or use the provided Docker image."
        )

    db = Database(config.db_path)
    try:
        await db.connect()
    except DatabaseUnavailable as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from None

    deezer = DeezerClient()
    await deezer.start()

    ingest = ChannelIngest()
    shazam = ShazamService(config.shazam, work_dir)
    relay = RelayService(
        config.relay,
        config.cache_channel_id,
        ingest,
        work_dir,
        proxy=config.proxy,
    )
    await relay.start()

    ytdlp = YtdlpDownloader(config.ytdlp, work_dir)
    if config.ytdlp.enabled and not await ytdlp.available():
        logger.warning(
            "YTDLP_ENABLED is on but the yt-dlp binary was not found. The "
            "fallback downloader is inactive; only the relay can fill the cache."
        )

    verifier = Verifier(config.verify, shazam, work_dir)
    prefetch = PrefetchService(
        db, relay, ytdlp, verifier, config.cache_channel_id, work_dir
    )

    if prefetch.enabled:
        providers = []
        if relay.configured:
            providers.append(f"relay(@{config.relay.bot_username})")
        if config.ytdlp.enabled:
            providers.append("yt-dlp")
        logger.info(
            "Inline serves full cached tracks. Providers, in order: %s. "
            "Verification: duration ±%ss%s.",
            " -> ".join(providers),
            config.verify.duration_tolerance,
            " + Shazam" if config.verify.use_shazam else "",
        )
    else:
        # This is the whole delivery mechanism, so be blunt about it: without a
        # relay and a cache channel nothing can ever be cached, and a strictly
        # cached-only panel would be permanently empty.
        logger.warning(
            "Full-track delivery is NOT active (relay configured: %s, cache "
            "channel set: %s). Inline results will be 30-second Deezer previews. "
            "Set RELAY_ENABLED, the TG_* values and CACHE_CHANNEL_ID to serve "
            "full tracks.",
            relay.configured,
            config.caching_enabled,
        )

    if not config.admin_ids:
        logger.warning("ADMIN_IDS is empty: nobody can open the admin panel.")

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=_build_session(config.proxy),
    )

    prefetch.set_bot(bot)
    await prefetch.start()

    dispatcher = Dispatcher(
        storage=MemoryStorage(),
        # Injected into every handler that declares a matching parameter name.
        deezer=deezer,
        shazam=shazam,
        relay=relay,
        prefetch=prefetch,
        verifier=verifier,
        ingest=ingest,
        work_dir=work_dir,
    )

    # Outer: runs once per Update, before filters, so `lang`/`is_admin` exist
    # for filters as well as handlers.
    dispatcher.update.outer_middleware(ContextMiddleware(db, config))
    dispatcher.update.outer_middleware(ThrottleMiddleware(config.throttle_seconds))
    dispatcher.update.outer_middleware(ForceJoinMiddleware(db))

    dispatcher.include_router(root_router)

    try:
        me = await bot.get_me()
    except TelegramUnauthorizedError:
        # By far the most common first-run mistake; a traceback helps nobody.
        logger.error(
            "Telegram rejected BOT_TOKEN as unauthorized. Copy the token from "
            "@BotFather again -- it looks like 123456789:AA... -- and check that "
            "the bot has not been deleted."
        )
        await _shutdown(db, deezer, relay, prefetch, bot)
        raise SystemExit(1) from None
    except TelegramNetworkError as exc:
        logger.error(
            "Could not reach api.telegram.org (%s). Check the server's network "
            "access, or set TG_PROXY in .env if Telegram is blocked from there.",
            exc,
        )
        await _shutdown(db, deezer, relay, prefetch, bot)
        raise SystemExit(1) from None
    except Exception:
        logger.exception("Unexpected error while contacting Telegram")
        await _shutdown(db, deezer, relay, prefetch, bot)
        raise SystemExit(1) from None

    logger.info("Starting @%s (id=%s)", me.username, me.id)
    if not me.can_read_all_group_messages:
        logger.info("Privacy mode is on (fine: this bot works in private chats and inline).")

    # channel_post must be requested explicitly or the cache-channel bridge
    # never receives anything. resolve_used_update_types() derives the rest from
    # the routers actually registered above.
    allowed = set(dispatcher.resolve_used_update_types())
    allowed.update({"channel_post", "inline_query", "chosen_inline_result"})
    logger.info("Subscribed to updates: %s", ", ".join(sorted(allowed)))

    if prefetch.enabled:
        # Warm the cache with the charts, so a fresh install shows something in
        # inline mode before anyone has searched for anything.
        try:
            await prefetch.enqueue(await top_tracks(deezer, limit=20))
        except Exception:
            logger.debug("chart warm-up failed", exc_info=True)

    try:
        # Drop anything queued while we were down; a day-old inline query is
        # worse than useless.
        await bot.delete_webhook(drop_pending_updates=True)
        await dispatcher.start_polling(bot, allowed_updates=sorted(allowed))
    finally:
        await _shutdown(db, deezer, relay, prefetch, bot)


async def _shutdown(
    db: Database,
    deezer: DeezerClient,
    relay: RelayService,
    prefetch: PrefetchService,
    bot: Bot,
) -> None:
    logger.info("Shutting down…")
    for label, closer in (
        ("prefetch", prefetch.stop()),
        ("relay", relay.stop()),
        ("deezer", deezer.close()),
        ("database", db.close()),
        ("bot session", bot.session.close()),
    ):
        try:
            await closer
        except Exception:
            logger.debug("error closing %s", label, exc_info=True)


def main() -> None:
    setup_logging()
    try:
        config = load_config()
    except ConfigError as exc:
        # A configuration mistake is the single most likely reason a first run
        # fails, so say exactly what is wrong instead of dumping a traceback.
        logger.error("Configuration error: %s", exc)
        raise SystemExit(2) from exc

    try:
        asyncio.run(run(config))
    except (KeyboardInterrupt, SystemExit):
        pass


if __name__ == "__main__":
    main()
