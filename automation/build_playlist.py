"""Build the Wavelengths M3U from the library and write it to the card.

The plan is analysis/playlist-wavelengths.json: every track of the Yandex
playlist, including the ones Yandex itself marks unavailable — those are the
tracks that vanish from streaming and the reason this library exists. Paths are
resolved through the panel's API (manifest -> album tracks), the same view the
player uses, so the playlist gets exactly what the panel sees.

    python3 tools/build_playlist.py --dry
    python3 tools/build_playlist.py            # writes the card copy
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN = Path(os.environ.get("MUSIC_EXPORT_PLAN", ROOT / "analysis" / "playlist-wavelengths.json"))
CARD = Path(os.environ["MUSIC_EXPORT_CARD"]) if os.environ.get("MUSIC_EXPORT_CARD") else None
NAME = os.environ.get("MUSIC_EXPORT_PLAYLIST", "Life is Strange - Wavelengths")
PANEL = os.environ.get("MUSIC_EXPORT_PANEL", "http://127.0.0.1:8777")
# "Sæglópur (2025 Remaster)" is the same track; "(DJDS Remix)" is not.
REMASTER = re.compile(r"\s*\([^)]*remaster[^)]*\)\s*$", re.I)


def same_title(left: str, right: str) -> bool:
    def key(text):
        return REMASTER.sub("", text or "").strip().lower()
    return key(left) == key(right)


def api(path: str):
    with urllib.request.urlopen(PANEL + path, timeout=180) as response:
        return json.load(response)


def m3u_text(entries: list[dict], name: str = NAME, playlist_id: str = "") -> str:
    """The file the player reads: comments carry identity, paths are relative."""
    lines = ["#EXTM3U", "#MXID:" + playlist_id, "#PLAYLIST:" + name]
    for item in entries:
        lines.append("#EXTINF:%d,%s - %s" % (int(item.get("duration") or 0),
                                             item["artist"], item["title"]))
        if item.get("start") is not None:
            lines.append("#GNARLYR-START:%d" % int(round(float(item["start"]) * 1000)))
        if item.get("end") is not None:
            lines.append("#GNARLYR-END:%d" % int(round(float(item["end"]) * 1000)))
        lines.append(item["path"])
    return "\n".join(lines) + "\n"


def resolve(title: str, artist: str, albums: list[dict], cache: dict,
            planned: set | None = None) -> tuple[str, str, int, float | None, float | None] | None:
    """First path whose track title matches, among the albums that artist owns.

    Albums the plan names come first: the same track often sits on a compilation
    the artist shares, and the compilation is the wrong answer.
    """
    ordered = sorted(albums, key=lambda a: 0 if planned and a.get("album") in planned else 1)
    for album in ordered:
        if artist.lower() not in (album.get("artist") or "").lower():
            continue
        found = track_in(album, title, cache)
        if found:
            return found
    return None


def album_tracks(album: dict, cache: dict) -> list[dict]:
    """The album's track list, asked once per path per run."""
    key = album["path"]
    if key not in cache:
        try:
            cache[key] = api("/api/album/tracks?path=" + urllib.parse.quote(key))["tracks"]
        except Exception:
            cache[key] = []
    return cache[key]


def track_in(album: dict, title: str, cache: dict):
    """(path, album, seconds) of the matching track, or None."""
    for track in album_tracks(album, cache):
        if same_title(track.get("title", ""), title):
            return (album["path"] + "/" + track["file"], album["album"],
                    int(round(track.get("duration") or 0)),
                    track.get("start"), track.get("end"))
    return None


def collect_entries(tracks: list[dict], albums: list[dict], planned: set,
                    cache: dict) -> tuple[list[dict], list[str]]:
    """Resolve the plan against the library. Returns (entries, missing labels)."""
    entries, missing, seen = [], [], set()
    for track in tracks:
        title = (track.get("title") or "").strip()
        artist = (track.get("artists") or "").split(",")[0].strip()
        if not title:
            continue
        found = resolve(title, artist, albums, cache, planned)
        if not found:
            missing.append("%s — %s" % (artist, title))
            continue
        key = (found[0], found[3])
        if key in seen:
            continue
        seen.add(key)
        entries.append({"path": found[0], "album": found[1], "title": title,
                        "artist": artist, "duration": found[2],
                        "start": found[3], "end": found[4]})
    return entries, missing


def load_plan() -> tuple[list[dict], set]:
    """The playlist as Yandex holds it: title, artists, the albums it appears on.

    An unavailable track still has a title and an artist, and that is all the
    resolver needs — the album list may be empty exactly for those.
    """
    raw = json.loads(PLAN.read_text(encoding="utf-8"))["tracks"]
    tracks = [{
        "title": item["title"],
        # "Hot Chip, Joe Goddard, …" — the first name is the album artist.
        "artists": (item.get("artists") or "").split(",")[0].strip(),
        "albums": [a.get("title") for a in (item.get("albums") or []) if a.get("title")],
    } for item in raw if item.get("title")]
    planned = {name for track in tracks for name in track["albums"]}
    return tracks, planned


def report(entries: list[dict], missing: list[str], expected: int) -> None:
    print("найдено %d из %d" % (len(entries), expected))
    for item in entries:
        print("  %-40s %s" % (item["title"][:40], item["path"][:72]))
    if missing:
        print("не найдено: " + "; ".join(missing))


def nas_identity(name: str = NAME) -> str:
    """The id of the playlist already on the NAS, so a rebuild keeps its identity."""
    try:
        data = api("/api/playlists")
        for item in data.get("playlists", []):
            if item.get("name") == name:
                return item.get("id") or ""
    except Exception:
        pass
    return ""


def save_nas(entries: list[dict], name: str = NAME, playlist_id: str = "") -> dict:
    """Write the playlist into /music/_Playlists through the panel; returns its id.

    The card gets a replica, the NAS has the original — both carry one #MXID, so
    the player and the panel agree on which playlist is which.
    """
    body = json.dumps({"id": playlist_id or uuid.uuid4().hex, "entries": entries}).encode("utf-8")
    request = urllib.request.Request(
        PANEL + "/api/playlists/" + urllib.parse.quote(name), data=body, method="PUT",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.load(response)


def write_card(entries: list[dict], playlist_id: str, card: Path | None = None) -> Path | None:
    """Write the M3U to the card; None when the card is not mounted."""
    card = card or CARD
    if card is None or not card.exists():
        return None
    target = card / (NAME + ".m3u")
    target.write_text(m3u_text(entries, NAME, playlist_id), encoding="utf-8")
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry", action="store_true")
    parser.add_argument("--id", default="")
    args = parser.parse_args()

    tracks, planned = load_plan()
    entries, missing = collect_entries(tracks, api("/api/manifest")["albums"], planned, {})
    expected = len(tracks)
    report(entries, missing, expected)
    if args.dry:
        return 0
    if not entries:
        print("нечего писать")
        return 1
    saved = save_nas(entries, NAME, args.id or nas_identity())
    target = write_card(entries, saved.get("id") or args.id)
    if target is None:
        print("карта не подключена: %s" % CARD)
        return 1
    print("записано: %s (%d байт)" % (target, target.stat().st_size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
