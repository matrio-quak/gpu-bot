"""
Айфоны на OLX: рыночная цена по модели и памяти (по всей Украине),
выгодные объявления — в Киеве. Отсекает iCloud/MDM/залоченные, битые,
копии, слабый аккумулятор и мульти-объявления перекупщиков.
"""

import re
import statistics
import time

FAMILIES = ["iphone 11", "iphone 12", "iphone 13", "iphone 14", "iphone 15"]
PAGES = 3
DEFAULT_BUDGET = 15000

MODEL_RE = re.compile(
    r"(?:iphone|айфон)\s*-?\s*(1[1-6])\s*-?\s*"
    r"(pro\s*-?\s*max|про\s*-?\s*макс|pro|про|mini|міні|мини|plus|плюс|max|макс)?",
    re.IGNORECASE,
)
VARIANT = {
    "pro max": "Pro Max", "про макс": "Pro Max", "pro": "Pro", "про": "Pro",
    "mini": "mini", "міні": "mini", "мини": "mini", "plus": "Plus", "плюс": "Plus",
    "max": "Pro Max", "макс": "Pro Max",
}
MULTI_RE = re.compile(r"(?<![\d.])(1[1-6]|[78]|x[rs]?)\s*(/|,|\|)\s*(1[1-6]|[78]|x[rs]?)(?![\d.])", re.IGNORECASE)
STORAGE_RE = re.compile(r"(?<!\d)(64|128|256|512)\s*(gb|гб|g\b)|(?<!\d)(1)\s*(tb|тб)\b", re.IGNORECASE)
STORAGE_BARE = re.compile(r"(?<![\d.,$])(64|128|256|512)(?![\d.,%$])")

# Сразу выкидываем: блокировки, битые, копии, запчасти.
# BAD_RAW ищем в тексте как есть («не працює», «icloud lock»),
# BAD_NEG — после удаления отрицательных фраз («без тріщин і сколів», «не копія»).
BAD_RAW = re.compile(
    r"icloud\s*(lock|заблок|залоч|не\s*(вих|вых|знят|снят))|(на|під|под|залочен\w*\s*на)\s*icloud|"
    r"activation\s*lock|забу(в|л)\w*\s*пароль|\bmdm\b|r-?sim|sim-?lock|"
    r"не\s*працю|не\s*работ|не\s*вмика|не\s*включа|"
    r"face\s*-?\s*id\s*(не|відсут|отсут)|без\s*face\s*-?\s*id|не\s*працює\s*face|"
    r"(на|для|під|под)\s*(запчаст|з/ч)|на\s*деталі|на\s*детали",
    re.IGNORECASE,
)
BAD_NEG = re.compile(
    r"залоч|заблокован|донор|(прив.?язан\w*|привязан\w*)\s*(до|к|на)?\s*(оператор|icloud|акаунт|аккаунт|apple\s*id)|"
    r"(під|под)\s*оператор|"
    r"розбит|разбит|тріщин|трещин|\bскол|відкол|"
    r"копія|копия|реплік|реплик|replica|\bcopy\b|китай",
    re.IGNORECASE,
)
def is_bad(text, strip=None):
    """strip — функция удаления отрицаний из основного бота (strip_negations)."""
    if BAD_RAW.search(text):
        return True
    return bool(BAD_NEG.search(strip(text) if strip else text))


