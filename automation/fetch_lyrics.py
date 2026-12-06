"""Fill missing lyrics from LRCLIB, falling back to lyrics.ovh.

Why these two, measured from this network on 2026-12-06: LRCLIB answers in
0.1–0.4 s, covers Russian tracks (Animal ДжаZ, Anacondaz found), returns a
duration and an `instrumental` flag; lyrics.ovh answers in about a second but
its catalogue is mostly Western. Yandex needs a signed request and Deezer does
not expose lyrics at all.

    python3 tools/fetch_lyrics.py --limit 20 --dry
    python3 tools/fetch_lyrics.py            # everything still missing

A track is accepted only when the artist matches, the title matches after
normalisation, and the duration is within five seconds — LRCLIB is a wiki and
has covers and live versions under the same names. Instrumentals are recorded
in the state file and never asked again. The tag is written on the NAS through
`lyrics_io.py --write`, and the state lives in analysis/lyrics-state.json, so an
interrupted run resumes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / "analysis" / "lyrics-state.json"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
        os.environ.get("MUSIC_EXPORT_NAS_HOST", "nas-root")]
LIST = ("export PATH=$PATH:/usr/local/bin; docker exec -u abc beets python3 "
        "/config/lyrics_io.py --list%s")
WRITE = ("export PATH=$PATH:/usr/local/bin; docker exec -i -u abc beets python3 "
         "/config/lyrics_io.py --write")
LRCLIB = "https://lrclib.net/api/search?%s"
FALLBACK = "https://api.lyrics.ovh/v1/%s/%s"
USER_AGENT = "music-export/1.0 (personal library)"
CHUNK = 25
TOLERANCE = 5.0


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def normalise(text: str) -> str:
    text = (text or "").lower().replace("ё", "е").replace("’", "'")
    text = re.sub(r"\s*\([^)]*\)\s*$", "", text)
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def pending(limit: int) -> list[dict]:
    command = LIST % ((" --limit %d" % limit) if limit else "")
    proc = subprocess.run(SSH + [command], capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "list failed").strip()[:300])
    return json.loads(proc.stdout or "[]")


def fetch(url: str, timeout: float = 20.0):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def pick(track: dict, rows: list) -> dict | None:
    """The one row that is this recording, or nothing."""
    want_title = normalise(track["title"])
    want_artist = normalise(track["artist"])
    length = track.get("duration") or 0
    for row in rows:
        if normalise(row.get("trackName", "")) != want_title:
            continue
        artist = normalise(row.get("artistName", ""))
        if want_artist and artist and want_artist not in artist and artist not in want_artist:
            continue
        if length and row.get("duration"):
            if abs(float(row["duration"]) - float(length)) > TOLERANCE:
                continue
        return row
    return None


def from_lrclib(track: dict) -> tuple[str, dict] | None:
    query = urllib.parse.urlencode({
        "track_name": track["title"], "artist_name": track["artist"],
    })
    try:
        rows = fetch(LRCLIB % query)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    if not isinstance(rows, list):
        return None
    row = pick(track, rows)
    if row is None:
        return None
    if row.get("instrumental"):
        return "", row
    text = (row.get("plainLyrics") or "").strip()
    return (text, row) if text else None


def from_ovh(track: dict) -> str | None:
    url = FALLBACK % (urllib.parse.quote(track["artist"]), urllib.parse.quote(track["title"]))
    try:
        body = fetch(url, timeout=20)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None
    text = (body.get("lyrics") or "").strip()
    return text or None


def write_tags(payload: dict) -> int:
    if not payload:
        return 0
    proc = subprocess.run(SSH + [WRITE], input=json.dumps(payload, ensure_ascii=False),
                          capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        print("  запись не удалась:", (proc.stderr or "").strip()[:200], file=sys.stderr)
        return 0
    try:
        return int((proc.stdout or "0").strip().split(":")[-1])
    except ValueError:
        return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args()

    state = load_state()
    # the database limit is applied before the state filter, so asking for
    # --limit 20 would otherwise re-read the same already-missing first 20
    tracks = [track for track in pending(0)
              if state.get(track["rel"], {}).get("status") not in ("missing", "instrumental")]
    if args.limit:
        tracks = tracks[:args.limit]
    print("к запросу:", len(tracks))
    found = missed = instrumental = 0
    batch = {}
    waiting = []

    def flush():
        """State says found only after the tag really landed in the file."""
        nonlocal batch, waiting
        if not batch:
            return
        if not args.dry:
            written = write_tags(batch)
            if written == len(batch):
                for rel in waiting:
                    state[rel] = {"status": "found", "when": int(time.time())}
            else:
                # a failed batch must not look finished on the next run
                for rel in waiting:
                    state[rel] = {"status": "missing", "when": int(time.time()),
                                  "write": "failed"}
            save_state(state)
        batch = {}
        waiting = []

    for index, track in enumerate(tracks, 1):
        result = from_lrclib(track)
        text = ""
        if result is not None:
            text = result[0]
        if not text and (result is None or result[0] != ""):
            text = from_ovh(track) or ""
        if result is not None and result[0] == "" and not text:
            instrumental += 1
            state[track["rel"]] = {"status": "instrumental", "when": int(time.time())}
            save_state(state) if not args.dry else None
        elif text:
            found += 1
            batch[track["path"]] = text
            waiting.append(track["rel"])
        else:
            missed += 1
            state[track["rel"]] = {"status": "missing", "when": int(time.time())}
            save_state(state) if not args.dry else None
        if index % 10 == 0 or index == len(tracks):
            print("  %d/%d · найдено %d · инструментал %d · пусто %d"
                  % (index, len(tracks), found, instrumental, missed))
        if len(batch) >= CHUNK:
            flush()
        time.sleep(0.7)
    flush()
    if not args.dry:
        save_state(state)
    print("\nитог: найдено %d, инструментал %d, без текста %d" % (found, instrumental, missed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
