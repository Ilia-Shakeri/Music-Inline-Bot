"""Persian (فارسی) strings.

Must define exactly the same keys as `en.py` -- tests/test_i18n.py enforces it.
Keep sections in the same order as en.py so the two files diff cleanly.

Note on formatting: Telegram renders these RTL automatically. Latin song titles
and usernames injected into these sentences are wrapped in bidi isolates by
`app.i18n.isolate()` at the call site, which is why you will not see any manual
direction marks here.
"""

STRINGS: dict[str, str] = {
    # -- generic ------------------------------------------------------------
    "common.error": "⚠️ مشکلی پیش آمد. لطفاً دوباره تلاش کنید.",
    "common.cancelled": "لغو شد.",
    # -- buttons ------------------------------------------------------------
    "btn.inline_search": "🔎 جستجوی موزیک در چت‌ها",
    "btn.language": "🌐 زبان",
    "btn.help": "❓ راهنما",
    "btn.admin": "🛠 پنل مدیریت",
    "btn.full_track": "⬇️ دریافت آهنگ کامل",
    "btn.back": "◀️ بازگشت",
    "btn.cancel": "✖️ انصراف",
    "btn.confirm": "✅ تأیید",
    "btn.joined": "✅ عضو شدم",
    # -- start / help -------------------------------------------------------
    "start.choose_lang": "Please choose your language:\n\nلطفاً زبان خود را انتخاب کنید:",
    "start.lang_set": "✅ زبان روی فارسی تنظیم شد.",
    "start.greeting": (
        "👋 سلام {name}!\n\n"
        "من یک ربات موزیک هستم و می‌توانم:\n"
        "🔎 میان میلیون‌ها آهنگ جستجو کنم — کافی است نام آهنگ را بنویسید\n"
        "🎧 آهنگ در حال پخش را تشخیص دهم — یک ویس یا فایل صوتی بفرستید\n"
        "⚡️ در <b>هر چتی</b> کار کنم — بنویسید <code>@{bot} نام آهنگ</code>\n\n"
        "همین حالا امتحان کنید: نام یک خواننده یا آهنگ را بفرستید."
    ),
    "help.text": (
        "<b>راهنمای استفاده</b>\n\n"
        "<b>۱. جستجو</b>\n"
        "نام آهنگ یا خواننده را بفرستید تا نتایج را نشان دهم.\n\n"
        "<b>۲. جستجوی این‌لاین — در هر چتی</b>\n"
        "در <i>هر</i> چتی بنویسید <code>@{bot} </code> و سپس نام آهنگ؛ "
        "بعد روی نتیجهٔ دلخواه بزنید تا ارسال شود. اصلاً لازم نیست به این چت بیایید.\n\n"
        "<b>۳. تشخیص آهنگ (شزم)</b>\n"
        "یک ویس، فایل صوتی یا ویدیو بفرستید تا بگویم چه آهنگی در حال پخش است. "
        "حدود ۵ تا ۱۵ ثانیه صدای واضح بهترین نتیجه را می‌دهد.\n\n"
        "<b>۴. زبان</b>\n"
        "با دستور /language می‌توانید بین فارسی و انگلیسی جابه‌جا شوید.\n\n"
        "دستورها: /start /help /language"
    ),
    # -- search -------------------------------------------------------------
    "search.searching": "🔎 در حال جستجوی «{query}»…",
    "search.no_results": (
        "😔 چیزی برای «{query}» پیدا نشد.\n\nاملای آن را بررسی کنید یا فقط نام خواننده را بنویسید."
    ),
    "search.results_header": "🎵 نتایج برای «{query}»:",
    "search.too_short": "برای جستجو حداقل ۲ حرف بفرستید.",
    "search.failed": "⚠️ سرویس موزیک پاسخ نمی‌دهد. لطفاً کمی بعد دوباره تلاش کنید.",
    # -- track card ---------------------------------------------------------
    "track.card": (
        "🎵 <b>{title}</b>\n"
        "👤 {artist}\n"
        "💿 {album}\n"
        "⏱ {duration}"
    ),
    "track.preview_note": "▶️ این یک پیش‌نمایش ۳۰ ثانیه‌ای است.",
    "track.full_note": "✅ آهنگ کامل.",
    # -- inline -------------------------------------------------------------
    "inline.switch_pm": "⚙️ تنظیمات و آهنگ کامل",
    "inline.chart_hint": "🔥 پرطرفدارترین‌ها — یا برای جستجو تایپ کنید",
    "inline.preview_caption": "🎧 {title} — {artist}  (پیش‌نمایش ۳۰ ثانیه‌ای)\nاز @{bot}",
    "inline.full_caption": "🎧 {title} — {artist}\nاز @{bot}",
    # -- recognise (Shazam) -------------------------------------------------
    "recognize.identifying": "🔎 در حال تشخیص آهنگ…",
    "recognize.found": "✨ پیدایش کردم!",
    "recognize.not_found": (
        "😔 نتوانستم این آهنگ را تشخیص دهم.\n\n"
        "نکته: ۵ تا ۱۵ ثانیه از <i>خودِ موسیقی</i> را تا حد ممکن واضح بفرستید، "
        "بدون صدای زمینه یا صحبت."
    ),
    "recognize.too_large": "این فایل خیلی بزرگ است. لطفاً بخش کوتاه‌تری بفرستید (کمتر از {mb} مگابایت).",
    "recognize.failed": "⚠️ سرویس تشخیص آهنگ در دسترس نیست. کمی بعد دوباره تلاش کنید.",
    "recognize.unsupported": "لطفاً یک ویس، فایل صوتی یا ویدیو بفرستید.",
    # -- full track / relay -------------------------------------------------
    "download.preparing": "⏳ در حال گرفتن آهنگ کامل… ممکن است تا یک دقیقه طول بکشد.",
    "download.disabled": (
        "ℹ️ دریافت آهنگ کامل روی این ربات فعال نیست.\n"
        "همچنان می‌توانید پیش‌نمایش ۳۰ ثانیه‌ای بالا را گوش دهید."
    ),
    "download.timeout": (
        "⌛️ گرفتن آهنگ کامل خیلی طول کشید. لطفاً بعداً دوباره تلاش کنید — "
        "پیش‌نمایش ۳۰ ثانیه‌ای بالا همچنان کار می‌کند."
    ),
    "download.failed": (
        "😔 نتوانستم آهنگ کامل این ترک را بگیرم. "
        "پیش‌نمایش بالا همچنان در دسترس است."
    ),
    "download.too_large": "حجم این آهنگ برای ارسال بیش از حد است ({mb} مگابایت).",
    # -- moderation ---------------------------------------------------------
    "ban.blocked": "🚫 دسترسی شما به این ربات مسدود شده است.",
    "force_join.message": (
        "🔒 برای استفاده از ربات، لطفاً ابتدا در کانال{plural} ما عضو شوید:"
    ),
    "force_join.still_missing": "❗️ هنوز در همهٔ کانال‌ها عضو نشده‌اید.",
    "force_join.ok": "✅ ممنون! حالا می‌توانید از ربات استفاده کنید.",
    # -- admin: panel -------------------------------------------------------
    "admin.panel.title": "🛠 <b>پنل مدیریت</b>\n\nیک گزینه را انتخاب کنید:",
    "admin.btn.stats": "📊 آمار",
    "admin.btn.broadcast": "📢 پیام همگانی",
    "admin.btn.users": "👤 کاربران",
    "admin.btn.channels": "🔒 کانال‌های عضویت اجباری",
    # -- admin: stats -------------------------------------------------------
    "admin.stats.title": "📊 <b>آمار</b>",
    "admin.stats.body": (
        "👥 <b>کاربران</b>\n"
        "کل: <b>{users_total}</b>\n"
        "جدید امروز: <b>{users_today}</b> · این هفته: <b>{users_week}</b>\n"
        "فعال امروز: <b>{users_active_today}</b>\n"
        "مسدودشده: <b>{users_banned}</b> · ربات را بلاک کرده‌اند: <b>{users_blocked}</b>\n\n"
        "📈 <b>فعالیت</b>\n"
        "جستجوی این‌لاین: <b>{inline}</b>\n"
        "جستجو در چت: <b>{search}</b>\n"
        "تشخیص آهنگ: <b>{recognize}</b>\n"
        "دریافت آهنگ کامل: <b>{download}</b>\n\n"
        "💾 آهنگ‌های ذخیره‌شده: <b>{cached_tracks}</b>\n"
        "🌐 زبان‌ها: {langs}\n\n"
        "🔥 <b>پرجستجوترین‌ها</b>\n{top_queries}"
    ),
    "admin.stats.no_queries": "<i>(هنوز چیزی نیست)</i>",
    # -- admin: broadcast ---------------------------------------------------
    "admin.broadcast.ask": (
        "📢 پیامی که می‌خواهید همگانی بفرستید را ارسال کنید.\n\n"
        "هر نوعی قابل قبول است — متن، عکس، صوت، ویدیو. پیام دقیقاً همان‌طور که "
        "می‌فرستید برای کاربران کپی می‌شود (بدون برچسب «فوروارد شده»).\n\n"
        "برای لغو /cancel را بفرستید."
    ),
    "admin.broadcast.choose_audience": "برای چه کسانی ارسال شود؟",
    "admin.broadcast.audience_all": "🌍 همه ({n})",
    "admin.broadcast.audience_en": "🇬🇧 فقط انگلیسی‌زبان‌ها ({n})",
    "admin.broadcast.audience_fa": "🇮🇷 فقط فارسی‌زبان‌ها ({n})",
    "admin.broadcast.confirm": (
        "پیام بالا برای <b>{n}</b> کاربر ارسال می‌شود.\n\nادامه می‌دهید؟"
    ),
    "admin.broadcast.started": "📤 در حال ارسال به {n} کاربر…",
    "admin.broadcast.progress": (
        "📤 در حال ارسال…\n\n"
        "ارسال‌شده: <b>{sent}</b> / {total}\n"
        "ناموفق: <b>{failed}</b>"
    ),
    "admin.broadcast.done": (
        "✅ <b>ارسال همگانی پایان یافت</b>\n\n"
        "تحویل‌شده: <b>{sent}</b>\n"
        "ناموفق / بلاک‌شده: <b>{failed}</b>\n"
        "مدت زمان: {seconds} ثانیه"
    ),
    "admin.broadcast.empty": "هیچ کاربری با این مشخصات وجود ندارد.",
    # -- admin: users -------------------------------------------------------
    "admin.users.ask_id": (
        "👤 آیدی عددی کاربر مورد نظر را بفرستید.\n\nبرای لغو /cancel را بفرستید."
    ),
    "admin.users.bad_id": "این یک آیدی عددی معتبر به نظر نمی‌رسد.",
    "admin.users.not_found": "کاربری با آیدی <code>{id}</code> از این ربات استفاده نکرده است.",
    "admin.users.card": (
        "👤 <b>کاربر</b>\n\n"
        "آیدی: <code>{id}</code>\n"
        "نام: {name}\n"
        "نام کاربری: {username}\n"
        "زبان: {lang}\n"
        "تاریخ عضویت: {joined}\n"
        "آخرین بازدید: {last_seen}\n"
        "وضعیت: {status}"
    ),
    "admin.users.status_ok": "✅ فعال",
    "admin.users.status_banned": "🚫 مسدود",
    "admin.users.status_blocked": "🔇 ربات را بلاک کرده",
    "admin.users.btn_ban": "🚫 مسدود کردن",
    "admin.users.btn_unban": "✅ رفع مسدودیت",
    "admin.users.banned": "🚫 کاربر <code>{id}</code> مسدود شد.",
    "admin.users.unbanned": "✅ مسدودیت کاربر <code>{id}</code> برداشته شد.",
    "admin.users.cannot_ban_admin": "نمی‌توانید یک مدیر را مسدود کنید.",
    # -- admin: force-join channels ----------------------------------------
    "admin.channels.title": (
        "🔒 <b>کانال‌های عضویت اجباری</b>\n\n"
        "کاربران باید پیش از استفاده از ربات در این کانال‌ها عضو شوند."
    ),
    "admin.channels.empty": "<i>هیچ کانالی تنظیم نشده — ربات برای همه باز است.</i>",
    "admin.channels.btn_add": "➕ افزودن کانال",
    "admin.channels.ask": (
        "کانال را به صورت <code>@username</code> بفرستید، یا یک پست از آن را فوروارد کنید.\n\n"
        "⚠️ ربات باید در آن کانال <b>ادمین</b> باشد، وگرنه نمی‌تواند عضویت را بررسی کند.\n\n"
        "برای لغو /cancel را بفرستید."
    ),
    "admin.channels.added": "✅ <b>{title}</b> اضافه شد.",
    "admin.channels.removed": "🗑 <b>{title}</b> حذف شد.",
    "admin.channels.not_admin": (
        "⚠️ من در <b>{title}</b> ادمین نیستم و نمی‌توانم عضویت را بررسی کنم. "
        "لطفاً مرا آنجا ادمین کنید و دوباره تلاش کنید."
    ),
    "admin.channels.bad": "نتوانستم این کانال را پیدا کنم. @username بفرستید یا پستی از آن را فوروارد کنید.",
    # -- startup warnings ---------------------------------------------------
}
