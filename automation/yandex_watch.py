#!/usr/bin/env python3
"""Track a Yandex Music playlist over time and keep what disappears.

The local library exists because streaming loses tracks: a licensing change and
an album is gone, quietly. The Yandex API marks such tracks `available: false`,
so the information is there — nobody keeps it. This tool does:

    python3 tools/yandex_watch.py sync      # snapshot the playlist, diff it
    python3 tools/yandex_watch.py report    # what is gone and what is missing
    python3 tools/yandex_watch.py missing   # the acquisition list, as JSON

The snapshot lives in analysis/yandex-watch.json: one record per track, when it
was first seen, when it went unavailable, and when it came back. The library
check runs against beets, so "missing" means missing from the NAS, not from the
card.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from nas_query import container_json

ROOT = Path(__file__).resolve().parent.parent
WATCH = ROOT / "analysis" / "yandex-watch.json"
MISSING = ROOT / "analysis" / "yandex-missing.json"
DEFAULT_PLAYLIST = ""

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
        os.environ.get("MUSIC_EXPORT_NAS_HOST", "nas-root")]
CDP = Path(__file__).resolve().parent / "cdp.py"

REMASTER = re.compile(r"\s*\([^)]*remaster[^)]*\)\s*$", re.I)

LISTING = """
(async () => {
  const r = await fetch('/playlist/%s', { credentials: 'include' });
  const d = await r.json();
  const p = d.result || d;
  return JSON.stringify({
    title: p.title,
    tracks: (p.tracks || []).map(x => {
      const t = x.track || x;
      return {
        id: String(t.id),
        title: t.title,
        artists: (t.artists || []).map(a => a.name).join(', '),
        available: !!t.available,
        album: ((t.albums || [])[0] || {}).title || '',
        year: ((t.albums || [])[0] || {}).year || 0,
      };
    }),
  });
})()
"""


def normalise(text: str) -> str:
    """Case, punctuation and remaster suffixes out; a title good for comparing."""
    text = REMASTER.sub("", text or "").lower().replace("ё", "е")
    # \W keeps every alphabet's letters, so Sæglópur stays Sæglópur.
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


def has_locally(title: str, artists: str, index: dict) -> bool:
    """Is this track on the NAS? Title first, then any of the credited artists."""
    wanted = normalise(title)
    owners = index.get(wanted)
    if not owners:
        return False
    if not artists:
        return True
    for owner in owners:
        for name in artists.split(","):
            one, other = normalise(owner), normalise(name)
            if one and other and (one in other or other in one):
                return True
    # A title alone is not enough: a cover by another artist would hide the
    # fact that the track we care about is missing.
    return False


def transition(old: dict, record: dict, now: str) -> str | None:
    """What changed for one track between two snapshots, if anything."""
    if not old:
        return None
    if old.get("available") and not record["available"]:
        record["disappeared_at"] = now
        return "unavailable"
    if not old.get("available") and record["available"]:
        record["restored_at"] = now
        return "restored"
    return None


def fold(old: dict, track: dict, now: str) -> tuple[dict, str | None]:
    """One track's record: what it is now, what it was, and which way it moved."""
    record = {
        "title": track["title"],
        "artists": track["artists"],
        "album": track.get("album", ""),
        "year": track.get("year", 0),
        "available": bool(track["available"]),
        "first_seen": old.get("first_seen", now),
        "last_seen": now,
        "disappeared_at": old.get("disappeared_at"),
        "restored_at": old.get("restored_at"),
    }
    return record, transition(old, record, now)


def merge(previous: dict, tracks: list, now: str) -> tuple[dict, list]:
    """Fold a fresh snapshot into the history. Returns (records, events).

    An event is something worth telling a person about: a track that just went
    unavailable, came back, or vanished from the playlist altogether.
    """
    records, events = {}, []
    fresh = {track["id"]: track for track in tracks}
    for track_id, track in fresh.items():
        record, kind = fold(previous.get(track_id) or {}, track, now)
        records[track_id] = record
        if kind:
            events.append((kind, record))
    for track_id, old in previous.items():
        if track_id in fresh:
            continue
        record = dict(old)
        record["last_seen"] = old.get("last_seen", now)
        record["removed_at"] = old.get("removed_at") or now
        records[track_id] = record
        if not old.get("removed_at"):
            events.append(("removed", record))
    return records, events


