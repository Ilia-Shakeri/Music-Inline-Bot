"""Persian query normalisation and Persian -> Latin artist aliasing.

Why this module exists
----------------------
Deezer's catalogue is indexed almost entirely with *Latin* metadata.  Measured
against the live API:

    "محسن یگانه"      -> 0 results
    "Mohsen Yeganeh"  -> 5 results

Some Persian artists do carry Persian-script metadata (گوگوش, شادمهر عقیلی
resolve fine), but most do not, so a Persian-speaking user typing an artist's
name the only way they know how gets an empty panel.

Naive romanisation cannot fix this.  Persian is an abjad -- short vowels are not
written -- so "یگانه" transliterates to "yganh", and Deezer's matching is not
fuzzy enough to bridge that (verified: "mhsn yganh" -> 0 results, while
"Yeganeh" -> results).  The only thing that actually works is a curated alias
table, which is what this module is.

`SEARCH_ALIASES` therefore trades completeness for correctness: it covers the
artists people actually search for, and unknown Persian queries simply fall
through to the raw Deezer search (which sometimes works).
"""

from __future__ import annotations

import re

# --- character normalisation -------------------------------------------------

#: Arabic codepoints that Persian keyboards and copy-pasted text mix in freely.
#: Deezer, Shazam and our own alias keys must all see one canonical form.
_CHAR_MAP = {
    "ي": "ی",  # ARABIC YEH        -> FARSI YEH
    "ى": "ی",  # ALEF MAKSURA      -> FARSI YEH
    "ك": "ک",  # ARABIC KAF        -> KEHEH
    "ة": "ه",  # TEH MARBUTA       -> HEH
    "أ": "ا",  # ALEF WITH HAMZA ABOVE -> ALEF
    "إ": "ا",  # ALEF WITH HAMZA BELOW -> ALEF
    "آ": "ا",  # ALEF WITH MADDA       -> ALEF
    "ؤ": "و",  # WAW WITH HAMZA        -> WAW
    "ئ": "ی",  # YEH WITH HAMZA        -> FARSI YEH
    "ۀ": "ه",  # HEH WITH YEH ABOVE    -> HEH
}

#: Zero-width non-joiner, zero-width joiner, tatweel, and the Arabic harakat
#: (short-vowel diacritics). All are invisible or decorative and must not affect
#: matching -- "می‌خواهم" and "میخواهم" are the same query to a user.
_STRIP_RE = re.compile(r"[​‌‍‎‏ـً-ْٰ]")

