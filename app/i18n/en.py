"""English strings.

This file is the canonical key set -- `fa.py` must define exactly the same keys
(enforced by tests/test_i18n.py). Keep the sections and ordering in sync so the
two files stay diffable side by side.
"""

STRINGS: dict[str, str] = {
    # -- generic ------------------------------------------------------------
    "common.error": "⚠️ Something went wrong. Please try again.",
    "common.cancelled": "Cancelled.",
    # -- buttons ------------------------------------------------------------
    "btn.inline_search": "🔎 Search music inline",
    "btn.language": "🌐 Language",
    "btn.help": "❓ Help",
    "btn.admin": "🛠 Admin panel",
    "btn.full_track": "⬇️ Get full track",
    "btn.back": "◀️ Back",
    "btn.cancel": "✖️ Cancel",
    "btn.confirm": "✅ Confirm",
    "btn.joined": "✅ I've joined",
    # -- start / help -------------------------------------------------------
    "start.choose_lang": "Please choose your language:\n\nلطفاً زبان خود را انتخاب کنید:",
    "start.lang_set": "✅ Language set to English.",
    "start.greeting": (
        "👋 Hi {name}!\n\n"
        "I'm a music bot. I can:\n"
        "🔎 Search millions of tracks — just type the name\n"
        "🎧 Identify a song — send me a voice message or an audio clip\n"
        "⚡️ Work in <b>any chat</b> — type <code>@{bot} song name</code>\n\n"
        "Try it now: send me an artist or a song title."
    ),
    "help.text": (
        "<b>How to use me</b>\n\n"
        "<b>1. Search</b>\n"
        "Send me a song or artist name and I'll show you matching tracks.\n\n"
        "<b>2. Inline — works in any chat</b>\n"
        "Type <code>@{bot} </code> followed by a song name in <i>any</i> chat, "
        "then tap a result to send it. No need to open this chat at all.\n\n"
        "<b>3. Identify a song (Shazam)</b>\n"
        "Send me a voice message, audio file or video and I'll tell you what's "
        "playing. Around 5–15 seconds of clear audio works best.\n\n"
        "<b>4. Language</b>\n"
        "Use /language to switch between English and Persian.\n\n"
        "Commands: /start /help /language"
    ),
    # -- search -------------------------------------------------------------
    "search.searching": "🔎 Searching for “{query}”…",
    "search.no_results": (
        "😔 Nothing found for “{query}”.\n\nCheck the spelling, or try just the artist name."
    ),
    "search.results_header": "🎵 Results for “{query}”:",
    "search.too_short": "Please send at least 2 characters to search.",
    "search.failed": "⚠️ The music service is not responding. Please try again in a moment.",
    # -- track card ---------------------------------------------------------
    "track.card": (
        "🎵 <b>{title}</b>\n"
        "👤 {artist}\n"
        "💿 {album}\n"
        "⏱ {duration}"
    ),
    "track.preview_note": "▶️ This is a 30-second preview.",
    "track.full_note": "✅ Full track.",
    # -- inline -------------------------------------------------------------
    "inline.switch_pm": "⚙️ Settings & full tracks",
    "inline.chart_hint": "🔥 Top charts — or type to search",
    "inline.preview_caption": "🎧 {title} — {artist}  (30s preview)\nvia @{bot}",
    "inline.full_caption": "🎧 {title} — {artist}\nvia @{bot}",
    # -- recognise (Shazam) -------------------------------------------------
    "recognize.identifying": "🔎 Identifying the track…",
    "recognize.found": "✨ I found it!",
    "recognize.not_found": (
        "😔 I couldn't identify that.\n\n"
        "Tips: send 5–15 seconds of the <i>music itself</i>, as clear as possible, "
        "with little background noise or talking."
    ),
    "recognize.too_large": "That file is too big. Please send a shorter clip (under {mb} MB).",
    "recognize.failed": "⚠️ Recognition service failed. Please try again in a moment.",
    "recognize.unsupported": "Please send a voice message, an audio file or a video.",
    # -- full track / relay -------------------------------------------------
    "download.preparing": "⏳ Fetching the full track… this can take up to a minute.",
    "download.disabled": (
        "ℹ️ Full-track downloads are not enabled on this bot.\n"
        "You can still play the 30-second preview above."
    ),
    "download.timeout": (
        "⌛️ The full track took too long to arrive. Please try again later — "
        "the 30-second preview above still works."
    ),
    "download.failed": (
        "😔 I couldn't fetch the full track for this song. "
        "The preview above still works."
    ),
    "download.too_large": "That track is too large for me to send ({mb} MB).",
    # -- moderation ---------------------------------------------------------
    "ban.blocked": "🚫 You have been blocked from using this bot.",
    "force_join.message": (
        "🔒 To use this bot, please join our channel{plural} first:"
    ),
    "force_join.still_missing": "❗️ You haven't joined all the channels yet.",
    "force_join.ok": "✅ Thanks! You can use the bot now.",
    # -- admin: panel -------------------------------------------------------
    "admin.panel.title": "🛠 <b>Admin panel</b>\n\nChoose an action:",
    "admin.btn.stats": "📊 Statistics",
    "admin.btn.broadcast": "📢 Broadcast",
    "admin.btn.users": "👤 Users",
    "admin.btn.channels": "🔒 Force-join channels",
    # -- admin: stats -------------------------------------------------------
    "admin.stats.title": "📊 <b>Statistics</b>",
    "admin.stats.body": (
        "👥 <b>Users</b>\n"
        "Total: <b>{users_total}</b>\n"
        "New today: <b>{users_today}</b> · this week: <b>{users_week}</b>\n"
        "Active today: <b>{users_active_today}</b>\n"
        "Banned: <b>{users_banned}</b> · blocked the bot: <b>{users_blocked}</b>\n\n"
        "📈 <b>Activity</b>\n"
        "Inline queries: <b>{inline}</b>\n"
        "Chat searches: <b>{search}</b>\n"
        "Recognitions: <b>{recognize}</b>\n"
        "Full-track downloads: <b>{download}</b>\n\n"
        "💾 Cached tracks: <b>{cached_tracks}</b>\n"
        "🌐 Languages: {langs}\n\n"
        "🔥 <b>Top searches</b>\n{top_queries}"
    ),
    "admin.stats.no_queries": "<i>(nothing yet)</i>",
    # -- admin: broadcast ---------------------------------------------------
    "admin.broadcast.ask": (
        "📢 Send me the message to broadcast.\n\n"
        "Any type works — text, photo, audio, video. It will be copied to users "
        "exactly as you send it (without a 'forwarded' label).\n\n"
        "Send /cancel to abort."
    ),
    "admin.broadcast.choose_audience": "Who should receive it?",
    "admin.broadcast.audience_all": "🌍 Everyone ({n})",
    "admin.broadcast.audience_en": "🇬🇧 English only ({n})",
    "admin.broadcast.audience_fa": "🇮🇷 Persian only ({n})",
    "admin.broadcast.confirm": (
        "The message above will be sent to <b>{n}</b> users.\n\nProceed?"
    ),
    "admin.broadcast.started": "📤 Broadcasting to {n} users…",
    "admin.broadcast.progress": (
        "📤 Broadcasting…\n\n"
        "Sent: <b>{sent}</b> / {total}\n"
        "Failed: <b>{failed}</b>"
    ),
    "admin.broadcast.done": (
        "✅ <b>Broadcast finished</b>\n\n"
        "Delivered: <b>{sent}</b>\n"
        "Failed / blocked: <b>{failed}</b>\n"
        "Took: {seconds}s"
    ),
    "admin.broadcast.empty": "There are no users matching that audience.",
    # -- admin: users -------------------------------------------------------
    "admin.users.ask_id": (
        "👤 Send me a numeric Telegram user ID to look up.\n\nSend /cancel to abort."
    ),
    "admin.users.bad_id": "That doesn't look like a numeric user ID.",
    "admin.users.not_found": "No user with ID <code>{id}</code> has used this bot.",
    "admin.users.card": (
        "👤 <b>User</b>\n\n"
        "ID: <code>{id}</code>\n"
        "Name: {name}\n"
        "Username: {username}\n"
        "Language: {lang}\n"
        "Joined: {joined}\n"
        "Last seen: {last_seen}\n"
        "Status: {status}"
    ),
    "admin.users.status_ok": "✅ active",
    "admin.users.status_banned": "🚫 banned",
    "admin.users.status_blocked": "🔇 has blocked the bot",
    "admin.users.btn_ban": "🚫 Ban",
    "admin.users.btn_unban": "✅ Unban",
    "admin.users.banned": "🚫 User <code>{id}</code> has been banned.",
    "admin.users.unbanned": "✅ User <code>{id}</code> has been unbanned.",
    "admin.users.cannot_ban_admin": "You can't ban an admin.",
    # -- admin: force-join channels ----------------------------------------
    "admin.channels.title": (
        "🔒 <b>Force-join channels</b>\n\n"
        "Users must join these before they can use the bot."
    ),
    "admin.channels.empty": "<i>No channels configured — the bot is open to everyone.</i>",
    "admin.channels.btn_add": "➕ Add channel",
    "admin.channels.ask": (
        "Send me the channel as <code>@username</code>, or forward any post from it.\n\n"
        "⚠️ The bot must be an <b>admin</b> in that channel, otherwise it cannot "
        "check membership.\n\nSend /cancel to abort."
    ),
    "admin.channels.added": "✅ Added <b>{title}</b>.",
    "admin.channels.removed": "🗑 Removed <b>{title}</b>.",
    "admin.channels.not_admin": (
        "⚠️ I'm not an admin in <b>{title}</b>, so I can't verify membership. "
        "Make me an admin there and try again."
    ),
    "admin.channels.bad": "I couldn't resolve that channel. Send @username or forward a post from it.",
    # -- startup warnings (logged and sent to LOG_CHANNEL_ID) ---------------
}
