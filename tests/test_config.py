"""Configuration parsing, including the ways a .env is commonly filled in wrong."""

from __future__ import annotations

import pytest

from app.config import ConfigError, load_config


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in (
        "BOT_TOKEN", "ADMIN_IDS", "DEFAULT_LANG", "CACHE_CHANNEL_ID", "LOG_CHANNEL_ID",
        "RELAY_ENABLED", "TG_API_ID", "TG_API_HASH", "TG_SESSION_STRING",
        "DEEZER_BOT_USERNAME", "DEEZER_BOT_MODE", "RELAY_TIMEOUT", "RAPIDAPI_KEY",
        "DB_PATH", "SEARCH_LIMIT", "THROTTLE_SECONDS", "TG_PROXY",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("BOT_TOKEN", "123:ABC")


def test_missing_token_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("BOT_TOKEN")
    with pytest.raises(ConfigError, match="BOT_TOKEN"):
        load_config()


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1,2,3", (1, 2, 3)),
        ("1, 2 , 3", (1, 2, 3)),
        ("1;2 3", (1, 2, 3)),      # tolerate the separators people actually use
        ("1,1,2", (1, 2)),          # de-duplicated
        ("", ()),
        ("  ", ()),
    ],
)
def test_admin_id_parsing(monkeypatch, raw, expected):
    monkeypatch.setenv("ADMIN_IDS", raw)
    assert load_config().admin_ids == expected


def test_bad_admin_ids_explain_themselves(monkeypatch):
    monkeypatch.setenv("ADMIN_IDS", "1,notanid")
    with pytest.raises(ConfigError, match="notanid"):
        load_config()


def test_is_admin(monkeypatch):
    monkeypatch.setenv("ADMIN_IDS", "42")
    config = load_config()
    assert config.is_admin(42) is True
    assert config.is_admin(43) is False
    assert config.is_admin(None) is False


def test_search_limit_is_clamped_to_telegram_max(monkeypatch):
    monkeypatch.setenv("SEARCH_LIMIT", "500")
    assert load_config().search_limit == 50
    monkeypatch.setenv("SEARCH_LIMIT", "0")
    assert load_config().search_limit == 1


def test_invalid_language_rejected(monkeypatch):
    monkeypatch.setenv("DEFAULT_LANG", "de")
    with pytest.raises(ConfigError, match="DEFAULT_LANG"):
        load_config()


def test_invalid_relay_mode_rejected(monkeypatch):
    monkeypatch.setenv("DEEZER_BOT_MODE", "carrier-pigeon")
    with pytest.raises(ConfigError, match="DEEZER_BOT_MODE"):
        load_config()


def test_relay_disabled_by_default():
    config = load_config()
    assert config.relay.enabled is False
    assert config.relay.usable is False


def test_relay_needs_every_field(monkeypatch):
    """A half-filled relay config must degrade to previews, not half-work."""
    monkeypatch.setenv("RELAY_ENABLED", "true")
    monkeypatch.setenv("TG_API_ID", "1234")
    config = load_config()
    assert config.relay.usable is False
    assert set(config.relay.missing()) == {
        "TG_API_HASH", "TG_SESSION_STRING", "DEEZER_BOT_USERNAME"
    }


def test_relay_usable_when_complete(monkeypatch):
    monkeypatch.setenv("RELAY_ENABLED", "yes")
    monkeypatch.setenv("TG_API_ID", "1234")
    monkeypatch.setenv("TG_API_HASH", "hash")
    monkeypatch.setenv("TG_SESSION_STRING", "session")
    monkeypatch.setenv("DEEZER_BOT_USERNAME", "@SomeBot")
    config = load_config()
    assert config.relay.usable is True
    assert config.relay.bot_username == "SomeBot"  # leading @ stripped
    assert config.relay.missing() == []


@pytest.mark.parametrize("raw,expected", [("true", True), ("1", True), ("yes", True),
                                          ("on", True), ("false", False), ("0", False),
                                          ("", False), ("nonsense", False)])
def test_bool_parsing(monkeypatch, raw, expected):
    monkeypatch.setenv("RELAY_ENABLED", raw)
    assert load_config().relay.enabled is expected


def test_channel_ids_optional_and_numeric(monkeypatch):
    assert load_config().cache_channel_id is None
    assert load_config().caching_enabled is False
    monkeypatch.setenv("CACHE_CHANNEL_ID", "-1001234567890")
    config = load_config()
    assert config.cache_channel_id == -1001234567890
    assert config.caching_enabled is True


def test_non_numeric_channel_id_rejected(monkeypatch):
    monkeypatch.setenv("CACHE_CHANNEL_ID", "@mychannel")
    with pytest.raises(ConfigError, match="CACHE_CHANNEL_ID"):
        load_config()


def test_shazam_fallback_follows_the_key(monkeypatch):
    assert load_config().shazam.fallback_enabled is False
    monkeypatch.setenv("RAPIDAPI_KEY", "abc")
    assert load_config().shazam.fallback_enabled is True
