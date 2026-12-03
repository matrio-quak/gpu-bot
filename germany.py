"""
Германия: ищет на Kleinanzeigen около Нюрнберга вещи, которые с учётом доставки
и пошлины в Украину можно перепродать на OLX дороже. Цены на OLX бот берёт живые.
"""

import html
import json
import re
import statistics
import time
import urllib.parse
import urllib.request
from datetime import datetime

KA = "https://www.kleinanzeigen.de"
LOCATION = "nuernberg"   # Нюрнберг
LOCATION_ID = 6810
RADIUS_KM = 30
DUTY_FREE_EUR = 150      # посылки до 150 € в Украину без пошлины
FALLBACK_RATE = 49.0

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}

# key, название, (категория KA, запрос KA, id категории), запрос OLX,
# обязательное слово, исключения, мин. цена € (дешевле — аксессуары), мин. цена на OLX, грн
ITEMS = [
    ("steam_deck", "Steam Deck", ("konsolen", "steam-deck", 279), "steam deck",
     r"steam\s*deck", r"\bdock\b(?!.*deck)|hülle|tasche\s*nur|чохол|чехол|док-станц", 150, 10000),
    ("switch_oled", "Nintendo Switch OLED", ("konsolen", "switch-oled", 279), "nintendo switch oled",
     r"oled", r"lite|switch\s*2|joy-?con|controller|джойстик|геймпад|чохол|чехол", 90, 6000),
    ("ps4_slim", "PS4 Slim", ("konsolen", "ps4-slim", 279), "ps4 slim",
     r"(ps\s*4|playstation\s*4)\s*slim", r"pro|controller|vr|джойстик|геймпад", 50, 3000),
    ("ps4_pro", "PS4 Pro", ("konsolen", "ps4-pro", 279), "ps4 pro",
     r"(ps\s*4|playstation\s*4)\s*pro", r"controller|vr|джойстик|геймпад", 80, 5000),
    ("ps5", "PS5", ("konsolen", "ps5", 279), "playstation 5",
     r"(ps\s*5|playstation\s*5)", r"\bpro\b|controller|dualsense|portal|vr|spiel|джойстик|геймпад|гра\b|игра", 250, 12000),
    ("xbox_s", "Xbox Series S", ("konsolen", "xbox-series-s", 279), "xbox series s",
     r"series\s*s\b", r"series\s*x|controller|джойстик|геймпад", 120, 6000),
    ("dualsense", "Геймпад DualSense", ("konsolen", "dualsense", 279), "dualsense",
     r"dualsense", r"edge|konsole|консол|приставк", 20, 1000),
    ("rtx_3060ti", "RTX 3060 Ti", ("pc-zubehoer-software", "rtx-3060-ti", 225), "rtx 3060 ti",
     r"3060\s*-?\s*ti", r"laptop|notebook|gaming\s*pc|rechner|ноутбук|пк|комп", 150, 8000),
    ("rtx_3070", "RTX 3070", ("pc-zubehoer-software", "rtx-3070", 225), "rtx 3070",
     r"3070(?!\s*-?\s*ti)", r"laptop|notebook|gaming\s*pc|rechner|ноутбук|пк|комп", 150, 8000),
    ("iphone_12", "iPhone 12", ("handy-telekom", "iphone-12", 173), "iphone 12",
     r"iphone\s*12(?!\s*(pro|mini|max))", r"pro|mini|max", 100, 4000),
    ("iphone_13", "iPhone 13", ("handy-telekom", "iphone-13", 173), "iphone 13",
     r"iphone\s*13(?!\s*(pro|mini|max))", r"pro|mini|max", 150, 5000),
]
NAME = {i[0]: i[1] for i in ITEMS}

DE_BAD = re.compile(
    r"defekt|kaputt|bastler|ersatzteil|gesuch|\bsuche\b|tausch|reparatur|icloud|gesperrt|"
    r"displayschaden|displaybruch|riss|nur\s*(ovp|karton|controller|hülle)|\bleer\b|attrappe|dummy",
    re.IGNORECASE,
)
UA_BAD = re.compile(
    r"куплю|скупк|викуп|выкуп|обмін|обмен|оренд|аренд|прокат|icloud|айклауд|r-?sim|залоч|"
    r"запчаст|донор|ремонт|не\s*працю|не\s*работ|розбит|разбит|тріщин|трещин|зламан|сломан|копія|копия|реплік|реплик",
    re.IGNORECASE,
)


# ---------------------------------------------------------------- загрузка


def fetch_html(path):
    req = urllib.request.Request(KA + path, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="ignore")


