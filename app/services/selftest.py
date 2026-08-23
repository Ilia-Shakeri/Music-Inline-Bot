"""Start-up self-test.

Every part of the delivery path can be misconfigured in a way that produces no
error at all -- the bot just quietly stops returning music. An empty
`CACHE_CHANNEL_ID` is the worst of them: nothing can be cached, so inline goes
silent while the process looks perfectly healthy.

So instead of hoping the operator reads a warning buried in the log, the bot
actively proves each piece works at boot: it really posts to the cache channel
and really deletes the message again. The result is printed as a checklist with
the exact command or setting that fixes each failure.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from app.config import Config
from app.services.audio import ffmpeg_available
from app.services.relay import RelayService
from app.services.ytdlp import YtdlpDownloader

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Check:
    name: str
    ok: bool
    detail: str = ""
    fatal: bool = False
    fix: str = ""

    @property
    def icon(self) -> str:
        if self.ok:
            return "✅"
        return "❌" if self.fatal else "⚠️ "


@dataclass(slots=True)
class Report:
    checks: list[Check] = field(default_factory=list)

    @property
    def can_deliver_music(self) -> bool:
        """True only if a full track can actually reach a user."""
        return all(c.ok for c in self.checks if c.fatal)

    def log(self) -> None:
        logger.info("─" * 62)
        logger.info("Start-up self-test")
        logger.info("─" * 62)
        for check in self.checks:
            logger.info("%s %-26s %s", check.icon, check.name, check.detail)
            if not check.ok and check.fix:
                for line in check.fix.splitlines():
                    logger.info("     ↳ %s", line)
        logger.info("─" * 62)

        if self.can_deliver_music:
            logger.info("Ready: inline search will return full tracks.")
        else:
            logger.error(
                "NOT READY: inline search will return nothing. Fix the ❌ items above."
            )
        logger.info("─" * 62)


async def run_self_test(
    bot: Bot, config: Config, relay: RelayService, ytdlp: YtdlpDownloader
) -> Report:
    report = Report()

    # --- the cache channel: the single most common misconfiguration ---------
    report.checks.append(await _check_cache_channel(bot, config))

    # --- at least one provider ---------------------------------------------
    providers: list[str] = []
    if relay.available:
        providers.append(f"relay @{config.relay.bot_username}")
    elif config.relay.enabled:
        providers.append("relay (configured but not connected)")

    ytdlp_ok = False
    if config.ytdlp.enabled:
        # Actually ask YouTube, rather than only checking the binary exists.
        # A datacenter IP is usually refused, and finding that out here beats
        # discovering it from a wall of failures once users start searching.
        ytdlp_ok, ytdlp_detail = await ytdlp.probe()
        report.checks.append(
            Check(
                name="yt-dlp / YouTube",
                ok=ytdlp_ok,
                detail=ytdlp_detail,
                fix=(
                    "YouTube gives datacenter IPs the strictest treatment and no\n"
                    "yt-dlp flag changes that. Either:\n"
                    "  - export cookies.txt from a logged-in browser session and\n"
                    "    set YTDLP_COOKIES=/app/data/cookies.txt, or\n"
                    "  - set YTDLP_PROXY to a residential proxy, or\n"
                    "  - use the relay provider instead, which is unaffected."
                ),
            )
        )
        if ytdlp_ok:
            providers.append("yt-dlp")

    has_provider = relay.available or ytdlp_ok
    report.checks.append(
        Check(
            name="Download provider",
            ok=has_provider,
            detail=", ".join(providers) if providers else "none working",
            fatal=True,
            fix=(
                "Nothing can fetch a track. Fix the yt-dlp item above, or set up\n"
                "the relay: RELAY_ENABLED=true plus TG_API_ID / TG_API_HASH /\n"
                "TG_SESSION_STRING / DEEZER_BOT_USERNAME (see README).\n"
                "On a VPS the relay is usually the reliable one."
            ),
        )
    )

    # --- ffmpeg: needed for tagging, cover art and recognition -------------
    ffmpeg_ok = await ffmpeg_available()
    report.checks.append(
        Check(
            name="ffmpeg",
            ok=ffmpeg_ok,
            detail="available" if ffmpeg_ok else "NOT FOUND",
            fatal=True,
            fix="Use the provided Docker image, or install ffmpeg on the host.",
        )
    )

    # --- non-fatal quality-of-life ----------------------------------------
    report.checks.append(
        Check(
            name="Admins",
            ok=bool(config.admin_ids),
            detail=(
                f"{len(config.admin_ids)} configured"
                if config.admin_ids
                else "none - the admin panel is unreachable"
            ),
            fix="Set ADMIN_IDS to your numeric Telegram id (get it from @userinfobot).",
        )
    )

    if config.relay.enabled and not relay.available:
        report.checks.append(
            Check(
                name="Relay userbot",
                ok=False,
                detail="enabled but not connected",
                fix=(
                    "Re-run scripts/gen_session.py, or set RELAY_ENABLED=false to\n"
                    "rely on yt-dlp alone."
                ),
            )
        )

    return report


async def _check_cache_channel(bot: Bot, config: Config) -> Check:
    """Prove we can actually post to the cache channel, by doing it.

    Membership and admin-rights checks both lie in edge cases (anonymous admins,
    restricted channels), so the only trustworthy test is a real write.
    """
    if config.cache_channel_id is None:
        return Check(
            name="Cache channel",
            ok=False,
            detail="CACHE_CHANNEL_ID is not set",
            fatal=True,
            fix=(
                "Create a PRIVATE channel, add this bot as an administrator with\n"
                "'Post messages', then put its numeric id (starts with -100) in\n"
                "CACHE_CHANNEL_ID. Forward any post from it to @userinfobot to\n"
                "find the id. Without this, downloaded tracks cannot be stored\n"
                "and inline search will stay empty."
            ),
        )

    try:
        probe = await bot.send_message(
            config.cache_channel_id,
            "🔧 startup check — safe to ignore",
            disable_notification=True,
        )
    except TelegramAPIError as exc:
        return Check(
            name="Cache channel",
            ok=False,
            detail=f"cannot post to {config.cache_channel_id}: {exc}",
            fatal=True,
            fix=(
                "Add the bot to that channel as an ADMINISTRATOR with the\n"
                "'Post messages' right, and check the id is correct (-100...)."
            ),
        )

    try:
        await bot.delete_message(config.cache_channel_id, probe.message_id)
        deletable = True
    except TelegramAPIError:
        deletable = False

    detail = f"can post to {config.cache_channel_id}"
    if not deletable:
        detail += " (cannot delete - grant 'Delete messages' to tidy rejects)"
    return Check(name="Cache channel", ok=True, detail=detail, fatal=True)
