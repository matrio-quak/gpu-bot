"""
Ноутбуки и оперативная память (DDR4/DDR5) на OLX.

Рынок считается по свежим б/у объявлениям по всей Украине, выгодные — в Киеве.
Ноутбуки группируются по видеокарте (игровые) или по чипу и памяти (MacBook),
память — по типу (DDR4/DDR5), форм-фактору (ПК/ноутбук) и объёму комплекта.
"""

import re
import statistics
import time

# ---------------------------------------------------------------- ноутбуки

LAPTOP_QUERIES = [
    "ноутбук rtx 3050", "ноутбук rtx 3060", "ноутбук rtx 3070", "ноутбук rtx 4050",
    "ноутбук rtx 4060", "ноутбук rtx 4070", "macbook air m1", "macbook air m2",
    "macbook air m3", "macbook pro m1", "macbook pro m2", "macbook pro m3",
]
LAPTOP_PARAMS = {"category_id": 80}

GPU_RE = re.compile(r"(?:rtx|geforce|нвидиа|nvidia)?\s*-?\s*(?<!\d)(30[5-8]0|40[5-9]0)(?!\d)\s*-?\s*(ti\b)?",
                    re.IGNORECASE)
RTX_HINT = re.compile(r"rtx|geforce|nvidia", re.IGNORECASE)
MAC_RE = re.compile(r"mac\s*book\s*(air|pro)?", re.IGNORECASE)
CHIP_RE = re.compile(r"(?<![a-z\d])m\s*([1-4])(?:\s*(pro|max))?(?![a-z\d])", re.IGNORECASE)
MAC_RAM_RE = re.compile(r"(?<!\d)(8|16|18|24|32|36|48|64)\s*(?:gb|гб)?\s*[/\\]\s*(?:128|256|512|1|2)(?!\d)|"
                        r"(?<!\d)(8|16|18|24|32|36|48|64)\s*(?:gb|гб)\b",
                        re.IGNORECASE)

LAPTOP_TITLE_BAD = re.compile(
    r"куплю|скупк|викуп|выкуп|обмін|обмен|оренд|аренд|розстроч|рассроч|частинами|кредит|trade-?in|"
    r"запчаст|донор|на\s*з/ч|материнськ|материнск|\bплата\b|корпус\s*(від|от|для)|матриц|дисплей\s*(для|до)|"
    r"клавіатур\w*\s*(для|до)|клавиатур\w*\s*(для|к)|кулер|вентилятор|зарядн|блок\s*живлен|блок\s*питан|"
    r"батаре\w*\s*(для|до|к)|акумулятор\s*(для|до)|чохол|чехол|сумк|рюкзак|підставк|подставк|"
    r"\d+\s*\+?\s*ноутбук|ноутбуків|ноутбуков|асортимент|ассортимент|в\s*наявності\s*\d|в\s*наличии\s*\d|"
    r"\bопт\b|\d+\s*шт\b",
    re.IGNORECASE,
)
LAPTOP_RAW_BAD = re.compile(
    r"не\s*(працю|работ|вмика|включа|запуска|заряджа|заряжа)|"
    r"activation\s*lock|icloud\s*(lock|заблок|не\s*(вих|вых))|(на|під|под)\s*icloud|забу(в|л)\w*\s*пароль|"
    r"без\s*(матриц|екран|экран|диск|ssd|оперативк|озу|батаре|акб|заряд)|"
    r"(на|для|під|под)\s*(запчаст|з/ч)|залит|залив|після\s*води|после\s*воды",
    re.IGNORECASE,
)
LAPTOP_NEG_BAD = re.compile(
    r"розбит|разбит|тріщин|трещин|\bскол|відкол|артефакт|полос|смуг|бит\w*\s*пікс|бит\w*\s*пикс|"
    r"перегріва|перегрева|вимика|выключа|синій\s*екран|синий\s*экран|bsod|глюч|здут|вздут|"
    r"заблокован|залоч|"
    r"парол\w*\s*(на\s*)?(bios|біос|биос|uefi)|(bios|біос|биос|uefi)\s*(під|под|на|з|с)?\s*парол|"
    r"computrace|\bmdm\b|intune|autopilot|корпоративн\w*\s*(блок|акаунт|аккаунт|обліков|учетн|профіл|профил)",
    re.IGNORECASE,
)
BATTERY_PCT = re.compile(r"(акб|акум\w*|аккум\w*|батаре\w*|battery|знос\w*|износ\w*|ємн\w*|емк\w*)\D{0,15}(\d{2,3})\s*%",
                         re.IGNORECASE)
