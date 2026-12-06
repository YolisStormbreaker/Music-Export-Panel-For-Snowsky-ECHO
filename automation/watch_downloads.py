#!/usr/bin/env python3
"""Wait until the requested artists' Soulseek transfers stop moving.

    python3 tools/watch_downloads.py --minutes 240

Prints a per-folder status once a minute and exits when no target file is
Queued/Transferring, or when the deadline passes. It does not delete, move or
import anything: the outcome is a report for the import step.
"""
import argparse
import collections
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sw_fetch

ARTISTS: list[str] = []
ACTIVE = {"Queued", "Transferring"}


def snapshot(artists: list[str]):
    answer = sw_fetch.call("/transfers", timeout=180)
    rows = answer.get("downloads") or []
    groups = collections.defaultdict(collections.Counter)
    for row in rows:
        path = row.get("path", "")
        if any(name.lower() in path.lower() for name in artists):
            groups[path.rsplit("\\", 1)[0]][row.get("status")] += 1
    return groups


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=int, default=240)
    parser.add_argument("--interval", type=int, default=90)
    parser.add_argument("--artist", action="append", default=[])
    args = parser.parse_args()
    if not args.artist:
        parser.error("at least one --artist is required")
    artists = args.artist
    deadline = time.time() + args.minutes * 60
    while True:
        groups = snapshot(artists)
        active = sum(count for status in groups.values() for key, count in status.items()
                     if key in ACTIVE)
        print(time.strftime("%H:%M:%S"), "folders", len(groups), "active", active, flush=True)
        if not active:
            for folder, status in sorted(groups.items()):
                print(folder[-90:], dict(status))
            return 0
        if time.time() >= deadline:
            print("deadline;", active, "files still active")
            return 1
        time.sleep(args.interval)


if __name__ == "__main__":
    raise SystemExit(main())
