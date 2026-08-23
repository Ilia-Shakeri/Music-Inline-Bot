-- Applied on every boot. Every statement must be idempotent.

CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,          -- Telegram user id
    first_name  TEXT    NOT NULL DEFAULT '',
    username    TEXT,
    lang        TEXT,                          -- NULL = never chose; resolve from client locale
    is_banned   INTEGER NOT NULL DEFAULT 0,
    is_blocked  INTEGER NOT NULL DEFAULT 0,    -- user blocked the bot; skip in broadcasts
    joined_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    last_seen   TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_users_joined  ON users(joined_at);
CREATE INDEX IF NOT EXISTS idx_users_lang    ON users(lang);

-- Permanent Telegram file_id cache. This is what turns a 30s preview result into
-- an instant full-length one: once a track lands here every future inline query
-- serves it as InlineQueryResultCachedAudio at zero bandwidth cost.
CREATE TABLE IF NOT EXISTS track_cache (
    provider    TEXT    NOT NULL,             -- 'deezer'
    track_id    TEXT    NOT NULL,             -- provider-native id
    file_id     TEXT    NOT NULL,
    file_unique_id TEXT,
    title       TEXT    NOT NULL DEFAULT '',
    performer   TEXT    NOT NULL DEFAULT '',
    duration    INTEGER NOT NULL DEFAULT 0,
    file_size   INTEGER,
    cached_at   TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (provider, track_id)
);

CREATE TABLE IF NOT EXISTS force_channels (
    chat_id     INTEGER PRIMARY KEY,
    title       TEXT NOT NULL DEFAULT '',
    username    TEXT,
    invite_link TEXT,
    added_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS stat_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER,
    kind       TEXT NOT NULL,                 -- inline | search | recognize | download | start
    query      TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_stat_kind_time ON stat_events(kind, created_at);
CREATE INDEX IF NOT EXISTS idx_stat_query     ON stat_events(query);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