CYCLES = re.compile(r"(\d{1,4})\s*(цикл|cycle)", re.IGNORECASE)


def laptop_key(title):
    t = title
    if MAC_RE.search(t):
        line = (MAC_RE.search(t).group(1) or "").lower()
        chips = {(c.group(1), (c.group(2) or "").lower()) for c in CHIP_RE.finditer(t)}
        if len(chips) != 1 or line not in ("air", "pro"):
            return None, None
        num, var = chips.pop()
        name = f"MacBook {line.capitalize()} M{num}" + (f" {var.capitalize()}" if var else "")
        m = MAC_RAM_RE.search(t)
        ram = (m.group(1) or m.group(2)) if m else None
        if not ram:
            return None, None  # без объёма памяти цену не сравнить
        return f"mac|{name}|{ram}", f"{name} {ram} ГБ"
    if not RTX_HINT.search(t):
        return None, None
    gpus = {(g.group(1), bool(g.group(2))) for g in GPU_RE.finditer(t)}
    if len(gpus) != 1:
        return None, None  # «RTX 3050Ti, 3060, 4060» — несколько вариантов в одном объявлении
    num, ti = gpus.pop()
    name = f"RTX {num}" + (" Ti" if ti else "")
    return f"gpu|{name}", f"ноутбук с {name}"


def laptop_checks(text, is_mac):
    warn = []
    m = BATTERY_PCT.search(text)
    if m and 40 <= int(m.group(2)) <= 100 and int(m.group(2)) < 80:
        warn.append(f"🔋 Аккумулятор ~{m.group(2)}% — заложи замену в цену")
    c = CYCLES.search(text)
    if c and is_mac and int(c.group(1)) > 800:
        warn.append(f"🔋 {c.group(1)} циклов — аккумулятор изношен")
    return warn


def laptop_message(bot, d):
    how = "заберу при зустрічі в Києві" if d["kyiv"] else "оформлю OLX Доставку"
    if d["is_mac"]:
        ask = ("Підкажіть: скільки циклів і стан батареї? Вийдете з iCloud/Знайти Mac і скинете при мені? "
               "Не корпоративний (без MDM)?")
    else:
        ask = ("Підкажіть: чи немає пароля на BIOS і корпоративних блокувань? Стан батареї (powercfg /batteryreport)? "
               "Можете по відеодзвінку показати стрес-тест OCCT/FurMark 5–10 хв з температурами?")
    return (f"Добрий день! Ноутбук ще актуальний?\n{ask}\n"
            f"Якщо все ок — {how} за {bot.money(bot.offer_price(d['price']))} грн.")


LAPTOP_CHECK = (
    "☝️ При встрече: зайди в BIOS (пароля быть не должно, серийник = наклейка снизу), "
    "Параметры → Учётные записи → «Доступ к учётной записи места работы» пусто, "
    "отчёт о батарее (powercfg /batteryreport), стресс-тест OCCT 10 мин, все клавиши и порты, "
    "экран на белом/чёрном фоне без пятен и полос."
)
MAC_CHECK = (
    "☝️ При встрече: Об этом Mac → модель, чип, память как в объявлении; Отчёт о системе → Электропитание "
    "(циклы, состояние); продавец выходит из iCloud и «Локатора» при тебе, после стирания Mac "
    "не просит чужой пароль и нет профиля управления (MDM)."
)

# ---------------------------------------------------------------- оперативная память

RAM_QUERIES = ["ddr4 8gb", "ddr4 16gb", "ddr4 32gb", "ddr4 64gb", "ddr5 16gb", "ddr5 32gb", "ddr5 64gb",
               "so-dimm ddr4", "so-dimm ddr5"]
