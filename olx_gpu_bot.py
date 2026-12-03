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
    ("rtx3050", "RTX 3050", "rtx 3050", n(3050), None),
    ("rtx3060", "RTX 3060 12GB", "rtx 3060", n(3060), n(3060) + TI + "|" + GB8),
    ("rtx3060_8", "RTX 3060 8GB", "rtx 3060 8gb", n(3060) + r".*" + GB8, n(3060) + TI),
    ("rtx3060ti", "RTX 3060 Ti", "rtx 3060 ti", n(3060) + TI, None),
    ("rtx3070", "RTX 3070", "rtx 3070", n(3070), n(3070) + TI),
    ("rtx4060", "RTX 4060", "rtx 4060", n(4060), n(4060) + TI),
    ("rx580", "RX 580 8GB", "rx 580 8gb", r"rx\s*-?\s*580", GB4),
    ("rx5600xt", "RX 5600 XT", "rx 5600 xt", n(5600) + XT, None),
    ("rx5700xt", "RX 5700 XT", "rx 5700 xt", n(5700) + XT, None),
    ("rx6600", "RX 6600", "rx 6600", n(6600), n(6600) + XT),
    ("rx6600xt", "RX 6600 XT", "rx 6600 xt", n(6600) + XT, None),
    ("rx6650xt", "RX 6650 XT", "rx 6650 xt", n(6650) + XT, None),
    ("rx6700xt", "RX 6700 XT", "rx 6700 xt", n(6700) + XT, None),
]

# В описании ищем только однозначные признаки поломки: фразы вроде
# "без артефактов" или "в майнинге не работала" не должны отсекать хорошие карты.
DESC_JUNK = re.compile(
    r"на\s*запчаст|донор|під\s*ремонт|под\s*ремонт|нерабоч|неробоч|"
    r"тільки\s*коробк|лише\s*коробк|только\s*коробк",
    re.IGNORECASE,
)

# Заголовки, которые точно не нужны (ПК, ноутбуки, сломанные, "куплю" и т.п.)
JUNK = re.compile(
    r"не\s*(працю|работ|роб)|нерабоч|неробоч|на\s*запчаст|запчастин|донор|"
    r"під\s*ремонт|под\s*ремонт|потребує\s*ремонт|требует\s*ремонт|"
    r"артефакт|відвал|отвал|не\s*стартує|не\s*запуска|"
    r"\bкуплю\b|\bскупк|\bвикуп|\bвыкуп|оренд|аренд|розстроч|рассроч|"
    r"ноутбук|laptop|моноблок|системн|\bпк\b|\bpc\b|комп.?ютер|компьютер|збірк|сборк|"
    r"(?<![a-z])i[3579][\s-]|ryzen|intel|xeon|core\s*i\d|\bssd\b|\bhdd\b|\bram\b|\bозу\b|\bddr[345]\b|"
    r"вентилятор|кулер|радіатор|радиатор|\bfans?\b|термопрокладк|термопаст|переходник|перехідник|"
    r"адаптер|кабель|кронштейн|підставк|подставк|блок\s*(живлення|питания)|корпус|"
    r"тільки\s*коробк|лише\s*коробк|только\s*коробк|коробка\s*від|коробка\s*от|"
    r"бекплейт|backplate|райзер|riser|"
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


def classify(offer):
    """Возвращает key модели или None."""
    title = (offer.get("title") or "").lower()
    for key, _name, _q, need, excl in reversed(MODELS):
        if re.search(need, title, re.IGNORECASE) and not (
            excl and re.search(excl, title, re.IGNORECASE)
        ):
            return key
    return None


MODEL_NAME = {m[0]: m[1] for m in MODELS}

# ---------------------------------------------------------------- Telegram


def tg_send(text):
    if not TG_TOKEN or not TG_CHAT_ID:
        log("[telegram не настроен]\n" + text + "\n")
        return True
    data = urllib.parse.urlencode({
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false",
    }).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data=data)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read()).get("ok", False)
    except urllib.error.HTTPError as e:
        log("Ошибка Telegram:", e.code, e.read().decode(errors="ignore")[:300])
        return False


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def money(x):
    return f"{x:,.0f}".replace(",", " ")