# Только по заголовку: «куплю», обмен, рассрочка, кредит — это не продажа телефона
TITLE_BAD = re.compile(
    r"куплю|скупк|викуп|выкуп|обмін|обмен|оренд|аренд|розстроч|рассроч|частинами|частями|кредит|trade-?in",
    re.IGNORECASE,
)
ACCESSORY = re.compile(r"чохол|чехол|\bскло\b|стекло|плівк|пленк|кабель|зарядк|навушник|наушник|airpods", re.IGNORECASE)
REFURB = re.compile(r"відновлен|восстановлен|refurb|ref\b", re.IGNORECASE)
REPLACED = re.compile(
    r"замін\w*\s*(екран|дисплей|акб|акумулятор|батаре|скло|корпус)|"
    r"замен\w*\s*(экран|дисплей|акб|аккумулятор|батаре|стекл|корпус)|"
    r"(неоригінал|неоригинал|не\s*оригінал|не\s*оригинал)\w*\s*(екран|экран|дисплей|акб|батаре)",
    re.IGNORECASE,
)
NONORIG = re.compile(r"(неоригінал|неоригинал|не\s*оригінал|не\s*оригинал|копі[яю]|копи[яю]|аналог)\w*\s*"
                     r"(екран|экран|дисплей|акб|акум|аккум|батаре)|(екран|экран|дисплей)\s*(копія|копия|аналог|china)|"
                     r"(екран|экран|дисплей|акб|батаре)\w*\W{0,3}(неоригінал|неоригинал|не\s*оригінал|не\s*оригинал)",
                     re.IGNORECASE)
NEVERLOCK = re.compile(r"never\s*-?\s*lock|неверлок|неверлок", re.IGNORECASE)
BATTERY_TXT = re.compile(r"(акб|акум\w*|аккум\w*|батаре\w*|battery|ємн\w*|емк\w*)\D{0,12}(\d{2,3})\s*%",
                         re.IGNORECASE)
BAD_BATTERY = {"below_70", "70_79"}


def param(o, key):
    for p in o.get("params") or []:
        if p.get("key") == key:
            return (p.get("value") or {}).get("key") or ""
    return ""


def classify(title):
    """'iPhone 13 Pro 128' -> ('13 Pro'); None, если моделей несколько или не айфон."""
    found = MODEL_RE.findall(title)
    nums = {n for n, _ in found}
    if len(nums) != 1 or MULTI_RE.search(title) or ACCESSORY.search(title):
        return None  # «7/8/11/12/13» — перекупщики со списком; чехлы и стёкла
    num, var = found[0]
    var = VARIANT.get(re.sub(r"[\s-]+", " ", var.lower()).strip(), "")
    return f"{num} {var}".strip()


def storage(o, text):
    s = param(o, "storage")
    m = re.match(r"(\d+)gb", s or "")
    if m:
        return int(m.group(1))
    m = STORAGE_RE.search(text)
    if m:
        return int(m.group(1)) if m.group(1) else 1024
    m = STORAGE_BARE.search(o.get("title") or "")  # «iPhone 13 Pro Max 128»
    return int(m.group(1)) if m else None


def battery(o, text):
    """(процент или None, плохая ли)"""
    bh = param(o, "battery_health")
    m = BATTERY_TXT.search(text)
    pct = int(m.group(2)) if m and 50 <= int(m.group(2)) <= 100 else None
    if bh in BAD_BATTERY or (pct is not None and pct < 80):
        return pct, True
    if pct is None and bh and bh not in ("unknown",):
        pct = 100 if bh == "100" else int(bh.split("_")[0])
    return pct, False


def fetch_family(bot, query):
    offers = []
    for page in range(PAGES):
        try:
            data = bot.http_get_json(bot.API, {
                "offset": page * 40, "limit": 40, "query": query,
                "category_id": 85, "filter_enum_mobile_phone_manufacturer[0]": 2065,
                "sort_by": "created_at:desc",
            })
        except Exception as e:  # noqa
            bot.log(f"  OLX ({query}): {e}")
            break
        batch = data.get("data") or []
        offers += batch
        if len(batch) < 40:
            break
        time.sleep(1)
    return offers


def median_for(st, key):
    vals = sorted(st.get("iphone_market", {}).get(key, {}).values())
    if len(vals) < 8:
        return None
    mid = statistics.median(vals)
    core = [v for v in vals if mid * 0.6 <= v <= mid * 1.5]
    return statistics.median(core) if len(core) >= 6 else None