RAM_PARAMS = {"category_id": 458, "filter_enum_subcategory[0]": "moduli-pamyati"}

DDR_RE = re.compile(r"(?<![a-z])(lp)?ddr\s*-?\s*([2-5])(?!\d)", re.IGNORECASE)
SODIMM_RE = re.compile(r"so\s*-?\s*dimm|sodimm|sodmm|ноутбук|laptop|notebook", re.IGNORECASE)
KIT_RE = re.compile(r"(?<!\d)([1-8])\s*[xх×*]\s*(4|8|16|24|32|48|64)(?!\d)|(?<!\d)(4|8|16|24|32|48|64)\s*(?:gb|гб|g)?\s*[xх×*]\s*([1-8])(?!\d)",
                    re.IGNORECASE)
SIZE_RE = re.compile(r"(?<!\d)(4|8|16|24|32|48|64|96|128)\s*(?:gb|гб|g)\b", re.IGNORECASE)
SPEED_RE = re.compile(r"(?<!\d)(2[1-9]\d\d|3[0-9]\d\d|4[0-9]\d\d|5[0-9]\d\d|6[0-9]\d\d|7[0-9]\d\d|8[0-9]\d\d)\s*(?:mhz|мгц|mt|мгц)?",
                      re.IGNORECASE)

RAM_TITLE_BAD = re.compile(
    r"куплю|скупк|викуп|выкуп|обмін|обмен|розстроч|рассроч|частинами|кредит|trade-?in|"
    r"ecc|\breg\b|rdimm|lrdimm|registered|buffered|серверн|server|xeon|"
    r"материн|процесор|процессор|\bcpu\b|\bплата\b|видеокарт|відеокарт|ноутбук\s+\w+\s+\d|"
    r"\bопт\b|\d+\s*шт\b|асортимент|ассортимент|в\s*наявності\s*\d|в\s*наличии\s*\d|"
    r"(\d+\s*/\s*){2,}\d+\s*(gb|гб)",  # «4/8/16 GB» — несколько вариантов
    re.IGNORECASE,
)
RAM_RAW_BAD = re.compile(
    r"не\s*(працю|работ|стартує|запуска|определя|визнача|бачить|видит)|помилк\w*\s*(в\s*)?(memtest|тест)|"
    r"ошибк\w*\s*(в\s*)?(memtest|тест)|(на|для|під|под)\s*(запчаст|з/ч)|не\s*тестувал|не\s*тестировал|"
    r"untested|без\s*перевірк|без\s*проверк",
    re.IGNORECASE,
)
RAM_NEG_BAD = re.compile(r"синій\s*екран|синий\s*экран|bsod|вилет|вылет|глюч|артефакт|дефект|бракован", re.IGNORECASE)


def ram_key(title, text):
    t = re.sub(r"\([^)]*\)", lambda m: " " + m.group(0)[1:-1] + " ", title)  # «32GB (2x16)» — скобки нужны
    ddrs = {(bool(m.group(1)), m.group(2)) for m in DDR_RE.finditer(t)}
    if len(ddrs) != 1:
        return None, None
    lp, gen = ddrs.pop()
    if lp or gen not in ("4", "5"):
        return None, None
    form = "SO-DIMM" if SODIMM_RE.search(text) else "DIMM"
    kits = []
    for m in KIT_RE.finditer(t):
        if m.group(1):
            kits.append((int(m.group(1)), int(m.group(2))))
        else:
            kits.append((int(m.group(4)), int(m.group(3))))
    sizes = {int(s) for s in SIZE_RE.findall(t)}
    if kits:
        n, each = kits[0]
        total = n * each
        if len({a * b for a, b in kits}) > 1:
            return None, None
    elif len(sizes) == 1:
        total = sizes.pop()
    else:
        return None, None
    if total < 8 or total > 128:
        return None, None
    speed = ""
    if gen == "5" and form == "DIMM":
        sp = [int(x) for x in SPEED_RE.findall(t)]
        speed = " 6000+" if sp and max(sp) >= 6000 else ""
    name = f"DDR{gen} {form} {total} ГБ{speed}"
    return f"ram|{name}", name


