#!/usr/bin/env python3
"""Queue one artist's albums in Nicotine+ by searching and picking at run time.

Why a script instead of a fixed list: Soulseek shares move. A folder that was
there an hour ago is offline now, and the plugin's folder download has to map a
folder through the user's (often huge) share list. Searching at the moment of
download and passing explicit file paths is the reliable route.

    python3 tools/sw_fetch.py --artist "Taylor Swift" --albums analysis/taylor-swift-albums.json
    python3 tools/sw_fetch.py --artist "Taylor Swift" --albums ... --only Lover --dry

Talks to the nicotine container through `docker exec ... call.py`, one JSON
request per call. Prints a table and appends it to analysis/sw-fetch.log.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

from nas_query import container_json

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
        os.environ.get("MUSIC_EXPORT_NAS_HOST", "nas-root")]
CALL = ("export PATH=$PATH:/usr/local/bin; docker exec -i nicotine python3 "
        "/data/plugins/soulseek_api/call.py")

REJECT = re.compile(
    r"karaoke|live|remix|demo|instrumental|nightcore|dj.mix|compilation|collection|"
    r"discography|anthology|eras tour|stadium tour|tour edition|playlist|acoustic|stripped|"
    r"sessions|radio|special|interview|commentary|clean|a cappella|big machine|"
    r"surprise|hits|track by track|karaoke", re.I)
DISC = re.compile(r"(^|[\\/ ])(cd|disc)[ _-]?\d+\s*$", re.I)


def norm(text: str) -> str:
    text = (text or "").lower().replace("\u2019", "'")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def call(path: str, body: dict | None = None, timeout: int = 120) -> dict:
    payload = json.dumps({"path": path, "body": body} if body else {"path": path})
    if os.environ.get("SSH_AUTH_SOCK") is None:
        raise RuntimeError("SSH_AUTH_SOCK is not set; start ssh-agent or 1Password")
    proc = subprocess.run(SSH + [CALL], input=payload, capture_output=True,
                          text=True, timeout=timeout)
    text = (proc.stdout or "").strip()
    if not text:
        raise RuntimeError((proc.stderr or "empty answer").strip()[:300])
    return json.loads(text)


def quality_rank(quality: str) -> int:
    """Higher bit depth first, then sample rate; lossy never chosen."""
    if "kbps" in quality:
        return -1
    match = re.search(r"(\d+(?:\.\d+)?)\s*kHz\s*/\s*(\d+)\s*bit", quality or "", re.I)
    if match:
        return int(match.group(2)) * 1000 + int(float(match.group(1)))
    return 1 if "flac" in (quality or "").lower() else 0


def folder_ok(name: str, title: str, year: int, tv: bool) -> bool:
    if DISC.search(name):
        return False
    if REJECT.search(name):
        return False
    if norm(title) not in norm(name):
        return False
    if year and not re.search(r"\b%d\b" % year, name):
        return False
    is_tv = bool(re.search(r"taylor'?s version", name.lower()))
    return is_tv == tv


REMIX = re.compile(r"\b(remix|rework|dub|extended edit)\b", re.I)


def looks_like_remixes(files: list[dict]) -> bool:
    """A folder of remixes wears the album's name; the file names betray it."""
    names = [f.get("path", "").rsplit("\\", 1)[-1] for f in files]
    loud = sum(1 for name in names if REMIX.search(name))
    return loud * 2 > len(names)


def pick(files: list, title: str, year: int, tv: bool) -> list[dict]:
    """Candidate folders, best first, each with the exact files to queue."""
    groups = {}
    for item in files:
        folder = item.get("folder") or ""
        if not folder_ok(folder, title, year, tv):
            continue
        if not item.get("lossless") or (item.get("ext") or "").lower() != "flac":
            continue
        not_free = not item.get("free_slots", True)
        key = (item.get("user"), folder)
        group = groups.setdefault(key, {"user": item.get("user"), "folder": folder,
                                        "quality": item.get("quality", ""),
                                        "files": [], "free": not not_free})
        group["files"].append({"path": item["path"], "size": item.get("size", 0)})
    def worth_trying(files):
        reason = contamination([f["path"].rsplit("\\", 1)[-1] for f in files])
        # "15 of 30 files are commentary" is the radio special: a release the
        # user wants. A folder where every title repeats without commentary is
        # just a doubled rip.
        return not looks_like_remixes(files) and not (reason and "commentary" not in reason)

    groups = {key: value for key, value in groups.items() if worth_trying(value["files"])}
    ranked = sorted(groups.values(),
                    key=lambda g: (g["free"], quality_rank(g["quality"]), len(g["files"])),
                    reverse=True)
    return [g for g in ranked if 8 <= len(g["files"]) <= 40]


def queue_one(cand: dict, title: str, place: int, dry: bool) -> dict | None:
    """Queue one candidate; None when it refuses and the next one should be tried."""
    if dry:
        return {"album": title, "status": "dry: " + cand["user"], "tried": 1,
                "files": len(cand["files"]), "quality": cand["quality"]}
    queued = call("/download", {"user": cand["user"], "files": cand["files"]})
    got = int(queued.get("queued") or 0) if isinstance(queued, dict) else 0
    if not got:
        return None
    return {"album": title, "status": "в очереди", "tried": place, "files": got,
            "quality": cand["quality"], "user": cand["user"], "folder": cand["folder"]}


