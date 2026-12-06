"""Playlists on the NAS: files, identity, and three-way conflict detection.

A playlist is one M3U in `/volume1/music/_Playlists` plus a base snapshot in
`index.json` beside it. The snapshot is what makes a conflict answerable: with
the last synced state of both sides we can tell "changed on the NAS" from
"changed on the player" instead of guessing by timestamps.

The firmware reads M3U/M3U8 from the music volume, ignores lines starting with
`#`, and takes the playlist name from the file name. That is why the identity
lives in a `#MXID:` comment: renaming the file on either side does not break the
link to the snapshot.
"""
from __future__ import annotations

import hashlib
import json
import shlex
import subprocess

REMOTE_DIR = "/volume1/music/_Playlists"
MUSIC_ROOT = "/volume1/music"
SUFFIXES = (".m3u", ".m3u8")


def is_playlist_key(key: str) -> bool:
    """A playlist key is a path under the music root, never a way out of it."""
    key = (key or "").strip("/")
    if not key or ".." in key.split("/") or key.startswith("/"):
        return False
    return key.lower().endswith(SUFFIXES)


def display_name(key: str) -> str:
    """The file name without its extension — what the panel lists."""
    base = key.rsplit("/", 1)[-1]
    return base[:-4] if base.lower().endswith(SUFFIXES) else base
ID_PREFIX = "#MXID:"
START_PREFIX = "#GNARLYR-START:"
END_PREFIX = "#GNARLYR-END:"
SKIP_PREFIXES = ("#",)


def entries_hash(entries) -> str:
    """Stable hash of the ordered entries, cue windows included.

    A plain entry still hashes as its path alone, so the snapshots written
    before cue windows existed stay valid instead of all becoming conflicts.
    """
    def one(entry):
        path = str(entry.get("path", ""))
        if entry.get("start") is None and entry.get("end") is None:
            return path
        return "%s|%s|%s" % (path, entry.get("start", ""), entry.get("end", ""))
    joined = "\n".join(one(entry) for entry in entries)
    return hashlib.sha1(joined.encode("utf-8")).hexdigest()


def parse_m3u(text: str) -> list[str]:
    """Paths of an M3U, in order, ignoring comments and blank lines."""
    paths = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith(SKIP_PREFIXES):
            continue
        paths.append(line.lstrip("/"))
    return paths


def parse_m3u_entries(text: str) -> list[dict]:
    """Entries with the duration and label carried by `#EXTINF`, when present."""
    entries = []
    pending = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            head, _, label = line[len("#EXTINF:"):].partition(",")
            pending = {"title": label.strip(), "duration": _seconds(head.split(" ", 1)[0])}
            continue
        if line.startswith(START_PREFIX):
            try:
                pending["start"] = int(float(line[len(START_PREFIX):].strip())) / 1000.0
            except ValueError:
                pass
            continue
        if line.startswith(END_PREFIX):
            try:
                pending["end"] = int(float(line[len(END_PREFIX):].strip())) / 1000.0
            except ValueError:
                pass
            continue
        if line.startswith("#"):
            continue
        entry = {"path": line.lstrip("/")}
        entry.update(pending)
        entries.append(entry)
        pending = {}
    return entries


