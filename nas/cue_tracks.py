"""Read one cue sheet and turn a single-file rip into track boundaries.

Shared by the panel's track list and the manifest builder, both of which run
inside the beets container. A cue is accepted only when the folder holds one
audio file and one sheet, and the sheet names that file; anything else is left
alone so a wrong pairing cannot invent tracks.
"""
import os
import re
import unicodedata

FRAMES = 75
AUDIO = (".flac", ".mp3", ".m4a", ".alac", ".wav", ".ape", ".aiff", ".aif")
INDEX = re.compile(r"([0-9]+)[ \t]+([0-9]+):([0-9]+):([0-9]+)[ \t]*\Z")
TRACK = re.compile(r"([0-9]+)(?:[ \t]+.*)?\Z", re.S)
LINE = re.compile(r"([^ \t]+)[ \t]*(.*)\Z", re.S)


def decode(raw):
    """Cue sheets in this library are UTF-8 or CP1251; try the strict one first."""
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("cp1252", "replace")


def unquote(value):
    value = value.strip()
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        return value[1:-1]
    return value


def stamp(rest):
    match = INDEX.match(rest)
    if match is None or int(match.group(1)) != 1:
        return -1
    minutes, seconds, frames = (int(match.group(i)) for i in (2, 3, 4))
    if seconds >= 60 or frames >= FRAMES:
        return -1
    return ((minutes * 60 + seconds) * FRAMES + frames) * 1000 // FRAMES


def parse(text):
    sheet = {"file": "", "title": "", "performer": "", "genre": "", "date": "",
             "tracks": []}
    files = 0
    track = None
    for line in text.splitlines():
        match = LINE.match(line.strip())
        if match is None:
            continue
        keyword, rest = match.group(1).lower(), match.group(2)
        if keyword == "file":
            files += 1
            if not sheet["file"]:
                quoted = re.match(r'"([^"]+)"', rest)
                sheet["file"] = quoted.group(1) if quoted else rest.split()[0]
        elif keyword == "track":
            number = TRACK.match(rest)
            track = {"number": int(number.group(1)) if number else 0,
                     "title": "", "performer": "", "start_ms": -1}
            sheet["tracks"].append(track)
        elif keyword == "title":
            (track if track is not None else sheet)["title"] = unquote(rest)
        elif keyword == "performer":
            (track if track is not None else sheet)["performer"] = unquote(rest)
        elif keyword == "index" and track is not None:
            start = stamp(rest)
            if start >= 0:
                track["start_ms"] = start
        elif keyword == "rem" and track is None:
            parts = rest.split(None, 1)
            if len(parts) == 2 and parts[0].lower() in ("genre", "date"):
                sheet[parts[0].lower()] = unquote(parts[1])
    if files != 1:
        return None
    usable = []
    for item in sheet["tracks"]:
        if not item["number"] or item["start_ms"] < 0:
            continue
        if usable and item["start_ms"] <= usable[-1]["start_ms"]:
            continue
        usable.append(item)
    sheet["tracks"] = usable
    return sheet if len(usable) >= 2 else None


def read(path):
    try:
        with open(path, "rb") as handle:
            return parse(decode(handle.read()))
    except OSError:
        return None


def _cue_rank(name):
    """EAC writes Cue.cue and Cue_RepG.cue for the same image; prefer the plain one."""
    low = name.lower()
    score = len(name)
    if "repg" in low or "replaygain" in low or "gain" in low:
        score += 100
    if "copy" in low or "копия" in low:
        score += 50
    return score


def find(folder, audio):
    """The cue for a one-file album, or None when the folder is not a candidate."""
    if len(audio) != 1:
        return None
    cues = sorted((name for name in os.listdir(folder) if name.lower().endswith(".cue")),
                  key=_cue_rank)
    name = unicodedata.normalize("NFC", audio[0].lower())
    stem = os.path.splitext(name)[0]
    for cue in cues:
        sheet = read(os.path.join(folder, cue))
        if sheet is None:
            continue
        wanted = unicodedata.normalize("NFC", os.path.basename(sheet["file"]).lower())
        if wanted != name and os.path.splitext(wanted)[0] != stem:
            continue
        sheet["cue"] = cue
        for track in sheet["tracks"]:
            track["title"] = track["title"] or "Track %02d" % track["number"]
            track["performer"] = track["performer"] or sheet["performer"]
        return sheet
    return None


def segments(sheet, total_ms):
    """Track starts and ends in milliseconds; the last ends at the file end."""
    starts = [track["start_ms"] for track in sheet["tracks"]]
    ends = starts[1:] + [total_ms]
    return [(track, start, max(end, start)) for track, start, end in
            zip(sheet["tracks"], starts, ends)]