#: Persian (۰-۹) and Arabic-Indic (٠-٩) digits -> ASCII.
_DIGIT_MAP = {ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")}
_DIGIT_MAP.update({ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")})

_WS_RE = re.compile(r"\s+")

#: Any Arabic-block codepoint, i.e. "this query is written in Persian script".
_PERSIAN_RE = re.compile(r"[؀-ۿݐ-ݿﭐ-﷿ﹰ-﻿]")


def is_persian(text: str) -> bool:
    """True if the text contains Persian/Arabic script."""
    return bool(_PERSIAN_RE.search(text))


def normalize(text: str) -> str:
    """Canonicalise Persian text for matching: unify codepoints, drop invisibles."""
    if not text:
        return ""
    text = text.translate(_DIGIT_MAP)
    text = "".join(_CHAR_MAP.get(ch, ch) for ch in text)
    text = _STRIP_RE.sub("", text)
    return _WS_RE.sub(" ", text).strip()


# --- curated Persian -> Latin artist aliases ---------------------------------
# Keys MUST be written in already-normalised form (FARSI YEH ی, KEHEH
# ک, no ZWNJ) -- `_ALIASES` is rebuilt through normalize() at import time
# anyway, so a stray Arabic yeh here is corrected rather than silently dead.

SEARCH_ALIASES: dict[str, str] = {
    # --- pop, contemporary ---
    "محسن یگانه": "Mohsen Yeganeh",
    "محسن چاوشی": "Mohsen Chavoshi",
    "چاوشی": "Mohsen Chavoshi",
    "سیروان خسروی": "Sirvan Khosravi",
    "سیروان": "Sirvan Khosravi",
    "شادمهر عقیلی": "Shadmehr Aghili",
    "شادمهر": "Shadmehr Aghili",
    "رضا صادقی": "Reza Sadeghi",
    "علی لهراسبی": "Ali Lohrasbi",
    "فرزاد فرزین": "Farzad Farzin",
    "بنیامین بهادری": "Benyamin Bahadori",
    "بنیامین": "Benyamin Bahadori",
    "مرتضی پاشایی": "Morteza Pashaei",
    "بابک جهانبخش": "Babak Jahanbakhsh",
    "احسان خواجه امیری": "Ehsan Khajeh Amiri",
    "خواجه امیری": "Ehsan Khajeh Amiri",
    "امید حاجیلی": "Omid Hajili",
    "مانی رهنما": "Mani Rahnama",
    "خشایار اعتمادی": "Khashayar Etemadi",
    "مازیار فلاحی": "Maziar Fallahi",
    "امیرعباس گلاب": "Amirabbas Golab",
    "امیر عباس گلاب": "Amirabbas Golab",
    "حامد همایون": "Hamed Homayoun",
    "سینا شعبانخانی": "Sina Shabankhani",
    "ماکان بند": "Macan Band",
    "علی یاسینی": "Ali Yasini",
    "شهاب مظفری": "Shahab Mozaffari",
    "رضا بهرام": "Reza Bahram",
    "علیرضا طلیسچی": "Alireza Talischi",
    "محسن ابراهیم زاده": "Mohsen Ebrahimzadeh",
    "پویا بیاتی": "Pouya Bayati",
    "زانیار خسروی": "Zanyar Khosravi",
    "سامان جلیلی": "Saman Jalili",
    "گرشا رضایی": "Garsha Rezaei",
    "محمد علیزاده": "Mohammad Alizadeh",
    "فرزاد فرخ": "Farzad Farokh",
    "آرون افشار": "Aron Afshar",
    "بهنام بانی": "Behnam Bani",
    "سیامک عباسی": "Siamak Abbasi",
    "روزبه بمانی": "Roozbeh Bemani",
    "مهدی احمدوند": "Mehdi Ahmadvand",
    "میثم ابراهیمی": "Meysam Ebrahimi",
    "امین حبیبی": "Amin Habibi",
    "حسین توکلی": "Hossein Tavakoli",
    "شهرام شکوهی": "Shahram Shokoohi",
    "نیما مسیحا": "Nima Masiha",
    "مهدی یراحی": "Mehdi Yarrahi",
    "رضا یزدانی": "Reza Yazdani",
    "کاوه یغمایی": "Kaveh Yaghmaei",
    "ایوان بند": "Evan Band",
    "امو بند": "Emo Band",
    "گروه سون": "7 Band",
    "سون": "7 Band",
    "راغب": "Ragheb",
    "علی اصحابی": "Ali Ashabi",
    "محسن لرستانی": "Mohsen Lorestani",
    "امید جهان": "Omid Jahan",
    "علی زند وکیلی": "Ali Zand Vakili",
    "سعید شهروز": "Saeed Shahrouz",
    # --- classic / legends ---
    "گوگوش": "Googoosh",
    "ابی": "Ebi",
    "داریوش": "Dariush",
    "معین": "Moein",
    "ستار": "Sattar",
    "هایده": "Hayedeh",
    "مهستی": "Mahasti",
    "حمیرا": "Homeyra",
    "ویگن": "Vigen",
    "عارف": "Aref",
    "ایرج": "Iraj",
    "شهرام شب پره": "Shahram Shabpareh",
    "لیلا فروهر": "Leila Forouhar",
    "سیاوش قمیشی": "Siavash Ghomayshi",
    "فرامرز اصلانی": "Faramarz Aslani",
    "مارتیک": "Martik",
    "شهره": "Shohreh",
    "اندی": "Andy",
    "فرهاد مهراد": "Farhad Mehrad",
    "فرهاد": "Farhad Mehrad",
    "کوروش یغمایی": "Kourosh Yaghmaei",
    "فریدون فروغی": "Fereydoun Foroughi",
    "ناصر عبدالهی": "Naser Abdollahi",
    "بیژن مرتضوی": "Bijan Mortazavi",
    "ناصر چشم آذر": "Naser Cheshmazar",
    # --- traditional / classical ---
    "محمدرضا شجریان": "Mohammadreza Shajarian",
    "شجریان": "Mohammadreza Shajarian",
    "همایون شجریان": "Homayoun Shajarian",
    "علیرضا قربانی": "Alireza Ghorbani",
    "سالار عقیلی": "Salar Aghili",
    "شهرام ناظری": "Shahram Nazeri",
    "محمد اصفهانی": "Mohammad Esfahani",
    "علیرضا افتخاری": "Alireza Eftekhari",
    "ایرج بسطامی": "Iraj Bastami",
    "پرواز همای": "Parvaz Homay",
    "حجت اشرف زاده": "Hojat Ashrafzadeh",
    "کیهان کلهر": "Kayhan Kalhor",
    "حسین علیزاده": "Hossein Alizadeh",
    # --- rap / hip-hop ---
    "هیچکس": "Hichkas",
    "یاس": "Yas",
    "امیر تتلو": "Amir Tataloo",
    "تتلو": "Amir Tataloo",
    "بهزاد لیتو": "Behzad Leito",
    "سورنا": "Ali Sorena",
    "علی سورنا": "Ali Sorena",
    "پیشرو": "Pishro",
    "عرفان": "Erfan",
    "سپهر خلسه": "Sepehr Khalse",
    "شاهین نجفی": "Shahin Najafi",
    "ساسی": "Sasy",
    "ساسی مانکن": "Sasy",
    "قاف": "Ghaf",
    # --- alternative / rock / fusion ---
    "محسن نامجو": "Mohsen Namjoo",
    "نامجو": "Mohsen Namjoo",
    "چارتار": "Chaartaar",
    "پالت": "Pallett",
    "دنگ شو": "Dang Show",
    "بمرانی": "Bomrani",
    "کیوسک": "Kiosk",
    "دارکوب": "Darkoob",
    "رستاک": "Rastak",
    "آرش": "Arash",
    # --- Afghan / Tajik Persian ---
    "احمد ظاهر": "Ahmad Zahir",
    "آریانا سعید": "Aryana Sayeed",
    "فرهاد دریا": "Farhad Darya",
}

#: Normalised lookup table, longest key first so that a query containing both
#: "شجریان" and "همایون شجریان" resolves to the more specific artist.
_ALIASES: dict[str, str] = {normalize(k): v for k, v in SEARCH_ALIASES.items()}
_ALIASES_BY_LENGTH: list[tuple[str, str]] = sorted(
    _ALIASES.items(), key=lambda kv: len(kv[0]), reverse=True
)


def latin_variants(query: str) -> list[str]:
    """Alternative Latin spellings to try when a Persian query comes up short.

    Returns an ordered, de-duplicated list that never contains the original
    query.  An empty list means "we have nothing better to offer".

    >>> latin_variants("محسن یگانه")
    ['Mohsen Yeganeh']
    >>> latin_variants("محسن یگانه بهت قول میدم")   # artist + Persian song title
    ['Mohsen Yeganeh بهت قول میدم', 'Mohsen Yeganeh']
    """
    norm = normalize(query)
    if not norm or not is_persian(norm):
        return []

    out: list[str] = []

    exact = _ALIASES.get(norm)
    if exact:
        out.append(exact)
    else:
        # Longest containing alias wins; keep the rest of the query so that
        # "<artist> <song>" still narrows the search, then fall back to the
        # artist alone, which is far more likely to actually match.
        for fa, latin in _ALIASES_BY_LENGTH:
            if fa in norm:
                remainder = norm.replace(fa, latin).strip()
                if remainder and remainder != latin:
                    out.append(remainder)
                out.append(latin)
                break

    seen: set[str] = set()
    unique: list[str] = []
    for candidate in out:
        key = candidate.casefold()
        if candidate and key != norm.casefold() and key not in seen:
            seen.add(key)
            unique.append(candidate)
    return unique
