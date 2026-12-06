#!/usr/bin/env python3
"""Bring the card in line with the library: drop stale paths, refresh, export.

Drives the panel's own API, so the same code path the buttons use is exercised:
  * delete the card folders whose library path no longer exists (renamed albums)
  * refresh the one album that differs
  * export the albums added or renamed since the last sync
  * the export job runs echo_sync at the end, so covers and the scan record follow

    python3 tools/sync_card.py --dry
    python3 tools/sync_card.py
"""
import argparse
import json
import os
import time
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PANEL = os.environ.get("MUSIC_EXPORT_PANEL", "http://127.0.0.1:8777")
VOLUME = os.environ.get("MUSIC_EXPORT_CARD", "")


def api(path, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        PANEL + path, data=data, method=method,
        headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def wait_job(job_id, label):
    while True:
        job = api("/api/job/" + urllib.parse.quote(job_id))
        if job.get("state") != "running":
            print("  %s: %s (%d/%d)" % (label, job.get("state"), job.get("copied", 0), job.get("total", 0)))
            return job
        time.sleep(2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args()

    if not VOLUME:
        print("MUSIC_EXPORT_CARD is not set", file=sys.stderr)
        return 2
    card = api("/api/card/compare?volume=" + urllib.parse.quote(VOLUME))
    library = {album["path"] for album in api("/api/manifest")["albums"]}
    stale = [row["path"] for row in card["albums"] if row["status"] == "card-only"]
    differs = [row["path"] for row in card["albums"] if row["status"] == "differs"]

    plan = ROOT / "analysis" / "card-sync.json"
    listed = json.loads(plan.read_text(encoding="utf-8")) if plan.exists() else []
    on_card = {row["path"] for row in card["albums"]}
    wanted = sorted(path for path in listed if path in library and path not in on_card)

    print("устаревших путей:", len(stale), "| отличаются:", len(differs), "| на экспорт:", len(wanted))
    for path in stale:
        print("  удалить:", path[:80])
    for path in wanted:
        print("  экспорт:", path[:80])
    if args.dry:
        return 0

    failed = 0
    if stale:
        job = api("/api/card/delete", "POST", {"volume": VOLUME, "paths": stale})["job"]
        if wait_job(job, "удаление").get("state") in ("error", "cancelled"):
            failed += 1
    if differs:
        # one job for all of them: the cover cache is rebuilt once at the end,
        # not once per album
        job = api("/api/card/refresh", "POST", {"volume": VOLUME, "paths": differs})["job"]
        if wait_job(job, "обновление").get("state") in ("error", "cancelled"):
            failed += 1
    if wanted:
        job = api("/api/export", "POST", {"volume": VOLUME, "paths": wanted})["job"]
        final = wait_job(job, "экспорт")
        if final.get("state") in ("error", "cancelled"):
            failed += 1
            print("  ошибка:", final.get("error_detail") or final.get("error") or final.get("state"))

    after = api("/api/card/compare?volume=" + urllib.parse.quote(VOLUME))
    print("на карте теперь:", after["totals"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
