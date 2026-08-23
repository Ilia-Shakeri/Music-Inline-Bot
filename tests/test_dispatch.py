"""End-to-end dispatch through the real Dispatcher, with Telegram mocked out.

Unit tests cannot catch the mistakes that actually break an aiogram bot at
runtime: a handler asking for a dependency nobody injects, a router registered in
the wrong order so a catch-all swallows a command, or a middleware that forgets
to pass `lang` through. This feeds synthetic Updates through the same wiring
`__main__.py` builds and asserts on the API calls that come out.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
import pytest_asyncio
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import TelegramMethod
from aiogram.types import (
    CallbackQuery,
    Chat,
    ChatMemberLeft,
    ChatMemberMember,
    InlineQuery,
    Message,
    Update,
    User as TgUser,
)

from app.config import load_config
from app.db import repo
from app.db.engine import Database
from app.handlers import router as root_router
from app.middlewares.context import ContextMiddleware
from app.middlewares.force_join import ForceJoinMiddleware
from app.middlewares.throttle import ThrottleMiddleware
from app.services import catalog
from app.services.deezer import Track
from app.services.ingest import ChannelIngest

BOT_ID = 999
BOT_USERNAME = "musicinlinebot"
USER_ID = 4242
ADMIN_ID = 42


class RecordingSession(BaseSession):
    """Captures outgoing API calls instead of performing them."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod] = []
        #: What getChatMember should report. Tests flip this to simulate a user
        #: who has / has not joined a force-join channel.
        self.is_channel_member = False

    async def close(self) -> None:  # pragma: no cover - nothing to close
        pass

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout=None) -> Any:
        self.calls.append(method)
        name = type(method).__name__

        if name == "GetMe":
            return TgUser(
                id=BOT_ID, is_bot=True, first_name="Music", username=BOT_USERNAME
            )
        if name == "GetChatMember":
            member = TgUser(id=USER_ID, is_bot=False, first_name="Tester")
            return (
                ChatMemberMember(user=member)
                if self.is_channel_member
                else ChatMemberLeft(user=member)
            )
        if name in {"SendMessage", "EditMessageText", "SendAudio"}:
            # `.as_(bot)` matters: handlers call `status.edit_text(...)` on the
            # returned Message, and an unbound Message cannot make requests.
            return Message(
                message_id=len(self.calls),
                date=dt.datetime.now(dt.timezone.utc),
                chat=Chat(id=getattr(method, "chat_id", USER_ID), type="private"),
                from_user=TgUser(id=BOT_ID, is_bot=True, first_name="Music"),
                text=getattr(method, "text", None),
            ).as_(bot)
        return True

    async def stream_content(self, *args, **kwargs):  # pragma: no cover
        yield b""

    def method_calls(self, name: str) -> list[TelegramMethod]:
        return [c for c in self.calls if type(c).__name__ == name]


class StubDeezer:
    """Stands in for the Deezer client; no network in tests."""

    def __init__(self, count: int = 3) -> None:
        self.tracks = [
            Track(
                id=str(i), title=f"Song {i}", artist="Adele", album="25",
                duration=240, preview=f"https://cdn.example/{i}.mp3",
                cover="", link="",
            )
            for i in range(1, count + 1)
        ]

    async def search(self, query, limit=25, index=0):
        return self.tracks[:limit]

    async def chart(self, limit=25):
        return self.tracks[:limit]

    async def get_track(self, track_id):
        return next((t for t in self.tracks if t.id == str(track_id)), None)


class StubRelay:
    available = False
    configured = False


class StubPrefetch:
    """Stands in for PrefetchService.

    `enabled` decides which branch the inline handler takes: True means
    cached-only results, False means the no-relay preview fallback.
    """

    def __init__(self, enabled: bool = False):
        self.enabled = enabled
        self.queued: list = []

    async def enqueue(self, tracks):
        self.queued.extend(tracks)
        return len(tracks)


