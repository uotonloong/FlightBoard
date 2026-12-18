"""Check ambiguous HKG departures against public route pages without paid API calls."""
import json
import os
import queue
import re
import threading
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AirportBoardLocal"
CACHE = DATA / "route-audit.json"
AIRLINES = {
    "CX": "Cathay_Pacific", "HX": "Hong_Kong_Airlines", "UO": "Hong_Kong_Express",
    "CA": "Air_China", "MU": "China_Eastern_Airlines", "CZ": "China_Southern_Airlines",
    "SQ": "Singapore_Airlines", "EK": "Emirates", "CI": "China_Airlines",
    "BR": "EVA_Air", "JL": "Japan_Airlines", "NH": "All_Nippon_Airways",
}
_jobs = queue.Queue()
_pending = set()
_lock = threading.Lock()
_started = False


def read_cache():
    try:
        return json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def inspect_route(flight, airline, expected):
    url = "https://info.flightmapper.net/flight/" + AIRLINES[airline] + "_" + airline + "_" + flight[2:]
    req = urllib.request.Request(url, headers={"User-Agent": "FlightBoardLocal/1.0"})
    with urllib.request.urlopen(req, timeout=20) as response:
        html = response.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
    if not re.search(r"\b" + re.escape(flight) + r"\s+schedule", html, re.I):
        return {"url": url, "result": "unrecognized"}
    airports = list(dict.fromkeys(re.findall(r'href="/airport/([A-Z]{3})"', html[:30000])))
    stop = re.search(r"Non-stop|\b[1-9] stops?\b", html[:30000], re.I)
    if not stop or "HKG" not in airports or expected not in airports:
        return {"url": url, "result": "inconclusive", "airports": airports[:6]}
    # Schedule pages can describe another date. Record evidence for review only.
    return {"url": url, "result": "public_schedule", "airports": airports[:6],
            "stops": stop.group(0)}


def worker():
    while True:
        key, flight, airline, expected = _jobs.get()
        try:
            try:
                result = inspect_route(flight, airline, expected)
            except Exception as exc:
                result = {"result": "unavailable", "error": type(exc).__name__}
            with _lock:
                saved = read_cache()
                saved[key] = dict(result, checked_at=time.time())
                tmp = CACHE.with_suffix(".tmp")
                tmp.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(CACHE)
        except OSError:
            pass
        finally:
            with _lock:
                _pending.discard(key)
            _jobs.task_done()
        time.sleep(2)


def observe(rows):
    """Queue public checks only for same-time, same-airline groups with distinct destinations."""
    global _started
    groups = defaultdict(list)
    for row in rows:
        flight = re.sub(r"\s", "", str(row.get("flight", "")).upper())
        match = re.fullmatch(r"([A-Z0-9]{2})(\d{1,4}[A-Z]?)", flight)
        if match and match[1] in AIRLINES and row.get("code"):
            groups[(row.get("date"), row.get("plan"), match[1])].append((flight, row["code"]))
    with _lock:
        saved = read_cache()
        for (date, _, airline), entries in groups.items():
            if len({c for _, c in entries}) < 2:
                continue
            for flight, destination in entries:
                key = str(date) + ":" + flight + ":" + destination
                if key in _pending or time.time() - saved.get(key, {}).get("checked_at", 0) < 86400:
                    continue
                _pending.add(key)
                _jobs.put((key, flight, airline, destination))
        if not _started:
            _started = True
            threading.Thread(target=worker, name="public-route-audit", daemon=True).start()
