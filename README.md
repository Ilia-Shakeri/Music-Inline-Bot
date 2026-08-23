# 🎵 Music Inline Bot

A Telegram music bot with **inline search**, **Shazam song recognition**, and a
**bilingual English / Persian** interface, deployable with one `docker compose up`.

*[فارسی را در پایین بخوانید ↓](#-راهنمای-فارسی)*

---

## What it does

| Feature | How it works |
|---|---|
| 🔎 **Inline search** | Type `@yourbot song name` in **any** chat and send the **full track** without leaving the conversation |
| 🎧 **Song recognition** | Send a voice message, audio file or video — it replies with the title and artist as text |
| 🌐 **English / Persian** | Full UI in both, switchable any time. Persian artist names are handled specially (see below) |
| ⬇️ **Full tracks only** | Every inline result is a complete file, never a preview, served from Telegram's own storage |
| 🚫 **No files in private chat** | The bot never sends audio in a PM. Inline is the only delivery path, by design |
| 🛠 **Admin panel** | Stats, broadcast, user management and force-join channels — visible only to IDs in `.env` |

### How delivery works

Inline mode must answer within a couple of seconds, but pulling a full track
through the relay takes tens of seconds. The two cannot happen in one request —
so they are separated:

```
inline query ──► Deezer search ──► cached?  ──yes──► full track, instant, zero bandwidth
                                   └────────no───► queued for background prefetch
                                                    (not shown this time)
```

**Previews are never served.** A 30-second clip is not what anyone wants from a
music bot, and showing one when the cache is empty makes a misconfigured bot look
like a working bot with a bad feature. If nothing is configured the panel stays
empty and the button says so.

A single background worker drains that queue. For each track it tries providers
in order, and **verifies whatever comes back before caching it**:

```
track ──► 1. relay bot  ──► verify ──► cache
          2. yt-dlp     ──► verify ──► cache
```

By the time the user finishes typing — or searches that artist again — the
tracks are there. **The bot gets better the more it is used.**

### Verification

The cache is permanent, so a wrong file cached once is served to every future
user forever. Two gates, cheapest first:

1. **Duration** against Deezer's own figure (`VERIFY_DURATION_TOLERANCE`, default
   ±8s). Free, and catches truncated downloads, hour-long "full album" uploads,
   and a radio edit standing in for the album version.
2. **Shazam** re-identifies the downloaded audio and compares the title. This is
   what catches covers, karaoke, remixes and live versions — files that are
   exactly the right length and completely the wrong recording. The sample is
   taken from 40% into the track, because intros are the least distinctive part
   of a song and on YouTube rips are often silence or a channel jingle.

A failed check drops the result and moves to the next provider instead of
poisoning the cache. Verification deliberately does **not** reject when Shazam
simply has no match — regional and older catalogues are full of tracks it cannot
place, and treating silence as failure would throw away exactly the Persian
music this bot exists to serve.

### Where the artwork comes from

yt-dlp downloads the audio from YouTube, but the **title, artist, album and cover
are written from the Deezer entry**, not from the YouTube upload. That matters:
YouTube thumbnails are video stills — letterboxed, branded, sometimes a face cam —
whereas Telegram renders an inline audio result's thumbnail from the file's own
embedded artwork. Embedding Deezer's 500×500 cover is the difference between a
panel that looks like a music app and one that looks like a YouTube rip.

Serving only cached files is also what makes the panel *look* right. A cached MP3
carries its own embedded cover art and Telegram renders it as the result's
thumbnail. Neither `InlineQueryResultAudio` nor `InlineQueryResultCachedAudio`
has a thumbnail field, so artwork can **only** come from inside the file.

> **You need `CACHE_CHANNEL_ID` and at least one provider.** yt-dlp is on by
> default and needs no phone number, so a cache channel alone is enough to get
> full tracks. The relay is optional on top of that.

---

## Quick start

```bash
cp .env.example .env
```