def format_deal(d):
    warn = []
    if d["price"] < d["median"] * 0.6:
        warn.append("⚠️ Сильно дешевле рынка — проверь особенно внимательно (возможен развод)")
    if d["mining"]:
        warn.append("⛏ Упоминается майнинг — проверяй особенно тщательно")
    if d["fake580"]:
        warn.append("⚠️ Похоже на урезанную RX 580 2048SP — продаётся дешевле")
    if d["business"]:
        warn.append("🏪 Продавец — магазин/бизнес")
    lines = [
        f"🔥 <b>{esc(d['model_name'])}</b> — <b>{money(d['price'])} грн</b>",
        f"📉 Рынок ≈ {money(d['median'])} грн, дешевле на {d['discount']:.0f}%",
        f"💰 Можно продать ≈ {money(d['resale'])} грн → прибыль ≈ {money(d['profit'])} грн",
        f"📍 {esc(d['city'])}" + (f" · {esc(d['state'])}" if d["state"] else ""),
        f"📝 {esc(d['title'])}",
    ]
    if warn:
        lines.append("")
        lines.extend(warn)
    lines.append("")
    lines.append(f'<a href="{d["url"]}">Открыть объявление</a>')
    return "\n".join(lines)


# ---------------------------------------------------------------- основное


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


def run():
    st = load_state()
    if st.get("v") != 2:  # старая статистика была засорена ПК и аксессуарами
        st["market"] = {}
        st["v"] = 2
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

    if ok_requests == 0:
        log("OLX не ответил ни на один запрос. Возможно, блокирует сервер.")
        return 1

    # 1) раскладываем по моделям и обновляем рыночные цены
    candidates = []
    for oid, o in all_offers.items():
        model = classify(o)
        if not model or not is_videocard(o):
            continue
        title = o.get("title") or ""
        desc = clean_text(o.get("description"))
        text = title + " " + desc
        if JUNK.search(title) or DESC_JUNK.search(desc):
            continue
        price = get_price(o)
        if not price or price < 500:
            continue
        st["market"].setdefault(model, {})[oid] = price
        candidates.append((oid, o, model, price, text))

    # 2) медиана по каждой модели
    medians = {}
    for model, prices in st["market"].items():
        vals = sorted(prices.values())
        if len(vals) >= 6:
            # убираем выбросы: опт/наборы (слишком дорого) и разводы/запчасти (слишком дёшево)
            mid = statistics.median(vals)
            core = [v for v in vals if mid * 0.5 <= v <= mid * 1.6]
            if len(core) >= 5:
                medians[model] = statistics.median(core)

    log("\nРыночные цены:")
    for m in sorted(medians, key=lambda k: medians[k]):
        log(f"  {MODEL_NAME.get(m, m):16} ≈ {medians[m]:>7.0f} грн  ({len(st['market'][m])} объявл.)")

    # 3) ищем выгодные
    deals = []
    for oid, o, model, price, text in candidates:
        if oid in st["seen"]:
            continue
        if CITY == "kyiv" and not is_kyiv(o):
            continue
        if price > MAX_PRICE or model not in medians:
            continue
        median = medians[model]
        discount = (1 - price / median) * 100
        resale = median * 0.95  # продаём чуть ниже рынка, чтобы ушло быстро
        profit = resale - price
        if discount < MIN_DISCOUNT or profit < MIN_PROFIT:
            continue
        if price < median * 0.45:  # в 2+ раза дешевле рынка — почти всегда развод или нерабочая
            continue
        deals.append({
            "id": oid,
            "model_name": MODEL_NAME[model],
            "price": price,
            "median": median,
            "discount": discount,
            "resale": resale,
            "profit": profit,
            "city": city_name(o),
            "state": get_state_label(o),
            "title": o.get("title") or "",
            "url": o.get("url") or f"https://www.olx.ua/d/obyavlenie/ID{oid}.html",
            "mining": bool(MINING.search(text)) and not NO_MINING.search(text),
            "fake580": model == "rx580" and bool(FAKE_580.search(text)),
            "business": bool(o.get("business")),
        })

    deals.sort(key=lambda d: d["profit"], reverse=True)
    log(f"\nНайдено выгодных: {len(deals)}")

    sent = 0
    for d in deals:
        if sent >= MAX_ALERTS:
            break
        if tg_send(format_deal(d)):
            st["seen"][d["id"]] = time.time()
            sent += 1
            time.sleep(0.5)

    save_state(st)
    log(f"Отправлено в Telegram: {sent}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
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
    ("rtx3050", "RTX 3050", "rtx 3050", n(3050), None),
    ("rtx3060", "RTX 3060 12GB", "rtx 3060", n(3060), n(3060) + TI + "|" + GB8),
    ("rtx3060_8", "RTX 3060 8GB", "rtx 3060 8gb", n(3060) + r".*" + GB8, n(3060) + TI),
    ("rtx3060ti", "RTX 3060 Ti", "rtx 3060 ti", n(3060) + TI, None),
    ("rtx3070", "RTX 3070", "rtx 3070", n(3070), n(3070) + TI),
    ("rtx4060", "RTX 4060", "rtx 4060", n(4060), n(4060) + TI),
    ("rx580", "RX 580 8GB", "rx 580 8gb", r"rx\s*-?\s*580", GB4),
    ("rx5600xt", "RX 5600 XT", "rx 5600 xt", n(5600) + XT, None),
    ("rx5700xt", "RX 5700 XT", "rx 5700 xt", n(5700) + XT, None),
    ("rx6600", "RX 6600", "rx 6600", n(6600), n(6600) + XT),
    ("rx6600xt", "RX 6600 XT", "rx 6600 xt", n(6600) + XT, None),
    ("rx6650xt", "RX 6650 XT", "rx 6650 xt", n(6650) + XT, None),
    ("rx6700xt", "RX 6700 XT", "rx 6700 xt", n(6700) + XT, None),
]

