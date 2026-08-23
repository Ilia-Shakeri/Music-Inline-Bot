"""Message rendering shared between the search, inline and recognise flows."""

from __future__ import annotations

from html import escape

from app.i18n import fmt_duration, isolate, t
from app.services.deezer import Track


def track_card(track: Track, lang: str, *, note: str | None = None) -> str:
    """The standard track description block.

    Titles are HTML-escaped (a song called "Rock & Roll" would otherwise break
    parse_mode=HTML) and wrapped in bidi isolates so a Latin title embedded in a
    Persian sentence does not scramble the line's punctuation.
    """
    body = t(
        "track.card",
        lang,
        title=isolate(escape(track.title), lang),
        artist=isolate(escape(track.artist or "—"), lang),
        album=isolate(escape(track.album or "—"), lang),
        duration=fmt_duration(track.duration),
    )
    if note:
        body = f"{body}\n\n{note}"
    return body


def inline_caption(track: Track, lang: str, bot_username: str, *, full: bool) -> str:
    key = "inline.full_caption" if full else "inline.preview_caption"
    return t(
        key,
        lang,
        title=isolate(escape(track.title), lang),
        artist=isolate(escape(track.artist or "—"), lang),
        bot=bot_username,
    )


def audio_title(track: Track) -> str:
    """Title as it appears in Telegram's own audio player."""
    return track.title[:64] or "Unknown"


def audio_performer(track: Track) -> str:
    return (track.artist or "Unknown")[:64]
