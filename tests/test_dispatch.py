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

    def __init__(self) -> None:
        self.tracks = [
            Track(
                id=str(i), title=f"Song {i}", artist="Adele", album="25",
                duration=240, preview=f"https://cdn.example/{i}.mp3",
                cover="", link="",
            )
            for i in range(1, 4)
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


@pytest_asyncio.fixture
async def harness(tmp_path, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", "123:TEST")
    monkeypatch.setenv("ADMIN_IDS", str(ADMIN_ID))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.sqlite3"))
    monkeypatch.setenv("THROTTLE_SECONDS", "0")  # no flood limit in tests
    for k in ("RELAY_ENABLED", "CACHE_CHANNEL_ID", "TG_PROXY", "DEFAULT_LANG"):
        monkeypatch.delenv(k, raising=False)

    config = load_config()
    db = Database(config.db_path)
    await db.connect()

    session = RecordingSession()
    bot = Bot(
        token="123:TEST",
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    dispatcher = Dispatcher(
        storage=MemoryStorage(),
        deezer=StubDeezer(),
        shazam=None,
        relay=StubRelay(),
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

    yield dispatcher, bot, session, db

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
    dispatcher, bot, session, db = harness
    await feed(dispatcher, bot, text_update("/start"))

    user = await repo.get_user(db, USER_ID)
    assert user is not None and user.first_name == "Tester"

    sent = session.method_calls("SendMessage")
    assert sent, "no reply was sent"
    # First contact with no stored language -> the bilingual picker.
    assert "language" in sent[-1].text.lower() or "زبان" in sent[-1].text


@pytest.mark.asyncio
async def test_start_after_choosing_a_language_shows_the_menu(harness):
    dispatcher, bot, session, db = harness
    await repo.upsert_user(db, USER_ID, "Tester", None)
    await repo.set_lang(db, USER_ID, "en")

    await feed(dispatcher, bot, text_update("/start"))
    text = session.method_calls("SendMessage")[-1].text
    assert "music bot" in text.lower()
    assert BOT_USERNAME in text  # inline usage is advertised with the real @name


@pytest.mark.asyncio
async def test_persian_user_gets_persian_ui(harness):
    dispatcher, bot, session, db = harness
    await repo.upsert_user(db, USER_ID, "Tester", None)
    await repo.set_lang(db, USER_ID, "fa")

    await feed(dispatcher, bot, text_update("/help"))
    assert "راهنمای استفاده" in session.method_calls("SendMessage")[-1].text


@pytest.mark.asyncio
async def test_plain_text_is_treated_as_a_search(harness):
    dispatcher, bot, session, db = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")

    await feed(dispatcher, bot, text_update("Adele"))

    assert session.method_calls("SendMessage"), "no 'searching' message"
    edits = session.method_calls("EditMessageText")
    assert edits, "results were never rendered"
    assert "Results for" in edits[-1].text
    assert edits[-1].reply_markup is not None

    events = await db.fetch_all("SELECT kind, query FROM stat_events")
    assert ("search", "Adele") in [(e["kind"], e["query"]) for e in events]


@pytest.mark.asyncio
async def test_a_search_containing_html_does_not_break_the_send(harness):
    """parse_mode is HTML globally, so '<3' must be escaped, not sent raw."""
    dispatcher, bot, session, db = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")

    await feed(dispatcher, bot, text_update("<3 & you"))
    body = session.method_calls("SendMessage")[-1].text
    assert "&lt;3" in body and "&amp;" in body
    assert "<3" not in body


@pytest.mark.asyncio
async def test_admin_command_is_refused_for_normal_users(harness):
    dispatcher, bot, session, db = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")

    await feed(dispatcher, bot, text_update("/admin"))
    # IsAdmin blocks the admin router; /admin then falls through to nothing,
    # because `search` only matches non-command text.
    assert not any(
        "Admin panel" in (c.text or "") for c in session.method_calls("SendMessage")
    )


@pytest.mark.asyncio
async def test_admin_command_works_for_listed_ids(harness):
    dispatcher, bot, session, db = harness
    await repo.set_lang(db, (await repo.upsert_user(db, ADMIN_ID, "Boss", None)).id, "en")

    await feed(dispatcher, bot, text_update("/admin", user_id=ADMIN_ID))
    assert "Admin panel" in session.method_calls("SendMessage")[-1].text


@pytest.mark.asyncio
async def test_banned_user_is_stopped_before_any_handler(harness):
    dispatcher, bot, session, db = harness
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
    dispatcher, bot, session, db = harness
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
    dispatcher, bot, session, db = harness
    await repo.set_lang(db, (await repo.upsert_user(db, ADMIN_ID, "Boss", None)).id, "en")
    await repo.add_force_channel(db, -1001, "News", "newschan", None)

    await feed(dispatcher, bot, text_update("Adele", user_id=ADMIN_ID))
    assert session.method_calls("EditMessageText"), "admin should have been served"


@pytest.mark.asyncio
async def test_ive_joined_button_replaces_the_prompt_with_the_menu(harness):
    """Without a handler this button was a no-op -- it looked broken to the user."""
    dispatcher, bot, session, db = harness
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
    dispatcher, bot, session, db = harness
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


@pytest.mark.asyncio
async def test_inline_query_answers_with_audio_results(harness):
    dispatcher, bot, session, db = harness
    update = Update(
        update_id=10,
        inline_query=InlineQuery(
            id="q1",
            from_user=TgUser(id=USER_ID, is_bot=False, first_name="T", language_code="en"),
            query="Adele",
            offset="",
            chat_type="sender",
        ),
    )
    await feed(dispatcher, bot, update)

    answers = session.method_calls("AnswerInlineQuery")
    assert len(answers) == 1
    results = answers[0].results
    assert results and all(r.type == "audio" for r in results)
    assert answers[0].is_personal is True
    assert answers[0].button is not None


@pytest.mark.asyncio
async def test_empty_inline_query_falls_back_to_charts(harness):
    dispatcher, bot, session, db = harness
    update = Update(
        update_id=11,
        inline_query=InlineQuery(
            id="q2",
            from_user=TgUser(id=USER_ID, is_bot=False, first_name="T", language_code="fa"),
            query="",
            offset="",
            chat_type="sender",
        ),
    )
    await feed(dispatcher, bot, update)

    answer = session.method_calls("AnswerInlineQuery")[0]
    assert answer.results, "empty query should show charts, not an empty panel"


@pytest.mark.asyncio
async def test_inline_results_use_the_cache_when_present(harness):
    dispatcher, bot, session, db = harness
    await repo.put_cached(db, "1", "CACHED_FILE_ID", title="Song 1", performer="Adele")

    update = Update(
        update_id=12,
        inline_query=InlineQuery(
            id="q3",
            from_user=TgUser(id=USER_ID, is_bot=False, first_name="T", language_code="en"),
            query="Adele",
            offset="",
            chat_type="sender",
        ),
    )
    await feed(dispatcher, bot, update)

    results = session.method_calls("AnswerInlineQuery")[0].results
    cached = [r for r in results if getattr(r, "audio_file_id", None)]
    assert len(cached) == 1 and cached[0].audio_file_id == "CACHED_FILE_ID"


@pytest.mark.asyncio
async def test_cached_track_is_sent_straight_from_the_cache(harness):
    """The deep-link path must not touch the relay when we already have the file."""
    dispatcher, bot, session, db = harness
    await repo.upsert_user(db, USER_ID, "T", None)
    await repo.put_cached(db, "1", "CACHED_FILE_ID", title="Song 1", performer="Adele")

    await feed(dispatcher, bot, text_update("/start dl_1"))

    audios = session.method_calls("SendAudio")
    assert len(audios) == 1
    assert audios[0].audio == "CACHED_FILE_ID"


@pytest.mark.asyncio
async def test_uncached_track_without_relay_sends_the_preview(harness):
    dispatcher, bot, session, db = harness
    await repo.set_lang(db, (await repo.upsert_user(db, USER_ID, "T", None)).id, "en")

    await feed(dispatcher, bot, text_update("/start dl_2"))

    audios = session.method_calls("SendAudio")
    assert len(audios) == 1
    assert audios[0].audio == "https://cdn.example/2.mp3"
    assert audios[0].duration == 30, "preview must report 30s, not the full length"
    assert "not enabled" in audios[0].caption
