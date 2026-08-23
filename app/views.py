"""Message rendering.

Small surface by design: the bot delivers music only through inline results, so
the only thing that needs formatting is an inline caption. The track cards and
audio-metadata helpers that used to live here went away with the private-chat
file sending they existed for.
"""

from __future__ import annotations

from html import escape

from app.i18n import isolate, t
from app.services.deezer import Track


def inline_caption(track: Track, lang: str, bot_username: str) -> str:
    """Caption attached to a track sent from inline mode.

    Titles are HTML-escaped (a song called "Rock & Roll" would otherwise break
    parse_mode=HTML) and wrapped in bidi isolates so a Latin title inside a
    Persian caption does not scramble the line's punctuation.
    """
    return t(
        "inline.caption",
        lang,
        title=isolate(escape(track.title), lang),
        artist=isolate(escape(track.artist or "—"), lang),
        bot=bot_username,
    )
