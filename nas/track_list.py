"""List the tracks of one album folder as JSON, for the panel's player.

Runs on the NAS (inside the beets container, which already has mutagen):

    python3 /config/track_list.py "Artist/Album"

Output: {"path": ..., "tracks": [{file, title, artist, album, disc, number,
duration, format, codec, size, samplerate, bits, bitrate}, ...]}
"""
import json
import os
import sys

from mutagen import File as MFile

import cue_tracks

ROOT = "/music"
AUDIO = (".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".aiff", ".aif",
         ".ape", ".dsf", ".dff", ".wma")


def codec_of(path, audio):
    suffix = os.path.splitext(path)[1].lower().lstrip(".")
    info = getattr(audio, "info", None)
    codec = getattr(info, "codec", None) if info else None
    if codec:
        codec = str(codec)
        if codec.startswith("mp4a"):
            return "aac"
        return codec.lower()
    return {"m4a": "aac", "dsf": "dsd", "dff": "dsd", "aif": "pcm", "aiff": "pcm",
            "wav": "pcm"}.get(suffix, suffix)


def first(values, default=""):
    if not values:
        return default
    value = values[0] if isinstance(values, (list, tuple)) else values
    return str(value).strip() if value is not None else default


def as_int(values, default=0):
    text = first(values)
    try:
        return int(text.split("/")[0])
    except (ValueError, IndexError):
        return default


def track(path, audio):
    def get(key):
        try:
            return audio.get(key)
        except Exception:
            return None

    info = getattr(audio, "info", None)
    return {
        "file": os.path.basename(path),
        "title": first(get("title")) or os.path.splitext(os.path.basename(path))[0],
        "artist": first(get("artist")),
        "album": first(get("album")),
        "disc": as_int(get("discnumber"), 1) or 1,
        "number": as_int(get("tracknumber"), 0),
        "duration": round(float(getattr(info, "length", 0) or 0), 1),
        "format": os.path.splitext(path)[1].lower().lstrip("."),
        "codec": codec_of(path, audio),
        "size": os.path.getsize(path),
        "samplerate": getattr(info, "sample_rate", 0) or 0,
        "bits": getattr(info, "bits_per_sample", 0) or 0,
        "bitrate": (getattr(info, "bitrate", 0) or 0) // 1000,
    }


def main():
    rel = sys.argv[1] if len(sys.argv) > 1 else ""
    folder = os.path.join(ROOT, rel)
    if not os.path.isdir(folder):
        print(json.dumps({"error": "no such folder", "path": rel}))
        return 1

    names = sorted(os.listdir(folder))
    audio_names = [name for name in names
                   if os.path.isfile(os.path.join(folder, name))
                   and os.path.splitext(name)[1].lower() in AUDIO]

    # one image plus one cue: the panel gets the cue's tracks, all pointing at
    # the same file with a start and an end
    sheet = cue_tracks.find(folder, audio_names) if audio_names else None
    if sheet is not None:
        source = os.path.join(folder, audio_names[0])
        try:
            base = track(source, MFile(source, easy=True))
        except Exception:
            base = None
        if base is not None and base.get("duration"):
            total = int(round(base["duration"] * 1000))
            out = []
            for item, start, end in cue_tracks.segments(sheet, total):
                if end - start < 500:
                    continue
                entry = dict(base)
                entry.update({
                    "title": item["title"],
                    "artist": item["performer"] or base.get("artist", ""),
                    "number": item["number"],
                    "duration": round((end - start) / 1000.0, 1),
                    "start": round(start / 1000.0, 3),
                    "end": round(end / 1000.0, 3),
                    "virtual": True,
                    "cue": sheet["cue"],
                })
                out.append(entry)
            if out:
                print(json.dumps({"path": rel, "tracks": out, "cue": sheet["cue"]},
                                 ensure_ascii=False))
                return 0

    tracks = []
    for name in names:
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or os.path.splitext(name)[1].lower() not in AUDIO:
            continue
        try:
            audio = MFile(path, easy=True)
        except Exception:
            audio = None
        if audio is None:
            continue
        try:
            tracks.append(track(path, audio))
        except Exception as error:                      # noqa: BLE001
            tracks.append({"file": name, "title": os.path.splitext(name)[0],
                           "error": "%s: %s" % (type(error).__name__, error),
                           "format": os.path.splitext(name)[1].lower().lstrip("."),
                           "size": os.path.getsize(path), "duration": 0,
                           "disc": 1, "number": 0, "codec": "", "artist": "", "album": "",
                           "samplerate": 0, "bits": 0, "bitrate": 0})

    tracks.sort(key=lambda item: (item["disc"], item["number"] or 10 ** 6, item["file"]))
    print(json.dumps({"path": rel, "tracks": tracks}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