def run_album(artist: str, album: dict, dry: bool) -> dict:
    title, year, tv = album["album"], int(album["year"]), bool(album.get("tv"))
    query = ("%s %s %d" % (artist, title, year)) if year else ("%s %s" % (artist, title))
    answer = call("/search", {"query": query, "seconds": 20, "folders": 40})
    cands = pick(answer.get("results") or [], title, year, tv)
    if not cands:
        return {"album": title, "status": "не найдено", "tried": 0}
    for place, cand in enumerate(cands[:3], 1):
        row = queue_one(cand, title, place, dry)
        if row:
            return row
        time.sleep(1)
    return {"album": title, "status": "все кандидаты отказали", "tried": 3}


def incoming_tags() -> dict:
    """Every loose file in _Incoming grouped by its album tag, read in the container."""
    return container_json("verify_incoming.py")


COMMENTARY = re.compile(r"commentary|interview|karaoke|a cappella", re.I)


def base_title(file_name: str) -> str:
    """A track title without its number, extension or parenthetical notes."""
    stem = re.sub(r"\.[a-z0-9]{2,5}$", "", file_name, flags=re.I)
    stem = re.sub(r"^\s*\d+[\s._-]*", "", stem)
    stem = re.sub(r"\s*\([^)]*\)\s*$", "", stem)
    return " ".join(stem.lower().split())


def contamination(file_names: list) -> str:
    """Why a downloaded album is not the album, or "" when it looks clean.

    A folder named "Taylor Swift (2006)" held 30 files for a 12-track record:
    every song twice, one copy a radio commentary. The album tag was right, so
    only the file list betrays it.
    """
    if not file_names:
        return ""
    noisy = sum(1 for name in file_names if COMMENTARY.search(name))
    if noisy:
        return "%d of %d files are commentary" % (noisy, len(file_names))
    bases = [base_title(name) for name in file_names]
    repeated = len(bases) - len(set(bases))
    if repeated >= max(2, len(bases) // 6):
        return "%d duplicate titles" % repeated
    return ""


def compare_expected(titles: list, found: dict) -> tuple[list, list]:
    """Which requested albums arrived as themselves, and which did not."""
    def norm(text):
        text = (text or "").lower().replace("\u2019", "'")
        text = re.sub(r"\s*\([^)]*remaster[^)]*\)\s*$", "", text)
        return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())

    seen = {norm(key.split("\t")[0]): key for key in found}
    ok, bad = [], []
    for title in titles:
        key = seen.get(norm(title))
        reason = contamination(found[key]) if key is not None else ""
        # a commentary edition is a release the user wants; a doubled rip is not
        if key is not None and (not reason or "commentary" in reason):
            ok.append(title)
        else:
            bad.append(title)
    return ok, bad


def verify(albums: list, found: dict | None = None) -> int:
    """Did the downloads land as the albums we asked for?

    The picker only sees folder names; a folder called "Taylor Swift (2006)"
    can hold a radio special. The album tag is the only honest check, and it is
    available after the files arrive.
    """
    found = incoming_tags() if found is None else found
    titles = [a["album"] for a in albums]
    ok, bad = compare_expected(titles, found)
    for title in ok:
        print("ok        %s" % title)
    for title in bad:
        print("НЕ ТА      %s" % title)
    for key, names in found.items():
        reason = contamination(names)
        if reason and any(norm(a["album"]) == norm(key.split("\t")[0]) for a in albums):
            label = "издание" if "commentary" in reason else "мусор"
            print("%-10s %s: %s" % (label, key.split("\t")[0], reason))
    if bad:
        print("\nв _Incoming лежит не то, что просили:", ", ".join(bad))
        print("теги найденных альбомов:", "; ".join(k.split("\t")[0] for k in found)[:300])
    return 0 if not bad else 2


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artist", required=True)
    parser.add_argument("--albums", required=True, help="JSON: [{album, year, tv}, ...]")
    parser.add_argument("--only", default="", help="substring of one album title")
    parser.add_argument("--dry", action="store_true")
    parser.add_argument("--verify", action="store_true", help="проверить теги скачанного")
    args = parser.parse_args()

    albums = json.load(open(args.albums, encoding="utf-8"))
    if args.only:
        albums = [a for a in albums if args.only.lower() in a["album"].lower()]

    if args.verify:
        return verify(albums)

    rows = []
    for album in albums:
        try:
            row = run_album(args.artist, album, args.dry)
        except Exception as error:                        # noqa: BLE001
            row = {"album": album["album"], "status": "ошибка: %s" % str(error)[:120]}
        rows.append(row)
        print("%-38s %-26s %s" % (row["album"][:38], row["status"],
                                  row.get("user", "") + " " + row.get("quality", "")), flush=True)

    log = os.path.join(os.path.dirname(__file__), "..", "analysis", "sw-fetch.log")
    with open(log, "a", encoding="utf-8") as handle:
        handle.write("\n== %s  %s\n" % (time.strftime("%Y-%m-%d %H:%M"), args.artist))
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
