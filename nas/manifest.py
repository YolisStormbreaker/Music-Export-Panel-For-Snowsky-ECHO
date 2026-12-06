#!/usr/bin/env python3
"""Build library manifest for the Mac export UI."""
import json
import os
import re
import sqlite3
import sys
import time

import cue_tracks
import digest

LIBRARY = "/music"
OUT = "/config/manifest.json"
SKIP_DIRS = {"@eaDir", "#recycle", "_Incoming", "_Playlists", ".incomplete", ".git", "__pycache__"}
AUDIO_EXT = {".flac", ".mp3", ".wav", ".m4a", ".ape", ".aiff", ".aif", ".ogg", ".opus", ".dsf", ".dff"}
LOSSLESS = {".flac", ".wav", ".aiff", ".aif", ".ape"}
COVER_NAMES = ("cover.jpg", "front.jpg", "folder.jpg", "cover.png", "front.png", "folder.png")
GAMES_FILE = "/config/ost-games.json"
LIBRARY_DB = "/config/library.db"
YEARS_FILE = "/config/album-years.json"

# Hand-checked years for folders beets does not manage (the soundtrack tree).
try:
    YEAR_OVERRIDES = json.load(open(YEARS_FILE, encoding="utf-8"))
except Exception:
    YEAR_OVERRIDES = {}

# Curated second level for soundtracks: franchise -> release folder -> game.
# Written by tools/ost_map.py on the Mac; an entry may be empty, which simply
# means "no second level for this release".
try:
    OST_GAMES = json.load(open(GAMES_FILE, encoding="utf-8"))
except Exception:
    OST_GAMES = {}

# Normalised album names, path -> name, written when the user approves a rename.
# The player reads the tag and the panel reads this map, so both show the same
# name without touching the folder on disk.
NAMES_FILE = "/config/album-names.json"
try:
    NAME_OVERRIDES = json.load(open(NAMES_FILE, encoding="utf-8"))
except Exception:
    NAME_OVERRIDES = {}

try:
    from mutagen import File as MFile
except Exception:
    MFile = None

# One spelling per genre family, shared with the panel. Deployed next to this
# file in /config; if it is missing the raw tag is used unchanged.
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from genre_map import canonical_genre
except Exception:
    def canonical_genre(text):
        return text


def library_years():
    """Folder -> year, straight from beets: the tags are not always readable.

    Some files refuse to be parsed by mutagen (and so by probe), yet beets has
    their year. Taking the most common year per folder keeps a stray track from
    deciding the album's year.
    """
    try:
        con = sqlite3.connect(LIBRARY_DB)
        rows = con.execute("select path, year from items where year > 0").fetchall()
        con.close()
    except Exception:
        return {}
    counts = {}
    for path, year in rows:
        if isinstance(path, bytes):
            path = path.decode("utf-8", "replace")
        path = str(path)
        # beets stores what was imported: relative to the music root in this
        # library, absolute "/config/Music/..." in older rows
        for prefix in ("/config/Music/", "/music/"):
            if path.startswith(prefix):
                path = path[len(prefix):]
                break
        if path.startswith("/"):
            continue
        folder = os.path.dirname(path)
        counts.setdefault(folder, {})
        counts[folder][int(year)] = counts[folder].get(int(year), 0) + 1
    return {folder: max(years.items(), key=lambda kv: kv[1])[0]
            for folder, years in counts.items()}


def album_dirs():
    for root, dirs, files in os.walk(LIBRARY):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        audio = [f for f in files if os.path.splitext(f)[1].lower() in AUDIO_EXT]
        if audio:
            yield root, audio, files


def first_tag(tags, names):
    """One string out of a mutagen tag map, whatever the container calls it."""
    for name in names:
        value = tags.get(name)
        if not value:
            continue
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        value = str(value).strip()
        if value:
            return value
    return ""


def probe(path):
    info = {"codec": os.path.splitext(path)[1].lower().lstrip("."),
            "bitrate": None, "samplerate": None, "bits": None, "genre": "", "album": "",
            "year": 0}
    if MFile is None:
        return info
    try:
        f = MFile(path)
        if f and getattr(f, "info", None):
            i = f.info
            info["bitrate"] = int(getattr(i, "bitrate", 0) or 0) or None
            info["samplerate"] = getattr(i, "sample_rate", None)
            info["bits"] = getattr(i, "bits_per_sample", None)
        if f and getattr(f, "tags", None):
            info["genre"] = first_tag(f.tags, ("genre", "GENRE", "TCON"))
            info["album"] = first_tag(f.tags, ("album", "ALBUM", "TALB", "\xa9alb"))
            info["year"] = tag_year(first_tag(
                f.tags, ("date", "DATE", "year", "YEAR", "TDRC", "TYER",
                         "\xa9day", "originaldate", "ORIGINALDATE")))
    except Exception:
        pass
    return info


def tag_year(value):
    """A plausible release year out of a date tag, or 0.

    Tags carry "2017", "2017-08-01", sometimes "0000"; only a year that could
    be real is taken, so a broken tag cannot poison the manifest.
    """
    m = re.search(r"(?<!\d)(19|20)\d{2}(?!\d)", str(value or ""))
    if not m:
        return 0
    year = int(m.group(0))
    return year if 1900 <= year <= 2100 else 0


