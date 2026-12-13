#!/usr/bin/env python3
"""
RoomMatch notifier: push alert as soon as a new room in the chosen city with
allocation by reaction date (first come, first served) appears.

Runs on GitHub Actions (see .github/workflows/watch.yml) or on any computer.
Python 3.8+, no extra packages.

Settings come from environment variables (with defaults below):
  NTFY_TOPIC     ntfy.sh topic to push to (keep it secret, it is your "address")
  CITIES         comma-separated city names, default "Delft"
  CATEGORY_IDS   comma-separated allocation categories, default "3"
                 (3 = reactiedatum / first come first served, 5 = hospiteren)
  MAX_RENT       optional max total rent in EUR
  POLL_SECONDS   seconds between checks, default 60

Usage:
  python notifier.py                    run forever
  python notifier.py --run-minutes 340  run for a while, then exit (used on GitHub)
  python notifier.py --test             send a test notification
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

CITIES = {c.strip().lower() for c in os.environ.get("CITIES", "Delft").split(",") if c.strip()}
CATEGORY_IDS = {int(c) for c in os.environ.get("CATEGORY_IDS", "3").split(",") if c.strip()}
MAX_RENT = float(os.environ["MAX_RENT"]) if os.environ.get("MAX_RENT") else None
POLL_SECONDS = max(30, int(os.environ.get("POLL_SECONDS", "60")))
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
ON_GITHUB = os.environ.get("GITHUB_ACTIONS") == "true"

API = ("https://roommatching-aanbodapi.zig365.nl/api/v1/actueel-aanbod"
       "?limit=500&locale=en_GB&page=0&sort=-publicationDate")
DETAILS = "https://www.roommatch.nl/en/offerings/to-rent/details/"
LISTINGS = "https://www.roommatch.nl/en/offerings/to-rent#?gesorteerd-op=zoekprofiel&toekenning=3"
HERE = os.path.dirname(os.path.abspath(__file__))
SEEN_FILE = os.path.join(HERE, "seen.json")

QUERY = {
    "filters": {"$and": [{"$or": [
        {"model.modelCategorie.id": {"$eq": str(c)}} for c in sorted(CATEGORY_IDS)
    ]}]},
    "hidden-filters": {"$and": [
        {"dwellingType.categorie": {"$eq": "woning"}},
        {"rentBuy": {"$eq": "Huur"}},
        {"isExtraAanbod": {"$eq": ""}},
        {"isWoningruil": {"$eq": ""}},
    ]},
}


def log(msg):
    print(f"[{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] {msg}", flush=True)


def fetch_rooms():
    req = urllib.request.Request(
        API,
        data=json.dumps(QUERY).encode(),
        headers={
            "Content-Type": "application/json; charset=UTF-8",
            "Accept": "application/json",
            "Referer": "https://www.roommatch.nl/",
            "X-Requested-With": "XMLHttpRequest",
            "User-Agent": "Mozilla/5.0 (room alert)",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)["data"]

    rooms = []
    for o in data:
        city = ((o.get("city") or {}).get("name") or o.get("gemeenteGeoLocatieNaam") or "")
        cat = ((o.get("model") or {}).get("modelCategorie") or {}).get("id")
        if city.lower() not in CITIES or cat not in CATEGORY_IDS:
            continue
        rent = o.get("totalRent")
        if MAX_RENT is not None and rent and float(rent) > MAX_RENT:
            continue
        rooms.append(o)
    return rooms


def describe(o):
    addr = f"{o.get('street', '')} {o.get('houseNumber', '')}"
    if o.get("houseNumberAddition"):
        addr += f"-{o['houseNumberAddition']}"
    city = (o.get("city") or {}).get("name", "")
    rent = o.get("totalRent")
    area = o.get("areaDwelling")
    kind = (o.get("dwellingType") or {}).get("localizedName", "")
    parts = [f"{addr}, {city}"]
    if rent:
        parts.append(f"EUR {float(rent):.0f}/month")
    if area:
        parts.append(f"{area} m2")
    if kind:
        parts.append(kind)
    return " | ".join(parts), DETAILS + str(o.get("urlKey", o.get("id")))


def push(title, body, url, priority="urgent"):
    if not NTFY_TOPIC:
        return
    try:
        req = urllib.request.Request(
            f"https://ntfy.sh/{NTFY_TOPIC}",
            data=body.encode("utf-8"),
            headers={"Title": title, "Priority": priority, "Tags": "house",
                     "Click": url, "Actions": f"view, Open room, {url}"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        log(f"Push failed: {e}")


def load_seen():
    try:
        with open(SEEN_FILE) as f:
            return set(json.load(f))
    except (FileNotFoundError, ValueError):
        return None


def git(*args):
    return subprocess.run(["git", "-C", HERE, *args], capture_output=True, text=True)


def save_seen(seen, message="Update seen rooms"):
    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen), f, indent=0)
        f.write("\n")
    if not ON_GITHUB:
        return
    # Persist state between GitHub runs by committing it as the Actions bot.
    git("add", "seen.json")
    if git("diff", "--cached", "--quiet").returncode == 0:
        return
    git("-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898299+github-actions[bot]@users.noreply.github.com",
        "commit", "-m", message)
    for _ in range(3):
        if git("push").returncode == 0:
            return
        git("pull", "--rebase", "-X", "ours")
    log("Warning: could not push state")


def main():
    if "--test" in sys.argv:
        if not NTFY_TOPIC:
            sys.exit("NTFY_TOPIC is not set.")
        push("RoomMatch notifier test", "If you see this, notifications work.", LISTINGS, "default")
        log("Test notification sent.")
        return

    if ON_GITHUB and not NTFY_TOPIC:
        sys.exit("NTFY_TOPIC secret is missing: add it under Settings > Secrets and variables > Actions.")

    stop_at = None
    if "--run-minutes" in sys.argv:
        stop_at = time.time() + 60 * float(sys.argv[sys.argv.index("--run-minutes") + 1])

    seen = load_seen()
    first_run = seen is None
    seen = seen or set()
    log(f"Watching {sorted(CITIES)} | categories {sorted(CATEGORY_IDS)} | every {POLL_SECONDS}s")

    errors = 0
    while stop_at is None or time.time() < stop_at:
        try:
            rooms = fetch_rooms()
            errors = 0
            new = [o for o in rooms if o["id"] not in seen]
            if first_run:
                new_to_alert = []
                log(f"First run: {len(rooms)} matching room(s) already online, saved as seen.")
                for o in rooms:
                    log("  - " + "  ".join(describe(o)))
                push("RoomMatch notifier is running",
                     f"Watching {', '.join(sorted(CITIES))}. {len(rooms)} matching room(s) already online; "
                     "you'll be alerted about new ones.", LISTINGS, "default")
                first_run = False
            else:
                new_to_alert = new
            for o in new_to_alert:
                text, url = describe(o)
                log(f"NEW: {text}  {url}")
                push("New room, first come first served!", text, url)
            if new or not os.path.exists(SEEN_FILE):
                seen.update(o["id"] for o in rooms)
                save_seen(seen)
            elif not new:
                log(f"No new rooms ({len(rooms)} matching online).")
        except Exception as e:
            errors += 1
            log(f"Error fetching listings ({errors}): {e}")
            if errors == 10:
                push("RoomMatch notifier problem", f"10 failed checks in a row: {e}", LISTINGS, "default")
        time.sleep(POLL_SECONDS if errors == 0 else min(POLL_SECONDS * (errors + 1), 600))
    log("Run time finished; the next scheduled run takes over.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Stopped.")
