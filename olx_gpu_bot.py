#!/usr/bin/env python3
"""
OLX GPU deal hunter -> Telegram.

Ищет на OLX.ua видеокарты, считает рыночную цену (медиану) по каждой модели
и присылает в Telegram объявления в Киеве, которые заметно дешевле рынка.

Без внешних библиотек: нужен только Python 3.9+.
Настройки берутся из переменных окружения (в GitHub — из Secrets / Variables).
"""

import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone

try:
    import germany  # поиск в Германии (Kleinanzeigen, Нюрнберг)
except Exception:  # noqa
    germany = None
try:
    import iphones  # айфоны на OLX
except Exception:  # noqa
    iphones = None
try:
    import more  # ноутбуки и оперативная память
except Exception:  # noqa
    more = None
import urllib.error
import urllib.parse
import urllib.request

# ---------------------------------------------------------------- настройки

TG_TOKEN = os.environ.get("TG_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

MAX_PRICE = int(os.environ.get("MAX_PRICE", "10000"))       # потолок цены, грн
MIN_DISCOUNT = float(os.environ.get("MIN_DISCOUNT", "15"))  # на сколько % дешевле рынка
MIN_PROFIT = int(os.environ.get("MIN_PROFIT", "700"))       # мин. ожидаемая прибыль, грн
CITY = os.environ.get("CITY", "kyiv").strip().lower()       # kyiv / all
USD_RATE = float(os.environ.get("USD_RATE", "42"))          # если цена в $
PAGES = int(os.environ.get("PAGES", "2"))                   # страниц по 40 на модель
MAX_ALERTS = int(os.environ.get("MAX_ALERTS", "10"))        # макс. сообщений за запуск
MAX_AGE_DAYS = int(os.environ.get("MAX_AGE_DAYS", "30"))    # старше — не присылать
STATE_FILE = os.environ.get("STATE_FILE", "state.json")

API = "https://www.olx.ua/api/v1/offers/"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
    "Accept-Language": "uk-UA,uk;q=0.9,ru;q=0.8",
}

KYIV_NAMES = {"київ", "киев", "kyiv", "kiev"}

# ---------------------------------------------------------------- модели


def n(num):
    """Номер модели как отдельное число (чтобы 3060 не ловилось в 13060)."""
    return rf"(?<!\d){num}(?!\d)"


TI = r"\s*-?\s*ti\b"
SUPER = r"\s*-?\s*(super|s)\b"
XT = r"\s*-?\s*xt\b"
GB8 = r"(?<!\d)8\s*(gb|гб|g)\b"
GB4 = r"(?<!\d)4\s*(gb|гб|g)\b"

# key, название, поисковый запрос, обязательный regex, исключающий regex
MODELS = [
    ("gtx1050ti", "GTX 1050 Ti", "gtx 1050 ti", n(1050) + TI, None),
    ("gtx1650", "GTX 1650", "gtx 1650", n(1650), n(1650) + SUPER),
    ("gtx1650s", "GTX 1650 Super", "gtx 1650 super", n(1650) + SUPER, None),
    ("gtx1070", "GTX 1070", "gtx 1070", n(1070), n(1070) + TI),
    ("gtx1070ti", "GTX 1070 Ti", "gtx 1070 ti", n(1070) + TI, None),
    ("gtx1080", "GTX 1080", "gtx 1080", n(1080), n(1080) + TI),
    ("gtx1080ti", "GTX 1080 Ti", "gtx 1080 ti", n(1080) + TI, None),
    ("gtx1660", "GTX 1660", "gtx 1660", n(1660), n(1660) + rf"({TI}|{SUPER})"),
    ("gtx1660s", "GTX 1660 Super", "gtx 1660 super", n(1660) + SUPER, None),
    ("gtx1660ti", "GTX 1660 Ti", "gtx 1660 ti", n(1660) + TI, None),
    ("rtx2060", "RTX 2060", "rtx 2060", n(2060), n(2060) + SUPER),
    ("rtx2060s", "RTX 2060 Super", "rtx 2060 super", n(2060) + SUPER, None),
    ("rtx2070", "RTX 2070", "rtx 2070", n(2070), n(2070) + SUPER),
    ("rtx2070s", "RTX 2070 Super", "rtx 2070 super", n(2070) + SUPER, None),
    ("rtx2080", "RTX 2080", "rtx 2080", n(2080), n(2080) + rf"({TI}|{SUPER})"),
    ("rtx2080s", "RTX 2080 Super", "rtx 2080 super", n(2080) + SUPER, None),
    ("rtx2080ti", "RTX 2080 Ti", "rtx 2080 ti", n(2080) + TI, None),
    ("rtx3050", "RTX 3050", "rtx 3050", n(3050), None),
    ("rtx3060", "RTX 3060 12GB", "rtx 3060", n(3060), n(3060) + TI + "|" + GB8),
    ("rtx3060_8", "RTX 3060 8GB", "rtx 3060 8gb", n(3060) + r".*" + GB8, n(3060) + TI),
    ("rtx3060ti", "RTX 3060 Ti", "rtx 3060 ti", n(3060) + TI, None),
    ("rtx3070", "RTX 3070", "rtx 3070", n(3070), n(3070) + TI),
    ("rtx3070ti", "RTX 3070 Ti", "rtx 3070 ti", n(3070) + TI, None),
    ("rtx3080", "RTX 3080", "rtx 3080", n(3080), n(3080) + TI),
    ("rtx4060", "RTX 4060", "rtx 4060", n(4060), n(4060) + TI),
    ("rtx4060ti", "RTX 4060 Ti", "rtx 4060 ti", n(4060) + TI, None),
    ("rx580", "RX 580 8GB", "rx 580 8gb", r"rx\s*-?\s*580", GB4),
    ("rx5600xt", "RX 5600 XT", "rx 5600 xt", n(5600) + XT, None),
    ("rx5700xt", "RX 5700 XT", "rx 5700 xt", n(5700) + XT, None),
    ("rx6600", "RX 6600", "rx 6600", n(6600), n(6600) + XT),
    ("rx6600xt", "RX 6600 XT", "rx 6600 xt", n(6600) + XT, None),
    ("rx6650xt", "RX 6650 XT", "rx 6650 xt", n(6650) + XT, None),
    ("rx6700xt", "RX 6700 XT", "rx 6700 xt", n(6700) + XT, None),
    ("rx6800", "RX 6800", "rx 6800", n(6800), n(6800) + XT),
]