@pytest_asyncio.fixture
async def harness(tmp_path, monkeypatch, request):
    monkeypatch.setenv("BOT_TOKEN", "123:TEST")
    monkeypatch.setenv("ADMIN_IDS", str(ADMIN_ID))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("THROTTLE_SECONDS", "0")  # no flood limit in tests
    for k in ("RELAY_ENABLED", "CACHE_CHANNEL_ID", "TG_PROXY", "DEFAULT_LANG"):
        monkeypatch.delenv(k, raising=False)

    # catalog._cache is a module-level TTL cache (correct in production, five
    # minutes). Across tests it leaks one test's search results into the next,
    # so clear it per test.
    catalog._cache.clear()

    config = load_config()
    db = Database(config.db_path)
    await db.connect()

    # Tests that want the cached-only path mark themselves with
    # @pytest.mark.prefetch_enabled.
    prefetch = StubPrefetch(
        enabled=request.node.get_closest_marker("prefetch_enabled") is not None
    )

    # @pytest.mark.deezer_count(N) lets one test exceed PREFETCH_TOP_N.
    marker = request.node.get_closest_marker("deezer_count")
    deezer = StubDeezer(count=marker.args[0] if marker else 3)

    session = RecordingSession()
    bot = Bot(
        token="123:TEST",
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    dispatcher = Dispatcher(
        storage=MemoryStorage(),
        deezer=deezer,
        shazam=None,
        relay=StubRelay(),
        prefetch=prefetch,
        ingest=ChannelIngest(),
        work_dir=tmp_path,
    )
    dispatcher.update.outer_middleware(ContextMiddleware(db, config))
    dispatcher.update.outer_middleware(ThrottleMiddleware(0))
    dispatcher.update.outer_middleware(ForceJoinMiddleware(db))

    # `root_router` is a module-level singleton (the normal aiogram pattern) and
    # refuses to attach to a second Dispatcher. Production attaches it exactly
    # once; each test builds a fresh Dispatcher for isolation, so detach it here.
    root_router._parent_router = None
    dispatcher.include_router(root_router)

    yield dispatcher, bot, session, db, prefetch

    catalog._cache.clear()
    root_router._parent_router = None
    await db.close()


def text_update(text: str, user_id: int = USER_ID, update_id: int = 1) -> Update:
    return Update(
        update_id=update_id,
        message=Message(
            message_id=update_id,
            date=dt.datetime.now(dt.timezone.utc),
            chat=Chat(id=user_id, type="private"),
            from_user=TgUser(
                id=user_id, is_bot=False, first_name="Tester", language_code="en"
            ),
            text=text,
        ),
    )


async def feed(dispatcher, bot, update):
    return await dispatcher.feed_update(bot, update)


@pytest.mark.asyncio
async def test_start_registers_the_user_and_asks_for_a_language(harness):
    dispatcher, bot, session, db, prefetch = harness
    await feed(dispatcher, bot, text_update("/start"))

    user = await repo.get_user(db, USER_ID)
    assert user is not None and user.first_name == "Tester"

    sent = session.method_calls("SendMessage")
    assert sent, "no reply was sent"
    # First contact with no stored language -> the bilingual picker.
    assert "language" in sent[-1].text.lower() or "زبان" in sent[-1].text


@pytest.mark.asyncio
async def test_start_after_choosing_a_language_shows_the_menu(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.upsert_user(db, USER_ID, "Tester", None)
    await repo.set_lang(db, USER_ID, "en")

    await feed(dispatcher, bot, text_update("/start"))
    text = session.method_calls("SendMessage")[-1].text
    assert "music bot" in text.lower()
    assert BOT_USERNAME in text  # inline usage is advertised with the real @name


@pytest.mark.asyncio
async def test_persian_user_gets_persian_ui(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.upsert_user(db, USER_ID, "Tester", None)
    await repo.set_lang(db, USER_ID, "fa")

    await feed(dispatcher, bot, text_update("/help"))
    assert "راهنمای استفاده" in session.method_calls("SendMessage")[-1].text


@pytest.mark.asyncio
async def test_plain_text_in_pm_nudges_to_inline_and_sends_no_file(harness):
    """The core rule of this bot: it never sends a file in a private chat."""
    dispatcher, bot, session, db, prefetch = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")

    await feed(dispatcher, bot, text_update("Adele"))

    assert session.method_calls("SendAudio") == [], "a file was sent in PM"
    replies = session.method_calls("SendMessage")
    assert len(replies) == 1
    assert "inline search" in replies[0].text.lower()
    # The button must carry the query the user typed, so one tap searches it.
    button = replies[0].reply_markup.inline_keyboard[0][0]
    assert button.switch_inline_query == "Adele"


@pytest.mark.asyncio
async def test_a_very_short_message_gets_an_empty_inline_button(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")

    await feed(dispatcher, bot, text_update("a"))
    button = session.method_calls("SendMessage")[0].reply_markup.inline_keyboard[0][0]
    assert button.switch_inline_query == ""


@pytest.mark.asyncio
async def test_admin_command_is_refused_for_normal_users(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")

    await feed(dispatcher, bot, text_update("/admin"))
    # IsAdmin blocks the admin router; /admin then falls through to nothing,
    # because `search` only matches non-command text.
    assert not any(
        "Admin panel" in (c.text or "") for c in session.method_calls("SendMessage")
    )


@pytest.mark.asyncio
async def test_admin_command_works_for_listed_ids(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.set_lang(db, (await repo.upsert_user(db, ADMIN_ID, "Boss", None)).id, "en")

    await feed(dispatcher, bot, text_update("/admin", user_id=ADMIN_ID))
    assert "Admin panel" in session.method_calls("SendMessage")[-1].text


@pytest.mark.asyncio
async def test_banned_user_is_stopped_before_any_handler(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.upsert_user(db, USER_ID, "T", None)
    await repo.set_banned(db, USER_ID, True)

    await feed(dispatcher, bot, text_update("Adele"))

    replies = session.method_calls("SendMessage")
    assert len(replies) == 1 and "blocked" in replies[0].text.lower()
    # The search never ran.
    assert await db.scalar("SELECT COUNT(*) FROM stat_events WHERE kind='search'") == 0


@pytest.mark.asyncio
async def test_force_join_prompts_instead_of_serving(harness):
    """Regression: outer middleware sees an Update, so the prompt used to be
    silently skipped and the user got nothing at all."""
    dispatcher, bot, session, db, prefetch = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")
    await repo.add_force_channel(db, -1001, "News", "newschan", None)

    await feed(dispatcher, bot, text_update("Adele"))

    replies = session.method_calls("SendMessage")
    assert replies, "force-join prompt was never delivered"
    assert "join" in replies[-1].text.lower()
    assert replies[-1].reply_markup is not None
    assert await db.scalar("SELECT COUNT(*) FROM stat_events WHERE kind='search'") == 0


@pytest.mark.asyncio
async def test_force_join_does_not_apply_to_admins(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.set_lang(db, (await repo.upsert_user(db, ADMIN_ID, "Boss", None)).id, "en")
    await repo.add_force_channel(db, -1001, "News", "newschan", None)

    await feed(dispatcher, bot, text_update("Adele", user_id=ADMIN_ID))

    replies = session.method_calls("SendMessage")
    assert replies, "admin should have been served"
    # The inline nudge, not the force-join prompt.
    assert "inline search" in replies[-1].text.lower()


@pytest.mark.asyncio
async def test_ive_joined_button_replaces_the_prompt_with_the_menu(harness):
    """Without a handler this button was a no-op -- it looked broken to the user."""
    dispatcher, bot, session, db, prefetch = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")
    await repo.add_force_channel(db, -1001, "News", "newschan", None)
    session.is_channel_member = True  # they really did join

    await feed(
        dispatcher,
        bot,
        Update(
            update_id=50,
            callback_query=CallbackQuery(
                id="cb1",
                from_user=TgUser(
                    id=USER_ID, is_bot=False, first_name="T", language_code="en"
                ),
                chat_instance="ci",
                data="joined",
                message=Message(
                    message_id=1,
                    date=dt.datetime.now(dt.timezone.utc),
                    chat=Chat(id=USER_ID, type="private"),
                    text="please join",
                ),
            ),
        ),
    )

    edits = session.method_calls("EditMessageText")
    assert edits, "the join prompt was never replaced"
    assert "music bot" in edits[-1].text.lower()


@pytest.mark.asyncio
async def test_inline_queries_are_never_throttled(harness):
    """Telegram fires an inline_query per keystroke; throttling them would make
    the panel feel broken. This also used to be dead code."""
    dispatcher, bot, session, db, prefetch = harness
    dispatcher.update.outer_middleware(ThrottleMiddleware(rate=5.0))

    for i in range(3):
        await feed(
            dispatcher,
            bot,
            Update(
                update_id=100 + i,
                inline_query=InlineQuery(
                    id=f"q{i}",
                    from_user=TgUser(
                        id=USER_ID, is_bot=False, first_name="T", language_code="en"
                    ),
                    query="Adele",
                    offset="",
                    chat_type="sender",
                ),
            ),
        )

    assert len(session.method_calls("AnswerInlineQuery")) == 3


def inline_update(query: str, update_id: int = 10, lang: str = "en") -> Update:
    return Update(
        update_id=update_id,
        inline_query=InlineQuery(
            id=f"q{update_id}",
            from_user=TgUser(id=USER_ID, is_bot=False, first_name="T", language_code=lang),
            query=query,
            offset="",
            chat_type="sender",
        ),
    )


@pytest.mark.asyncio
@pytest.mark.prefetch_enabled
async def test_inline_serves_only_cached_full_tracks(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.put_cached(db, "1", "CACHED_1", title="Song 1", performer="Adele")

    await feed(dispatcher, bot, inline_update("Adele"))

    results = session.method_calls("AnswerInlineQuery")[0].results
    assert len(results) == 1
    assert results[0].audio_file_id == "CACHED_1"
    assert all(getattr(r, "audio_url", None) is None for r in results)


@pytest.mark.asyncio
@pytest.mark.prefetch_enabled
async def test_uncached_hits_are_queued_for_prefetch(harness):
    dispatcher, bot, session, db, prefetch = harness

    await feed(dispatcher, bot, inline_update("Adele"))

    # Nothing cached yet, so nothing to show -- but everything gets queued.
    assert session.method_calls("AnswerInlineQuery")[0].results == []
    assert sorted(t.id for t in prefetch.queued) == ["1", "2", "3"]


@pytest.mark.asyncio
@pytest.mark.prefetch_enabled
async def test_already_cached_tracks_are_not_re_queued(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.put_cached(db, "2", "CACHED_2")

    await feed(dispatcher, bot, inline_update("Adele"))

    assert sorted(t.id for t in prefetch.queued) == ["1", "3"]


@pytest.mark.asyncio
@pytest.mark.prefetch_enabled
async def test_empty_panel_tells_the_user_tracks_are_being_prepared(harness):
    dispatcher, bot, session, db, prefetch = harness

    await feed(dispatcher, bot, inline_update("Adele"))
    button = session.method_calls("AnswerInlineQuery")[0].button
    assert button is not None
    assert "ready" in button.text.lower() or "preparing" in button.text.lower()


@pytest.mark.asyncio
async def test_an_unconfigured_bot_says_so_instead_of_serving_previews(harness):
    """A 30-second clip would make a broken setup look like a working feature."""
    dispatcher, bot, session, db, prefetch = harness
    assert prefetch.enabled is False

    await feed(dispatcher, bot, inline_update("Adele"))

    answer = session.method_calls("AnswerInlineQuery")[0]
    assert answer.results == []
    assert "set up" in answer.button.text.lower()
    assert prefetch.queued == []


@pytest.mark.asyncio
@pytest.mark.prefetch_enabled
async def test_empty_query_shows_cached_chart_tracks(harness):
    dispatcher, bot, session, db, prefetch = harness
    await repo.put_cached(db, "1", "CACHED_1", title="Song 1", performer="Adele")

    await feed(dispatcher, bot, inline_update("", update_id=11, lang="fa"))
    assert session.method_calls("AnswerInlineQuery")[0].results


@pytest.mark.asyncio
@pytest.mark.prefetch_enabled
@pytest.mark.deezer_count(20)
async def test_only_the_top_n_hits_are_queued(harness):
    """A search returns up to 25 hits and nobody scrolls to the end. Queueing
    all of them buries the track the user actually wants behind 24 they don't."""
    dispatcher, bot, session, db, prefetch = harness

    await feed(dispatcher, bot, inline_update("Adele"))

    from app.config import load_config

    top_n = load_config().prefetch.top_n
    assert len(prefetch.queued) == top_n < 20
    # And it must be the *top* hits, in order.
    assert [t.id for t in prefetch.queued] == [str(i) for i in range(1, top_n + 1)]


@pytest.mark.asyncio
async def test_inline_answer_is_personal(harness):
    """Results depend on this user's language, so they must not be shared."""
    dispatcher, bot, session, db, prefetch = harness
    await feed(dispatcher, bot, inline_update("Adele"))
    assert session.method_calls("AnswerInlineQuery")[0].is_personal is True