# В описании ищем только однозначные признаки поломки: фразы вроде
# "без артефактов" или "в майнинге не работала" не должны отсекать хорошие карты.
DESC_JUNK = re.compile(
    r"на\s*запчаст|донор|під\s*ремонт|под\s*ремонт|нерабоч|неробоч|"
    r"тільки\s*коробк|лише\s*коробк|только\s*коробк",
    re.IGNORECASE,
)

# Заголовки, которые точно не нужны (ПК, ноутбуки, сломанные, "куплю" и т.п.)
JUNK = re.compile(
    r"не\s*(працю|работ|роб)|нерабоч|неробоч|на\s*запчаст|запчастин|донор|"
    r"під\s*ремонт|под\s*ремонт|потребує\s*ремонт|требует\s*ремонт|"
    r"артефакт|відвал|отвал|не\s*стартує|не\s*запуска|"
    r"\bкуплю\b|\bскупк|\bвикуп|\bвыкуп|оренд|аренд|розстроч|рассроч|"
    r"ноутбук|laptop|моноблок|системн|системник|\bпк\b|\bpc\b|комп'?ютер|компьютер|"
    r"(?<![a-z])i[3579][\s-]|ryzen\s*[3579]\b|"
    r"тільки\s*коробк|лише\s*коробк|только\s*коробк|коробка\s*від|коробка\s*от|"
    r"кулер\s*від|кулер\s*от|бекплейт|backplate|райзер|riser|"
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


def classify(offer):
    """Возвращает key модели или None."""
    title = (offer.get("title") or "").lower()
    for key, _name, _q, need, excl in reversed(MODELS):
        if re.search(need, title, re.IGNORECASE) and not (
            excl and re.search(excl, title, re.IGNORECASE)
        ):
            return key
    return None


MODEL_NAME = {m[0]: m[1] for m in MODELS}

# ---------------------------------------------------------------- Telegram


def tg_send(text):
    if not TG_TOKEN or not TG_CHAT_ID:
        log("[telegram не настроен]\n" + text + "\n")
        return True
    data = urllib.parse.urlencode({
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "false",
    }).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data=data)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read()).get("ok", False)
    except urllib.error.HTTPError as e:
        log("Ошибка Telegram:", e.code, e.read().decode(errors="ignore")[:300])
        return False


def esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def money(x):
    return f"{x:,.0f}".replace(",", " ")