# В описании ищем только однозначные признаки поломки: фразы вроде
# "без артефактов" или "в майнинге не работала" не должны отсекать хорошие карты.
DESC_JUNK = re.compile(
    r"на\s*запчаст|донор|під\s*ремонт|под\s*ремонт|нерабоч|неробоч|"
    r"тільки\s*коробк|лише\s*коробк|только\s*коробк|"
    r"не\s*робоч|не\s*рабоч|не\s*працю(є|ет)|не\s*работает|не\s*стартує|не\s*запуска",
    re.IGNORECASE,
)
# Дефекты, которые ищем ПОСЛЕ удаления отрицаний («без артефактів», «не глючить»,
# «без відвалів і перегріву» — это хорошие слова, а не поломка)
DESC_NEG = re.compile(r"бракован|дефект|нюанс|глюч|артефакт|відвал|отвал|перегріва|перегрева", re.IGNORECASE)
NEG_PHRASE = re.compile(
    r"(?<!\w)(без|не|ні|ни|нет|немає|нема|жодн\w*|никак\w*|відсутн\w*|отсутств\w*)\s+"
    r"(?:(?!(?:не|без|ні|ни|нет)\b)[\w'’ʼ-]+(?:\s*(?:,|\b(?:і|и|та|й|чи|или|ни)\b)\s*|\s+)){0,3}"
    r"(?!(?:не|без|ні|ни|нет)\b)[\w'’ʼ-]+",
    re.IGNORECASE,
)
NEG_AFTER = re.compile(r"(?<!\w)(немає|нема|нет|нету|відсутн\w*|отсутству\w*)(?!\w)", re.IGNORECASE)
CLAUSE_END = re.compile(r"[.;!?]|(?<!\w)(є|есть|але|но|однак|однако|крім|кроме|лише|только|тільки)(?!\w)",
                        re.IGNORECASE)


def strip_negations(text):
    """Убирает отрицательные фразы: «без тріщин і сколів», «сколів, подряпин немає»,
    «ни царапин ни трещин нету» — чтобы не принять их за дефект."""
    out, pos = [], 0
    for m in NEG_AFTER.finditer(text):
        seg = text[pos:m.start()]
        last = None
        for b in CLAUSE_END.finditer(seg):
            last = b
        cut = last.end() if last else 0
        clause = seg[cut:]
        parts = clause.split(",")
        # «скол на рамці, тріщин немає» — отрицается только последняя часть;
        # «сколів, подряпин, тріщин немає» — весь короткий список
        if len(parts) > 1 and not all(len(p.split()) <= 2 for p in parts):
            cut += len(clause) - len(parts[-1])
        out.append(seg[:cut])
        out.append(" ")
        pos = m.end()
    out.append(text[pos:])
    return NEG_PHRASE.sub(" ", "".join(out))


def has_defect(text):
    return bool(DESC_NEG.search(strip_negations(text)))

# Заголовки, которые точно не нужны (ПК, ноутбуки, сломанные, "куплю" и т.п.)
JUNK = re.compile(
    r"не\s*(працю|работ|роб)|нерабоч|неробоч|на\s*запчаст|запчастин|донор|"
    r"під\s*ремонт|под\s*ремонт|потребує\s*ремонт|требует\s*ремонт|"
    r"не\s*стартує|не\s*запуска|"
    r"\bкуплю\b|\bскупк|\bвикуп|\bвыкуп|оренд|аренд|розстроч|рассроч|"
    r"ноутбук|laptop|моноблок|системн|\bпк\b|\bpc\b|комп.?ютер|компьютер|збірк|сборк|"
    r"(?<![a-z])i[3579][\s-]|ryzen|intel|xeon|core\s*i\d|\bssd\b|\bhdd\b|\bram\b|\bозу\b|\bddr[345]\b|"
    r"вентилятор|кулер|радіатор|радиатор|\bfans?\b|термопрокладк|термопаст|переходник|перехідник|"
    r"адаптер|кабель|кронштейн|підставк|подставк|блок\s*(живлення|питания)|корпус|"
    r"тільки\s*коробк|лише\s*коробк|только\s*коробк|коробка\s*від|коробка\s*от|"
    r"бекплейт|backplate|райзер|riser|"
    # майнинговые карты без видеовыходов, ноутбучные чипы, запчасти охлаждения
    r"p10[2-6]|cmp\s*\d|\d0\s*hx\b|mining\s*edition|ферм|кожух|водоблок|охолодж|охлажд|охложд|"
    r"мікросхем|микросхем|відеочіп|видеочип|\bчип\b|pld\d|t12\d{4}|"
    r"\d{4}\s*m\b|mobile|мобільн|мобильн|gn20|n18e|"
    r"не\s*(працезд|робоч|рабоч|исправ|справн)|неисправ|несправн|непрацезд|"
    # несколько карт в одном объявлении / оптовики
    r"\bопт\b|асортимент|ассортимент|в\s*наявності\s*\d|в\s*наличии\s*\d|\d+\s*шт\b|відеокарти\b|видеокарты\b|"
    r"обмін\s*на|обмен\s*на",
    re.IGNORECASE,
)
MINING = re.compile(r"майн|mining|ферм", re.IGNORECASE)
# "в майнінгу не була", "без майнінгу", "не майнила" — продавец пишет, что майнинга не было
NO_MINING = re.compile(
    r"(не|ні|нет|без)\W+(\w+\W+){0,2}?(майн|mining)|(майн|mining)\w*\W+(\w+\W+){0,1}?(не|ні|нет)\b",
    re.IGNORECASE,
)
FAKE_580 = re.compile(r"2048", re.IGNORECASE)
# Продавец предлагает гарантию, возврат или проверку
GUARANTEE = re.compile(
    r"гарант|можна\s*перевір|можно\s*провер|перевірк|проверк|повернен|возврат|"
    r"обмін\s*протягом|обмен\s*в\s*течени|\b(7|14|30)\s*(дн|день|днів)",
    re.IGNORECASE,
)
NO_GUARANTEE = re.compile(
    r"без\s*(гарант|перевір|проверк|повернен|возврат)|гарантії\s*нема|гарантии\s*нет|"
    r"повернення\s*не|возврата\s*нет",
    re.IGNORECASE,
)