def seller_message(bot, d):
    how = "заберу при зустрічі в Києві" if d["kyiv"] else "оформлю OLX Доставку"
    return (
        "Добрий день! Айфон ще актуальний?\n"
        "Підкажіть: Neverlock? Скільки зараз стан акумулятора? Чи мінялись деталі "
        "(Налаштування → Основні → Про пристрій → Деталі та історія обслуговування)?\n"
        "При зустрічі вийдете з iCloud і скинете налаштування при мені? "
        f"Якщо все ок — {how} за {bot.money(bot.offer_price(d['price']))} грн."
    )


def format_deal(bot, d):
    m, esc = bot.money, bot.esc
    warn = []
    if d["guarantee"]:
        warn.append("✅ Продавец пишет про гарантию/проверку — уточни условия")
    if d["refurb"]:
        warn.append("♻️ Восстановленный (refurbished) — стоит дешевле, учитывай при перепродаже")
    if d["replaced"] or d["repaired"]:
        warn.append("🔧 Был ремонт или замена деталей — проверь «Детали и история обслуживания»")
    if d["battery"] is None:
        warn.append("🔋 Состояние аккумулятора не указано — спроси, ниже 80% бери только со скидкой")
    if d["business"]:
        warn.append("🏪 Продавец — магазин/бизнес")
    s = d.get("seller") or {}
    if s.get("days") is not None and s["days"] < 60:
        warn.append(f"🚩 Новый аккаунт продавца ({s['days']} дн.) — частый признак развода!")
    if s.get("ads") and s["ads"] > 30 and not d["business"]:
        warn.append(f"ℹ️ У продавца {s['ads']} объявлений — скорее всего перекупщик")
    if d["price"] < d["median"] * 0.65:
        warn.append("⚠️ Сильно дешевле рынка — проверь iCloud и IMEI особенно внимательно")

    tags = [f"{d['storage']} ГБ"]
    if d["battery"] is not None:
        tags.append(f"АКБ {d['battery']}%")
    if d["neverlock"]:
        tags.append("Neverlock ✔")
    lines = [
        ("✅ " if d["guarantee"] else "📱 ") + f"<b>iPhone {esc(d['model'])}</b> — <b>{m(d['price'])} грн</b>",
        "🏷 " + " · ".join(tags),
        f"📉 Рынок ≈ {m(d['median'])} грн, дешевле на {d['discount']:.0f}%",
        f"💰 Можно продать ≈ {m(d['resale'])} грн → прибыль ≈ {m(d['profit'])} грн",
        f"📍 {esc(d['city'])}" + (f" · {esc(d['state'])}" if d["state"] else ""),
    ]
    if d.get("age") is not None:
        lines.append("📅 " + ("опубликовано сегодня" if d["age"] == 0 else f"висит {d['age']} дн."))
    if s.get("name") or s.get("year"):
        extra = []
        if s.get("year"):
            extra.append(f"на OLX с {s['year']} г.")
        if s.get("ads") is not None:
            extra.append(f"объявлений: {s['ads']}")
        lines.append(f"👤 {esc(s.get('name') or 'продавец')}" + (" — " + ", ".join(extra) if extra else ""))
    lines.append(f"📝 {esc(d['title'])}")
    # из описания берём только общие признаки: предоплата, отказ от видео, без торга
    cons = [c for c in bot.read_description(d.get("text", ""))[1]
            if c.startswith(("🚩", "⚠️ Не хочет видео", "ℹ️"))]
    if cons:
        lines += ["", "🔎 <b>Из описания:</b>"] + cons
    if warn:
        lines += [""] + warn
    lines += [
        "",
        f'<a href="{d["url"]}">Открыть объявление</a>',
        "",
        "✉️ Сообщение продавцу (нажми, чтобы скопировать):",
        f"<pre>{esc(seller_message(bot, d))}</pre>",
        "",
        "☝️ При встрече: Настройки → [имя] → Локатор выключен, выход из iCloud и сброс при тебе, "
        "своя SIM ловит сеть, Face ID и камеры работают, IMEI (*#06#) совпадает с коробкой.",
    ]
    return "\n".join(lines)