def format_deal(d):
    warn = []
    if d["price"] < d["median"] * 0.55:
        warn.append("⚠️ Подозрительно дёшево — возможен развод или неисправность")
    if d["mining"]:
        warn.append("⛏ Упоминается майнинг — проверяй особенно тщательно")
    if d["fake580"]:
        warn.append("⚠️ Похоже на урезанную RX 580 2048SP — продаётся дешевле")
    if d["business"]:
        warn.append("🏪 Продавец — магазин/бизнес")
    lines = [
        f"🔥 <b>{esc(d['model_name'])}</b> — <b>{money(d['price'])} грн</b>",
        f"📉 Рынок ≈ {money(d['median'])} грн, дешевле на {d['discount']:.0f}%",
        f"💰 Можно продать ≈ {money(d['resale'])} грн → прибыль ≈ {money(d['profit'])} грн",
        f"📍 {esc(d['city'])}" + (f" · {esc(d['state'])}" if d["state"] else ""),
        f"📝 {esc(d['title'])}",
    ]
    if warn:
        lines.append("")
        lines.extend(warn)
    lines.append("")
    lines.append(f'<a href="{d["url"]}">Открыть объявление</a>')
    return "\n".join(lines)


# ---------------------------------------------------------------- основное


def fetch_model(query):
    offers = []
    for page in range(PAGES):
        params = {
            "offset": page * 40,
            "limit": 40,
            "query": query,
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


def get_state_label(offer):
    for p in offer.get("params") or []:
        if p.get("key") == "state":
            return (p.get("value") or {}).get("label") or ""
    return ""


def run():
    st = load_state()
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

    if ok_requests == 0:
        log("OLX не ответил ни на один запрос. Возможно, блокирует сервер.")
        return 1

    # 1) раскладываем по моделям и обновляем рыночные цены
    candidates = []
    for oid, o in all_offers.items():
        model = classify(o)
        if not model:
            continue
        title = o.get("title") or ""
        desc = clean_text(o.get("description"))
        text = title + " " + desc
        if JUNK.search(title) or DESC_JUNK.search(desc):
            continue
        price = get_price(o)
        if not price or price < 500:
            continue
        st["market"].setdefault(model, {})[oid] = price
        candidates.append((oid, o, model, price, text))

    # 2) медиана по каждой модели
    medians = {}
    for model, prices in st["market"].items():
        vals = sorted(prices.values())
        if len(vals) >= 6:
            # отбрасываем крайние 10% с каждой стороны — убираем выбросы
            cut = len(vals) // 10
            core = vals[cut: len(vals) - cut] if cut else vals
            medians[model] = statistics.median(core)

    log("\nРыночные цены:")
    for m in sorted(medians, key=lambda k: medians[k]):
        log(f"  {MODEL_NAME.get(m, m):16} ≈ {medians[m]:>7.0f} грн  ({len(st['market'][m])} объявл.)")

    # 3) ищем выгодные
    deals = []
    for oid, o, model, price, text in candidates:
        if oid in st["seen"]:
            continue
        if CITY == "kyiv" and not is_kyiv(o):
            continue
        if price > MAX_PRICE or model not in medians:
            continue
        median = medians[model]
        discount = (1 - price / median) * 100
        resale = median * 0.95  # продаём чуть ниже рынка, чтобы ушло быстро
        profit = resale - price
        if discount < MIN_DISCOUNT or profit < MIN_PROFIT:
            continue
        deals.append({
            "id": oid,
            "model_name": MODEL_NAME[model],
            "price": price,
            "median": median,
            "discount": discount,
            "resale": resale,
            "profit": profit,
            "city": city_name(o),
            "state": get_state_label(o),
            "title": o.get("title") or "",
            "url": o.get("url") or f"https://www.olx.ua/d/obyavlenie/ID{oid}.html",
            "mining": bool(MINING.search(text)) and not NO_MINING.search(text),
            "fake580": model == "rx580" and bool(FAKE_580.search(text)),
            "business": bool(o.get("business")),
        })

    deals.sort(key=lambda d: d["profit"], reverse=True)
    log(f"\nНайдено выгодных: {len(deals)}")

    sent = 0
    for d in deals:
        if sent >= MAX_ALERTS:
            break
        if tg_send(format_deal(d)):
            st["seen"][d["id"]] = time.time()
            sent += 1
            time.sleep(0.5)

    save_state(st)
    log(f"Отправлено в Telegram: {sent}")
    return 0


if __name__ == "__main__":
    sys.exit(run())
