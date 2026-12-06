#!/usr/bin/env python3
"""Queue a whole album from Soulseek with a looser match than sw_fetch.

sw_fetch is strict on purpose (a known discography, year in the folder, 8-40
files). Playlist singles and compilations often have no year in the folder and
one file, so this variant trusts artist+title in the path and allows 1-60 files.
"""
from __future__ import annotations
import json, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sw_fetch


def norm(text):
    return " ".join(re.sub(r"[^a-z0-9а-яё]+", " ", (text or "").lower().replace("ё", "е")).split())


def candidates(artist, title):
    for query in (artist + " " + title, title):
        answer = sw_fetch.call("/search", {"query": query, "seconds": 20, "folders": 80})
        rows = answer.get("results") or []
        groups = {}
        for row in rows:
            if not row.get("lossless") or (row.get("ext") or "").lower() != "flac":
                continue
            folder = row.get("folder") or ""
            path = row.get("path") or ""
            hay = norm(folder + " " + path)
            if norm(title) not in hay:
                continue
            if norm(artist) and norm(artist) not in hay and norm(artist) not in hay.replace(" ", ""):
                # compilations may omit the artist from the folder, accept if the
                # track itself names them
                if norm(artist) not in norm(row.get("name", "")):
                    continue
            key = (row.get("user"), folder)
            group = groups.setdefault(key, {"user": row["user"], "folder": folder,
                                            "quality": row.get("quality", ""),
                                            "files": [], "free": bool(row.get("free_slots", True))})
            group["files"].append({"path": row["path"], "size": row.get("size", 0)})
        ranked = sorted(groups.values(), key=lambda g: (g["free"], sw_fetch.quality_rank(g["quality"]), len(g["files"])), reverse=True)
        ranked = [g for g in ranked if 1 <= len(g["files"]) <= 60]
        if ranked:
            return ranked
    return []


def main():
    rows = json.load(open(sys.argv[1], encoding="utf-8"))
    only = (sys.argv[2] if len(sys.argv) > 2 else "").lower()
    for i, item in enumerate(rows, 1):
        artist, title = item["artist"], item["album"]
        if only and only not in title.lower():
            continue
        cands = candidates(artist, title)
        if not cands:
            print("%2d %-30s не найдено" % (i, title[:30]), flush=True)
            continue
        queued = False
        for cand in cands[:3]:
            ans = sw_fetch.call("/download", {"user": cand["user"], "files": cand["files"]})
            n = int(ans.get("queued") or 0) if isinstance(ans, dict) else 0
            if n:
                print("%2d %-30s в очереди %s %s (%d файлов)" % (i, title[:30], cand["user"], cand["quality"], n), flush=True)
                queued = True
                break
        if not queued:
            print("%2d %-30s все кандидаты отказали" % (i, title[:30]), flush=True)
        time.sleep(1)


if __name__ == "__main__":
    main()
