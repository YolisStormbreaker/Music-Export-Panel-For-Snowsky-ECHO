"""Read lyrics tasks from the beets database: pending tracks, or write tags.

Runs inside the beets container, where the library and mutagen live.

    python3 /config/lyrics_io.py --list --limit 50
    echo '{"/music/A/B/01.flac": "text"}' | python3 /config/lyrics_io.py --write

`--list` prints the tracks that have no lyrics yet, with the fields a lyrics
lookup needs. `--write` takes a JSON map of file path -> lyrics and stores it in
the tag the format understands.
"""
import argparse
import json
import sys

from beets.library import Library
from mutagen import File as MFile

DB = "/config/library.db"
PREFIXES = ("/config/Music/", "/music/")


def relative(path: str) -> str:
    for prefix in PREFIXES:
        if path.startswith(prefix):
            return path[len(prefix):]
    return path


def pending(limit: int) -> list[dict]:
    library = Library(DB)
    out = []
    for item in library.items():
        if (item.lyrics or "").strip():
            continue
        path = item.path.decode("utf-8", "replace") if isinstance(item.path, bytes) else item.path
        rel = relative(path)
        out.append({
            # beets stores /config/Music in old rows; inside the container the
            # library is mounted at /music, and that is the path mutagen can open
            "path": "/music/" + rel,
            "rel": rel,
            "artist": (item.artist or item.albumartist or "").strip(),
            "title": (item.title or "").strip(),
            "album": (item.album or "").strip(),
            "duration": int(item.length or 0),
        })
        if limit and len(out) >= limit:
            break
    return out


def write(payload: dict) -> int:
    """Tags and the database together: the database is what `--list` reads."""
    library = Library(DB)
    by_rel = {}
    for item in library.items():
        stored = item.path.decode("utf-8", "replace") if isinstance(item.path, bytes) else item.path
        by_rel[relative(stored)] = item
    written = 0
    for path, text in payload.items():
        if not text or not str(text).strip():
            continue
        try:
            audio = MFile(path, easy=True)
            if audio is None:
                continue
            audio["lyrics"] = str(text).strip()
            audio.save()
            item = by_rel.get(relative(path))
            if item is not None:
                item.lyrics = str(text).strip()
                item.store()
            written += 1
        except Exception as exc:
            print("не записалось:", path[-60:], type(exc).__name__, file=sys.stderr)
    return written


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--read", default="")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    if args.list:
        print(json.dumps(pending(args.limit), ensure_ascii=False))
        return 0
    if args.read:
        try:
            audio = MFile(args.read, easy=True)
            text = (audio.get("lyrics", [""])[0] if audio else "") or ""
        except Exception:
            text = ""
        print(json.dumps({"lyrics": text.strip()}, ensure_ascii=False))
        return 0
    if args.write:
        payload = json.load(sys.stdin)
        print("записано:", write(payload))
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