def parse_ads(page):
    """Объявления со страницы поиска Kleinanzeigen."""
    ads = []
    for chunk in page.split("<article")[1:]:
        chunk = chunk.split("</article>")[0]
        m_id = re.search(r'data-adid="(\d+)"', chunk)
        m_href = re.search(r'data-href="([^"]+)"', chunk)
        if not m_id or not m_href:
            continue
        body = re.sub(r"<script[\s\S]*?</script>|<svg[\s\S]*?</svg>", "", chunk)
        title = re.search(r"<h3[^>]*>\s*<a[^>]*>([^<]+)</a>", body)
        desc = re.search(r"</h3>\s*<p[^>]*>([^<]*)</p>", body)
        price = re.search(r"<p[^>]*>\s*([\d.]+)\s*€(\s*VB)?\s*</p>", body)
        loc = re.search(r"<span[^>]*>(\d{5}\s[^<]+)</span>\s*<span[^>]*>\((\d+)\s*km\)</span>", body)
        date = re.search(r"<span[^>]*>(Heute, \d\d:\d\d|Gestern, \d\d:\d\d|\d\d\.\d\d\.\d{4})</span>", body)
        ads.append({
            "id": m_id.group(1),
            "url": KA + m_href.group(1),
            "title": html.unescape(title.group(1).strip()) if title else "",
            "desc": html.unescape(desc.group(1).strip()) if desc else "",
            "price": float(price.group(1).replace(".", "")) if price else None,
            "vb": bool(price and price.group(2)),
            "free": "Zu verschenken" in body,
            "gesuch": "Gesuch" in body,
            "place": html.unescape(loc.group(1).strip()) if loc else "",
            "km": int(loc.group(2)) if loc else None,
            "date": date.group(1) if date else "",
        })
    return ads


def is_fresh(date):
    return date.startswith("Heute") or date.startswith("Gestern")


def eur_rate(bot, st):
    today = datetime.now().strftime("%Y-%m-%d")
    if st.get("eur_rate_date") != today:
        try:
            req = urllib.request.Request(
                "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange?valcode=EUR&json")
            with urllib.request.urlopen(req, timeout=20) as r:
                st["eur_rate"] = float(json.loads(r.read())[0]["rate"])
                st["eur_rate_date"] = today
        except Exception as e:  # noqa
            bot.log("Курс НБУ недоступен:", e)
    return st.get("eur_rate") or FALLBACK_RATE


def update_ua_market(bot, st, key, query, need, excl, ua_min):
    try:
        data = bot.http_get_json(bot.API, {"limit": 40, "query": query, "sort_by": "created_at:desc"})
    except Exception as e:  # noqa
        bot.log(f"  OLX ({query}): {e}")
        return
    market = st.setdefault("ua_market", {}).setdefault(key, {})
    for o in data.get("data") or []:
        t = o.get("title") or ""
        if not re.search(need, t, re.IGNORECASE) or re.search(excl, t, re.IGNORECASE) or UA_BAD.search(t):
            continue
        p = bot.get_price(o)
        if p and p >= ua_min:
            market[str(o["id"])] = p
    if len(market) > 200:
        st["ua_market"][key] = dict(list(market.items())[-200:])


def ua_median(st, key):
    vals = sorted((st.get("ua_market") or {}).get(key, {}).values())
    if len(vals) < 6:
        return None
    mid = statistics.median(vals)
    core = [v for v in vals if mid * 0.5 <= v <= mid * 1.6]
    return statistics.median(core) if len(core) >= 5 else None


def customs_eur(price):
    """Пошлина Украины: 10% мито + 20% ПДВ с суммы сверх 150 €."""
    over = max(0.0, price - DUTY_FREE_EUR)
    duty = over * 0.10
    vat = (over + duty) * 0.20
    return duty + vat


