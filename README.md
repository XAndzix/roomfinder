# RoomMatch notifier

Sends a phone push (via [ntfy](https://ntfy.sh)) when a new RoomMatch room
appears in the chosen city that is allocated by **reaction date**
(first come, first served). It runs on GitHub Actions, so no computer has to stay on.

## Setup

1. Install the **ntfy** app (Android / iOS) and subscribe to a long, random
   topic name. Anyone who knows the name can read the alerts, so treat it like a password.
2. In this repo: **Settings → Secrets and variables → Actions → New repository secret**,
   name `NTFY_TOPIC`, value = your topic name.
3. **Actions** tab → enable workflows if asked → **RoomMatch watcher** → **Run workflow**.
   Within a minute you get a "notifier is running" push.

## Options (Settings → Secrets and variables → Actions → Variables)

| Variable       | Default | Meaning |
|----------------|---------|---------|
| `CITIES`       | `Delft` | Comma-separated city names |
| `CATEGORY_IDS` | `3`     | `3` = reaction date, `5` = hospiteren (housemates choose) |
| `MAX_RENT`     | none    | Ignore rooms above this total rent (EUR) |
| `POLL_SECONDS` | `60`    | Seconds between checks (minimum 30) |

## How it works

`notifier.py` reads the same listing feed the RoomMatch website uses, keeps
the matching rooms, and pushes an alert for each one not in `seen.json`.
Each workflow run polls for about 5h40m. A new run is queued every 30 minutes
and takes over when the previous one ends. `seen.json` is committed by the
Actions bot so a room is never announced twice.

Run locally: `NTFY_TOPIC=your-topic python3 notifier.py`