def main():
    albums = []
    db_years = library_years()
    total_files = 0
    for root, audio, files in album_dirs():
        total_files += len(audio)
        rel = os.path.relpath(root, LIBRARY)
        parts = rel.split(os.sep)
        artist = parts[0]
        folder_name = parts[-1]
        album_name = NAME_OVERRIDES.get(rel) or folder_name
        category = parts[1] if len(parts) >= 3 else ""
        year = None
        # The year stays on the folder: a normalised name drops it on purpose.
        # It may sit behind a list counter ("01.1) 2002 - ...") or stay on the
        # parent when the folder itself is a disc (".../2013 - Album/CD1").
        m = re.match(r"^\s*(\d{4})(?!\d)", folder_name)
        if not m:
            m = re.search(r"(?<!\d)(19|20)\d{2}(?!\d)", folder_name)
        if not m and re.match(r"^(cd|disc|диск)\s*\d+", folder_name, re.I):
            parent_name = os.path.basename(os.path.dirname(root))
            m = re.search(r"(?<!\d)(19|20)\d{2}(?!\d)", parent_name)
        if m:
            year = int(m.group(0)[:4])
        size = 0
        for f in audio:
            try:
                size += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
        # Soundtracks live in a hand-built tree: Soundtracks/<franchise>/<release>/<disc>.
        # Beets never touches them (see flac-batch.sh), so the panel has to show
        # them by folder instead of by tags.
        in_ost_tree = parts[0].lower() == "soundtracks"
        # word boundaries: "Hostile", "Nostalgia" and "Ghosts" must not match "ost"
        is_ost = in_ost_tree or bool(re.search(
            r"(?i)(?<![a-zа-яё])(ost|саундтрек|gamerip)(?![a-zа-яё])"
            r"|original soundtrack|original score|video game soundtrack|music from the game",
            rel))
        # group only inside the deliberate tree; an OST single by an artist keeps
        # its own artist folder as the group
        ost_group = parts[1] if in_ost_tree and len(parts) > 2 else (artist if is_ost else "")
        ost_game = ""
        if in_ost_tree and len(parts) > 2:
            # keyed by the path inside the franchise: releases may be nested
            # in a game folder, or share a leaf name
            ost_game = (OST_GAMES.get(parts[1]) or {}).get("/".join(parts[2:]), "")
        ost_depth = len(parts) if in_ost_tree else 0
        # the database carries the year a human verified; the folder name and
        # the tag are only fallbacks, and a folder year outside 1900..2100 is a
        # numbering artefact ("0021 - Heat Waves"), not a year
        if year and not (1900 <= year <= 2100):
            year = None
        year = db_years.get(rel) or YEAR_OVERRIDES.get(rel) or year
        first = probe(os.path.join(root, sorted(audio)[0]))
        if not year and first.get("year"):
            year = first["year"]
        # The tag travels with the files, the folder name does not: beets
        # re-laid a few albums from their tags, which left the path-keyed map
        # behind. Soundtracks are excluded - one tag covers a whole game tree.
        if rel not in NAME_OVERRIDES and not in_ost_tree and first.get("album"):
            album_name = first["album"]
        # the share is case-insensitive over SMB but the real name matters to
        # `cat` over ssh, so resolve the cover by lowercased listing
        by_lower = {f.lower(): f for f in files if os.path.isfile(os.path.join(root, f))}
        cover_file = ""
        for c in COVER_NAMES:
            real = by_lower.get(c.lower())
            if real:
                cover_file = real
                break
        has_cover = bool(cover_file)
        exts = sorted({os.path.splitext(f)[1].lower() for f in audio})
        lossless = all(e in LOSSLESS for e in exts)
        # one image plus a cue is a multi-track album; the player reads the cue,
        # and the row must not claim the album has a single track
        sheet = cue_tracks.find(root, audio)
        albums.append({
            "path": rel,
            "artist": artist,
            "album": album_name,
            "category": category,
            "year": year,
            "tracks": len(sheet["tracks"]) if sheet else len(audio),
            "cue_file": sheet["cue"] if sheet else "",
            "digest": digest.album_digest(root, audio),
            "size_bytes": size,
            "formats": exts,
            "lossless": lossless,
            "bitrate": first["bitrate"],
            "samplerate": first["samplerate"],
            "bits": first["bits"],
            "has_cover": has_cover,
            "cover_file": cover_file,
            "best_edition": True,
            "is_ost": is_ost,
            "ost_group": ost_group,
            "ost_depth": ost_depth,
            "ost_game": ost_game,
            "genre": canonical_genre(first["genre"]),
        })
    albums.sort(key=lambda a: (a["artist"].lower(), a["year"] or 0, a["album"].lower()))
    out = {
        "generated": int(time.time()),
        "library": "music",
        "albums_total": len(albums),
        "files_total": total_files,
        "albums": albums,
    }
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, OUT)
    print("albums:", len(albums), "files:", total_files)


if __name__ == "__main__":
    sys.exit(main())
