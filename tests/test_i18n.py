"""The Persian and English tables must stay in lockstep.

A missing Persian key would not crash (t() falls back to English), but it would
silently ship an English string to a Persian user, which is exactly the kind of
bug nobody notices until a user complains.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.i18n import LOCALES, fmt_duration, isolate, resolve_lang, t
from app.i18n.en import STRINGS as EN
from app.i18n.fa import STRINGS as FA

PLACEHOLDER = re.compile(r"\{(\w+)\}")
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_key_sets_are_identical():
    assert set(EN) == set(FA), (
        f"only in en: {sorted(set(EN) - set(FA))}\n"
        f"only in fa: {sorted(set(FA) - set(EN))}"
    )


def test_no_empty_strings():
    for table, name in ((EN, "en"), (FA, "fa")):
        empty = [k for k, v in table.items() if not v.strip()]
        assert not empty, f"{name} has empty values: {empty}"


@pytest.mark.parametrize("key", sorted(EN))
def test_placeholders_match(key):
    """A translator dropping a {placeholder} would break .format() at runtime."""
    assert PLACEHOLDER.findall(EN[key]).sort() == PLACEHOLDER.findall(FA[key]).sort()
    assert set(PLACEHOLDER.findall(EN[key])) == set(PLACEHOLDER.findall(FA[key])), key


def test_persian_is_actually_persian():
    """Guard against a copy-paste that leaves English text in the fa table."""
    persian = re.compile(r"[؀-ۿ]")
    # Legitimately identical in both tables: the bilingual language prompt, and
    # strings that are pure markup/placeholders with no words to translate.
    exempt = {"start.choose_lang", "recognize.result"}
    untranslated = [
        k
        for k, v in FA.items()
        if k not in exempt and v == EN[k] and not persian.search(v)
    ]
    assert not untranslated, f"still in English: {untranslated}"


def test_every_key_used_in_code_exists():
    """Catch `t("typo.key")` before a user hits that code path."""
    call = re.compile(r"""\bt\(\s*["']([a-z0-9_]+(?:\.[a-z0-9_]+)+)["']""", re.I)
    used: set[str] = set()
    for path in (PROJECT_ROOT / "app").rglob("*.py"):
        if path.parent.name == "i18n":
            continue
        used |= set(call.findall(path.read_text(encoding="utf-8")))

    missing = sorted(used - set(EN))
    assert not missing, f"t() called with keys that do not exist: {missing}"


def test_fallbacks_never_raise():
    assert t("does.not.exist", "en") == "does.not.exist"
    assert t("common.error", "klingon") == EN["common.error"]
    # A wrong placeholder must degrade, not blow up mid-handler.
    assert t("search.searching", "en", wrong="x")


def test_resolve_lang_precedence():
    assert resolve_lang("fa", "en", "en") == "fa"          # explicit choice wins
    assert resolve_lang(None, "fa-IR", "en") == "fa"       # telegram locale
    assert resolve_lang(None, "de", "en") == "en"          # unknown -> default
    assert resolve_lang(None, None, "fa") == "fa"
    assert resolve_lang("klingon", None, "en") == "en"     # junk in DB


def test_isolate_only_wraps_rtl():
    assert isolate("Hello", "en") == "Hello"
    wrapped = isolate("Hello", "fa")
    # U+2068 FIRST STRONG ISOLATE / U+2069 POP DIRECTIONAL ISOLATE: FSI derives
    # direction from the content, which is what we want for arbitrary titles.
    assert wrapped.startswith("⁨") and wrapped.endswith("⁩")
    assert isolate("", "fa") == ""


@pytest.mark.parametrize(
    "seconds,expected",
    [(0, "0:00"), (5, "0:05"), (65, "1:05"), (295, "4:55"), (3661, "1:01:01"), (-5, "0:00")],
)
def test_fmt_duration(seconds, expected):
    assert fmt_duration(seconds) == expected


def test_locales_registered():
    assert set(LOCALES) == {"en", "fa"}
