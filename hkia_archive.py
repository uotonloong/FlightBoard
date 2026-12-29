"""Local HKIA flight snapshots. No uploads or VariFlight requests."""
import datetime
import gzip
import json
import os
from pathlib import Path
import time
import threading
import urllib.request

HKT = datetime.timezone(datetime.timedelta(hours=8))
SOURCE = "https://www.hongkongairport.com/flightinfo-rest/rest/flights"
DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AirportBoardLocal" / "hkia-history"


def next_slot(now, seconds):
    candidate = (int(now) // seconds + 1) * seconds
    local = datetime.datetime.fromtimestamp(candidate, HKT)
    if 0 <= local.hour < 7:
        local = local.replace(hour=7, minute=0, second=0, microsecond=0)
        candidate = int(local.timestamp())
    return candidate


def _collect():
    now = datetime.datetime.now(HKT)
    date = now.date().isoformat()
    url = SOURCE + "?date=" + date + "&span=1"
    req = urllib.request.Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "FlightBoard-local/1.0",
    })
    with urllib.request.urlopen(req, timeout=45) as response:
        groups = json.load(response)
    if not isinstance(groups, list) or not any(
        isinstance(g, dict) and isinstance(g.get("list"), list) and g["list"]
        for g in groups
    ):
        raise ValueError("HKIA returned no valid flight groups")
    stamp = datetime.datetime.now(HKT)
    snapshot = {
        "fetched_at": stamp.isoformat(timespec="seconds"),
        "requested": date,
        "source": url,
        "groups": groups,
    }
    DATA.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")) + "\n"
    archive = DATA / (stamp.date().isoformat() + ".jsonl.gz")
    with gzip.open(archive, "at", encoding="utf-8") as out:
        out.write(encoded)
    tmp = DATA / "latest.json.tmp"
    tmp.write_text(encoded, encoding="utf-8")
    tmp.replace(DATA / "latest.json")
    return archive, len(groups)


_collect_lock = threading.Lock()


def load_latest():
    try:
        return json.loads((DATA / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def collect(max_age=0):
    with _collect_lock:
        if max_age:
            latest = load_latest()
            try:
                age = time.time() - datetime.datetime.fromisoformat(latest["fetched_at"]).timestamp()
                if 0 <= age <= max_age:
                    return DATA / (latest["fetched_at"][:10] + ".jsonl.gz"), len(latest["groups"])
            except (TypeError, KeyError, ValueError):
                pass
        return _collect()


def next_snapshot_slot(now):
    # HKIA snapshots continue every 15 minutes, including overnight.
    return (int(now) // 900 + 1) * 900


def run_scheduler(on_snapshot=None, initial=True):
    # On normal login, request only the public HKIA source if recent cache is unavailable.
    # Hot reloads explicitly skip this immediate request.
    if initial:
        try:
            archive, groups = collect(max_age=120)
            if on_snapshot: on_snapshot(load_latest())
            print("HKIA startup snapshot ready:", groups, flush=True)
        except Exception as exc:
            print("HKIA startup snapshot unavailable:", type(exc).__name__, flush=True)
    due = next_snapshot_slot(time.time())
    while True:
        now = time.time()
        if now < due:
            time.sleep(min(10, due - now))
            continue
        if now - due <= 60:
            try:
                archive, groups = collect(max_age=120)
                if on_snapshot: on_snapshot(load_latest())
                print("HKIA snapshot saved:", archive, "groups:", groups, flush=True)
            except Exception as exc:
                print("HKIA snapshot failed:", type(exc).__name__, str(exc)[:160], flush=True)
        due = next_snapshot_slot(time.time())


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["--once"]:
        raise SystemExit("Use --once for one local snapshot")
    archive, groups = collect()
    print("Saved", archive, "groups:", groups)
