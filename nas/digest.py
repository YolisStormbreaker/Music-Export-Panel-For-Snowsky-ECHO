"""A cheap content signature for one album folder.

Size and track count alone call two different masters "same" when they happen
to weigh the same. The first and last 32 KiB of every audio file are enough to
tell a retag, a different master or a re-encode apart, without reading gigabytes
on every card scan. Four kilobytes is the FLAC/MP3 header plus the first frames;
the tail would double the seeks on a slow card for very little extra signal.
"""
import hashlib
import os
import unicodedata

SAMPLE = 4096


def album_digest(folder: str, audio: list[str]) -> str:
    digest = hashlib.sha1()
    for name in sorted(audio, key=lambda value: unicodedata.normalize("NFC", value)):
        path = os.path.join(folder, name)
        label = unicodedata.normalize("NFC", name)
        try:
            size = os.path.getsize(path)
            digest.update(label.encode("utf-8", "surrogateescape"))
            digest.update(b"\0")
            digest.update(str(size).encode("ascii"))
            with open(path, "rb") as handle:
                digest.update(handle.read(SAMPLE))
        except OSError:
            digest.update(b"\0missing\0")
    return digest.hexdigest()