def ram_message(bot, d):
    how = "заберу при зустрічі в Києві" if d["kyiv"] else "оформлю OLX Доставку"
    return ("Добрий день! Пам'ять ще актуальна?\n"
            "Можете по відеодзвінку показати її в ПК: CPU-Z (вкладка SPD — тип, частота, виробник чипів) "
            "і TestMem5 або MemTest86 хоча б 15–20 хв без помилок?\n"
            f"Якщо все ок — {how} за {bot.money(bot.offer_price(d['price']))} грн.")


RAM_CHECK = (
    "☝️ Проверка: в CPU-Z (вкладки Memory и SPD) тип и объём совпадают с объявлением, у комплекта одинаковые "
    "номера моделей; тест TestMem5/MemTest86 без ошибок. Есть подделки DDR5 с чипами DDR4 под радиатором — "
    "если цена сильно ниже рынка, будь особенно осторожен."
)

# ---------------------------------------------------------------- общий движок

KINDS = {
    "laptop": dict(queries=LAPTOP_QUERIES, params=LAPTOP_PARAMS, pages=2, min_key="l_min", max_key="l_max",
                   disc_key="l_discount", icon="💻", market="laptop_market"),
    "ram": dict(queries=RAM_QUERIES, params=RAM_PARAMS, pages=2, min_key="r_min", max_key="r_max",
                disc_key="discount", icon="🧠", market="ram_market"),
}


def fetch(bot, query, params, pages):
    offers = []
    for page in range(pages):
        try:
            data = bot.http_get_json(bot.API, dict(params, offset=page * 40, limit=40, query=query,
                                                   sort_by="created_at:desc"))
        except Exception as e:  # noqa
            bot.log(f"  OLX ({query}): {e}")
            break
        batch = data.get("data") or []
        offers += batch
        if len(batch) < 40:
            break
        time.sleep(1)
    return offers


def classify(kind, o, text):
    title = o.get("title") or ""
    if kind == "laptop":
        if LAPTOP_TITLE_BAD.search(title) or LAPTOP_RAW_BAD.search(text):
            return None, None
        return laptop_key(title)
    if RAM_TITLE_BAD.search(title) or RAM_RAW_BAD.search(text):
        return None, None
    return ram_key(title, text)


def has_defect(kind, bot, text):
    rx = LAPTOP_NEG_BAD if kind == "laptop" else RAM_NEG_BAD
    return bool(rx.search(bot.strip_negations(text)))


def median_for(st, kind, key):
    vals = sorted(st.get(KINDS[kind]["market"], {}).get(key, {}).values())
    if len(vals) < 8:
        return None
    mid = statistics.median(vals)
    core = [v for v in vals if mid * 0.6 <= v <= mid * 1.5]
    return statistics.median(core) if len(core) >= 6 else None