def acquire(records: dict, index: dict) -> list:
    """Tracks the playlist names and the NAS does not have, unavailable first."""
    out = []
    for record in records.values():
        if record.get("removed_at"):
            continue
        if has_locally(record["title"], record["artists"], index):
            continue
        out.append({
            "title": record["title"],
            "artists": record["artists"],
            "album": record.get("album", ""),
            "year": record.get("year", 0),
            "yandex_available": bool(record.get("available")),
            "unavailable_since": record.get("disappeared_at"),
        })
    out.sort(key=lambda item: (item["yandex_available"], item["artists"], item["title"]))
    return out


def fetch(playlist_id: str) -> dict:
    """Ask the browser for the playlist: it is the only thing holding the cookie."""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as handle:
        handle.write(LISTING % playlist_id)
        script = handle.name
    try:
        proc = subprocess.run(
            [sys.executable, str(CDP), "eval", "api.music.yandex", "@" + script],
            capture_output=True, text=True, timeout=180)
    finally:
        Path(script).unlink(missing_ok=True)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "cdp failed").strip()[:300])
    return json.loads(proc.stdout)


def index_rows(rows: list) -> dict:
    """{normalised title: [credited names]} from the beets rows."""
    index = {}
    for title, artist, albumartist in rows:
        names = index.setdefault(normalise(title), [])
        for name in (artist, albumartist):
            if name and name not in names:
                names.append(name)
    return index


def library() -> dict:
    return index_rows(container_json("library_index.py", timeout=900, empty=[]))


def load(path: Path = WATCH) -> dict:
    if not path.exists():
        return {"playlists": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def save(data: dict, path: Path = WATCH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def playlist(data: dict, playlist_id: str) -> dict:
    return data.setdefault("playlists", {}).setdefault(
        playlist_id, {"tracks": {}, "checked_at": None})


def sync(playlist_id: str, now: str, data: dict | None = None) -> tuple[dict, list, list]:
    """One snapshot: fetch, merge into history, compare with the NAS."""
    data = data if data is not None else load()
    answer = fetch(playlist_id)
    entry = playlist(data, playlist_id)
    entry["title"] = answer.get("title") or entry.get("title") or playlist_id
    entry["tracks"], events = merge(entry.get("tracks") or {}, answer["tracks"], now)
    entry["checked_at"] = now
    missing = acquire(entry["tracks"], library())
    return data, events, missing


EVENT_WORDS = {"unavailable": "пропал", "restored": "вернулся",
               "removed": "убран из плейлиста"}


def event_line(kind: str, record: dict) -> str:
    return "  %-10s %s — %s" % (EVENT_WORDS[kind], record["artists"], record["title"])


def missing_line(item: dict) -> str:
    flag = "" if item["yandex_available"] else "  (у Яндекса недоступен)"
    return "  НЕТ       %s — %s%s" % (item["artists"], item["title"], flag)


def report(entry: dict, missing: list, events: list, stream=sys.stdout) -> None:
    records = [r for r in entry["tracks"].values() if not r.get("removed_at")]
    gone = [r for r in records if not r.get("available")]
    removed = [r for r in entry["tracks"].values() if r.get("removed_at")]
    print("%s: %d треков, %d недоступно у Яндекса, %d нет на NAS, %d удалено из плейлиста"
          % (entry.get("title", "?"), len(records), len(gone), len(missing), len(removed)),
          file=stream)
    for kind, record in events:
        print(event_line(kind, record), file=stream)
    for item in missing:
        print(missing_line(item), file=stream)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["sync", "report", "missing"])
    parser.add_argument("playlist", nargs="?", default=DEFAULT_PLAYLIST)
    parser.add_argument("--json", action="store_true", help="print the acquisition list only")
    args = parser.parse_args()

    if not args.playlist:
        print("a playlist id is required", file=sys.stderr)
        return 2
    if args.command == "sync":
        now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        data, events, missing = sync(args.playlist, now)
        save(data)
        MISSING.write_text(json.dumps(missing, ensure_ascii=False, indent=1), encoding="utf-8")
        entry = playlist(data, args.playlist)
        if args.json:
            print(json.dumps(missing, ensure_ascii=False))
        else:
            report(entry, missing, events)
            print("список на добор: %s" % MISSING)
        return 0

    data = load()
    entry = data.get("playlists", {}).get(args.playlist)
    if not entry:
        print("плейлист ещё не снимался: %s" % args.playlist, file=sys.stderr)
        return 1
    missing = acquire(entry["tracks"], library())
    if args.command == "missing" or args.json:
        print(json.dumps(missing, ensure_ascii=False, indent=1))
    else:
        report(entry, missing, [])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
