"""Second lyrics pass: looser LRCLIB matching for the tracks the strict pass missed.

The first pass required a normalised title to match exactly, the artist to be a
substring and the duration to be within five seconds. That rejects remixes,
deluxe editions, featured credits and Russian titles with different punctuation.
This pass searches by album and by free text, cleans the title first and scores
the candidates, but still refuses anything whose duration or title does not fit.

    python3 tools/fetch_lyrics_pass2.py --limit 50 --dry
    python3 tools/fetch_lyrics_pass2.py

State stays in analysis/lyrics-state.json: found tracks are remembered, so this
pass is resumable and never asks for the same track twice.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import random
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
        "/config/lyrics_io.py --list")
WRITE = ("export PATH=$PATH:/usr/local/bin; docker exec -i -u abc beets python3 "
         "/config/lyrics_io.py --write")
LRCLIB = "https://lrclib.net/api/search?%s"
USER_AGENT = "music-export/1.0 (personal library)"
CHUNK = 25
TITLE_MIN = 0.80
ARTIST_MIN = 0.55
ALBUM_BONUS = 0.10


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def normalise(text: str) -> str:
    text = (text or "").lower().replace("ё", "е").replace("’", "'")
    text = re.sub(r"\s*[\(\[].*?[\)\]]", " ", text)
    text = re.sub(r"\s+-\s+(remaster(ed)?|deluxe|expanded|bonus|single|radio edit).*$", " ", text)
    text = re.sub(r"\b(feat|ft|featuring)\b.*$", " ", text)
    text = re.sub(r"[^\w]+", " ", text)
    return " ".join(text.split())


def ratio(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    return difflib.SequenceMatcher(None, left, right).ratio()


def fetch(params: dict) -> list:
    url = LRCLIB % urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = json.load(response)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return []
    return body if isinstance(body, list) else []


def plain(row: dict) -> str:
    text = (row.get("plainLyrics") or "").strip()
    if not text:
        synced = (row.get("syncedLyrics") or "").strip()
        if synced:
            text = "\n".join(re.sub(r"^\[\d+:\d+(?:\.\d+)?\]\s*", "", line)
                             for line in synced.splitlines())
    return text.strip()


def choose(track: dict, rows: list) -> tuple[dict | None, str]:
    title = normalise(track["title"])
    artist = normalise(track["artist"])
    album = normalise(track.get("album", ""))
    length = float(track.get("duration") or 0)
    best, best_score = None, 0.0
    for row in rows:
        row_title = normalise(row.get("trackName", ""))
        row_artist = normalise(row.get("artistName", ""))
        row_album = normalise(row.get("albumName", ""))
        title_score = ratio(title, row_title)
        artist_score = ratio(artist, row_artist)
        album_score = ratio(album, row_album)
        if max(title_score, ratio(title, row_album)) < TITLE_MIN:
            continue
        if artist_score < ARTIST_MIN and album_score < 0.75:
            continue
        if length and row.get("duration"):
            delta = abs(float(row["duration"]) - length)
            if delta > (15 if length > 360 else 8):
                continue
        else:
            delta = 0.0
        score = title_score + artist_score * 0.35 + album_score * ALBUM_BONUS - delta / 100.0
        if score > best_score:
            best, best_score = row, score
    return best, ("duration" if best and length else "title")


def lookup(track: dict) -> tuple[str, dict | None, str]:
    """The lyrics, an instrumental marker, or a miss; query kind for the log."""
    title = track["title"]
    clean = normalise(title) or title
    attempts = [
        ("strict", {"track_name": title, "artist_name": track["artist"], "album_name": track.get("album", "")}),
        ("clean", {"track_name": clean, "artist_name": track["artist"]}),
        ("album", {"artist_name": track["artist"], "album_name": track.get("album", "")}),
        ("text", {"q": track["artist"] + " " + clean}),
    ]
    seen = set()
    for kind, params in attempts:
        rows = fetch(params)
        rows = [row for row in rows if row.get("id") not in seen]
        seen.update(row.get("id") for row in rows)
        row, basis = choose(track, rows)
        if row is None:
            continue
        if row.get("instrumental"):
            return "instrumental", row, kind + "/" + basis
        text = plain(row)
        if text and len(text) > 10:
            return text, row, kind + "/" + basis
    return "", None, ""


def pending(limit: int) -> list[dict]:
    proc = subprocess.run(SSH + [LIST], capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "list failed").strip()[:300])
    return json.loads(proc.stdout or "[]")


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
    parser.add_argument("--random", action="store_true",
                        help="take a random sample instead of the first N")
    args = parser.parse_args()

    state = load_state()
    all_tracks = pending(0)
    tracks = [track for track in all_tracks
              if state.get(track["rel"], {}).get("status") == "missing"]
    if args.limit and args.random:
        tracks = random.Random(20261206).sample(tracks, min(args.limit, len(tracks)))
    elif args.limit:
        tracks = tracks[:args.limit]
    print("к запросу:", len(tracks), "| всего без текста:", len(all_tracks))
    found = instrumental = 0
    batch = {}
    waiting = []
    examples = []

    def flush():
        nonlocal batch, waiting
        if not batch:
            return
        if not args.dry:
            written = write_tags(batch)
            if written == len(batch):
                for rel in waiting:
                    state[rel] = {"status": "found", "when": int(time.time()), "source": "lrclib2"}
            else:
                for rel in waiting:
                    state[rel] = {"status": "missing", "when": int(time.time()),
                                  "write": "failed"}
            save_state(state)
        batch = {}
        waiting = []

    for index, track in enumerate(tracks, 1):
        text, row, basis = lookup(track)
        if text == "instrumental":
            instrumental += 1
            state[track["rel"]] = {"status": "instrumental", "when": int(time.time()), "source": "lrclib2"}
            if not args.dry:
                save_state(state)
            if len(examples) < 8:
                examples.append("instrumental: %s — %s" % (track["artist"], track["title"]))
        elif text:
            found += 1
            batch[track["path"]] = text
            waiting.append(track["rel"])
            if len(examples) < 8:
                examples.append("%s — %s -> %s (%.0f c, %s)" % (
                    track["artist"], track["title"], row.get("trackName"), row.get("duration") or 0, basis))
        if index % 10 == 0 or index == len(tracks):
            print("  %d/%d · найдено %d · инструментал %d" % (index, len(tracks), found, instrumental))
        if len(batch) >= CHUNK:
            flush()
        time.sleep(0.7)
    flush()
    if not args.dry:
        save_state(state)
    print("\nитог: найдено %d, инструментал %d, из %d" % (found, instrumental, len(tracks)))
    for line in examples:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