def _seconds(value: str) -> int:
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def read_identity(text: str) -> str | None:
    """The `#MXID:` value of an M3U, if it carries one."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith(ID_PREFIX):
            value = line[len(ID_PREFIX):].strip()
            if value:
                return value
    return None


def _verdict(base_hash: str, nas_hash: str, device_hash: str) -> str:
    """Same paths on both sides is not a conflict, whatever the base says."""
    if nas_hash == device_hash:
        return "same"
    if nas_hash == base_hash:
        return "device"
    if device_hash == base_hash:
        return "nas"
    return "conflict"


def _entry_key(entry: dict) -> tuple:
    return (entry.get("path"), entry.get("start"), entry.get("end"))


def _union(nas: list, device: list) -> list:
    seen = {_entry_key(entry) for entry in nas}
    return list(nas) + [entry for entry in device if _entry_key(entry) not in seen]


def merge(base: list, nas: list, device: list) -> dict:
    """Three-way comparison of one playlist.

    Returns `state` and, for a conflict, both sides plus the suggested merge
    (NAS order first, then the entries the player has and the NAS does not).
    """
    nas = list(nas or [])
    device = list(device or [])
    base_hash = entries_hash(base or [])
    nas_hash = entries_hash(nas)
    device_hash = entries_hash(device)
    state = _verdict(base_hash, nas_hash, device_hash)
    return {
        "state": state,
        "nas_changed": nas_hash != base_hash,
        "device_changed": device_hash != base_hash,
        "nas": nas,
        "device": device,
        "merged": _union(nas, device) if state == "conflict" else [],
    }


def index_entry(playlist_id: str, name: str, entries: list, now_ms: int) -> dict:
    """The snapshot written after a successful sync of one playlist."""
    return {
        "id": playlist_id,
        "name": name,
        "entries": entries,
        "hash": entries_hash(entries),
        "synced_at": now_ms,
    }


def parse_index(text: str) -> dict:
    """`index.json` → {playlist_id: snapshot}; a broken file means no base."""
    try:
        data = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {}
    items = data.get("playlists") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return {}
    out = {}
    for item in items:
        if isinstance(item, dict) and item.get("id"):
            out[str(item["id"])] = item
    return out


def dump_index(snapshots: dict) -> str:
    items = sorted(snapshots.values(), key=lambda item: item.get("name", ""))
    return json.dumps({"version": 1, "playlists": items}, ensure_ascii=False, indent=1)


def ssh_run(alias: str, timeout: float = 60.0):
    """A runner for `PlaylistStore`: `ssh <alias> <command>`, body on stdin.

    The store never builds shell strings out of file contents — the M3U goes in
    through stdin, so a quote in a track name cannot break the command.
    """

    def run(command: str, stdin_text: str | None = None):
        proc = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12", alias, command],
            input=stdin_text, capture_output=True, text=True, encoding="utf-8",
            errors="surrogateescape", timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr

    return run


class PlaylistStore:
    """Every M3U in the library, reached through `run(command, stdin_text=None)`.

    A playlist is a file, and it can live anywhere under the music root: the
    panel keeps its own in `_Playlists`, while rips carry an M3U inside the
    album folder. The key is the path relative to the root, extension included,
    so two files with the same name stay apart.
    """

    def __init__(self, run, root: str = MUSIC_ROOT, home: str = REMOTE_DIR):
        self.run = run
        self.root = root.rstrip("/")
        self.home = home.rstrip("/")
        self.last_error = ""      # stderr of the last failing call, for the panel

    def _abs(self, key: str) -> str | None:
        if not is_playlist_key(key):
            return None
        return "%s/%s" % (self.root, key.strip("/"))

    def home_key(self, name: str) -> str:
        """Where a playlist created in the panel goes."""
        return "%s/%s.m3u" % (self.home[len(self.root):].strip("/"), name)

    def list_files(self) -> list[str]:
        command = ("find %s -type f \\( -iname '*.m3u' -o -iname '*.m3u8' \\) "
                   "! -path '*/@eaDir/*' ! -path '*/_Incoming/*' 2>/dev/null | sort"
                   % shlex.quote(self.root))
        code, out, _ = self.run(command)
        if code != 0:
            return []
        keys = [line[len(self.root) + 1:] for line in out.splitlines()
                if line.startswith(self.root + "/")]
        return sorted(keys, key=lambda key: (not key.startswith("_Playlists/"), key.lower()))

    def read(self, key: str) -> str | None:
        path = self._abs(key)
        if path is None:
            return None
        code, out, _ = self.run("cat %s" % shlex.quote(path))
        return out if code == 0 else None

    def write(self, key: str, text: str) -> bool:
        path = self._abs(key)
        if path is None:
            return False
        folder = path.rsplit("/", 1)[0]
        code, _, err = self.run("mkdir -p %s && cat > %s" % (shlex.quote(folder), shlex.quote(path)), text)
        self.last_error = "" if code == 0 else (err or "").strip()[:300]
        return code == 0

    def remove(self, key: str) -> bool:
        path = self._abs(key)
        if path is None:
            return False
        code, _, _ = self.run("rm -f %s" % shlex.quote(path))
        return code == 0

    def read_index(self) -> dict:
        code, out, _ = self.run("cat %s/index.json 2>/dev/null || true" % shlex.quote(self.home))
        return parse_index(out) if code == 0 else {}

    def write_index(self, snapshots: dict) -> bool:
        code, _, _ = self.run(
            "mkdir -p %s && cat > %s/index.json" % (shlex.quote(self.home), shlex.quote(self.home)),
            dump_index(snapshots))
        return code == 0