def offer_eur(price):
    return int(price * 0.9 // 5 * 5)


def german_message(ad):
    return (
        "Hallo! Ist der Artikel noch verfügbar?\n"
        "Funktioniert alles einwandfrei? Ich könnte ihn kurzfristig abholen und vor Ort kurz testen.\n"
        f"Wären {offer_eur(ad['price'])} € in Ordnung? Danke und viele Grüße!"
    )


def format_de(bot, d):
    m = bot.money
    lines = [
        f"🇩🇪 <b>{bot.esc(d['name'])}</b> — <b>{d['price']:.0f} €</b>" + (" (VB, можно торговаться)" if d["vb"] else ""),
        f"📍 {bot.esc(d['place'])}" + (f" ({d['km']} км от Нюрнберга)" if d["km"] is not None else "") +
        (f" · {d['date']}" if d["date"] else ""),
        f"💶 Итого в Украине ≈ {m(d['total_uah'])} грн "
        f"({d['price']:.0f} € + доставка {d['ship']:.0f} €"
        + (f" + помощь {d['fee']:.0f} €" if d["fee"] else "")
        + (f" + пошлина {d['customs']:.0f} €" if d["customs"] >= 1 else ", без пошлины") + ")",
        f"🇺🇦 На OLX ≈ {m(d['ua'])} грн → <b>прибыль ≈ {m(d['profit'])} грн</b>",
        f"📝 {bot.esc(d['title'])}",
    ]
    if d["desc"]:
        lines.append(f"<i>{bot.esc(d['desc'][:160])}</i>")
    lines += [
        "",
        f'<a href="{d["url"]}">Открыть объявление</a>',
        "",
        "✉️ Сообщение продавцу на немецком (для знакомого):",
        f"<pre>{bot.esc(german_message(d))}</pre>",
    ]
    return "\n".join(lines)


def send_to(bot, chat_id, text):
    r = bot.tg_api("sendMessage", {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "false"})
    return bool(r and r.get("ok"))


# ---------------------------------------------------------------- основной цикл


def run(bot, st):
    cfg = bot.cfg
    rate = eur_rate(bot, st)
    ship, fee = float(cfg(st, "de_ship")), float(cfg(st, "de_fee"))
    min_profit = float(cfg(st, "de_profit"))
    seen = st.setdefault("de_seen", {})
    deals, ok_pages = [], 0

    for key, name, (cat, q, cid), olx_q, need, excl, de_min, ua_min in ITEMS:
        bot.log(f"🇩🇪 {name}...")
        update_ua_market(bot, st, key, olx_q, need, excl, ua_min)
        try:
            page = fetch_html(f"/s-{cat}/{LOCATION}/{q}/k0c{cid}l{LOCATION_ID}r{RADIUS_KM}")
            ok_pages += 1
        except Exception as e:  # noqa
            bot.log(f"  Kleinanzeigen ({name}): {e}")
            time.sleep(3)
            continue
        ua = ua_median(st, key)
        for ad in parse_ads(page):
            if ad["id"] in seen or ad["gesuch"] or not is_fresh(ad["date"]):
                continue
            text = ad["title"] + " " + ad["desc"]
            if not re.search(need, ad["title"], re.IGNORECASE) or re.search(excl, ad["title"], re.IGNORECASE):
                continue
            if DE_BAD.search(text):
                continue
            price = 0.0 if ad["free"] else ad["price"]
            if price is None or (not ad["free"] and price < de_min) or not ua:
                continue
            customs = customs_eur(price)
            total_uah = (price + ship + fee + customs) * rate
            resale = ua * 0.95
            profit = resale - total_uah
            if profit < min_profit:
                continue
            deals.append(dict(ad, key=key, name=name, price=price, ship=ship, fee=fee,
                              customs=customs, total_uah=total_uah, ua=ua, profit=profit))
        bot.poll_commands(st, 0)
        time.sleep(2)

    st["de_last_check"] = time.time()
    if ok_pages == 0:
        if time.time() - st.get("de_error_alert", 0) > 24 * 3600:
            bot.tg_send("🇩🇪 Kleinanzeigen сейчас не пускает бота. Попробую позже; "
                        "если повторяется — скажи Claude.")
            st["de_error_alert"] = time.time()
        return

    deals.sort(key=lambda d: d["profit"], reverse=True)
    bot.log(f"🇩🇪 Найдено выгодных: {len(deals)}")
    friends = st.get("friends", {})
    for d in deals[:5]:
        text = format_de(bot, d)
        if bot.tg_send(text):
            seen[d["id"]] = time.time()
            for fid in friends:
                send_to(bot, fid, text)
            time.sleep(0.5)
    st["de_seen"] = {k: v for k, v in seen.items() if time.time() - v < 30 * 86400}


def prices_text(bot, st):
    rate = eur_rate(bot, st)
    rows = []
    for key, name, *_ in ITEMS:
        ua = ua_median(st, key)
        if ua:
            rows.append(f"{name}: на OLX ≈ {bot.money(ua)} грн (≈ {ua / rate:.0f} €)")
    if not rows:
        return "🇩🇪 Пока нет данных — дождись проверки."
    return (f"🇩🇪 <b>Цены на OLX для товаров из Германии</b> (курс НБУ {rate:.2f})\n" + "\n".join(rows) +
            "\n\nВыгодно, если в Германии с доставкой и пошлиной выходит заметно дешевле.")
