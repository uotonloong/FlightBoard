"""Weekly public airport relocation checks. No flight-provider credentials are used."""
import datetime as dt
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AirportBoardLocal"
HKT = dt.timezone(dt.timedelta(hours=8))
STATE = DATA / "airport-watch.json"
AUTO = DATA / "airport-transitions-verified.json"
SEED = ROOT / "airport_transitions.json"
_changes = {}
_lock = threading.Lock()


def read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def reviewed_names():
    return dict(line.split(maxsplit=1) for line in
                (ROOT / "airport_names_reviewed.tsv").read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#"))


def tracked_names(airports):
    names = reviewed_names()
    for code in ("HKG", "ZUH", "CAN", "SZX", "MFM"):
        board = read(DATA / (code + ".json"), {})
        for direction in ("dep", "arr"):
            for row in board.get(direction, {}).get("rows", []):
                for iata in row.get("codes") or [row.get("code")]:
                    airport = airports.get(iata, [])
                    if iata and re.fullmatch(r"[A-Z]{3}", iata) and iata not in names:
                        names[iata] = airport[5] if len(airport) > 5 else iata
    return names


def reload_changes():
    global _changes
    merged = read(AUTO, {})
    for code, events in read(SEED, {}).items():
        by_date = {e["from"]: e for e in merged.get(code, [])}
        by_date.update({e["from"]: e for e in events})
        merged[code] = sorted(by_date.values(), key=lambda e: e["from"])
    with _lock:
        _changes = merged


def changes():
    with _lock:
        return _changes


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "FlightBoardLocal/1.0 airport-name-review"})
    with urllib.request.urlopen(req, timeout=25) as response:
        return response.read(4 * 1024 * 1024)


def official(url):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return (host.endswith(".gov.cn") or host.endswith(".gov.hk") or
            any(host == d or host.endswith("." + d) for d in
                ("ceair.com", "singaporeair.com", "hongkongairport.com", "cninfo.com.cn")))


def page_text(url):
    parser = PageText()
    parser.feed(get(url).decode("utf-8", errors="replace"))
    return re.sub(r"\s+", "", "".join(parser.parts))


def dated_opening(text, name, date):
    day = dt.date.fromisoformat(date)
    dates = (f"{day.year}年{day.month}月{day.day}日", date)
    return any(name in sentence and any(d in sentence for d in dates)
               and re.search(r"启用|投运|投入运营|正式通航", sentence)
               for sentence in re.split(r"[。！？；\n]", text) if len(sentence) <= 250)


def structured_check(names):
    """Accept only same-code replacements with day precision and an official reference."""
    accepted, review = {}, []
    codes = sorted(names)
    for pos in range(0, len(codes), 40):
        values = " ".join('"' + c + '"' for c in codes[pos:pos + 40])
        query = """SELECT ?code ?new ?date ?precision ?source ?hans ?hant WHERE {
          VALUES ?code { %s }
          ?old wdt:P238 ?code. ?new wdt:P238 ?code.
          { ?new wdt:P1365 ?old } UNION { ?old wdt:P1366 ?new }
          ?new p:P1619 ?statement. ?statement psv:P1619 ?value.
          ?value wikibase:timeValue ?date; wikibase:timePrecision ?precision.
          OPTIONAL { ?statement prov:wasDerivedFrom/pr:P854 ?source }
          OPTIONAL { ?new rdfs:label ?hans FILTER(LANG(?hans)="zh-hans") }
          OPTIONAL { ?new rdfs:label ?hant FILTER(LANG(?hant)="zh-hant") }
          FILTER(?new != ?old)
        }""" % values
        url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode(
            {"query": query, "format": "json"})
        payload = json.loads(get(url))
        for binding in payload["results"]["bindings"]:
            row = {k: v["value"] for k, v in binding.items()}
            code = row["code"]
            date = row.get("date", "")[:10]
            hans = re.sub(r"(国际机场|机场)$", "", row.get("hans", ""))
            hant = re.sub(r"(國際機場|機場)$", "", row.get("hant", ""))
            valid = (row.get("precision") == "11" and re.fullmatch(r"\d{4}-\d\d-\d\d", date)
                     and hans and hant and hans[:2] == names[code][:2]
                     and official(row.get("source", "")))
            if valid:
                try:
                    valid = dated_opening(page_text(row["source"]), hans, date)
                except Exception:
                    valid = False
            if not valid:
                review.append(row)
                continue
            accepted.setdefault(code, []).append({"from": date, "names": [hans, hant, None],
                "source": row["source"], "status": "structured", "entity": row["new"]})
        time.sleep(0.5)
    # Conflicting dates or names require review.
    clean = {c: e for c, e in accepted.items()
             if len({(x["from"], x["names"][0]) for x in e}) == 1}
    return clean, review


