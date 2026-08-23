#!/usr/bin/env python3
"""One-off generator for TG_SESSION_STRING (the full-track relay).

Run it once, interactively, paste the result into .env, and never run it again:

    docker compose run --rm bot python scripts/gen_session.py

It asks for a phone number and the login code Telegram sends you.  The output is
a *session string* -- a long-lived credential equivalent to being logged in as
that account.  Treat it exactly like a password:

  * never commit it, never paste it in a chat, never share it;
  * if it leaks, revoke it from Telegram → Settings → Devices;
  * use a SECONDARY phone number, not your main account. Automating a user
    account is against Telegram's ToS and the account can be limited or banned.

Nothing else in this project needs interactive input, which is why this lives in
a script instead of the bot's start-up path.
"""

from __future__ import annotations

import asyncio
import os
import sys

# Allow `python scripts/gen_session.py` from the project root.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - convenience only
    pass


BANNER = """
======================================================================
  Telegram session string generator  --  Music Inline Bot
======================================================================
  This logs in as a Telegram USER account (not the bot) so the bot can
  fetch full tracks from a Deezer relay bot.

  * Use a SECONDARY number. This is against Telegram's ToS and the
    account can be limited or banned.
  * The output is as sensitive as a password. Do not share it.
  * If you do not want full-track downloads, you do not need this at
    all -- leave RELAY_ENABLED=false and the bot works on 30s previews.
======================================================================
"""


def prompt(label: str, env_key: str) -> str:
    """Take the value from the environment if present, else ask."""
    value = (os.getenv(env_key) or "").strip()
    if value:
        print(f"{label}: using {env_key} from the environment")
        return value
    try:
        return input(f"{label}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.")
        raise SystemExit(1) from None


async def main() -> int:
    print(BANNER)

    try:
        from telethon import TelegramClient
        from telethon.sessions import StringSession
    except ImportError:
        print("Telethon is not installed. Run: pip install -r requirements.txt")
        return 1

    api_id_raw = prompt("API ID (from my.telegram.org)", "TG_API_ID")
    if not api_id_raw.isdigit():
        print(f"API ID must be numeric, got {api_id_raw!r}")
        return 1
    api_hash = prompt("API hash (from my.telegram.org)", "TG_API_HASH")
    if not api_hash:
        print("API hash is required.")
        return 1

    proxy = None
    proxy_url = (os.getenv("TG_PROXY") or "").strip()
    if proxy_url:
        from app.services.relay import _parse_proxy

        proxy = _parse_proxy(proxy_url)
        print(f"Using proxy {proxy_url}")

    print("\nConnecting to Telegram…\n")
    client = TelegramClient(StringSession(), int(api_id_raw), api_hash, proxy=proxy)

    try:
        # start() drives the whole interactive login: phone -> code -> optional
        # 2FA password. Telethon prompts for each as needed.
        await client.start()

        me = await client.get_me()
        session_string = client.session.save()

        print("\n" + "=" * 70)
        print(f"  Logged in as: {me.first_name} (@{me.username or 'no username'})")
        print(f"  User ID:      {me.id}")
        print("=" * 70)
        print("\nAdd this line to your .env file:\n")
        print(f"TG_SESSION_STRING={session_string}\n")
        print("Then set RELAY_ENABLED=true and DEEZER_BOT_USERNAME=<the bot>,")
        print("and restart:  docker compose up -d --build\n")
        print("Keep this string secret. Anyone holding it is logged into that")
        print("account. Revoke via Telegram -> Settings -> Devices if it leaks.\n")
        return 0
    except Exception as exc:
        print(f"\nLogin failed: {type(exc).__name__}: {exc}")
        return 1
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