# Что бот вычитывает из описания: плюсы и тревожные признаки
NOT_ = r"(?<!не )(?<!без )"
DESC_PROS = [
    (re.compile(r"(дам|даю|є|есть)\s*час\w*\s*на\s*(перевір|провер|тест)|можна\s*перевір|можно\s*провер|"
                r"тест\w*\s*при\s*(отрим|зустр|получ|встреч)|покаж\w*\s*(роботу|работу)|показати\s*роботу|"
                r"перевір\w*\s*при\s*(отрим|зустр)|провер\w*\s*при\s*(получ|встреч)", re.I),
     "✅ Даёт проверить карту перед покупкой"),
    (re.compile(r"післяплат|наложен|накладен\w*\s*плат|olx\s*доставк|олх\s*доставк", re.I),
     "✅ Можно наложенным платежом / OLX Доставкой"),
    (re.compile(NOT_ + r"(обслуж|замін\w*\s*термо|замен\w*\s*термо|нов\w*\s*термо|фазов|ptm\s*7950|7950)", re.I),
     "✅ Обслужена (новая термопаста/прокладки)"),
    (re.compile(r"коробк|\bчек\b|чеком|гарантійн|гарантийн", re.I),
     "✅ Есть коробка/чек"),
]
DESC_CONS = [
    (re.compile(r"передоплат|предоплат|тільки\s*на\s*карт|только\s*на\s*карт|оплата\s*наперед", re.I),
     "🚩 Хочет предоплату — НЕ соглашайся, только наложенный платёж или встреча"),
    (re.compile(r"відео\s*не\s*(запис|знім)|видео\s*не\s*(запис|сним)|без\s*відео|без\s*видео|"
                r"відео\s*не\s*(роблю|надсил)|видео\s*не\s*(делаю|присыл)", re.I),
     "⚠️ Не хочет видео — проси видеозвонок; откажет — не бери"),
    (re.compile(NOT_ + r"(ремонт|паял|перепаю|перепай|реболл|reball|прогрів|прогрев)", re.I),
     "⚠️ В описании упоминается ремонт/пайка"),
    (re.compile(r"без\s*торг|торг\s*не\s*(доречн|уместен)|торгу\s*не\s*буде|не\s*торгуюсь", re.I),
     "ℹ️ Без торга — цена окончательная"),
    (re.compile(r"(ціна|цена)\s*(вказана\s*|указана\s*)?(з|с)\s*доставк", re.I),
     "ℹ️ Цена уже с доставкой"),
]
PREPAY = DESC_CONS[0][0]  # предоплата — почти всегда развод
SEAL = re.compile(r"пломб", re.I)
OPENED = re.compile(NOT_ + r"(обслуж|замін\w*\s*термо|замен\w*\s*термо|розбир|разбир|чистк|чищен)", re.I)
TEMP = re.compile(r"(\d{2,3})\s*(°|градус|º)", re.I)


def read_description(text):
    """Плюсы и минусы, которые видно из текста объявления."""
    pros = [label for rx, label in DESC_PROS if rx.search(text)]
    cons = [label for rx, label in DESC_CONS if rx.search(text)]
    if SEAL.search(text) and OPENED.search(text) and not re.search(r"без\s*пломб|пломб\w*\s*(нема|нет|знят|снят|зірван|сорван)", text, re.I):
        cons.insert(0, "⚠️ Пишет «на пломбе», но и что карту обслуживали/разбирали — одно из двух неправда, уточни")
    temps = [int(t) for t, _ in TEMP.findall(text) if 30 <= int(t) <= 110]
    if temps:
        t = max(temps)
        if t > 85:
            cons.append(f"🌡 В описании до {t}°C — горячо, нужна чистка/термопаста")
        else:
            pros.append(f"🌡 Температура по описанию до {t}°C")
    return pros, cons


# ---------------------------------------------------------------- утилиты


def log(*a):
    print(*a, flush=True)


def http_get_json(url, params):
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            st = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        st = {}
    st.setdefault("seen", {})     # offer_id -> время отправки
    st.setdefault("market", {})   # model -> {offer_id: price}
    return st