def run(bot, st):
    cfg = bot.cfg
    budget = cfg(st, "i_budget")
    min_price = cfg(st, "i_min")
    city = cfg(st, "city")
    min_discount, min_profit = cfg(st, "discount"), cfg(st, "profit")
    market = st.setdefault("iphone_market", {})
    seen = st["seen"]
    cands = []

    for fam in FAMILIES:
        bot.log(f"📱 {fam}...")
        for o in fetch_family(bot, fam):
            oid = str(o.get("id"))
            title = o.get("title") or ""
            desc = bot.clean_text(o.get("description"))
            text = title + " " + desc
            model = classify(title)
            if not model or TITLE_BAD.search(title) or is_bad(text, bot.strip_negations) or NONORIG.search(text):
                continue
            gb = storage(o, text)
            price = bot.get_price(o)
            if not gb or not price or price < 2000:
                continue
            key = f"{model}|{gb}"
            mage = bot.age_days(o)
            if param(o, "state") != "new" and (mage is None or mage <= 60):  # рынок по свежим б/у
                market.setdefault(key, {})[oid] = price
            if len(market[key]) > 150:
                market[key] = dict(list(market[key].items())[-150:])
            cands.append((oid, o, model, gb, price, text))
        bot.poll_commands(st, 0)
        time.sleep(1)

    deals = []
    for oid, o, model, gb, price, text in cands:
        if oid in seen:
            continue
        kyiv = bot.is_kyiv(o)
        if city == "kyiv" and not kyiv:
            continue
        if price > budget or price < min_price:
            continue
        age = bot.age_days(o)
        if age is not None and age > bot.MAX_AGE_DAYS:
            continue
        pct, bad_batt = battery(o, text)
        if bad_batt:
            continue  # аккумулятор ниже 80% — сложно продать
        med = median_for(st, f"{model}|{gb}")
        if not med:
            continue
        discount = (1 - price / med) * 100
        resale = med * 0.95
        profit = resale - price
        if discount < min_discount or profit < min_profit or price < med * 0.5:
            continue
        deals.append({
            "id": oid, "offer": o, "model": model, "storage": gb, "price": price,
            "median": med, "discount": discount, "resale": resale, "profit": profit,
            "kyiv": kyiv, "city": bot.city_name(o), "state": bot.get_state_label(o),
            "title": o.get("title") or "",
            "url": o.get("url") or f"https://www.olx.ua/d/obyavlenie/ID{oid}.html",
            "battery": pct, "neverlock": bool(NEVERLOCK.search(text)),
            "refurb": bool(REFURB.search(text)), "replaced": bool(REPLACED.search(text)),
            "repaired": param(o, "serviced") == "repaired",
            "business": bool(o.get("business")),
            "guarantee": bool(bot.GUARANTEE.search(text)) and not bot.NO_GUARANTEE.search(text)
                         and not bot.PREPAY.search(text),
            "prepay": bool(bot.PREPAY.search(text)),
            "age": age,
            "text": text,
        })

    deals.sort(key=lambda d: (not d["prepay"], d["guarantee"], d["profit"]), reverse=True)
    bot.log(f"📱 Найдено выгодных айфонов: {len(deals)}")
    sent = 0
    for d in deals[:5]:
        d["seller"] = bot.seller_info(d["offer"])
        if d["seller"].get("days") is not None and d["seller"]["days"] < 14:
            seen[d["id"]] = time.time()  # аккаунту меньше 2 недель — почти наверняка развод
            continue
        if bot.tg_send(format_deal(bot, d)):
            seen[d["id"]] = time.time()
            sent += 1
            time.sleep(0.5)
    return sent


def prices_text(bot, st):
    rows = []
    for key in sorted(st.get("iphone_market", {}), key=lambda k: (k.split("|")[0], int(k.split("|")[1]))):
        med = median_for(st, key)
        if med:
            model, gb = key.split("|")
            rows.append(f"iPhone {model} {gb} ГБ — {bot.money(med)} грн")
    if not rows:
        return "📱 Пока нет данных по айфонам — дождись проверки."
    return "📱 <b>Айфоны: рыночные цены (медиана по Украине)</b>\n" + "\n".join(rows)