Fill in `BOT_TOKEN` and `ADMIN_IDS`, then:

```bash
docker compose up -d --build
```

```bash
docker compose logs -f
```

That is enough for search, inline mode and recognition. Full-track downloads are
opt-in — see [Full-track relay](#full-track-relay-optional).

---

## Setup checklist

### 1. Create the bot — 2 minutes

1. Message [@BotFather](https://t.me/BotFather) → `/newbot` → copy the token into `BOT_TOKEN`.
2. **`/setinline`** → pick your bot → send a placeholder like `Search music…`

> ⚠️ **Inline search does not work until you run `/setinline`.** This is the single
> most common reason "the bot works in chat but nothing happens when I type @mybot".

3. Optional: `/setcommands` and paste:
   ```
   start - Start the bot
   help - How to use
   language - Change language
   ```

### 2. Your admin ID

Message [@userinfobot](https://t.me/userinfobot), copy the number into `ADMIN_IDS`.
Multiple admins: `ADMIN_IDS=111111,222222`.

The **🛠 Admin panel** button then appears on `/start` for those users only, and
`/admin` opens it. Every admin action is re-checked server-side, so hiding the
button is not the security boundary — the ID list is.

### 3. Cache channel — **REQUIRED**

> **Without this the bot returns nothing at all.** Downloaded tracks are
> uploaded here so Telegram gives back a permanent `file_id`, and inline results
> are served from those ids. An empty `CACHE_CHANNEL_ID` means nothing can ever
> be cached, so the inline panel stays empty.

The bot proves this works at start-up by actually posting and deleting a test
message, and prints a checklist. **Read the logs after your first run:**

```
docker compose logs --tail 40
```

```
──────────────────────────────────────────────────────────────
Start-up self-test
──────────────────────────────────────────────────────────────
✅ Cache channel              can post to -1001234567890
✅ Download provider          yt-dlp
✅ ffmpeg                     available
✅ Admins                     1 configured
──────────────────────────────────────────────────────────────
Ready: inline search will return full tracks.
──────────────────────────────────────────────────────────────
```

Anything marked ❌ comes with the exact fix underneath it.

1. Create a **private channel**.
2. Add your bot as an **administrator** (it needs "Post messages").
3. Get its numeric ID (starts with `-100`) — forward any post from it to
   [@userinfobot](https://t.me/userinfobot).
4. Put it in `CACHE_CHANNEL_ID`.

> The bot must be an **admin** in that channel or it will never receive the
> `channel_post` updates the cache is built from.

---

## Full-track relay (optional)

> ### ⚠️ Read this before enabling
> The relay signs in as a **Telegram user account** (MTProto) to talk to a
> third-party Deezer bot. **This is against Telegram's Terms of Service and the
> account can be limited or banned.** Use a **secondary phone number**, never your
> main account.
>
> It is also fragile by nature: it depends on a bot nobody here controls
> continuing to exist and answer in the same format.
>
> **You can skip the relay entirely** and rely on the yt-dlp fallback instead —
> it needs no phone number and no session string, only `CACHE_CHANNEL_ID`. The
> relay is faster when it has the song; yt-dlp is slower but depends on nobody
> else's bot. With neither provider, inline serves 30-second previews.

1. Get `TG_API_ID` and `TG_API_HASH` from [my.telegram.org](https://my.telegram.org)
   → *API development tools*.
2. Generate a session string (interactive, once):

```bash
docker compose run --rm bot python scripts/gen_session.py
```

3. Paste the result into `TG_SESSION_STRING`, set `RELAY_ENABLED=true`, and set
   `DEEZER_BOT_USERNAME`.
4. `docker compose up -d`

### Choosing a relay bot

`DEEZER_BOT_USERNAME` deliberately ships **empty**. Shipping a default would mean
hard-coding a third-party bot that may be dead, may have changed hands, or may be
malicious — and it would send your requests there silently. Pick one yourself:

- Search Telegram for a Deezer/music downloader bot and confirm it works **manually first**.
- Prefer one with **inline mode** (`@thatbot query` shows results) and set
  `DEEZER_BOT_MODE=inline`. That mode is far more reliable, because Telegram tells
  us exactly which message the result produced.
- **Check whether it needs a command word.** Several bots do. `@DeezLoad2bot`,
  for example, answers `.trk <query>` and returns *nothing* for a bare query —
  which looks identical to "the song is unavailable". Set it as:

  ```
  DEEZER_BOT_INLINE_PREFIX=.trk
  ```

  (with the trailing space). Type `@thatbot ` in Telegram yourself and see what
  it expects before configuring it here.
- If it only answers in a private chat, use `DEEZER_BOT_MODE=chat`. This waits for
  the first audio reply and presses the first button if it asks a question — a
  heuristic that will not fit every bot.

Watch `docker compose logs -f` the first time; the relay logs exactly what it
sent and what came back.

---

## "yt-dlp is blocked on my server"

If the log shows `Sign in to confirm you're not a bot`, YouTube has flagged your
server's IP. This is expected on a VPS, not a bug in the bot:

> **Datacenter IP ranges get the strictest treatment, and no yt-dlp flag fixes
> it.** It needs cookies from a logged-in session, a residential proxy, or both.

The start-up self-test probes YouTube directly and tells you before any user
notices. After five consecutive refusals the bot disables yt-dlp by itself,
rather than filling the log and making the IP look worse.

Three ways out, best first:

### 1. Use the relay (recommended on a VPS)

The relay asks another Telegram bot for the track, so YouTube is never involved
and there is nothing to block. It is also how bots like `@DeezLoad2bot` "have
all the music" — they pull from Deezer, not YouTube.

Set up [the relay](#full-track-relay-optional), and remember
`DEEZER_BOT_INLINE_PREFIX` if that bot needs a command word.

### 2. Give yt-dlp cookies

Export `cookies.txt` (Netscape format) from a browser logged into YouTube, put it
next to `docker-compose.yml` — it is already mounted at `/app/cookies.txt` — and:

```
YTDLP_COOKIES=/app/cookies.txt
```

Use a throwaway Google account: these cookies are credentials, and YouTube may
flag an account used this way. They also expire, so this needs re-doing
periodically.

### 3. Route yt-dlp through a residential proxy

```
YTDLP_PROXY=socks5://user:pass@host:port
```

It must be *residential*. Another datacenter IP gets refused in the same way.

---

## Persian support

Persian is not just a translated UI here, because a translated UI alone would
still be broken. Against the live Deezer API:

```
"محسن یگانه"      →  0 results
"Mohsen Yeganeh"  →  5 results
```

Deezer indexes its catalogue almost entirely with **Latin** metadata. A Persian
speaker typing an artist's name the only way they know how would get an empty panel.

Naive transliteration cannot fix it — Persian is an abjad, so short vowels are not
written: `یگانه` → `yganh`, and Deezer is not fuzzy enough to bridge that
(`mhsn yganh` → 0 results, verified). So the bot ships a **curated alias table** of
~125 popular Persian artists in [`app/services/translit.py`](app/services/translit.py),
plus text normalisation that folds the Arabic/Persian character variants people
actually type (`ي`→`ی`, `ك`→`ک`, ZWNJ, Persian digits).

Alias results are ranked **first**, not merely appended, because Deezer answers
`شجریان` with unrelated *Arabic* tracks rather than with nothing — so a
count-based fallback would never trigger.

**Adding an artist** is one line in `SEARCH_ALIASES`:

```python
"نام هنرمند": "Latin Name",
```

The test suite checks that no two entries disagree, and that every Persian UI
string has an English counterpart.

---

## Configuration

Everything lives in `.env` — see [`.env.example`](.env.example) for the annotated list.

| Variable | Required | Notes |
|---|---|---|
| `BOT_TOKEN` | ✅ | From @BotFather |
| `ADMIN_IDS` | — | Comma-separated. Empty means nobody can open the panel |
| `CACHE_CHANNEL_ID` | — | `-100…`; bot must be admin. Without it, previews only |
| `DEFAULT_LANG` | — | `en` or `fa`; used when the user's Telegram language is neither |
| `RELAY_ENABLED` | — | `false` by default. See the warning above |
| `DEEZER_BOT_INLINE_PREFIX` | — | Command word some relay bots need, e.g. `.trk ` for @DeezLoad2bot |
| `YTDLP_ENABLED` | — | Fallback downloader, on by default |
| `YTDLP_PROXY` | — | Separate proxy for YouTube, which blocks datacenter IPs hard |
| `VERIFY_WITH_SHAZAM` | — | Re-identify downloads before caching them. On by default |
| `RAPIDAPI_KEY` | — | Optional Shazam fallback if the free path fails |
| `TG_PROXY` | — | Proxy for **all** Telegram traffic, if it is blocked from your server |
| `SEARCH_LIMIT` | — | Results per page, clamped to Telegram's max of 50 |

Deezer and Shazam separately honour the standard `HTTPS_PROXY` / `HTTP_PROXY`
environment variables.

---

## Operations

```bash
docker compose logs -f
```

```bash
docker compose restart
```

```bash
docker compose up -d --build
```

**Backups.** Everything that matters is one SQLite file, held in the named
volume `botdata`:

```bash
docker compose cp bot:/app/data/bot.sqlite3 ./backup-$(date +%F).sqlite3
```

> The data directory is a **named volume**, not a bind mount, and deliberately
> so: the container runs as non-root `botuser` (uid 10001), and a bind mount
> would hand it a host directory owned by root, so SQLite could not create its
> file (`unable to open database file`). Docker seeds a named volume from the
> image with ownership intact, so it just works.
>
> If you would rather have the file on the host, swap the volume line in
> `docker-compose.yml` for `- ./data:/app/data` and run once:
> `mkdir -p data && sudo chown -R 10001:10001 data`.

`docker compose down` keeps the volume; **`docker compose down -v` deletes it**,
along with every user and cached track.

Do **not** delete the cache channel — the stored `file_id`s point at it.

**Seeding the cache.** A fresh bot is empty, so the first person to search any
artist gets nothing. As an admin:

```
/fill Mohsen Yeganeh
```

queues that artist's catalogue immediately; bare `/fill` warms the global charts.
Watch progress in **/admin → Statistics**, which shows `cached · queued ·
rejected · failed`.

---

## Troubleshooting

| Symptom | Cause |
|---|---|
| Inline search does nothing | `/setinline` was never run in @BotFather |
| `Telegram rejected BOT_TOKEN as unauthorized` | Wrong or revoked token |
| `Could not reach api.telegram.org` | Server can't reach Telegram — set `TG_PROXY` |
| Full tracks never arrive | Bot is not **admin** in the cache channel, so no `channel_post` arrives. Logs show `no waiter; ignored` or a relay timeout |
| Recognition always fails | ffmpeg missing — the Docker image includes it; a bare-metal run needs it installed |
| `unable to open database file` | The data directory isn't writable by uid 10001. Use the named volume (default), or `sudo chown -R 10001:10001 data` if you switched to a bind mount |
| Inline panel is empty | Read the start-up self-test in the logs — it names the missing piece. Most often `CACHE_CHANNEL_ID` is unset |
| Inline empty but self-test is all ✅ | Nothing cached *for that query* yet. Wait ~30s and search again, or `/fill <artist>` to queue it now |
| Relay always returns nothing | The bot probably needs a command word — set `DEEZER_BOT_INLINE_PREFIX` (e.g. `.trk `) |
| Tracks fetched but never cached | They're failing verification. The log gives the reason per track (`duration_mismatch`, `wrong_track`); loosen `VERIFY_DURATION_TOLERANCE` or set `VERIFY_WITH_SHAZAM=false` if it is too strict |
| `Sign in to confirm you're not a bot` | YouTube flagged your server's IP. See ["yt-dlp is blocked on my server"](#yt-dlp-is-blocked-on-my-server) — the relay is the reliable fix on a VPS |
| yt-dlp disabled itself | Five consecutive refusals. Fix cookies/proxy and restart, or switch to the relay |
| Bot doesn't send a file in PM | Working as intended — inline is the only delivery path |
| Admin button not showing | Your ID is not in `ADMIN_IDS`, or you edited `.env` without restarting |
| Persian artist finds nothing | Not in the alias table yet — add it (see above) |

---

## Architecture

```
app/
├── __main__.py          entry point, long polling, DI wiring
├── config.py            typed .env parsing
├── db/                  SQLite (WAL) — engine, schema, repository
├── i18n/                en.py / fa.py string tables + t()
├── middlewares/         identity+locale, throttle, force-join
├── services/
│   ├── deezer.py        Deezer API client (rate-limited)
│   ├── catalog.py       search policy + Persian fallback + TTL cache
│   ├── translit.py      Persian normalisation and alias table
│   ├── shazam.py        shazamio, with RapidAPI fallback
│   ├── audio.py         ffmpeg transcoding
│   ├── relay.py         Telethon userbot (provider 1)
│   ├── ytdlp.py         YouTube fallback + Deezer tagging (provider 2)
│   ├── verify.py        duration + Shazam checks before caching
│   ├── prefetch.py      background queue and the provider chain
│   └── ingest.py        userbot → Bot API hand-off
├── handlers/            start, inline, recognize, join, errors, admin/
└── keyboards/, views.py, filters.py
```

**Design notes worth knowing:**

- **Long polling, not webhooks** — no domain, TLS certificate, open port or
  reverse proxy on the server.
- **The relay hand-off is race-free.** A `channel_post` can reach the bot *before*
  the Telethon call that produced it returns, so the waiter is opened **before**
  the relay is triggered, and relay jobs are serialised so an early post is still
  attributable. See [`ingest.py`](app/services/ingest.py).
- **Everything degrades.** No relay → previews. Relay times out → preview.
  Stale `file_id` → re-fetch. Deezer down → empty results, not a crash.
  Force-join check failing → fails **open**, because locking every user out over a
  misconfigured channel is worse than letting a non-member through.
- **`InlineQueryResultAudio` has no thumbnail field**, so cover art goes in the
  track card rather than the inline row. Previews report `audio_duration=30`, not
  the full track length — otherwise Telegram draws a 4-minute scrubber over a
  30-second file.

### Dependency notes

Pins in `requirements.txt` are deliberate. The image installs with **no C or Rust
compilation**: `shazamio-core` ships a `cp312` `manylinux_2_28` wheel and bookworm's
glibc 2.36 satisfies it, so no Rust toolchain is ever fetched. `pydantic 2.13.4`
and `aiofiles 23.2.1` are the versions that satisfy aiogram and shazamio
simultaneously — bumping either can make the resolve fail.

One dependency, `pyaes` (via Telethon), is published as a source distribution
only. It is pure Python and builds in about a second; `setuptools`/`wheel` are
pre-installed in the image so pip does not have to fetch them separately.

### Tests

```bash
pip install -r requirements.txt pytest pytest-asyncio && pytest -q
```

236 tests covering i18n parity, Persian aliasing, inline result construction
(cached-only vs preview fallback, the 50-result cap, duration correctness), the
prefetch queue (dedupe, bounding, give-up-after-N-failures, worker survival,
provider fallback), verification (both gates, plus the cases where it must
*not* reject), the database layer, config parsing, and the relay hand-off race.

`tests/test_dispatch.py` is the one worth knowing about: it feeds synthetic
Updates through the **real** Dispatcher with Telegram mocked out, which is the
only way to catch a handler asking for a dependency nobody injects, or a router
ordered so a catch-all swallows a command. It caught a real bug during
development -- outer middlewares receive an `Update`, not the inner `Message`,
so the ban notice, the force-join prompt and the inline throttle-skip were all
silently dead code.

---
---

# 📖 راهنمای فارسی

رباتی برای تلگرام با **جستجوی این‌لاین**، **تشخیص آهنگ با شزم** و رابط کاربری
کامل **فارسی و انگلیسی**.

## امکانات

| قابلیت | توضیح |
|---|---|
| 🔎 **جستجوی این‌لاین** | در **هر چتی** بنویسید `@نام‌ربات نام آهنگ` و بدون خروج از گفتگو آهنگ بفرستید |
| 🎧 **تشخیص آهنگ** | یک ویس، فایل صوتی یا ویدیو بفرستید تا نام آهنگ و خواننده را به صورت متن بگوید |
| 🌐 **دو زبانه** | فارسی و انگلیسی، با امکان تغییر در هر لحظه |
| ⬇️ **فقط آهنگ کامل** | هر نتیجهٔ این‌لاین یک فایل کامل است، نه پیش‌نمایش |
| 🚫 **بدون ارسال فایل در پیوی** | ربات هرگز در چت خصوصی فایل نمی‌فرستد؛ تنها راه تحویل، این‌لاین است |
| 🛠 **پنل مدیریت** | آمار، پیام همگانی، مدیریت کاربران و کانال‌های عضویت اجباری |

## راه‌اندازی سریع

```bash
cp .env.example .env
```

مقدار `BOT_TOKEN` و `ADMIN_IDS` را پر کنید، سپس:

```bash
docker compose up -d --build
```

## مراحل ضروری

1. **ساخت ربات:** در [@BotFather](https://t.me/BotFather) دستور `/newbot` را بزنید و توکن را در `BOT_TOKEN` بگذارید.
2. **فعال‌سازی این‌لاین:** دستور **`/setinline`** را بزنید و ربات را انتخاب کنید.

   > ⚠️ **تا زمانی که `/setinline` را نزنید، جستجوی این‌لاین کار نمی‌کند.** این رایج‌ترین دلیل این است که «ربات در چت کار می‌کند ولی با @ چیزی نشان نمی‌دهد».

3. **آیدی مدیر:** آیدی عددی خود را از [@userinfobot](https://t.me/userinfobot) بگیرید و در `ADMIN_IDS` بگذارید. دکمهٔ «🛠 پنل مدیریت» فقط برای همین آیدی‌ها نمایش داده می‌شود.
4. **کانال کش:** یک کانال **خصوصی** بسازید، ربات را در آن **ادمین** کنید، و آیدی عددی آن (که با `-100` شروع می‌شود) را در `CACHE_CHANNEL_ID` بگذارید.

   > اگر ربات در کانال ادمین نباشد، آهنگ‌های کامل هرگز ذخیره نمی‌شوند.

## دربارهٔ دریافت آهنگ کامل

> ⚠️ **مهم:** برای گرفتن آهنگ کامل، ربات باید با یک **اکانت کاربری تلگرام**
> وارد شود. این کار **خلاف قوانین تلگرام است و ممکن است باعث محدود یا مسدود شدن
> آن اکانت شود.** حتماً از یک **شمارهٔ دوم** استفاده کنید، نه شمارهٔ اصلی خودتان.
>
> **این بخش اختیاری است.** yt-dlp به‌صورت پیش‌فرض روشن است و به شماره تلفن
> نیاز ندارد، پس فقط با `CACHE_CHANNEL_ID` هم آهنگ کامل می‌گیرید. ریلی یک
> پروایدر اضافه است که وقتی آهنگ را داشته باشد سریع‌تر جواب می‌دهد.

> ⚠️ **مهم:** بدون `CACHE_CHANNEL_ID` ربات **هیچی** برنمی‌گرداند. ربات موقع
> بالا آمدن خودش این را تست می‌کند و چک‌لیست چاپ می‌کند — بعد از اولین اجرا
> حتماً `docker compose logs --tail 40` را ببینید.

> **پر کردن اولیهٔ کش:** ربات تازه خالی است. با دستور `/fill محسن یگانه`
> (به‌عنوان ادمین) کل آثار آن خواننده را همان لحظه در صف بگذارید.

> **چطور کار می‌کند:** این‌لاین باید در چند ثانیه جواب بدهد ولی گرفتن آهنگ کامل
> ده‌ها ثانیه طول می‌کشد. پس این‌لاین فقط آهنگ‌هایی را نشان می‌دهد که از قبل کش
> شده‌اند، و بقیه را به صف پس‌زمینه می‌سپارد. چند ثانیه بعد که دوباره جستجو کنید،
> آنجا هستند. یعنی ربات هرچه بیشتر استفاده شود بهتر می‌شود.

> **اگر ربات ریلی پیشوند بخواهد:** بعضی ربات‌ها بدون کلمهٔ دستور هیچ نتیجه‌ای
> برنمی‌گردانند. مثلاً `@DeezLoad2bot` به `.trk <عبارت>` جواب می‌دهد و برای
> عبارت خالی هیچی برنمی‌گرداند — که دقیقاً شبیه «آهنگ موجود نیست» به نظر می‌رسد.
> در این حالت `DEEZER_BOT_INLINE_PREFIX=.trk ` را تنظیم کنید (با فاصلهٔ آخر).

> **ربات دوم (yt-dlp):** اگر ربات ریلی آهنگ را نداشته باشد، ربات خودش از یوتیوب
> دانلود می‌کند. اطلاعات آهنگ و کاور از دیزر نوشته می‌شود نه از یوتیوب — چون
> تصویر بندانگشتی در این‌لاین از کاور داخل خود فایل می‌آید.

> ⚠️ **اگر در لاگ دیدید `Sign in to confirm you're not a bot`:** یوتیوب آی‌پی
> سرور شما را بلاک کرده. این روی سرورهای مجازی طبیعی است و هیچ تنظیمی در yt-dlp
> آن را حل نمی‌کند. سه راه دارید، به ترتیب اولویت:
>
> ۱. **از ریلی استفاده کنید** — بهترین راه روی سرور. اصلاً سراغ یوتیوب نمی‌رود.
>    ربات‌هایی مثل `@DeezLoad2bot` هم دقیقاً به همین دلیل «همهٔ آهنگ‌ها را دارند»:
>    از دیزر می‌گیرند نه یوتیوب.
> ۲. **کوکی بدهید** — فایل `cookies.txt` را از مرورگری که به یوتیوب لاگین است
>    بگیرید، کنار `docker-compose.yml` بگذارید و `YTDLP_COOKIES=/app/cookies.txt`
>    را تنظیم کنید. از یک اکانت گوگل یک‌بارمصرف استفاده کنید.
> ۳. **پروکسی خانگی** — `YTDLP_PROXY=socks5://...` . حتماً باید residential باشد؛
>    یک آی‌پی دیتاسنتر دیگر هم بلاک می‌شود.

> **بررسی صحت:** هر فایل قبل از ذخیره شدن بررسی می‌شود: اول مدت‌زمان با عدد دیزر
> مقایسه می‌شود، بعد خود فایل شزم می‌شود تا مطمئن شویم همان آهنگ است. چون کش
> دائمی است، یک فایل اشتباه برای همیشه به همهٔ کاربران بعدی داده می‌شود.

برای فعال‌سازی، `TG_API_ID` و `TG_API_HASH` را از [my.telegram.org](https://my.telegram.org) بگیرید و اجرا کنید:

```bash
docker compose run --rm bot python scripts/gen_session.py
```

سپس رشتهٔ خروجی را در `TG_SESSION_STRING` بگذارید، `RELAY_ENABLED=true` کنید و
نام ربات دیزر را در `DEEZER_BOT_USERNAME` بنویسید.

> `DEEZER_BOT_USERNAME` به‌صورت پیش‌فرض خالی است. عمداً هیچ رباتی پیش‌فرض قرار
> داده نشده — چون آن ربات ممکن است از کار افتاده یا غیرقابل‌اعتماد باشد. خودتان
> یکی را انتخاب و اول دستی امتحان کنید.

## نکتهٔ مهم دربارهٔ جستجوی فارسی

دیزر کاتالوگ خود را تقریباً همیشه با حروف **لاتین** ثبت کرده است:

```
«محسن یگانه»      ←  ۰ نتیجه
«Mohsen Yeganeh»  ←  ۵ نتیجه
```

به همین دلیل این ربات یک **جدول معادل‌های فارسی به لاتین** برای حدود ۱۲۵ خوانندهٔ
محبوب ایرانی دارد، به‌همراه یکسان‌سازی حروف عربی/فارسی (`ي`←`ی`، `ك`←`ک`)، حذف
نیم‌فاصله و تبدیل اعداد فارسی.

برای افزودن خواننده‌ای جدید، یک خط به `SEARCH_ALIASES` در فایل
[`app/services/translit.py`](app/services/translit.py) اضافه کنید:

```python
"نام هنرمند": "Latin Name",
```

## رفع اشکال

| مشکل | علت |
|---|---|
| جستجوی این‌لاین کار نمی‌کند | دستور `/setinline` در BotFather زده نشده |
| خطای Unauthorized | توکن اشتباه است |
| به تلگرام وصل نمی‌شود | سرور به تلگرام دسترسی ندارد — `TG_PROXY` را تنظیم کنید |
| آهنگ کامل نمی‌آید | ربات در کانال کش ادمین نیست |
| تشخیص آهنگ کار نمی‌کند | ffmpeg نصب نیست (در ایمیج داکر هست) |
| خطای `unable to open database file` | پوشهٔ داده برای کاربر uid 10001 قابل نوشتن نیست — از ولوم پیش‌فرض استفاده کنید |
| پنل این‌لاین خالی است | لاگ راه‌اندازی را بخوانید — خودش می‌گوید کدام قسمت کم است. معمولاً `CACHE_CHANNEL_ID` تنظیم نشده |
| همه‌چیز ✅ ولی باز خالی است | هنوز برای آن جستجو چیزی کش نشده. ۳۰ ثانیه صبر کنید و دوباره جستجو کنید، یا با `/fill <خواننده>` همان لحظه صف کنید |
| در پیوی فایل نمی‌فرستد | درست کار می‌کند — تحویل فقط از راه این‌لاین است |
| دکمهٔ مدیریت نمایش داده نمی‌شود | آیدی شما در `ADMIN_IDS` نیست، یا بعد از ویرایش `.env` ربات ری‌استارت نشده |

## پشتیبان‌گیری

تمام اطلاعات در یک فایل SQLite است:

```bash
docker compose cp bot:/app/data/bot.sqlite3 ./backup.sqlite3
```

> اطلاعات در یک ولوم با نام `botdata` نگهداری می‌شود (نه پوشهٔ روی هاست). دلیلش
> این است که کانتینر با کاربر غیر روت اجرا می‌شود و اگر پوشهٔ هاست را مستقیم وصل
> کنیم، مالکیت آن root می‌شود و ربات نمی‌تواند فایل دیتابیس را بسازد.
>
> دستور `docker compose down -v` ولوم را **پاک می‌کند** و همهٔ کاربران و
> آهنگ‌های ذخیره‌شده از بین می‌روند. برای توقف ساده از `docker compose down`
> استفاده کنید.

کانال کش را حذف نکنید — شناسه‌های فایل‌های ذخیره‌شده به آن اشاره می‌کنند.