def save_state(st):
    # чистим: помним отправленное 30 дней, по рынку — последние 300 цен на модель
    now = time.time()
    st["seen"] = {k: v for k, v in st["seen"].items() if now - v < 30 * 86400}
    for k, prices in st["market"].items():
        if len(prices) > 300:
            st["market"][k] = dict(list(prices.items())[-300:])
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def clean_text(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", s).strip()


def get_price(offer):
    """Цена в гривнах или None (договорная, обмен, бесплатно)."""
    for p in offer.get("params") or []:
        if p.get("key") != "price":
            continue
        v = p.get("value") or {}
        if v.get("type") not in (None, "price"):
            return None
        val = v.get("value")
        if not val:
            return None
        cur = (v.get("currency") or "UAH").upper()
        if cur == "UAH":
            return float(val)
        conv = v.get("converted_value")
        if conv and (v.get("converted_currency") or "").upper() == "UAH":
            return float(conv)
        if cur == "USD":
            return float(val) * USD_RATE
        return None
    return None


def is_kyiv(offer):
    city = ((offer.get("location") or {}).get("city") or {})
    names = {str(city.get("name", "")).lower(), str(city.get("normalized_name", "")).lower()}
    return bool(names & KYIV_NAMES)


def city_name(offer):
    loc = offer.get("location") or {}
    c = (loc.get("city") or {}).get("name") or ""
    d = (loc.get("district") or {}).get("name") or ""
    return f"{c}, {d}" if d else c


GPU_NUMS = re.compile(r"(?<!\d)(1050|1060|1070|1080|1650|1660|2060|2070|2080|3050|3060|3070|3080|3090|"
                      r"4060|4070|4080|4090|470|480|570|580|590|5500|5600|5700|6500|6600|6650|6700|"
                      r"6750|6800|6900|7600|7700|7800|7900)(?!\d)")
COMPARE = re.compile(r"\b(як|как|аналог\w*|рівн\w*|уровн\w*|vs|замість|вместо|краще|лучше|не\s*гірше|не\s*хуже)\b.*$",
                     re.IGNORECASE)


def classify(offer):
    """Возвращает key модели или None.

    Берём модель, названную в заголовке ПЕРВОЙ: сравнения вроде
    «1080ti (rtx3060 12gb)» или «как RTX 3060» не считаются.
    """
    title = (offer.get("title") or "").lower()
    title = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", title)  # текст в скобках — обычно сравнение
    title = COMPARE.sub(" ", title)
    if len(set(GPU_NUMS.findall(title))) > 1:
        return None  # в заголовке несколько разных карт
    best = None
    for key, _name, _q, need, excl in MODELS:
        m = re.search(need, title, re.IGNORECASE)
        if not m or (excl and re.search(excl, title, re.IGNORECASE)):
            continue
        rank = (m.start(), -len(m.group(0)))
        if best is None or rank < best[0]:
            best = (rank, key)
    return best[1] if best else None


MODEL_NAME = {m[0]: m[1] for m in MODELS}

# ---------------------------------------------------------------- Telegram

CYCLE_SECONDS = int(os.environ.get("CYCLE_SECONDS", "600"))  # как часто проверять OLX
REPORT_HOUR = int(os.environ.get("REPORT_HOUR", "21"))        # ежедневный отчёт после этого часа

DEFAULTS = {
    "budget": MAX_PRICE,
    "min_price": 0,    # минимальная цена карты, грн
    "city": CITY,
    "discount": MIN_DISCOUNT,
    "profit": MIN_PROFIT,
    "paused": False,
    "iphone": True,    # искать айфоны
    "i_budget": 15000, # макс. цена айфона, грн
    "i_min": 0,        # мин. цена айфона, грн
    "laptop": True,    # искать ноутбуки
    "l_min": 15000,    # ноутбуки: мин. цена, грн
    "l_max": 45000,    # ноутбуки: макс. цена, грн
    "l_discount": 20,  # ноутбуки: на сколько % дешевле рынка (разброс цен больше)
    "ram": True,       # искать оперативную память DDR4/DDR5
    "r_min": 0,        # память: мин. цена, грн
    "r_max": 30000,    # память: макс. цена, грн
    "de": True,        # искать в Германии
    "de_ship": 20,     # доставка Германия -> Украина, €
    "de_fee": 0,       # оплата знакомому за одну вещь, €
    "de_profit": 1500, # мин. прибыль для находок из Германии, грн
}


def cfg(st, key):
    return st.setdefault("settings", {}).get(key, DEFAULTS[key])


def tg_api(method, params=None, timeout=30):
    if not TG_TOKEN:
        return None
    data = urllib.parse.urlencode(params or {}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", data=data)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        log("Ошибка Telegram:", e.code, e.read().decode(errors="ignore")[:300])
    except Exception as e:  # noqa
        log("Ошибка сети Telegram:", e)
    return None


def tg_send(text):
    if not TG_TOKEN or not TG_CHAT_ID:
        log("[telegram не настроен]\n" + text + "\n")
        return True
    r = tg_api("sendMessage", {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false",
    })
    return bool(r and r.get("ok"))


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def money(x):
    return f"{x:,.0f}".replace(",", " ")


def offer_price(price):
    """Цена для торга: ~8% ниже, округлённая вниз до 100 грн."""
    return int(price * 0.92 // 100 * 100)


def seller_message(d):
    how = "заберу при зустрічі в Києві або оформлю OLX Доставку" if d["kyiv"] else "оформлю OLX Доставку"
    return (
        "Добрий день! Відеокарта ще актуальна?\n"
        "Можете показати по відеодзвінку в Telegram/Viber роботу в ПК: "
        "GPU-Z, FurMark 5–10 хв і серійний номер на карті?\n"
        f"Якщо все ок — {how} за {money(offer_price(d['price']))} грн. Дякую!"
    )


def seller_info(offer):
    """Данные о продавце: имя, дата регистрации, сколько у него объявлений."""
    u = offer.get("user") or {}
    info = {"name": u.get("company_name") or u.get("name") or "", "days": None, "year": None, "ads": None}
    try:
        t = datetime.fromisoformat(u.get("created"))
        info["days"] = (datetime.now(timezone.utc) - t).days
        info["year"] = t.year
    except Exception:
        pass
    if u.get("id"):
        try:
            r = http_get_json(API, {"user_id": u["id"], "limit": 1})
            info["ads"] = (r.get("metadata") or {}).get("total_elements")
        except Exception:
            pass
    return info


def format_deal(d):
    warn = []
    if d["guarantee"]:
        warn.append("✅ Продавец пишет про гарантию/проверку — уточни условия")
    if d["price"] < d["median"] * 0.6:
        warn.append("⚠️ Сильно дешевле рынка — проверь особенно внимательно (возможен развод)")
    if d["mining"]:
        warn.append("⛏ Упоминается майнинг — проверяй особенно тщательно")
    if d["fake580"]:
        warn.append("⚠️ Похоже на урезанную RX 580 2048SP — продаётся дешевле")
    if d["business"]:
        warn.append("🏪 Продавец — магазин/бизнес")
    s = d.get("seller") or {}
    if s.get("days") is not None and s["days"] < 60:
        warn.append(f"🚩 Новый аккаунт продавца ({s['days']} дн.) — частый признак развода!")
    if s.get("ads") and s["ads"] > 30 and not d["business"]:
        warn.append(f"ℹ️ У продавца {s['ads']} объявлений — скорее всего перекупщик")

    lines = [
        ("✅ " if d["guarantee"] else "🔥 ") + f"<b>{esc(d['model_name'])}</b> — <b>{money(d['price'])} грн</b>",
        f"📉 Рынок ≈ {money(d['median'])} грн, дешевле на {d['discount']:.0f}%",
        f"💰 Можно продать ≈ {money(d['resale'])} грн → прибыль ≈ {money(d['profit'])} грн",
        f"📍 {esc(d['city'])}" + (f" · {esc(d['state'])}" if d["state"] else ""),
    ]
    if d.get("age") is not None:
        lines.append("📅 " + ("опубликовано сегодня" if d["age"] == 0 else f"висит {d['age']} дн."))
    if s.get("name") or s.get("year"):
        who = esc(s.get("name") or "продавец")
        extra = []
        if s.get("year"):
            extra.append(f"на OLX с {s['year']} г.")
        if s.get("ads") is not None:
            extra.append(f"объявлений: {s['ads']}")
        lines.append(f"👤 {who}" + (" — " + ", ".join(extra) if extra else ""))
    lines.append(f"📝 {esc(d['title'])}")
    pros, cons = read_description(d.get("text", ""))
    if any(p.startswith("✅ Даёт проверить") for p in pros):
        warn = [w for w in warn if not w.startswith("✅ Продавец пишет про гарантию")]
    if pros or cons:
        lines.append("")
        lines.append("🔎 <b>Из описания:</b>")
        lines.extend(cons + pros)
    if warn:
        lines.append("")
        lines.extend(warn)
    lines.append("")
    lines.append(f'<a href="{d["url"]}">Открыть объявление</a>')
    lines.append("")
    lines.append("✉️ Сообщение продавцу (нажми, чтобы скопировать):")
    lines.append(f"<pre>{esc(seller_message(d))}</pre>")
    return "\n".join(lines)


# ---------------------------------------------------------------- поиск на OLX


def fetch_model(query):
    offers = []
    for page in range(PAGES):
        params = {
            "offset": page * 40,
            "limit": 40,
            "query": query,
            "category_id": 458,                         # Комплектующие
            "filter_enum_subcategory[0]": "videokarty",  # -> Видеокарты
            "sort_by": "created_at:desc",
            "currency": "UAH",
        }
        try:
            data = http_get_json(API, params)
        except urllib.error.HTTPError as e:
            log(f"  OLX ответил {e.code} на '{query}'")
            if e.code in (403, 429):
                time.sleep(5)
            break
        except Exception as e:  # noqa
            log(f"  Ошибка сети на '{query}': {e}")
            break
        batch = data.get("data") or []
        offers.extend(batch)
        if len(batch) < 40:
            break
        time.sleep(1.0)
    return offers


def age_days(offer):
    try:
        t = datetime.fromisoformat(offer.get("created_time"))
        return (datetime.now(timezone.utc) - t).days
    except Exception:
        return None


def get_state_key(offer):
    for p in offer.get("params") or []:
        if p.get("key") == "state":
            return (p.get("value") or {}).get("key") or ""
    return ""


def get_state_label(offer):
    for p in offer.get("params") or []:
        if p.get("key") == "state":
            return (p.get("value") or {}).get("label") or ""
    return ""


def is_videocard(offer):
    for p in offer.get("params") or []:
        if p.get("key") == "subcategory":
            return (p.get("value") or {}).get("key") == "videokarty"
    return True


def today_stats(st):
    today = datetime.now().strftime("%Y-%m-%d")
    s = st.get("stats") or {}
    if s.get("date") != today:
        s = {"date": today, "checks": 0, "offers": 0, "deals": 0, "errors": 0}
        st["stats"] = s
    return s


def compute_medians(st):
    medians = {}
    for model, prices in st["market"].items():
        vals = sorted(prices.values())
        if len(vals) >= 8:  # меньше 8 объявлений — цена ненадёжная
            # убираем выбросы: опт/наборы (слишком дорого) и разводы/запчасти (слишком дёшево)
            mid = statistics.median(vals)
            core = [v for v in vals if mid * 0.5 <= v <= mid * 1.6]
            if len(core) >= 6:
                medians[model] = statistics.median(core)
    return medians


def run_cycle(st):
    if st.get("v") != 3:  # пересчёт рынка: только б/у, без майнинговых карт и запчастей
        st["market"] = {}
        st["iphone_market"] = {}
        st["v"] = 3
    stats = today_stats(st)
    all_offers = {}
    ok_requests = 0

    for key, name, query, _need, _excl in MODELS:
        log(f"Ищу {name}...")
        got = fetch_model(query)
        if got:
            ok_requests += 1
        for o in got:
            if o.get("id"):
                all_offers[str(o["id"])] = o
        time.sleep(1.0)
        poll_commands(st, 0)  # отвечаем на команды, не дожидаясь конца проверки

    st["last_check"] = time.time()
    if ok_requests == 0:
        log("OLX не ответил ни на один запрос. Возможно, блокирует сервер.")
        stats["errors"] += 1
        if time.time() - st.get("last_error_alert", 0) > 3 * 3600:
            tg_send("⚠️ OLX сейчас не отвечает боту (нет интернета или блокировка). "
                    "Попробую снова через 10 минут.")
            st["last_error_alert"] = time.time()
        save_state(st)
        return 1

    stats["checks"] += 1
    stats["offers"] += len(all_offers)

    budget = cfg(st, "budget")
    min_price = cfg(st, "min_price")
    city = cfg(st, "city")
    min_discount = cfg(st, "discount")
    min_profit = cfg(st, "profit")

    # 1) раскладываем по моделям и обновляем рыночные цены
    candidates = []
    for oid, o in all_offers.items():
        model = classify(o)
        if not model or not is_videocard(o):
            continue
        title = o.get("title") or ""
        desc = clean_text(o.get("description"))
        text = title + " " + desc
        if JUNK.search(title) or DESC_JUNK.search(desc) or has_defect(text):
            continue
        price = get_price(o)
        if not price or price < 500:
            continue
        mage = age_days(o)
        # рынок считаем по свежим б/у: новые из магазинов дороже, а висящие месяцами — завышены
        if get_state_key(o) != "new" and (mage is None or mage <= 60):
            st["market"].setdefault(model, {})[oid] = price
        candidates.append((oid, o, model, price, text))

    # 2) медиана по каждой модели
    medians = compute_medians(st)
    log("\nРыночные цены:")
    for m in sorted(medians, key=lambda k: medians[k]):
        log(f"  {MODEL_NAME.get(m, m):16} ≈ {medians[m]:>7.0f} грн  ({len(st['market'][m])} объявл.)")

    # 3) ищем выгодные
    deals = []
    for oid, o, model, price, text in candidates:
        if oid in st["seen"]:
            continue
        kyiv = is_kyiv(o)
        if city == "kyiv" and not kyiv:
            continue
        if price > budget or price < min_price or model not in medians:
            continue
        age = age_days(o)
        if age is not None and age > MAX_AGE_DAYS:  # месяцами не продаётся — цена не выгодная
            continue
        median = medians[model]
        discount = (1 - price / median) * 100
        resale = median * 0.95  # продаём чуть ниже рынка, чтобы ушло быстро
        profit = resale - price
        if discount < min_discount or profit < min_profit:
            continue
        if price < median * 0.45:  # в 2+ раза дешевле рынка — почти всегда развод или нерабочая
            continue
        deals.append({
            "id": oid,
            "offer": o,
            "model_name": MODEL_NAME[model],
            "price": price,
            "median": median,
            "discount": discount,
            "resale": resale,
            "profit": profit,
            "kyiv": kyiv,
            "city": city_name(o),
            "state": get_state_label(o),
            "title": o.get("title") or "",
            "url": o.get("url") or f"https://www.olx.ua/d/obyavlenie/ID{oid}.html",
            "mining": bool(MINING.search(text)) and not NO_MINING.search(text),
            "fake580": model == "rx580" and bool(FAKE_580.search(text)),
            "business": bool(o.get("business")),
            "guarantee": bool(GUARANTEE.search(text)) and not NO_GUARANTEE.search(text)
                         and not PREPAY.search(text),
            "prepay": bool(PREPAY.search(text)),
            "age": age,
            "text": text,
        })

    # сначала с гарантией/проверкой, предоплата — в конец, внутри — по прибыли
    deals.sort(key=lambda d: (not d["prepay"], d["guarantee"], d["profit"]), reverse=True)
    log(f"\nНайдено выгодных: {len(deals)}")

    sent = 0
    for d in deals:
        if sent >= MAX_ALERTS:
            break
        d["seller"] = seller_info(d["offer"])
        if tg_send(format_deal(d)):
            st["seen"][d["id"]] = time.time()
            sent += 1
            time.sleep(0.5)

    if iphones and cfg(st, "iphone"):
        try:
            sent += iphones.run(sys.modules[__name__], st) or 0
        except Exception as e:  # noqa
            log("Ошибка модуля айфонов:", e)
    for kind in ("laptop", "ram"):
        if more and cfg(st, kind):
            try:
                sent += more.run(sys.modules[__name__], st, kind) or 0
            except Exception as e:  # noqa
                log(f"Ошибка модуля {kind}:", e)
    stats["deals"] += sent
    if germany and cfg(st, "de"):
        try:
            germany.run(sys.modules[__name__], st)
        except Exception as e:  # noqa
            log("Ошибка модуля Германии:", e)
    save_state(st)
    log(f"Отправлено в Telegram: {sent}")
    return 0


# ---------------------------------------------------------------- команды в Telegram

HELP = (
    "🤖 <b>Команды бота</b>\n"
    "/status — работает ли бот, настройки и статистика за сегодня\n"
    "/prices — текущие рыночные цены по моделям\n"
    "/check — проверить OLX прямо сейчас\n"
    "/pause — приостановить поиск\n"
    "/resume — возобновить поиск\n"
    "/budget 5000-12000 — диапазон цен карты (или /budget 8000 — только максимум)\n"
    "/city kyiv или /city all — только Киев или вся Украина\n"
    "/discount 15 — на сколько % дешевле рынка\n"
    "/profit 700 — минимальная прибыль, грн\n\n"
    "📱 <b>Айфоны</b>\n"
    "/iphone on или /iphone off — включить/выключить\n"
    "/ibudget 8000-20000 — диапазон цен айфона (или /ibudget 15000)\n"
    "/iprices — рыночные цены по моделям и памяти\n\n"
    "💻 <b>Ноутбуки</b>\n"
    "/laptop on или /laptop off\n"
    "/lbudget 15000-45000 — диапазон цен\n"
    "/ldiscount 20 — на сколько % дешевле рынка\n"
    "/lprices — рыночные цены\n\n"
    "🧠 <b>Оперативная память DDR4/DDR5</b>\n"
    "/ram on или /ram off\n"
    "/rbudget 2000-30000 — диапазон цен\n"
    "/rprices — рыночные цены\n\n"
    "🇩🇪 <b>Германия (Нюрнберг)</b>\n"
    "/de on или /de off — включить/выключить\n"
    "/deprices — цены на OLX для товаров из Германии\n"
    "/deship 20 — доставка в Украину, €\n"
    "/defee 10 — оплата знакомому за вещь, €\n"
    "/deprofit 1500 — мин. прибыль, грн\n"
    "/addfriend ID и /delfriend ID — кому ещё слать находки из Германии"
)

COMMANDS = [
    ("status", "Статус и статистика"),
    ("prices", "Рыночные цены"),
    ("check", "Проверить OLX сейчас"),
    ("pause", "Пауза"),
    ("resume", "Возобновить"),
    ("budget", "Цены: /budget 5000-12000"),
    ("city", "Город: /city kyiv или all"),
    ("discount", "Скидка от рынка, %"),
    ("profit", "Мин. прибыль, грн"),
    ("iphone", "Айфоны: /iphone on или off"),
    ("iprices", "Цены на айфоны"),
    ("laptop", "Ноутбуки: /laptop on или off"),
    ("lbudget", "Цены ноутбуков: /lbudget 15000-45000"),
    ("lprices", "Цены на ноутбуки"),
    ("ram", "Память: /ram on или off"),
    ("rbudget", "Цены памяти: /rbudget 2000-30000"),
    ("rprices", "Цены на память"),
    ("de", "Германия: /de on или off"),
    ("deprices", "Цены для Германии"),
    ("help", "Помощь"),
]


def status_text(st):
    s = today_stats(st)
    last = st.get("last_check")
    last_s = datetime.fromtimestamp(last).strftime("%H:%M") if last else "ещё не было"
    city = "Киев" if cfg(st, "city") == "kyiv" else "вся Украина"
    state = "⏸ на паузе" if cfg(st, "paused") else "🟢 работает"
    return (
        f"{state}\n"
        f"Последняя проверка OLX: {last_s}\n\n"
        f"<b>Сегодня:</b> проверок {s['checks']}, просмотрено объявлений {s['offers']}, "
        f"отправлено сделок {s['deals']}" + (f", ошибок OLX {s['errors']}" if s.get("errors") else "") + "\n\n"
        f"<b>Настройки:</b> {price_range(st, 'min_price', 'budget')} · {city} · "
        f"дешевле рынка на {cfg(st, 'discount'):g}%+ · прибыль от {money(cfg(st, 'profit'))} грн\n"
        f"<b>Айфоны:</b> " + (price_range(st, "i_min", "i_budget") if cfg(st, "iphone") else "выключены") + "\n"
        f"<b>Ноутбуки:</b> " + (f"{price_range(st, 'l_min', 'l_max')}, дешевле рынка на {cfg(st, 'l_discount'):g}%+"
                                if cfg(st, "laptop") else "выключены") + "\n"
        f"<b>Память:</b> " + (price_range(st, "r_min", "r_max") if cfg(st, "ram") else "выключена") + "\n"
        f"<b>Германия:</b> " + ("включена" if cfg(st, "de") else "выключена") +
        f" · доставка {cfg(st, 'de_ship'):g} € · знакомому {cfg(st, 'de_fee'):g} € · "
        f"прибыль от {money(cfg(st, 'de_profit'))} грн · помощников: {len(st.get('friends', {}))}"
    )


def prices_text(st):
    med = compute_medians(st)
    if not med:
        return "Пока нет данных о ценах — дождись первой проверки."
    rows = [f"{MODEL_NAME.get(m, m)} — {money(med[m])} грн" for m in sorted(med, key=lambda k: med[k])]
    return "📊 <b>Рыночные цены (медиана по Украине)</b>\n" + "\n".join(rows)


def set_number(st, key, arg, lo, hi, label):
    try:
        v = float(arg.replace(" ", ""))
    except ValueError:
        return f"Нужно число, например: /{key} {int(DEFAULTS[key])}"
    if not lo <= v <= hi:
        return f"Значение должно быть от {lo} до {hi}."
    st["settings"][key] = int(v) if key != "discount" else v
    return f"✅ {label}: {money(v) if key != 'discount' else f'{v:g}%'}"


def price_range(st, kmin, kmax):
    lo, hi = cfg(st, kmin), cfg(st, kmax)
    return f"{money(lo)}–{money(hi)} грн" if lo else f"до {money(hi)} грн"


def set_range(st, kmin, kmax, arg, what, cmd="budget"):
    """«/budget 5000-12000», «/budget 5000 12000», «/budget от 5000 до 12000» или «/budget 12000»."""
    nums = [int(x) for x in re.findall(r"\d+", arg.replace(" 000", "000"))]
    if not nums:
        return f"Напиши диапазон, например: /{cmd} 5000-12000"
    lo, hi = (0, nums[0]) if len(nums) == 1 else (min(nums[:2]), max(nums[:2]))
    if hi < 500 or hi > 200000:
        return "Максимум должен быть от 500 до 200 000 грн."
    st["settings"][kmin] = lo
    st["settings"][kmax] = hi
    return f"✅ Цены {what}: {price_range(st, kmin, kmax)}"


def handle_command(st, text):
    st.setdefault("settings", {})
    parts = text.strip().split(maxsplit=1)
    cmd = parts[0].split("@")[0].lower().lstrip("/")
    arg = parts[1].strip() if len(parts) > 1 else ""
    if cmd in ("start", "help"):
        return HELP
    if cmd == "status":
        return status_text(st)
    if cmd == "prices":
        return prices_text(st)
    if cmd == "pause":
        st["settings"]["paused"] = True
        return "⏸ Поиск на паузе. Включить: /resume"
    if cmd == "resume":
        st["settings"]["paused"] = False
        st["force_check"] = True
        return "▶️ Поиск снова работает, сейчас проверю OLX."
    if cmd == "check":
        st["force_check"] = True
        return "🔎 Проверяю OLX, это займёт 1–2 минуты..."
    if cmd == "budget":
        return set_range(st, "min_price", "budget", arg, "видеокарт")
    if cmd == "discount":
        return set_number(st, "discount", arg, 5, 60, "Дешевле рынка минимум на")
    if cmd == "profit":
        return set_number(st, "profit", arg, 0, 50000, "Минимальная прибыль, грн")
    if cmd == "city":
        a = arg.lower()
        if a in ("kyiv", "kiev", "киев", "київ"):
            st["settings"]["city"] = "kyiv"
            return "✅ Ищу только в Киеве."
        if a in ("all", "все", "вся", "україна", "украина"):
            st["settings"]["city"] = "all"
            return "✅ Ищу по всей Украине (покупка через OLX Доставку)."
        return "Напиши /city kyiv или /city all"
    if cmd == "de":
        if arg.lower() in ("on", "вкл", "1"):
            st["settings"]["de"] = True
            return "🇩🇪 Поиск в Германии включён."
        if arg.lower() in ("off", "выкл", "0"):
            st["settings"]["de"] = False
            return "🇩🇪 Поиск в Германии выключен."
        return "Напиши /de on или /de off"
    if cmd == "iphone":
        if arg.lower() in ("on", "вкл", "1"):
            st["settings"]["iphone"] = True
            return "📱 Поиск айфонов включён."
        if arg.lower() in ("off", "выкл", "0"):
            st["settings"]["iphone"] = False
            return "📱 Поиск айфонов выключен."
        return "Напиши /iphone on или /iphone off"
    if cmd == "ibudget":
        return set_range(st, "i_min", "i_budget", arg, "айфонов", "ibudget")
    if cmd == "iprices":
        return iphones.prices_text(sys.modules[__name__], st) if iphones else "Модуль айфонов не найден."
    if cmd in ("laptop", "ram"):
        name = "ноутбуков" if cmd == "laptop" else "памяти"
        if arg.lower() in ("on", "вкл", "1"):
            st["settings"][cmd] = True
            return f"✅ Поиск {name} включён."
        if arg.lower() in ("off", "выкл", "0"):
            st["settings"][cmd] = False
            return f"Поиск {name} выключен."
        return f"Напиши /{cmd} on или /{cmd} off"
    if cmd == "lbudget":
        return set_range(st, "l_min", "l_max", arg, "ноутбуков", "lbudget")
    if cmd == "rbudget":
        return set_range(st, "r_min", "r_max", arg, "памяти", "rbudget")
    if cmd == "ldiscount":
        return set_number(st, "l_discount", arg, 5, 60, "Ноутбуки: дешевле рынка минимум на, %")
    if cmd in ("lprices", "rprices"):
        if not more:
            return "Модуль ноутбуков/памяти не найден."
        return more.prices_text(sys.modules[__name__], st, "laptop" if cmd == "lprices" else "ram")
    if cmd == "deprices":
        return germany.prices_text(sys.modules[__name__], st) if germany else "Модуль Германии не найден."
    if cmd == "deship":
        return set_number(st, "de_ship", arg, 0, 200, "Доставка в Украину, €")
    if cmd == "defee":
        return set_number(st, "de_fee", arg, 0, 500, "Оплата знакомому, €")
    if cmd == "deprofit":
        return set_number(st, "de_profit", arg, 0, 100000, "Мин. прибыль из Германии, грн")
    if cmd in ("addfriend", "delfriend"):
        fid = arg.strip()
        if not fid.lstrip("-").isdigit():
            return f"Напиши /{cmd} и ID, например: /{cmd} 123456789"
        friends = st.setdefault("friends", {})
        if cmd == "addfriend":
            friends[fid] = time.time()
            tg_api("sendMessage", {"chat_id": fid, "text":
                   "✅ Тебя добавили: сюда будут приходить выгодные объявления из Германии (Нюрнберг и до 30 км)."})
            return f"✅ {fid} будет получать находки из Германии."
        friends.pop(fid, None)
        return f"Убрал {fid} из рассылки."
    return "Не знаю такую команду. Список: /help"


def poll_commands(st, timeout):
    if not TG_TOKEN:
        time.sleep(timeout)
        return
    r = tg_api("getUpdates", {"offset": st.get("tg_offset", 0), "timeout": int(timeout)},
               timeout=timeout + 15)
    if not r or not r.get("ok"):
        time.sleep(5)
        return
    for upd in r.get("result", []):
        st["tg_offset"] = upd["update_id"] + 1
        msg = upd.get("message") or {}
        chat = msg.get("chat") or {}
        cid = str(chat.get("id"))
        if cid != str(TG_CHAT_ID):
            # чужой человек: если это знакомый, сообщаем владельцу, как его добавить
            if cid in st.get("friends", {}):
                tg_api("sendMessage", {"chat_id": cid, "text":
                       "Я присылаю сюда выгодные объявления из Германии. Настройки меняет владелец бота."})
            elif cid not in st.setdefault("friend_requests", {}):
                st["friend_requests"][cid] = time.time()
                who = " ".join(x for x in [chat.get("first_name"), chat.get("last_name")] if x)
                if chat.get("username"):
                    who += f" (@{chat['username']})"
                tg_send(f"👋 Боту написал {esc(who) or 'кто-то'}, ID <code>{cid}</code>.\n"
                        f"Если это твой знакомый из Германии, отправь:\n<code>/addfriend {cid}</code>")
            save_state(st)
            continue
        text = msg.get("text") or ""
        if text.startswith("/"):
            tg_send(handle_command(st, text))
        save_state(st)


def maybe_daily_report(st):
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    if now.hour >= REPORT_HOUR and st.get("last_report") != today:
        tg_send("🌙 <b>Ежедневный отчёт</b>\n" + status_text(st))
        st["last_report"] = today
        save_state(st)


def main():
    st = load_state()
    if st.get("commands_v") != 4 and TG_TOKEN:
        tg_api("setMyCommands", {"commands": json.dumps(
            [{"command": c, "description": d} for c, d in COMMANDS], ensure_ascii=False)})
        st["commands_v"] = 4
    # BOT_LOOP=1 ставит run.sh: процесс сам держит 10-минутный цикл и отвечает на команды.
    loop = os.environ.get("BOT_LOOP") == "1"
    deadline = time.time() + (CYCLE_SECONDS if loop else 60)
    if not cfg(st, "paused"):
        run_cycle(st)
    else:
        log("Поиск на паузе (/resume в Telegram)")
    maybe_daily_report(st)
    while time.time() < deadline - 3:
        poll_commands(st, min(25, max(1, deadline - time.time())))
        if st.pop("force_check", False) and not cfg(st, "paused"):
            run_cycle(st)
    save_state(st)
    return 0


if __name__ == "__main__":
    sys.exit(main())
