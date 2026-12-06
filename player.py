"""Track listing, audio streaming and M3U building for the player.

Pure helpers live here so they can be tested without Flask or SSH.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import threading

# codecs the browser cannot decode: the server converts them to FLAC once
TRANSCODE = {"alac", "ape", "dsd", "wma", "wv", "tta", "dff"}

MIME = {
    "flac": "audio/flac",
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "aac": "audio/aac",
    "ogg": "audio/ogg",
    "opus": "audio/ogg",
    "wav": "audio/wav",
    "aiff": "audio/aiff",
    "aif": "audio/aiff",
}

RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _suffix_range(last: str, size: int) -> tuple[int, int]:
    length = int(last)
    if length <= 0:
        raise ValueError("empty suffix range")
    return max(0, size - length), size - 1


def _absolute_range(first: str, last: str, size: int) -> tuple[int, int]:
    start = int(first)
    if start >= size:
        raise ValueError("start beyond end")
    end = min(int(last), size - 1) if last else size - 1
    if end < start:
        raise ValueError("end before start")
    return start, end


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """(start, end) inclusive, or None for the whole file.

    Raises ValueError when the header is syntactically valid but asks for
    something outside the file, which the caller turns into a 416.
    """
    if not header:
        return None
    match = RANGE.match(header.strip())
    if not match:
        return None
    first, last = match.groups()
    if not first and not last:
        return None
    if not first:
        return _suffix_range(last, size)
    return _absolute_range(first, last, size)


def content_type(name: str, codec: str = "") -> str:
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if codec == "alac":
        return "audio/mp4"
    return MIME.get(suffix, "application/octet-stream")


def needs_transcode(name: str, codec: str) -> bool:
    if codec.lower() in TRANSCODE:
        return True
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return suffix in TRANSCODE and codec.lower() not in {"aac", "pcm", "flac", "mp3", "vorbis"}


def cache_key(rel: str, size: int) -> str:
    return hashlib.sha1(f"{rel}|{size}".encode()).hexdigest()


class TranscodeCache:
    """One FLAC per unsupported source file, written once and reused.

    ALAC and APE are lossless, so converting them to FLAC loses nothing; a
    single 40 MB file takes about a second on this Mac.
    """

    def __init__(self, folder, remote_root: str, ssh_alias: str, quote):
        self.folder = folder
        self.remote_root = remote_root
        self.ssh_alias = ssh_alias
        self.quote = quote
        self.folder.mkdir(parents=True, exist_ok=True)
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def _lock(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = self._locks[key] = threading.Lock()
            return lock

    def path(self, rel: str, size: int):
        return self.folder / (cache_key(rel, size) + ".flac")

    def _ready(self, out) -> bool:
        return out.exists() and out.stat().st_size > 0

    def _convert(self, rel: str, out):
        part = out.with_suffix(".part")
        if not self._pipe(rel, part):
            part.unlink(missing_ok=True)
            return None
        part.replace(out)
        return out

    def _pipe(self, rel: str, part) -> bool:
        remote = "%s/%s" % (self.remote_root, rel)
        ssh = subprocess.Popen(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12",
             self.ssh_alias, "cat", self.quote(remote)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ffmpeg = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-i", "pipe:0", "-vn",
             "-c:a", "flac", "-f", "flac", str(part)],
            stdin=ssh.stdout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ssh.stdout is not None:
            ssh.stdout.close()
        ffmpeg.wait()
        ssh.wait()
        return ffmpeg.returncode == 0 and self._ready(part)

    def ensure(self, rel: str, size: int):
        out = self.path(rel, size)
        if self._ready(out):
            return out
        with self._lock(out.name):
            if self._ready(out):
                return out
            return self._convert(rel, out)


def m3u(entries, name: str = "", playlist_id: str = "") -> str:
    """An M3U the firmware reads: relative paths, comment lines for identity."""
    lines = ["#EXTM3U"]
    if playlist_id:
        lines.append("#MXID:" + playlist_id)
    if name:
        lines.append("#PLAYLIST:" + name)
    for entry in entries:
        seconds = int(round(entry.get("duration") or 0))
        artist = (entry.get("artist") or "").strip()
        title = (entry.get("title") or "").strip() or \
            entry["path"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        label = (artist + " - " + title) if artist else title
        lines.append("#EXTINF:%d,%s" % (seconds, label))
        if entry.get("start") is not None:
            lines.append("#GNARLYR-START:%d" % int(round(float(entry["start"]) * 1000)))
        if entry.get("end") is not None:
            lines.append("#GNARLYR-END:%d" % int(round(float(entry["end"]) * 1000)))
        lines.append(entry["path"])
    return "\n".join(lines) + "\n"


def safe_name(name: str) -> str:
    """A playlist name that is also a file name the firmware accepts."""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name or "").strip(" .")
    return cleaned[:80] or "Playlist"