def format_deal(bot, kind, d):
    m, esc = bot.money, bot.esc
    k = KINDS[kind]
    warn = list(d["warn"])
    s = d.get("seller") or {}
    if d["business"]:
        warn.append("🏪 Продавец — магазин/бизнес")
    if s.get("days") is not None and s["days"] < 60:
        warn.append(f"🚩 Новый аккаунт продавца ({s['days']} дн.) — частый признак развода!")
    if d["price"] < d["median"] * 0.65:
        warn.append("⚠️ Сильно дешевле рынка — проверь особенно внимательно")
    lines = [
        ("✅ " if d["guarantee"] else k["icon"] + " ") + f"<b>{esc(d['name'])}</b> — <b>{m(d['price'])} грн</b>",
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
    cons = [c for c in bot.read_description(d["text"])[1] if c.startswith(("🚩", "⚠️ Не хочет видео", "ℹ️"))]
    if cons:
        lines += ["", "🔎 <b>Из описания:</b>"] + cons
    if warn:
        lines += [""] + warn
    msg = laptop_message(bot, d) if kind == "laptop" else ram_message(bot, d)
    check = (MAC_CHECK if d.get("is_mac") else LAPTOP_CHECK) if kind == "laptop" else RAM_CHECK
    lines += ["", f'<a href="{d["url"]}">Открыть объявление</a>', "",
              "✉️ Сообщение продавцу (нажми, чтобы скопировать):", f"<pre>{esc(msg)}</pre>", "", check]
    return "\n".join(lines)


def run(bot, st, kind):
    k, cfg = KINDS[kind], bot.cfg
    lo, hi = cfg(st, k["min_key"]), cfg(st, k["max_key"])
    city, min_disc, min_profit = cfg(st, "city"), cfg(st, k["disc_key"]), cfg(st, "profit")
    market = st.setdefault(k["market"], {})
    seen = st["seen"]
    cands = {}
    for q in k["queries"]:
        bot.log(f"{k['icon']} {q}...")
        for o in fetch(bot, q, k["params"], k["pages"]):
            oid = str(o.get("id"))
            if oid in cands:
                continue
            text = (o.get("title") or "") + " " + bot.clean_text(o.get("description"))
            key, name = classify(kind, o, text)
            if not key or has_defect(kind, bot, text):
                continue
            price = bot.get_price(o)
            if not price or price < 300:
                continue
            age = bot.age_days(o)
            if bot.get_state_key(o) != "new" and (age is None or age <= 60):
                market.setdefault(key, {})[oid] = price
                if len(market[key]) > 200:
                    market[key] = dict(list(market[key].items())[-200:])
            cands[oid] = (o, key, name, price, text, age)
        bot.poll_commands(st, 0)
        time.sleep(1)

    deals = []
    for oid, (o, key, name, price, text, age) in cands.items():
        if oid in seen or price > hi or price < lo:
            continue
        kyiv = bot.is_kyiv(o)
        if city == "kyiv" and not kyiv:
            continue
        if age is not None and age > bot.MAX_AGE_DAYS:
            continue
        med = median_for(st, kind, key)
        if not med:
            continue
        discount = (1 - price / med) * 100
        resale = med * 0.95
        profit = resale - price
        if discount < min_disc or profit < min_profit or price < med * 0.5:
            continue  # в 2 раза дешевле рынка — почти всегда развод или подделка
        is_mac = key.startswith("mac|")
        deals.append({
            "id": oid, "offer": o, "name": name, "price": price, "median": med, "discount": discount,
            "resale": resale, "profit": profit, "kyiv": kyiv, "city": bot.city_name(o),
            "state": bot.get_state_label(o), "title": o.get("title") or "", "text": text, "age": age,
            "url": o.get("url") or f"https://www.olx.ua/d/obyavlenie/ID{oid}.html",
            "business": bool(o.get("business")), "is_mac": is_mac,
            "guarantee": bool(bot.GUARANTEE.search(text)) and not bot.NO_GUARANTEE.search(text)
                         and not bot.PREPAY.search(text),
            "prepay": bool(bot.PREPAY.search(text)),
            "warn": laptop_checks(text, is_mac) if kind == "laptop" else [],
        })
    deals.sort(key=lambda d: (not d["prepay"], d["guarantee"], d["profit"]), reverse=True)
    bot.log(f"{k['icon']} Найдено выгодных: {len(deals)}")
    sent = 0
    for d in deals[:5]:
        d["seller"] = bot.seller_info(d["offer"])
        if d["seller"].get("days") is not None and d["seller"]["days"] < 14:
            seen[d["id"]] = time.time()  # аккаунту меньше 2 недель — почти наверняка развод
            continue
        if bot.tg_send(format_deal(bot, kind, d)):
            seen[d["id"]] = time.time()
            sent += 1
            time.sleep(0.5)
    return sent


def prices_text(bot, st, kind):
    k = KINDS[kind]
    rows = []
    for key in sorted(st.get(k["market"], {})):
        med = median_for(st, kind, key)
        if med:
            rows.append(f"{key.split('|')[1]}" + (f" {key.split('|')[2]} ГБ" if key.startswith("mac|") else "")
                        + f" — {bot.money(med)} грн")
    title = "💻 <b>Ноутбуки</b>" if kind == "laptop" else "🧠 <b>Оперативная память</b>"
    if not rows:
        return f"{title}: пока нет данных — дождись проверки."
    return f"{title} — рыночные цены (медиана по Украине, б/у)\n" + "\n".join(rows)
