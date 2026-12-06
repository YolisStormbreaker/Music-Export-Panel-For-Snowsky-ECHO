"""Split a single-file CD rip into tracks using the cue sheet beside it.

The library has 97 folders where one long audio file is accompanied by a .cue;
the panel shows such an album as one 37-minute track. This tool reads the cue,
cuts the file with ffmpeg on the NAS, tags every track, embeds the folder cover
and moves the untouched original into `_Incoming/unsplit-cue/` so nothing is
lost. The manifest is rebuilt at the end, and a running panel is told to drop
its cache.

    python3 tools/split_cue_album.py --album "Morphine/Morphine - Cure for Pain 1993" --dry
    python3 tools/split_cue_album.py --album "Morphine/Morphine - Cure for Pain 1993"

Only one audio file and one cue are accepted per folder; a folder with several
images is left alone, because the correct pairing cannot be guessed.
"""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20",
        os.environ.get("MUSIC_EXPORT_NAS_HOST", "nas-root")]

REMOTE = r'''
import json
import os
import re
import shutil
import subprocess
import sys

ROOT = "/volume1/music"
album = os.environ["ALBUM"]
dry = os.environ.get("DRY") == "1"
folder = os.path.realpath(os.path.join(ROOT, album))
AUDIO = (".flac", ".mp3", ".m4a", ".alac", ".wav", ".ape")

if not folder.startswith(ROOT + os.sep):
    print(json.dumps({"error": "album must stay inside the library"}))
    raise SystemExit(3)
if not os.path.isdir(folder):
    print(json.dumps({"error": "no such folder: " + folder}))
    raise SystemExit(3)

files = os.listdir(folder)
audio = [f for f in files if os.path.splitext(f)[1].lower() in AUDIO]
cues = [f for f in files if f.lower().endswith(".cue")]
if len(audio) != 1 or not cues:
    print(json.dumps({"error": "expected one audio file and one cue",
                      "audio": audio, "cues": cues}))
    raise SystemExit(4)

def cue_rank(name):
    low = name.lower()
    score = len(name)
    if "repg" in low or "replaygain" in low or "gain" in low:
        score += 100
    if "copy" in low or "копия" in low:
        score += 50
    return score

cues.sort(key=cue_rank)
cue_path = os.path.join(folder, cues[0])
raw = open(cue_path, "rb").read()
text = None
for encoding in ("utf-8-sig", "cp1251"):
    try:
        text = raw.decode(encoding)
        break
    except UnicodeDecodeError:
        continue
if text is None:
    text = raw.decode("cp1252", "replace")

def unquote(value):
    value = value.strip()
    if value.startswith('"') and value.endswith('"') and len(value) >= 2:
        value = value[1:-1]
    return value

def stamp(value):
    m = re.match(r"^\s*(\d+):(\d+):(\d+)\s*$", value)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 75.0

tracks = []
current = None
file_name = None
for line in text.splitlines():
    raw = line.rstrip("\r\n")
    stripped = raw.strip()
    upper = stripped.upper()
    if upper.startswith("FILE "):
        m = re.match(r'FILE\s+"([^"]+)"', stripped, re.I) or re.match(r"FILE\s+(\S+)", stripped, re.I)
        if m:
            file_name = m.group(1)
    elif upper.startswith("TRACK "):
        m = re.match(r"TRACK\s+(\d+)", stripped, re.I)
        if m:
            current = {"number": int(m.group(1)), "title": "", "artist": "", "start": None}
            tracks.append(current)
    elif current is not None and upper.startswith("TITLE "):
        current["title"] = unquote(stripped[6:])
    elif current is not None and upper.startswith("PERFORMER "):
        current["artist"] = unquote(stripped[10:])
    elif current is not None and upper.startswith("INDEX 01 "):
        current["start"] = stamp(stripped[9:])

if len(re.findall(r"(?im)^\s*FILE\s+", text)) > 1:
    print(json.dumps({"error": "cue references more than one file; split by hand"}))
    raise SystemExit(5)
if file_name is None:
    print(json.dumps({"error": "the cue has no FILE line"}))
    raise SystemExit(5)
source = os.path.join(folder, file_name)
if not os.path.exists(source):
    # EAC often writes FILE "track.wav" next to a FLAC; with one audio file the
    # pairing is still unambiguous
    source = os.path.join(folder, audio[0])
folder_real = os.path.realpath(folder)
source_real = os.path.realpath(source)
if not source_real.startswith(folder_real + os.sep):
    print(json.dumps({"error": "cue points outside the album folder"}))
    raise SystemExit(6)

tracks = [t for t in tracks if t["start"] is not None]
if len(tracks) < 2:
    print(json.dumps({"error": "cue has fewer than two playable tracks", "tracks": len(tracks)}))
    raise SystemExit(7)
tracks.sort(key=lambda t: t["start"])

def duration(path):
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-i", path],
                          capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", proc.stderr)
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))

total = duration(source)
if total <= 0:
    print(json.dumps({"error": "cannot read the duration", "file": file_name}))
    raise SystemExit(8)

for index, track in enumerate(tracks):
    track["end"] = tracks[index + 1]["start"] if index + 1 < len(tracks) else total
    track["length"] = track["end"] - track["start"]
    track.setdefault("album_artist", "")

album_title = ""
album_artist = ""
year = ""
genre = ""
for line in text.splitlines():
    raw = line.rstrip("\r\n")
    stripped = raw.strip()
    upper = stripped.upper()
    top_level = bool(raw) and not raw[:1].isspace()
    if upper.startswith("TITLE ") and top_level:
        album_title = unquote(stripped[6:])
    elif upper.startswith("PERFORMER ") and top_level:
        album_artist = unquote(stripped[10:])
    elif upper.startswith("REM DATE "):
        year = stripped[9:].strip()
    elif upper.startswith("REM GENRE "):
        genre = stripped[10:].strip()
if not album_title:
    m = re.search(r"(?<!\d)(19|20)\d{2}(?!\d)", os.path.basename(folder))
    album_title = os.path.basename(folder)
if not album_artist:
    album_artist = os.path.basename(album).split("/")[0]
for track in tracks:
    if not track["artist"]:
        track["artist"] = album_artist
    if not track["title"]:
        track["title"] = "Track %02d" % track["number"]

cover = None
for name in files:
    if name.lower() in ("cover.jpg", "cover.jpeg", "folder.jpg", "front.jpg"):
        cover = os.path.join(folder, name)
        break
if cover is None:
    for name in files:
        if os.path.splitext(name)[1].lower() in (".jpg", ".jpeg", ".png") and not name.startswith("."):
            cover = os.path.join(folder, name)
            break

safe = lambda value: re.sub(r'[<>:"/\\|?*]', "-", value).strip(" .")
plan = [{
    "number": t["number"], "title": t["title"], "artist": t["artist"],
    "start": round(t["start"], 3), "length": round(t["length"], 3),
    "file": "%02d - %s.flac" % (t["number"], safe(t["title"])),
} for t in tracks]

if dry:
    print(json.dumps({"album": album, "source": file_name, "cue": cues[0],
                      "cover": os.path.basename(cover) if cover else None,
                      "duration": round(total, 1), "tracks": plan}, ensure_ascii=False))
    raise SystemExit(0)

temp = os.path.join(ROOT, "_Incoming", ".cuesplit", os.path.basename(folder.rstrip("/")))
if os.path.isdir(temp):
    shutil.rmtree(temp)
os.makedirs(temp, exist_ok=True)

written = []
for t in tracks:
    out = os.path.join(temp, "%02d - %s.flac" % (t["number"], safe(t["title"])))
    # seeking before the input keeps the FLAC STREAMINFO intact; seeking after
    # it produced files with an unknown duration in this ffmpeg build
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-ss", "%.3f" % t["start"], "-t", "%.3f" % t["length"],
           "-i", source]
    if cover:
        cmd += ["-i", cover]
    cmd += ["-map", "0:a"]
    if cover:
        cmd += ["-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
    cmd += ["-c:a", "flac", "-compression_level", "8", "-map_metadata", "-1",
            "-metadata", "title=" + t["title"],
            "-metadata", "artist=" + t["artist"],
            "-metadata", "albumartist=" + album_artist,
            "-metadata", "album=" + album_title,
            "-metadata", "track=%d/%d" % (t["number"], len(tracks))]
    if year:
        cmd += ["-metadata", "date=" + year]
    if genre:
        cmd += ["-metadata", "genre=" + genre]
    cmd += [out]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        shutil.rmtree(temp, ignore_errors=True)
        print(json.dumps({"error": "ffmpeg failed on track %d" % t["number"],
                          "detail": (proc.stderr or "")[-400:]}))
        raise SystemExit(9)
    written.append(out)

backup = os.path.join(ROOT, "_Incoming", "unsplit-cue", album)
os.makedirs(backup, exist_ok=True)
shutil.move(source, os.path.join(backup, os.path.basename(source)))
for cue in cues:
    shutil.move(os.path.join(folder, cue), os.path.join(backup, cue))

for name in files:
    if name in (os.path.basename(source), os.path.basename(cue_path)):
        continue
    if name.lower().endswith(".log"):
        shutil.copy2(os.path.join(folder, name), os.path.join(backup, name))

for path in written:
    target = os.path.join(folder, os.path.basename(path))
    shutil.move(path, target)
    os.chown(target, 1026, 100)
    os.chmod(target, 0o644)
shutil.rmtree(temp, ignore_errors=True)

try:
    env = dict(os.environ)
    env["PATH"] = env.get("PATH", "") + ":/usr/local/bin"
    subprocess.run(["docker", "exec", "-u", "abc", "beets", "python3",
                    "/config/manifest.py"], check=False, env=env,
                   capture_output=True, text=True)
finally:
    pass

print(json.dumps({"album": album, "tracks": len(written), "source": file_name,
                  "cue": os.path.basename(cue_path), "backup": backup,
                  "cover": os.path.basename(cover) if cover else None}, ensure_ascii=False))
'''


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--album", required=True,
                        help="folder under /volume1/music, e.g. Morphine/…")
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args()

    remote = "ALBUM=%s DRY=%s python3 -" % (
        shlex.quote(args.album.strip("/")), "1" if args.dry else "0")
    proc = subprocess.run(SSH + [remote], input=REMOTE, capture_output=True, text=True,
                          timeout=3600)
    output = (proc.stdout or "").strip()
    if proc.returncode != 0 and not output:
        print("ssh failed:", (proc.stderr or "").strip()[:300], file=sys.stderr)
        return proc.returncode
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        print(output or (proc.stderr or "").strip()[:400], file=sys.stderr)
        return 1
    if data.get("error"):
        print("ошибка:", data["error"], file=sys.stderr)
        if data.get("detail"):
            print(data["detail"], file=sys.stderr)
        return 1

    if args.dry:
        print("альбом:", data["album"])
        print("файл:", data["source"], "| cue:", data["cue"], "| обложка:", data["cover"])
        print("длительность: %.1f с · треков: %d" % (data["duration"], len(data["tracks"])))
        for track in data["tracks"]:
            print("  %2d  %6.1f + %6.1f  %s" % (
                track["number"], track["start"], track["length"], track["title"]))
        return 0

    print("разбито: %(tracks)d треков · %(album)s" % data)
    print("оригинал и cue: %(backup)s" % data)
    try:
        import urllib.request
        request = urllib.request.Request("http://127.0.0.1:8777/api/refresh", method="POST")
        with urllib.request.urlopen(request, timeout=120) as response:
            body = json.load(response)
        print("манифест пересобран:", body.get("albums_total"), "альбомов")
    except Exception as exc:
        print("манифест пересоберётся при следующем экспорте; панель не ответила:",
              type(exc).__name__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
