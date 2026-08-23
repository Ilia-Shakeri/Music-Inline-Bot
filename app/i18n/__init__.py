"""Tiny dict-based i18n.

Plain Python dicts rather than gettext/Babel on purpose: no .po/.mo compilation
step in the Dockerfile, no extra dependency, and the Persian strings stay
directly editable in a normal text editor.

A missing key never raises -- it degrades to English, then to the key name --
because a translator typo must not take a handler down in production.  The
`test_i18n.py` suite asserts the two tables have identical key sets, so gaps get
caught at build time instead.
"""

from __future__ import annotations

import logging

from app.i18n.en import STRINGS as EN
from app.i18n.fa import STRINGS as FA

logger = logging.getLogger(__name__)

LOCALES: dict[str, dict[str, str]] = {"en": EN, "fa": FA}

#: Shown on the language-picker buttons, each in its own script.
LANG_NAMES: dict[str, str] = {"en": "🇬🇧 English", "fa": "🇮🇷 فارسی"}

DEFAULT_LOCALE = "en"

#: Locales that render right-to-left; used to pick the correct bidi isolate.
RTL_LOCALES = frozenset({"fa"})

#: Unicode bidi isolates. Wrapping a Latin song title inside a Persian sentence
#: in FSI/PDI stops the punctuation from jumping to the wrong end of the line --
#: the classic "(Remix) دانلود" scrambling you see in poorly localised bots.
_FSI = "⁨"
_PDI = "⁩"


def t(key: str, lang: str | None = None, /, **kwargs: object) -> str:
    """Look up `key` in `lang`, falling back to English and then to the key."""
    table = LOCALES.get(lang or DEFAULT_LOCALE, EN)
    template = table.get(key)
    if template is None:
        template = EN.get(key)
        if template is None:
            logger.warning("i18n: missing key %r in every locale", key)
            return key
        logger.warning("i18n: key %r missing for locale %r", key, lang)
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError):
        logger.warning("i18n: bad placeholders for key %r in locale %r", key, lang)
        return template


def isolate(text: str, lang: str | None = None) -> str:
    """Wrap foreign-script text so it renders correctly inside an RTL sentence.

    A no-op for LTR locales, so call sites do not need to branch.
    """
    if lang in RTL_LOCALES and text:
        return f"{_FSI}{text}{_PDI}"
    return text


def resolve_lang(
    stored: str | None, telegram_code: str | None, default: str = DEFAULT_LOCALE
) -> str:
    """Pick a locale: explicit user choice > Telegram client language > default."""
    if stored in LOCALES:
        return stored  # type: ignore[return-value]
    if telegram_code:
        primary = telegram_code.split("-")[0].lower()
        if primary in LOCALES:
            return primary
        # Telegram reports Dari/Tajik-adjacent codes for many Persian speakers.
        if primary in {"pes", "prs", "fa_ir"}:
            return "fa"
    return default if default in LOCALES else DEFAULT_LOCALE


def fmt_duration(seconds: int) -> str:
    """Seconds -> m:ss (or h:mm:ss). ASCII digits: Telegram renders them fine in
    both locales and they stay copy-pasteable."""
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"