def news_check(name):
    query = urllib.parse.urlencode({"q": name + " 机场 转场 启用", "format": "rss"})
    root = ET.fromstring(get("https://www.bing.com/news/search?" + query))
    return [{"title": item.findtext("title", ""), "link": item.findtext("link", "")}
            for item in root.findall("./channel/item")[:5]]


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def official_news_events(code, name, city, articles, english):
    """Only accept an explicit dated replacement in an official Chinese notice."""
    if not city or len(city) < 2 or not name.startswith(city):
        return []
    events = []
    for article in articles:
        link = article["link"]
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
        url = params.get("url", [link])[0]
        if not official(url):
            continue
        try:
            text = page_text(url)
        except Exception:
            continue
        if name not in text and code not in text:
            continue
        closure = r"关闭|停用|停止运行|停止运营|停运"
        old_closed = any(name in sentence and re.search(closure, sentence)
                         for sentence in re.split(r"[。！？；\n]", text) if len(sentence) <= 250)
        if not old_closed or re.search(r"延期启用|推迟启用|取消转场", text):
            continue
        pattern = re.escape(city) + r"[\u4e00-\u9fff·]{1,8}?(?:国际机场|机场)"
        for match in re.finditer(pattern, text):
            short = re.sub(r"(国际机场|机场)$", "", match.group())
            if short == name or short == city:
                continue
            nearby = text[max(0, match.start() - 70):match.end() + 110]
            dates = re.findall(r"(20\d{2})年(\d{1,2})月(\d{1,2})日", nearby)
            if len(set(dates)) != 1:
                continue
            try:
                day = dt.date(*map(int, dates[0])).isoformat()
                if not dated_opening(text, short, day):
                    continue
                from build_airport_names import traditional
                events.append({"from": day, "names": [short, traditional(short), english],
                               "source": url, "status": "official-news"})
            except (ValueError, OSError):
                continue
    unique = {(e["from"], e["names"][0]): e for e in events}
    return list(unique.values()) if len(unique) == 1 else []


def next_week(now):
    local = dt.datetime.fromtimestamp(now, HKT)
    target = (local + dt.timedelta(days=(7 - local.weekday()) % 7)).replace(
        hour=7, minute=0, second=0, microsecond=0)
    if target <= local:
        target += dt.timedelta(days=7)
    return target.timestamp()


def run():
    reload_changes()
    airports = {r[0]: r for r in read(ROOT / "airports.json", [])}
    reviewed = set(reviewed_names())
    while True:
        names = tracked_names(airports)
        state = read(STATE, {})
        now = time.time()
        if now < state.get("next_due", 0):
            time.sleep(min(60, state["next_due"] - now))
            continue
        if not state.get("active"):
            state = {"active": True, "started": now, "checked": [], "news": {}, "errors": {}}
            write(STATE, state)
        state.setdefault("attempts", {})
        state["checked"] = [c for c in state["checked"] if c not in state["errors"]]
        if not state.get("structured_done"):
            try:
                found, review = structured_check(names)
                saved = read(AUTO, {})
                for code, events in found.items():
                    by_date = {e["from"]: e for e in saved.get(code, [])}
                    for event in events:
                        by_date[event["from"]] = event
                    saved[code] = sorted(by_date.values(), key=lambda e: e["from"])
                write(AUTO, saved)
                reload_changes()
                state["structured_review"] = review
                state["structured_done"] = True
            except Exception as exc:
                state["errors"]["structured"] = type(exc).__name__
                state["structured_done"] = True
            write(STATE, state)
        done = set(state["checked"])
        for code, name in names.items():
            if code in done:
                continue
            try:
                articles = news_check(name)
                state["news"][code] = articles
                state["errors"].pop(code, None)
                airport = airports.get(code, [])
                if len(airport) > 7 and code in reviewed:
                    city = airport[5] if name.startswith(airport[5]) else name[:2]
                    if len(city) > 3 and name.startswith(city):
                        city = city[:2]
                    events = official_news_events(code, name, city, articles, airport[7])
                    if events:
                        saved = read(AUTO, {})
                        known = read(SEED, {}).get(code, []) + saved.get(code, [])
                        for event in events:
                            if not any(e["from"] == event["from"] for e in known):
                                saved.setdefault(code, []).append(event)
                        saved[code] = sorted(saved.get(code, []), key=lambda e: e["from"])
                        write(AUTO, saved)
                        reload_changes()
            except Exception as exc:
                state["errors"][code] = type(exc).__name__
                state["attempts"][code] = state["attempts"].get(code, 0) + 1
                if state["attempts"][code] < 3:
                    write(STATE, state)
                    time.sleep(1.2)
                    continue
            state["checked"].append(code)
            write(STATE, state)
            time.sleep(1.2)
        if len(state["checked"]) < len(names) and any(
                state["attempts"].get(c, 0) < 3 for c in names if c not in state["checked"]):
            state["next_due"] = time.time() + 1800
            write(STATE, state)
            continue
        state.update(active=False, completed=time.time(), next_due=next_week(time.time()))
        write(STATE, state)


def start():
    reload_changes()
    threading.Thread(target=run, name="airport-name-watch", daemon=True).start()
