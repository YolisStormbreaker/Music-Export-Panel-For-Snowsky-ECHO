#!/usr/bin/env python3
"""Local web UI for exporting selected albums from the Synology music share to the
Snowsky ECHO SD card. Reads a manifest produced on the NAS, copies with tar and
runs the existing FAT fixup scripts from AlbumCompare."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import plistlib
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

from player import (TranscodeCache, content_type, m3u, needs_transcode,
                    parse_range, safe_name)
from player_state import PlayerStore

sys.path.insert(0, str(Path(__file__).resolve().parent / "nas"))
import cue_tracks  # noqa: E402
import digest as nas_digest  # noqa: E402
from playlists import (PlaylistStore, display_name, index_entry, is_playlist_key,
                       merge, parse_m3u_entries, read_identity, ssh_run)

from flask import (Flask, Response, jsonify, redirect, render_template,
                   request, send_file)

BASE = Path(__file__).resolve().parent
CACHE = BASE / "manifest-cache.json"
CARD_DIGESTS = BASE / "card-digests.json"
# The SSH alias and the two NAS paths are configurable so the panel can be
# pointed at another machine without editing the code.
NAS_HOST = os.environ.get("MUSIC_EXPORT_NAS_HOST", "nas-root").strip() or "nas-root"
NAS_MANIFEST = os.environ.get(
    "MUSIC_EXPORT_NAS_MANIFEST",
    "/volume1/docker/music-tools/beets/config/manifest.json")
NAS_LIBRARY = os.environ.get("MUSIC_EXPORT_NAS_LIBRARY", "/volume1/music").rstrip("/")
SCRIPTS = BASE.parent / "AlbumCompare"
FAT_SORTER = SCRIPTS / "fat-sorter.py"
VOLUME_CLEAN = SCRIPTS / "macos-volume-clean.py"
RSYNC_EXCLUDES = ["@eaDir", "*/@eaDir", ".DS_Store", "*/.DS_Store", "._*", "*/._*",
                  ".Spotlight-V100", ".Trashes", ".fseventsd", "__MACOSX",
                  "#recycle", ".incomplete"]

app = Flask(__name__)
JOBS: dict[str, dict] = {}
_lock = threading.Lock()

COVERS = BASE / "covers"
COVERS.mkdir(exist_ok=True)
_cover_locks: dict[str, threading.Lock] = {}
_cover_locks_guard = threading.Lock()


def run(cmd: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kwargs)


def fetch_manifest() -> dict:
    res = run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12",
               NAS_HOST, "cat", NAS_MANIFEST])
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "ssh failed")
    data = json.loads(res.stdout)
    CACHE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def load_manifest(refresh: bool = False) -> dict:
    if refresh or not CACHE.exists():
        return fetch_manifest()
    try:
        data = json.loads(CACHE.read_text(encoding="utf-8"))
        albums = data.get("albums") or []
        # a cached manifest from before a schema change is refetched once
        if albums and "cover_file" not in albums[0]:
            return fetch_manifest()
        return data
    except Exception:
        return fetch_manifest()


def cover_key(rel: str, generated: int, size: int) -> str:
    """Cache key: a regenerated manifest invalidates every thumbnail."""
    return hashlib.sha1(f"{rel}|{generated}|{size}".encode()).hexdigest()


def cover_lock(key: str) -> threading.Lock:
    with _cover_locks_guard:
        lock = _cover_locks.get(key)
        if lock is None:
            lock = _cover_locks[key] = threading.Lock()
        return lock


def cached_cover(key: str) -> Path | None:
    out = COVERS / f"{key}.jpg"
    if out.exists() and out.stat().st_size > 0:
        return out
    return None


def download_cover(rel: str, cover_file: str, key: str) -> bytes | None:
    """Fetch the original from the NAS. Binary: run() decodes UTF-8, a JPEG is not text."""
    remote = f"{NAS_LIBRARY}/{rel}/{cover_file}"
    res = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12",
         NAS_HOST, "cat", shell_quote(remote)],
        capture_output=True)
    if res.returncode != 0 or not res.stdout:
        return None
    return res.stdout


def resize_cover(raw: Path, out: Path, size: int) -> bool:
    conv = run(["sips", "-Z", str(size), "--setProperty", "format", "jpeg",
                str(raw), "--out", str(out)])
    return conv.returncode == 0 and out.exists() and out.stat().st_size > 0


def fetch_cover(rel: str, cover_file: str, generated: int, size: int) -> Path | None:
    """Pull one cover from the NAS once, downscale it and keep the thumbnail.

    The cache key includes the manifest timestamp, so a regenerated manifest
    invalidates every thumbnail instead of serving art for a folder that has
    since changed.
    """
    key = cover_key(rel, generated, size)
    hit = cached_cover(key)
    if hit:
        return hit
    with cover_lock(key):
        hit = cached_cover(key)
        if hit:
            return hit
        data = download_cover(rel, cover_file, key)
        if data is None:
            return None
        raw = COVERS / f"{key}.src"
        raw.write_bytes(data)
        ok = resize_cover(raw, COVERS / f"{key}.jpg", size)
        raw.unlink(missing_ok=True)
        return COVERS / f"{key}.jpg" if ok else None


def shell_quote(s: str) -> str:
    """Quote a path for the remote shell used by rsync over ssh."""
    return "'" + s.replace("'", "'\\''") + "'"


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def is_removable_volume(path: Path) -> bool:
    """True only for removable/ejectable media; skips internal APFS volumes."""
    res = run(["diskutil", "info", "-plist", str(path)])
    if res.returncode != 0:
        return False
    try:
        info = plistlib.loads(res.stdout.encode())
    except Exception:
        return False
    if info.get("Internal"):
        return False
    return bool(info.get("Removable") or info.get("Ejectable") or info.get("RemovableMedia"))


# the player writes music_gen.bin only on its own memory; the card never has it
PLAYER_INTERNAL = ("music_gen.bin",)
PLAYER_CARD = ("library.db", "scan.bin", "covers.bin")


def volume_role(entry: Path) -> str:
    """A player shows up as two volumes: the card and its internal memory.

    They are told apart by what the player writes into .gnarlyr: the internal
    one holds device settings, the card holds the library and the cover cache.
    A plain card in a reader has neither and stays "card" by default.
    """
    data = entry / ".gnarlyr"
    try:
        names = {item.name for item in data.iterdir()} if data.is_dir() else set()
    except OSError:
        names = set()
    if any(name in names for name in PLAYER_INTERNAL):
        return "internal"
    return "card"


def volume_info(entry: Path) -> dict | None:
    try:
        st = os.statvfs(entry)
    except OSError:
        return None
    free = st.f_bavail * st.f_frsize
    total = st.f_blocks * st.f_frsize
    return {"name": entry.name, "path": str(entry), "role": volume_role(entry),
            "free_bytes": free, "total_bytes": total,
            "free": human(free), "total": human(total)}


def list_volumes(root: Path) -> list[dict]:
    """Only removable media, never an internal disk."""
    out = []
    if not root.exists():
        return out
    for entry in sorted(root.iterdir()):
        if not entry.is_dir() or not is_removable_volume(entry):
            continue
        info = volume_info(entry)
        if info:
            out.append(info)
    return out


def player_state(items: list[dict]) -> dict:
    """The player is present when both its volumes are mounted together."""
    card = next((item["path"] for item in items if item.get("role") == "card"), None)
    internal = next((item["path"] for item in items if item.get("role") == "internal"), None)
    return {"present": bool(card and internal), "card": card, "internal": internal}


def volumes() -> list[dict]:
    return list_volumes(Path("/Volumes"))


@app.get("/")
def index():
    """The panel is the front door; the export page moved to /classic."""
    return redirect("/panel")


@app.get("/classic")
def classic():
    """The export page, kept for the day the panel cannot do something.

    EXPORT_DEV=1 brings back the review aids (state switcher, simulated failure).
    """
    dev = os.environ.get("EXPORT_DEV") == "1"
    return render_template("index.html", dev=dev)


@app.get("/panel")
def panel():
    """The new panel: real library, real playback, one screen for now."""
    return render_template("panel.html")


@app.get("/favicon.ico")
def favicon():
    """No icon yet; a 204 keeps the console clean."""
    return Response(status=204)


@app.get("/api/manifest")
def api_manifest():
    refresh = request.args.get("refresh") == "1"
    try:
        data = load_manifest(refresh=refresh)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 502
    data["cached_at"] = int(CACHE.stat().st_mtime) if CACHE.exists() else None
    return jsonify(data)


@app.post("/api/refresh")
def api_refresh():
    try:
        data = fetch_manifest()
        with _tracks_guard:
            _tracks_cache.clear()
    except Exception as exc:
        return jsonify({"error": str(exc)}), 502
    return jsonify({"albums_total": data.get("albums_total"), "generated": data.get("generated")})


@app.get("/api/volumes")
def api_volumes():
    items = volumes()
    return jsonify({"volumes": items, "player": player_state(items)})


def cover_request() -> tuple[str, int]:
    """Path and a clamped size from the query string."""
    rel = (request.args.get("path") or "").strip("/")
    try:
        size = max(32, min(512, int(request.args.get("size") or 64)))
    except ValueError:
        size = 64
    return rel, size


@app.get("/api/cover")
def api_cover():
    """Thumbnail for one album, cached on disk; 404 means "draw the placeholder"."""
    rel, size = cover_request()
    if not rel:
        return jsonify({"error": "path is required"}), 400
    try:
        manifest = load_manifest()
    except Exception:
        return jsonify({"error": "manifest unavailable"}), 502
    album = next((a for a in manifest.get("albums", []) if a.get("path") == rel), None)
    if not album or not album.get("cover_file"):
        return jsonify({"error": "no cover"}), 404
    path = fetch_cover(rel, album["cover_file"], int(manifest.get("generated") or 0), size)
    if path is None:
        return jsonify({"error": "cover unavailable"}), 404
    resp = send_file(path, mimetype="image/jpeg", max_age=86400, conditional=True)
    resp.headers["Cache-Control"] = "public, max-age=86400, immutable"
    return resp


AUDIO_CACHE = BASE / ".audio-cache"
PLAYER_STATE = BASE / ".player-state.json"
PLAYER = PlayerStore(PLAYER_STATE)
PLAYLISTS = PlaylistStore(ssh_run(NAS_HOST))
TRANSCODES = TranscodeCache(AUDIO_CACHE, NAS_LIBRARY, NAS_HOST, shell_quote)
_playlists_cache = None
_lyrics_cache: dict[str, tuple[float, str]] = {}


def card_root() -> Path | None:
    """The player's card, when it is mounted right now."""
    try:
        state = player_state(volumes()) or {}
    except Exception:
        return None
    card = Path(str(state.get("card") or ""))
    return card if card.is_dir() else None


def write_replica(key: str, text: str) -> bool:
    """The card keeps a copy of the panel's playlists, with the same MXID."""
    if not key.startswith("_Playlists/"):
        return False
    root = card_root()
    if root is None:
        return False
    target = root / (display_name(key) + ".m3u")
    try:
        target.write_text(text, encoding="utf-8")
        return True
    except OSError:
        return False


def reset_playlists_cache() -> None:
    global _playlists_cache
    with _lock:
        _playlists_cache = None
_lyrics_cache: dict[str, tuple[float, str]] = {}
NAS_RANGE_READ = os.environ.get(
    "MUSIC_EXPORT_NAS_RANGE_READ",
    "/volume1/docker/music-tools/beets/config/range_read.py")
TRACKS_TTL = 120
_tracks_cache: dict[str, tuple[float, dict]] = {}
_tracks_guard = threading.Lock()


def album_paths() -> set[str]:
    """Album paths from the manifest; the only folders the player may read."""
    return {album.get("path", "") for album in load_manifest().get("albums", [])}


def fetch_tracks(rel: str) -> dict:
    """Tracks of one album, asked from the NAS and cached for two minutes."""
    with _tracks_guard:
        hit = _tracks_cache.get(rel)
        if hit and time.time() - hit[0] < TRACKS_TTL:
            return hit[1]

    command = ("export PATH=$PATH:/usr/local/bin; docker exec -u abc beets python3 "
               "/config/track_list.py " + shell_quote(rel))
    res = run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12", NAS_HOST, command])
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "ssh failed")

    data = json.loads(res.stdout)
    if data.get("error"):
        raise RuntimeError(data["error"])

    with _tracks_guard:
        _tracks_cache[rel] = (time.time(), data)
    return data


def track_record(rel: str) -> dict | None:
    folder, _, name = rel.rpartition("/")
    if not folder:
        return None
    try:
        data = fetch_tracks(folder)
    except Exception:
        return None
    return next((item for item in data.get("tracks", []) if item.get("file") == name), None)


@app.get("/api/album/tracks")
def api_album_tracks():
    """Track list of one album for the player; read from the NAS tags."""
    rel = (request.args.get("path") or "").strip("/")
    if not rel:
        return jsonify({"error": "path is required"}), 400
    try:
        known = album_paths()
    except Exception:
        return jsonify({"error": "manifest unavailable"}), 502
    if rel not in known:
        return jsonify({"error": "unknown album"}), 404
    try:
        return jsonify(fetch_tracks(rel))
    except Exception as exc:                            # noqa: BLE001
        return jsonify({"error": str(exc)}), 502


@app.get("/api/track/lyrics")
def api_track_lyrics():
    """The lyrics stored in the file, read on demand and cached for a minute."""
    rel = (request.args.get("path") or "").strip("/")
    name, problem = locate_track(rel)
    if problem:
        return jsonify({"error": problem}), TRACK_ERRORS[problem]
    now = time.time()
    with _lock:
        hit = _lyrics_cache.get(rel)
    if hit and now - hit[0] < 120:
        return jsonify({"lyrics": hit[1]})
    # the container sees the library at /music, not at the host's /volume1/music
    command = ("export PATH=$PATH:/usr/local/bin; docker exec -u abc beets python3 "
               "/config/lyrics_io.py --read " + shell_quote("/music/" + rel))
    proc = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12",
                           NAS_HOST, command], capture_output=True, text=True, timeout=60)
    try:
        text = json.loads(proc.stdout or "{}").get("lyrics", "")
    except json.JSONDecodeError:
        text = ""
    with _lock:
        _lyrics_cache[rel] = (now, text)
        if len(_lyrics_cache) > 200:
            _lyrics_cache.clear()
    return jsonify({"lyrics": text})


@app.get("/api/track/audio")
def api_track_audio():
    """One track with byte ranges, so the browser can seek.

    Formats the browser cannot decode are converted to FLAC once and served
    from a cache; ALAC and APE are lossless, so nothing is lost on the way.
    """
    rel = (request.args.get("path") or "").strip("/")
    name, problem = locate_track(rel)
    if problem:
        return jsonify({"error": problem}), TRACK_ERRORS[problem]

    record = track_record(rel) or {}
    codec = str(record.get("codec") or "")
    size = int(record.get("size") or 0)

    if needs_transcode(name, codec):
        return audio_transcoded(rel, size)
    if not size:
        return jsonify({"error": "unknown track"}), 404

    try:
        span = parse_range(request.headers.get("Range"), size)
    except ValueError:
        return Response(status=416, headers={"Content-Range": "bytes */%d" % size})
    return stream_range(rel, size, span, name, codec)


TRACK_ERRORS = {"path is required": 400, "manifest unavailable": 502,
                "unknown album": 404}


def locate_track(rel: str) -> tuple[str, str]:
    """(file name, "") for a library track, or ("", what is wrong with it)."""
    folder, _, name = rel.rpartition("/")
    if not folder or not name:
        return "", "path is required"
    known = album_known(folder)
    if known is None:
        return "", "manifest unavailable"
    if not known:
        return "", "unknown album"
    return name, ""


def album_known(folder: str) -> bool | None:
    """Is this folder in the library? None when the manifest cannot be read."""
    try:
        return folder in album_paths()
    except Exception:
        return None


def audio_transcoded(rel: str, size: int):
    """Serve the FLAC the transcoder cached, or say it could not be made."""
    cached = TRANSCODES.ensure(rel, size)
    if cached is None:
        return jsonify({"error": "transcode failed"}), 502
    resp = send_file(cached, mimetype="audio/flac", conditional=True)
    resp.headers["Accept-Ranges"] = "bytes"
    return resp


def stream_range(rel: str, size: int, span, name: str, codec: str):
    """Stream the requested byte range straight off the NAS."""
    start, end = span if span else (0, size - 1)
    length = end - start + 1
    remote = "%s/%s" % (NAS_LIBRARY, rel)
    command = "python3 %s %s %d %d" % (shell_quote(NAS_RANGE_READ), shell_quote(remote), start, length)
    proc = subprocess.Popen(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12", NAS_HOST, command],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def stream():
        try:
            while True:
                chunk = proc.stdout.read(65536) if proc.stdout else b""
                if not chunk:
                    break
                yield chunk
        finally:
            if proc.poll() is None:
                proc.kill()

    response = Response(stream(), status=206 if span else 200,
                        mimetype=content_type(name, codec), direct_passthrough=True)
    response.headers["Accept-Ranges"] = "bytes"
    response.headers["Content-Length"] = str(length)
    if span:
        response.headers["Content-Range"] = "bytes %d-%d/%d" % (start, end, size)
    return response


@app.get("/api/player/state")
def api_player_state():
    """The queue, the position and the modes, as the panel last left them.

    The browser keeps no authoritative copy: a reload asks for this, so the
    queue survives a tab refresh and a second window sees the same thing.
    """
    return jsonify(PLAYER.load())


@app.patch("/api/player/state")
def api_player_patch():
    """Merge a partial state over the stored one and return the result."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "a JSON object is required"}), 400
    return jsonify(PLAYER.patch(payload))


def _clear_queue(state: dict) -> None:
    state["queue"] = []
    state["index"] = -1
    state["position"] = 0.0


@app.post("/api/player/queue")
def api_player_queue():
    """Queue mutations the panel performs: replace, append, clear, jump.

    Every mutation goes through `PLAYER.mutate`, so a read and its write happen
    under one lock; doing it in two calls loses a concurrent append. Entries are
    checked against the library first, so a stale tab cannot push a path that no
    album owns.
    """
    payload = request.get_json(silent=True) or {}
    action = payload.get("action")

    if action == "clear":
        return jsonify(PLAYER.mutate(_clear_queue))
    if action == "jump":
        return queue_jump(payload)
    if action in ("replace", "append"):
        return queue_set(payload, action)
    return jsonify({"error": "unknown action"}), 400


def queue_jump(payload: dict):
    """Move the play head; an index outside the queue clears it."""
    try:
        index = int(payload.get("index", -1))
    except (TypeError, ValueError):
        return jsonify({"error": "index must be a number"}), 400
    if index < 0:
        return jsonify({"error": "index out of range"}), 400

    def jump(state: dict) -> None:
        inside = index < len(state["queue"])
        state["index"] = index if inside else -1
        state["position"] = 0.0

    state = PLAYER.mutate(jump)
    if state["index"] < 0:
        return jsonify({"error": "index out of range"}), 400
    return jsonify(state)


def queue_set(payload: dict, action: str):
    """Replace the queue or append to it, keeping only library tracks."""
    tracks = payload.get("tracks")
    if not isinstance(tracks, list) or not tracks:
        return jsonify({"error": "tracks must be a non-empty list"}), 400
    allowed = _library_entries(tracks)
    if not allowed:
        return jsonify({"error": "no track belongs to the library"}), 400

    def replace(state: dict) -> None:
        state["queue"] = allowed
        try:
            wanted = int(payload.get("index", 0))
        except (TypeError, ValueError):
            wanted = 0
        # the index travels with the queue: a second patch could land before
        # this write and be validated against the old, shorter queue
        state["index"] = wanted if 0 <= wanted < len(allowed) else 0
        state["position"] = 0.0

    def append(state: dict) -> None:
        state["queue"] = state["queue"] + allowed
        if state["index"] < 0:
            state["index"] = 0

    return jsonify(PLAYER.mutate(replace if action == "replace" else append))


def _library_entries(items) -> list[dict]:
    """Keep the entries that point into an album the manifest knows."""
    if not isinstance(items, list):
        return []
    known = album_paths()
    kept = []
    for item in items:
        if not isinstance(item, dict):
            continue
        folder = str(item.get("path") or "").strip("/").rpartition("/")[0]
        if folder in known:
            kept.append(item)
    return kept


@app.get("/api/playlists")
def api_playlists():
    """Every M3U in the library: the panel's own and the ones rips carry.

    The list is cached for a minute: each entry needs its file read to count
    tracks, and the player's shares scale with the library.
    """
    global _playlists_cache
    with _lock:
        hit = _playlists_cache
    if hit and time.time() - hit[0] < 60:
        return jsonify({"playlists": hit[1]})

    index = PLAYLISTS.read_index()
    out = []
    for key in PLAYLISTS.list_files():
        text = PLAYLISTS.read(key) or ""
        entries = parse_m3u_entries(text)
        playlist_id = read_identity(text)
        snapshot = index.get(playlist_id) if playlist_id else None
        out.append({
            "name": display_name(key),
            "path": key,
            "kind": "user" if key.startswith("_Playlists/") else "album",
            "folder": key.rsplit("/", 1)[0] if "/" in key else "",
            "id": playlist_id,
            "tracks": len(entries),
            "duration": round(sum(entry.get("duration", 0) for entry in entries), 1),
            "synced_at": (snapshot or {}).get("synced_at"),
        })
    with _lock:
        _playlists_cache = (time.time(), out)
    return jsonify({"playlists": out})


@app.get("/api/playlists/<path:name>")
def api_playlist(name):
    if not is_playlist_key(name):
        return jsonify({"error": "no such playlist"}), 404
    text = PLAYLISTS.read(name)
    if text is None:
        return jsonify({"error": "no such playlist"}), 404
    return jsonify({
        "name": display_name(name),
        "path": name,
        "id": read_identity(text),
        "entries": parse_m3u_entries(text),
    })


@app.put("/api/playlists/<path:name>")
def api_playlist_save(name):
    """Replace a playlist with the given entries and move its base forward."""
    payload = request.get_json(silent=True) or {}
    entries = _library_entries(payload.get("entries"))
    # An empty playlist is a real thing: "create it now, fill it later". A
    # selection where nothing is in the library is not, and stays an error.
    if not entries and not (payload.get("allow_empty") and not payload.get("entries")):
        return jsonify({"error": "no entry belongs to the library"}), 400
    key = name if is_playlist_key(name) else PLAYLISTS.home_key(safe_name(name))
    clean = display_name(key)
    playlist_id = str(payload.get("id") or uuid.uuid4().hex)
    body = m3u(entries, clean, playlist_id)
    if not PLAYLISTS.write(key, body):
        detail = getattr(PLAYLISTS, "last_error", "")
        print("playlist write failed: %s" % detail, flush=True)
        return jsonify({"error": "the NAS did not accept the file", "detail": detail}), 502
    replica = write_replica(key, body)
    # the snapshot is the last state both sides agreed on; if the card copy did
    # not land, moving it forward would later blame a stale card for the change
    if replica or not key.startswith("_Playlists/"):
        index = PLAYLISTS.read_index()
        index[playlist_id] = index_entry(playlist_id, clean, entries, int(time.time() * 1000))
        PLAYLISTS.write_index(index)
    reset_playlists_cache()
    return jsonify({"name": clean, "path": key, "id": playlist_id,
                    "tracks": len(entries), "replica": replica})


@app.post("/api/playlists/<path:name>/rename")
def api_playlist_rename(name):
    """Rename a playlist in place: the file moves, the id stays."""
    if not is_playlist_key(name):
        return jsonify({"error": "no such playlist"}), 404
    payload = request.get_json(silent=True) or {}
    wanted = safe_name(payload.get("name") or "")
    if not wanted:
        return jsonify({"error": "a name is required"}), 400
    text = PLAYLISTS.read(name)
    if text is None:
        return jsonify({"error": "no such playlist"}), 404
    folder, _, old_file = name.rpartition("/")
    suffix = ".m3u8" if old_file.lower().endswith(".m3u8") else ".m3u"
    new_key = (folder + "/" if folder else "") + wanted + suffix
    if new_key == name:
        return jsonify({"name": wanted, "path": name, "id": read_identity(text)})
    if PLAYLISTS.read(new_key) is not None:
        return jsonify({"error": "a playlist with that name already exists"}), 409
    if not PLAYLISTS.write(new_key, text):
        return jsonify({"error": "the NAS did not accept the new name"}), 502
    PLAYLISTS.remove(name)
    playlist_id = read_identity(text)
    if playlist_id:
        index = PLAYLISTS.read_index()
        if playlist_id in index:
            index[playlist_id]["name"] = wanted
            PLAYLISTS.write_index(index)
    root = card_root()
    if root is not None and name.startswith("_Playlists/"):
        old_card = root / (display_name(name) + ".m3u")
        if old_card.exists():
            old_card.unlink()
            write_replica(new_key, text)
    reset_playlists_cache()
    return jsonify({"name": wanted, "path": new_key, "id": playlist_id})


@app.get("/api/playlists/<path:name>/compare")
def api_playlist_compare(name):
    """Three-way view of a panel playlist: the NAS copy against the card's."""
    if not is_playlist_key(name) or not name.startswith("_Playlists/"):
        return jsonify({"error": "only panel playlists have a replica"}), 404
    text = PLAYLISTS.read(name)
    if text is None:
        return jsonify({"error": "no such playlist"}), 404
    root = card_root()
    if root is None:
        return jsonify({"error": "the card is not mounted"}), 404
    card_file = root / (display_name(name) + ".m3u")
    device_text = card_file.read_text(encoding="utf-8") if card_file.exists() else ""
    nas = parse_m3u_entries(text)
    device = parse_m3u_entries(device_text)
    playlist_id = read_identity(text) or ""
    index = PLAYLISTS.read_index()
    base = (index.get(playlist_id) or {}).get("entries") or []
    result = merge(base, nas, device)
    return jsonify({"name": display_name(name), "path": name, "id": playlist_id,
                    "state": result["state"], "nas": nas, "device": device,
                    "merged": result["merged"],
                    "device_present": card_file.exists()})


@app.post("/api/playlists/<path:name>/apply")
def api_playlist_apply(name):
    """Take one side of the comparison and write it to both."""
    if not is_playlist_key(name) or not name.startswith("_Playlists/"):
        return jsonify({"error": "only panel playlists have a replica"}), 404
    payload = request.get_json(silent=True) or {}
    side = payload.get("side")
    text = PLAYLISTS.read(name)
    if text is None:
        return jsonify({"error": "no such playlist"}), 404
    root = card_root()
    if root is None:
        return jsonify({"error": "the card is not mounted"}), 404
    card_file = root / (display_name(name) + ".m3u")
    if side == "nas":
        written = card_file.write_text(text, encoding="utf-8") or True
        return jsonify({"applied": "nas", "written": bool(written)})
    if side == "device":
        device = card_file.read_text(encoding="utf-8") if card_file.exists() else ""
        if not device:
            return jsonify({"error": "the card has no copy"}), 404
        if not PLAYLISTS.write(name, device):
            return jsonify({"error": "the NAS did not accept the file"}), 502
        reset_playlists_cache()
        return jsonify({"applied": "device"})
    return jsonify({"error": "side must be nas or device"}), 400


@app.delete("/api/playlists/<path:name>")
def api_playlist_delete(name):
    if not is_playlist_key(name):
        return jsonify({"error": "no such playlist"}), 404
    clean = display_name(name)
    text = PLAYLISTS.read(name)
    if text is None:
        return jsonify({"error": "no such playlist"}), 404
    playlist_id = read_identity(text)
    PLAYLISTS.remove(name)
    if name.startswith("_Playlists/"):
        root = card_root()
        if root is not None:
            (root / (display_name(name) + ".m3u")).unlink(missing_ok=True)
    if playlist_id:
        index = PLAYLISTS.read_index()
        if index.pop(playlist_id, None) is not None:
            PLAYLISTS.write_index(index)
    reset_playlists_cache()
    return jsonify({"removed": clean})


AUDIO_SUFFIXES = {".flac", ".mp3", ".m4a", ".wav", ".ape",
                  ".aiff", ".aif", ".ogg", ".opus", ".dsf", ".dff"}


def audio_entries(folder: Path) -> list[Path]:
    try:
        return [f for f in folder.iterdir() if f.is_file()]
    except OSError:
        return []


def album_record(folder: Path) -> tuple[int, int] | None:
    """(files, bytes) when the folder holds audio, otherwise None."""
    entries = audio_entries(folder)
    if not any(f.suffix.lower() in AUDIO_SUFFIXES for f in entries):
        return None
    size = 0
    for f in entries:
        try:
            size += f.stat().st_size
        except OSError:
            pass
    return len(entries), size


def artist_folders(root: Path) -> list[Path]:
    try:
        return [d for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    except OSError:
        return []


def scan_card(root: Path) -> dict:
    """Every folder on the card that holds audio, as a manifest-style path.

    The card keeps the library's shape, which is not always two levels deep:
    `artist/category/album` and `artist/album/CD 1` both occur, and a two-level
    walk silently reported a tenth of the card.
    """
    albums, files, total_bytes = [], 0, 0
    for current, dirs, _names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in CARD_SKIP and not disposable(d)]
        folder = Path(current)
        if folder == root:
            continue
        record = album_record(folder)
        if record is None:
            continue
        # macOS writes decomposed names to the card, the manifest is composed;
        # without this every Cyrillic album looked like it was not on the card
        albums.append(unicodedata.normalize("NFC", folder.relative_to(root).as_posix()))
        files += record[0]
        total_bytes += record[1]
    return {"albums": sorted(albums), "count": len(albums), "files": files, "bytes": total_bytes}


CARD_SKIP = {"@eaDir", "#recycle", ".gnarlyr", ".Spotlight-V100", ".fseventsd",
             "System Volume Information", "$RECYCLE.BIN"}


def disposable(name: str) -> bool:
    """macOS leaves AppleDouble twins and its own bookkeeping on a plain card."""
    return name.startswith("._") or name in (".DS_Store", ".Spotlight-V100", ".fseventsd")


def audio_bytes(folder: str, names: list[str]) -> int:
    """Sizes of the audio files only: the manifest counts the same way."""
    total = 0
    for name in names:
        try:
            total += os.path.getsize(os.path.join(folder, name))
        except OSError:
            pass
    return total


_card_digests: dict[str, list] = {}
_digest_guard = threading.Lock()


def _load_card_digests() -> None:
    try:
        data = json.loads(CARD_DIGESTS.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _card_digests.update(data)
    except (OSError, json.JSONDecodeError):
        pass


def _save_card_digests() -> None:
    try:
        part = CARD_DIGESTS.with_suffix(".tmp")
        part.write_text(json.dumps(_card_digests, ensure_ascii=False), encoding="utf-8")
        os.replace(part, CARD_DIGESTS)
    except OSError:
        pass


def _card_digest(folder: Path, audio: list[str]) -> str:
    """Hash the first block, cached until the file names or mtimes change."""
    key = str(folder)
    signature = []
    for name in sorted(audio):
        try:
            stat = os.stat(os.path.join(folder, name))
            signature.append([unicodedata.normalize("NFC", name),
                              stat.st_size, stat.st_mtime_ns])
        except OSError:
            signature.append([name, 0, 0])
    with _digest_guard:
        hit = _card_digests.get(key)
    if hit and hit[0] == signature:
        return hit[1]
    value = nas_digest.album_digest(str(folder), audio)
    with _digest_guard:
        _card_digests[key] = [signature, value]
    return value


_load_card_digests()


def card_albums(root: Path) -> list[dict]:
    """Album folders on the card at any depth, plus their size and track count."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in CARD_SKIP and not d.startswith(".")]
        audio = [f for f in files
                 if Path(f).suffix.lower() in AUDIO_SUFFIXES and not disposable(f)]
        if not audio:
            continue
        sheet = cue_tracks.find(folder, audio)
        found.append({"path": unicodedata.normalize(
            "NFC", Path(folder).relative_to(root).as_posix()),
                      "card_size_bytes": audio_bytes(folder, audio),
                      "card_tracks": len(sheet["tracks"]) if sheet else len(audio),
                      "card_digest": _card_digest(folder, audio)})
    return sorted(found, key=lambda album: album["path"].lower())


def compare_card(root: Path) -> dict:
    """Card albums against the library manifest: same, differs or gone from the NAS."""
    library = {album["path"]: album for album in load_manifest().get("albums", [])}
    rows = []
    totals = {"all": 0, "same": 0, "differs": 0, "card_only": 0}
    for item in card_albums(root):
        source = library.get(item["path"])
        row = dict(item)
        if source is None:
            row["status"] = "card-only"
            totals["card_only"] += 1
        elif (source.get("size_bytes") == item["card_size_bytes"]
              and source.get("tracks") == item["card_tracks"]
              and (not source.get("digest")
                   or source.get("digest") == item.get("card_digest"))):
            row["status"] = "same"
            totals["same"] += 1
        else:
            row["status"] = "differs"
            row["source_size_bytes"] = source.get("size_bytes")
            row["source_tracks"] = source.get("tracks")
            totals["differs"] += 1
        totals["all"] += 1
        rows.append(row)
    _save_card_digests()
    return {"albums": rows, "totals": totals}


def volume_root(volume: str) -> Path | None:
    root = Path(volume).expanduser()
    if not volume or not root.is_dir():
        return None
    return root.resolve()


def safe_target(root: Path, rel: str) -> Path | None:
    """Never touch anything outside the card, and never follow a symlink out."""
    if not rel or rel.startswith("/") or ".." in Path(rel).parts:
        return None
    target = (root / rel).resolve()
    if root != target and root not in target.parents:
        return None
    return target


def stream_album(rel: str, root: Path) -> tuple[bool, str]:
    """Copy one album from the NAS again, replacing what is on the card."""
    ssh = subprocess.Popen(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12",
                            NAS_HOST, remote_tar_command(rel)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    untar = subprocess.Popen(["tar", "-C", str(root), "-xf", "-", "--no-xattrs"], stdin=ssh.stdout,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert ssh.stdout is not None
    ssh.stdout.close()
    _, untar_err = untar.communicate()
    ssh_err = ssh.stderr.read().decode(errors="replace") if ssh.stderr else ""
    ssh.wait()
    detail = (ssh_err + untar_err.decode(errors="replace")).strip()
    return untar.returncode == 0 and ssh.returncode == 0, detail


@app.get("/api/card/compare")
def api_card_compare():
    """What is on the card and how it differs from the library."""
    root = volume_root(request.args.get("volume", ""))
    if root is None:
        return jsonify({"error": "volume not mounted", "albums": [], "totals": {}}), 404
    return jsonify({"volume": str(root), **compare_card(root)})


def card_album_size(root: Path, rel: str) -> int:
    folder = root / rel
    total = 0
    for current, _dirs, files in os.walk(folder):
        for name in files:
            if Path(name).suffix.lower() in AUDIO_SUFFIXES and not disposable(name):
                try:
                    total += os.path.getsize(os.path.join(current, name))
                except OSError:
                    pass
    return total


def card_one_album(rel: str, root: Path, kind: str) -> None:
    """Delete or re-copy one album on the card; raises OSError on failure."""
    target = safe_target(root, rel)
    if target is None:
        raise OSError("bad path")
    if kind != "refresh":
        if target.exists():
            shutil.rmtree(target)
        return
    backup = None
    if target.exists():
        # a failed refresh must put the old, playable copy back
        backup = target.with_name("." + target.name + ".mxbak-" + uuid.uuid4().hex[:8])
        os.replace(target, backup)
    try:
        ok, detail = stream_album(rel, root)
        if not ok:
            raise OSError(detail or "tar failed")
    except BaseException:
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        if backup is not None and backup.exists():
            os.replace(backup, target)
        raise
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


def apply_one_album(job_id: str, kind: str, root: Path, album: dict) -> None:
    """Run one album through the job, recording how it ended."""
    rel = album["path"]
    album["state"] = "copying"
    job_update(job_id, current={"path": rel, "size_bytes": album["size_bytes"]},
               stage="deleting" if kind == "delete" else "copying")
    try:
        card_one_album(rel, root, kind)
        album["state"] = "done"
        log(job_id, ("удалён: " if kind == "delete" else "перезаписан: ") + rel)
    except OSError as exc:
        album["state"] = "failed"
        log(job_id, "ошибка: " + rel + " — " + str(exc)[:120])
        JOBS[job_id]["errors"] = JOBS[job_id].get("errors", 0) + 1


def run_card_job(job_id: str, kind: str, root: Path, albums: list[dict]) -> None:
    """Delete or re-copy albums one by one, updating the shared job record."""
    for album in albums:
        if JOBS[job_id].get("cancel_requested"):
            break
        apply_one_album(job_id, kind, root, album)
        done = [a for a in albums if a["state"] == "done"]
        job_update(job_id, copied=len(done),
                   done_bytes=sum(a["size_bytes"] for a in done))
    if kind == "refresh" and not JOBS[job_id].get("cancel_requested"):
        finish_card_copy(job_id, root, albums)
        # the album files changed, so the player's cover cache is stale; the
        # export ends the same way
        if not JOBS[job_id].get("cancel_requested"):
            refresh_covers(job_id, root)
    cancelled = bool(JOBS[job_id].get("cancel_requested"))
    errors = JOBS[job_id].get("errors") or 0
    if cancelled:
        job_update(job_id, state="cancelled", stage="cancelled", current=None,
                   error_code=None)
    elif errors:
        job_update(job_id, state="error", stage="error", current=None,
                   error_code="card-operation-failed",
                   error_detail="%d album(s) failed; see the job log" % errors)
    else:
        job_update(job_id, state="done", stage="done", current=None, error_code=None)


def finish_card_copy(job_id: str, root: Path, albums: list[dict]) -> None:
    """Sort and clean only the folders this job rewrote.

    A whole-volume pass rewrites every directory entry on the card and takes
    tens of minutes; the player only reads the folders we just touched, so each
    of them is finished on its own.
    """
    for album in albums:
        if album.get("state") != "done":
            continue
        folder = root / album["path"]
        if not folder.is_dir():
            continue
        job_update(job_id, stage="fat", current={"path": album["path"], "size_bytes": 0})
        rc = run_and_log(job_id, ["python3", str(FAT_SORTER), str(folder), "--no-progress"],
                         stdin_text="\n")
        if rc != 0:
            log(job_id, "fat-sorter exited with %d: %s" % (rc, album["path"]))
    # the cleaner walks the whole card: it also removes the shadow that lands in
    # the parent folder next to the album, which a per-folder pass never sees
    job_update(job_id, stage="cleanup", current=None)
    log(job_id, "Чищу macOS-мусор…")
    rc = run_and_log(job_id, ["python3", str(VOLUME_CLEAN), str(root), "-y"])
    if rc != 0:
        log(job_id, "macos-volume-clean exited with %d" % rc)


def start_card_job(kind: str, root: Path, paths: list[str]) -> str:
    albums = [{"path": rel, "size_bytes": card_album_size(root, rel), "state": "pending"}
              for rel in paths]
    job_id = uuid.uuid4().hex[:8]
    JOBS[job_id] = {"state": "running", "stage": "deleting" if kind == "delete" else "copying",
                    "log": [], "copied": 0, "total": len(albums),
                    "total_bytes": sum(a["size_bytes"] for a in albums), "done_bytes": 0,
                    "current": None, "albums": albums, "started": time.time(),
                    "cancel_requested": False, "errors": 0, "error_code": None,
                    "kind": kind}
    threading.Thread(target=run_card_job, args=(job_id, kind, root, albums), daemon=True).start()
    return job_id


def card_job_request(kind: str, done_key: str):
    """Shared body of the card delete and refresh endpoints."""
    payload = request.get_json(silent=True) or {}
    root = volume_root(payload.get("volume", ""))
    test_root = os.environ.get("EXPORT_TEST_ROOT", "")
    test_root = str(Path(test_root).resolve()) if test_root else ""
    allowed = (root is not None and
               (any(Path(item["path"]).resolve() == root for item in volumes())
                or (test_root and str(root).startswith(test_root))))
    if root is None or not allowed:
        return jsonify({"error": "volume is not a mounted card",
                        done_key: [], "failed": []}), 404
    paths = [rel for rel in payload.get("paths", []) if safe_target(root, rel)]
    if not paths:
        return jsonify({"error": "nothing to " + kind}), 400
    return jsonify({"job": start_card_job(kind, root, paths), "covers_stale": True})


@app.post("/api/card/delete")
def api_card_delete():
    return card_job_request("delete", "deleted")


@app.post("/api/card/refresh")
def api_card_refresh():
    return card_job_request("refresh", "refreshed")


@app.get("/api/card")
def api_card():
    """Album folders already present on the mounted card, as manifest paths."""
    volume = request.args.get("volume", "")
    root = Path(volume)
    if not volume or not root.is_dir():
        return jsonify({"error": "volume not mounted", "albums": [], "count": 0}), 404
    return jsonify({"volume": volume, **scan_card(root)})


def log(job_id: str, text: str) -> None:
    with _lock:
        JOBS[job_id]["log"].append(text)


def job_update(job_id: str, **fields) -> None:
    with _lock:
        if "stage" in fields:
            job = JOBS[job_id]
            previous = job.get("stage")
            started = job.get("stage_started")
            if previous and started and previous != fields["stage"]:
                record_stage(previous, time.time() - started)
            fields.setdefault("stage_started", time.time())
        JOBS[job_id].update(fields)


# Measured duration of the fix-up stages, per process. The first runs fall back
# to a byte-based guess; after that the average of what actually happened wins.
_STAGE_HISTORY: dict[str, list[float]] = {"chmod": [], "fat": [], "covers": [], "cleanup": []}


def record_stage(stage: str, seconds: float) -> None:
    if stage not in _STAGE_HISTORY or seconds <= 0 or seconds > 900:
        return
    hist = _STAGE_HISTORY[stage]
    hist.append(seconds)
    del hist[:-8]


def stage_budget(job: dict) -> dict:
    """Expected seconds per fix-up stage for this job."""
    total_mb = (job.get("total_bytes") or 0) / (1024 * 1024)
    guess = {
        "chmod": max(1.0, total_mb / 500),
        "fat": max(2.0, total_mb / 60),      # the sorter walks the whole card
        "covers": 240.0,                     # measured on a 90 GB card
        "cleanup": max(1.0, total_mb / 300),
    }
    out = {}
    for stage, value in guess.items():
        hist = _STAGE_HISTORY.get(stage) or []
        out[stage] = round((sum(hist) / len(hist)), 1) if hist else round(value, 1)
    return out


STAGE_ORDER = ["checking", "copying", "chmod", "fat", "covers", "cleanup"]
DEFAULT_SPEED = 40 * 1024 * 1024


def copy_seconds_left(job: dict) -> float:
    """Bytes left divided by the measured speed, or by a USB 3 card reader guess."""
    total = job.get("total_bytes") or 0
    done = job.get("done_bytes") or 0
    speed = job.get("speed") or DEFAULT_SPEED
    return max(0.0, (total - done) / speed)


def stage_seconds_left(job: dict, stage: str, budget: dict) -> float:
    """The rest of the current fix-up stage plus every stage after it."""
    started = job.get("stage_started") or time.time()
    spent = time.time() - started
    left = max(0.0 if stage == "checking" else 1.0, budget.get(stage, 0.0) - spent)
    for later in STAGE_ORDER[STAGE_ORDER.index(stage) + 1:]:
        left += budget.get(later, 0.0)
    return left


def estimate_eta(job: dict) -> int | None:
    """Seconds left for the whole job, including the fixes after the copy."""
    if job.get("state") != "running":
        return 0
    stage = job.get("stage") or "checking"
    if stage not in STAGE_ORDER:
        return None
    budget = stage_budget(job)
    if stage == "copying":
        # the copy plus everything that still has to happen to the card
        left = copy_seconds_left(job) + sum(budget.get(s, 0.0) for s in STAGE_ORDER[2:])
    elif stage == "checking":
        left = sum(budget.values())
    else:
        left = stage_seconds_left(job, stage, budget)
    return int(round(left))


ERROR_RULES = [
    (("not enough space", "no space left", "errno 28"), "no-space", "на карте закончилось место"),
    (("permission denied", "operation not permitted"), "permission", "нет доступа к файлу или папке на NAS"),
    (("cannot stat", "no such file", "not found"), "source-missing", "папка альбома пропала с NAS"),
    (("ssh", "connection", "timed out"), "read-error", "соединение с NAS прервалось"),
]


def classify_error(exc: BaseException, vol: Path) -> tuple[str, str]:
    """Map an exception to one of the UI error codes plus a short detail."""
    text = str(exc)
    if not vol.exists():
        return "card-removed", "том назначения исчез"
    low = text.lower()
    for needles, code, detail in ERROR_RULES:
        if any(n in low for n in needles):
            return code, detail
    return "unknown", text[:200]


def pump_stream(src, dst, parser, chunk_size: int = 65536, stop=None) -> bool:
    """Copy the tar stream through, reporting progress; False when told to stop."""
    while True:
        if stop and stop():
            return False
        chunk = src.read(chunk_size)
        if not chunk:
            return True
        parser.feed(chunk)
        dst.write(chunk)
        dst.flush()


def report_copy_end(job_id: str, rel: str, vol: Path, album_dir: Path,
                    rc_ssh: int, rc_untar: int, ssh_err: str, err: bytes) -> None:
    """Either both halves of the pipe succeeded, or the album is dropped and raised."""
    if rc_ssh == 0 and rc_untar == 0:
        return
    remove_partial_album(album_dir, vol, rel, job_id)
    if rc_ssh != 0:
        raise RuntimeError(f"ssh/tar failed for {rel}: {ssh_err.strip()[:300]}")
    raise RuntimeError(f"untar failed for {rel}: {err.decode(errors='replace')[:300]}")


class TarProgress:
    """Minimal tar reader: reports the file being written and bytes seen.

    The stream is copied through anyway; parsing the headers on the side is what
    turns "album in progress" into "track 4 of 11, 214 MB of 384 MB".
    """

    def __init__(self, on_file):
        self.buf = b""
        self.skip = 0
        self.bytes = 0
        self.file = ""
        self.on_file = on_file

    def feed(self, data: bytes) -> None:
        self.bytes += len(data)
        self.buf += data
        while True:
            if self.skip:
                take = min(self.skip, len(self.buf))
                self.buf = self.buf[take:]
                self.skip -= take
                if self.skip:
                    return
            if len(self.buf) < 512:
                return
            header, self.buf = self.buf[:512], self.buf[512:]
            name = header[:100].split(b"\0")[0].decode("utf-8", "replace")
            raw_size = header[124:136].split(b"\0")[0].strip()
            try:
                size = int(raw_size or b"0", 8)
            except ValueError:
                size = 0
            self.skip = (size + 511) // 512 * 512
            if name:
                self.file = name
                self.on_file(name, self.bytes)


def remote_tar_command(rel: str) -> str:
    """The one-liner that streams one album out of the NAS."""
    excludes = " ".join("--exclude=" + shell_quote(e) for e in RSYNC_EXCLUDES)
    return ("tar -C " + shell_quote(NAS_LIBRARY) + " "
            + "--mode=" + shell_quote("u+rwX,go+rX") + " "
            + excludes + " -cf - " + shell_quote(rel))


def remove_partial_album(album_dir: Path, vol: Path, rel: str, job_id: str) -> None:
    """A half-written album is worse than none: drop it before reporting."""
    try:
        if str(album_dir).startswith(str(vol)) and album_dir.exists():
            shutil.rmtree(album_dir, ignore_errors=True)
            log(job_id, f"removed partial album: {rel}")
    except Exception:
        pass


def instant_speed(now: float, last: list, done: int) -> float:
    """Bytes per second since the previous sample; 0 when the sample is useless."""
    if not last[0]:
        return 0.0
    dt = now - last[0]
    delta = done - last[1]
    return delta / dt if dt > 0.05 and delta > 0 else 0.0


def progress_callback(job_id: str):
    """on_file handler: bytes of the current album plus an average speed."""
    album_bytes = JOBS[job_id].get("current", {}).get("size_bytes") or 0
    done_before = sum(a.get("size_bytes", 0) for a in JOBS[job_id].get("albums", [])
                      if a.get("state") == "done")
    last_push = [0.0]
    last_speed = [0.0, 0.0]

    def on_file(name: str, seen: int) -> None:
        now = time.time()
        if now - last_push[0] < 0.25:
            return
        last_push[0] = now
        with _lock:
            cur = JOBS[job_id].get("current")
            if cur:
                cur["file"] = name
                cur["bytes_copied"] = min(seen, album_bytes or seen)
                JOBS[job_id]["current"] = dict(cur)
                JOBS[job_id]["done_bytes"] = done_before + cur["bytes_copied"]
            inst = instant_speed(now, last_speed, JOBS[job_id]["done_bytes"])
            if inst:
                prev = JOBS[job_id].get("speed") or inst
                JOBS[job_id]["speed"] = int(prev * 0.6 + inst * 0.4)
            last_speed[0], last_speed[1] = now, JOBS[job_id]["done_bytes"]

    return on_file


def start_copy_processes(rel: str, vol: Path):
    """One ssh tar on the NAS, one untar on the card, connected by us."""
    ssh = subprocess.Popen(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12", NAS_HOST, remote_tar_command(rel)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    untar = subprocess.Popen(["tar", "-C", str(vol), "-xf", "-", "--no-xattrs"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return ssh, untar


def copy_album(job_id: str, rel: str, vol: Path) -> bool:
    """Stream one album from the NAS; False when the user cancelled midway."""
    album_dir = safe_target(vol, rel)
    if album_dir is None:
        raise ValueError("album path leaves the target volume")
    backup = None
    success = False
    if album_dir.exists():
        # overwriting in place leaves files the new edition no longer has, and
        # a failed transfer would leave no album at all; move the old one aside
        backup = album_dir.with_name("." + album_dir.name + ".mxbak-" + uuid.uuid4().hex[:8])
        os.replace(album_dir, backup)
    try:
        ssh, untar = start_copy_processes(rel, vol)
        assert ssh.stdout is not None and untar.stdin is not None
        parser = TarProgress(progress_callback(job_id))
        finished = False
        try:
            finished = pump_stream(
                ssh.stdout, untar.stdin, parser,
                stop=lambda: bool(JOBS.get(job_id, {}).get("cancel_requested")))
        finally:
            try:
                untar.stdin.close()
            except Exception:
                pass
        if not finished:
            for proc in (ssh, untar):
                if proc.poll() is None:
                    proc.kill()
            try:
                ssh.stdout.close()
            except Exception:
                pass
            remove_partial_album(album_dir, vol, rel, job_id)
            return False
        out, err = untar.communicate()
        ssh_err = ssh.stderr.read().decode(errors="replace") if ssh.stderr else ""
        rc_ssh = ssh.wait()
        report_copy_end(job_id, rel, vol, album_dir, rc_ssh, untar.returncode, ssh_err, err)
        for line in (out or b"").decode(errors="replace").splitlines():
            if line.strip():
                log(job_id, line)
        success = True
        return True
    finally:
        if backup is not None:
            if success:
                shutil.rmtree(backup, ignore_errors=True)
            else:
                shutil.rmtree(album_dir, ignore_errors=True)
                os.replace(backup, album_dir)


def run_and_log(job_id: str, cmd: list[str], stdin_text: str | None = None) -> int:
    log(job_id, "$ " + " ".join(cmd[:6]) + (" …" if len(cmd) > 6 else ""))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, stdin=subprocess.PIPE if stdin_text is not None else None)
    out, _ = proc.communicate(input=stdin_text)
    for line in (out or "").splitlines():
        if line.strip():
            log(job_id, line)
    return proc.returncode


def resolve_target_volume(volume: str, albums: list[dict]) -> Path:
    """Accept only a mounted, allowed volume with room for the whole selection."""
    vol = Path(volume).resolve()
    test_root = os.environ.get("EXPORT_TEST_ROOT", "")
    test_root = str(Path(test_root).resolve()) if test_root else ""
    allowed = str(vol).startswith("/Volumes/") or (test_root and str(vol).startswith(test_root))
    if not vol.exists() or not allowed:
        raise ValueError(f"Target volume does not exist or is not allowed: {volume}")
    need = sum(a.get("size_bytes") or 0 for a in albums)
    free = shutil.disk_usage(vol).free
    if need > free:
        raise RuntimeError(f"not enough space: need {need} bytes, free {free} bytes")
    return vol


def wait_while_paused(job_id: str) -> bool:
    """Block while the user has the job paused; True when it was cancelled."""
    while JOBS[job_id].get("paused") and not JOBS[job_id].get("cancel_requested"):
        time.sleep(0.3)
    return bool(JOBS[job_id].get("cancel_requested"))


def copy_one(job_id: str, idx: int, total: int, album: dict, vol: Path) -> bool:
    """Copy one album and move the job's counters; False when cancelled."""
    rel = album["path"].strip("/")
    log(job_id, f"[{idx}/{total}] {rel}")
    job_update(job_id, stage="copying", index=idx,
               current={"path": rel, "artist": album.get("artist", ""),
                        "display_title": album.get("display_title", rel),
                        "tracks": album.get("tracks", 0),
                        "size_bytes": album.get("size_bytes", 0),
                        "state": "copying", "bytes_copied": 0})
    album["state"] = "copying"
    if not copy_album(job_id, rel, vol):
        album["state"] = "pending"
        album["bytes_copied"] = 0
        return False
    album["state"] = "done"
    album["bytes_copied"] = album.get("size_bytes", 0)
    return True


def copy_selection(job_id: str, albums: list[dict], vol: Path) -> bool:
    """Copy every album; False when the user cancelled."""
    total, copied = len(albums), 0
    for idx, album in enumerate(albums, 1):
        if wait_while_paused(job_id):
            return False
        if not vol.exists():
            raise RuntimeError("target volume disappeared")
        if not copy_one(job_id, idx, total, album, vol):
            return False
        copied += 1
        job_update(job_id, copied=copied,
                   done_bytes=sum(a.get("size_bytes", 0) for a in albums if a["state"] == "done"))
    return True


def refresh_covers(job_id: str, vol: Path) -> None:
    """Rebuild the player's cover cache and scan record on the Mac.

    The player would otherwise spend tens of minutes rendering 112 px covers in
    the background; echo-sync does the same work with Lanczos scaling while the
    card is still connected, and refreshes the record so the player does not
    rescan at start-up. Configured through the environment so the panel still
    runs without the checkout.
    """
    tool = os.environ.get("MUSIC_EXPORT_ECHO_SYNC", "").strip()
    if not tool or not Path(tool).exists():
        log(job_id, "echo-sync not configured, the player will build its own covers")
        return
    python = os.environ.get("MUSIC_EXPORT_ECHO_PYTHON", "python3")
    job_update(job_id, stage="covers")
    log(job_id, "Rebuilding covers.bin and the scan record…")
    try:
        proc = subprocess.run([python, tool, str(vol), "--yes"], capture_output=True,
                              text=True, timeout=1800)
    except (OSError, subprocess.SubprocessError) as exc:
        log(job_id, f"echo-sync failed: {type(exc).__name__}")
        return
    for line in (proc.stdout or "").strip().splitlines()[-4:]:
        log(job_id, line)
    if proc.returncode != 0:
        log(job_id, f"echo-sync exited with {proc.returncode}")


def fix_card(job_id: str, vol: Path) -> bool:
    """Permissions, FAT order, macOS junk: the three passes after the copy."""
    def stopped() -> bool:
        return bool(JOBS.get(job_id, {}).get("cancel_requested"))

    job_update(job_id, stage="chmod", current=None)
    log(job_id, "Normalising permissions…")
    run_and_log(job_id, ["chmod", "-R", "u+rwX,go+rX", str(vol)])
    if stopped():
        return False

    job_update(job_id, stage="fat")
    log(job_id, "Copy finished, running FAT sorter…")
    rc = run_and_log(job_id, ["python3", str(FAT_SORTER), str(vol), "--no-progress"], stdin_text="\n")
    if rc != 0:
        log(job_id, f"fat-sorter exited with {rc}")
    if stopped():
        return False

    refresh_covers(job_id, vol)
    if stopped():
        return False

    job_update(job_id, stage="cleanup")
    log(job_id, "Cleaning macOS metadata…")
    rc = run_and_log(job_id, ["python3", str(VOLUME_CLEAN), str(vol), "-y"])
    if rc != 0:
        log(job_id, f"macos-volume-clean exited with {rc}")
    return not stopped()


def record_failure(job_id: str, exc: BaseException, albums: list[dict], vol: Path) -> None:
    """Mark the job failed with a code the panel can explain to the user."""
    code, detail = classify_error(exc, vol)
    failed = None
    for album in albums:
        if album.get("state") == "copying":
            album["state"] = "error"
            failed = album.get("path")
    job_update(job_id, state="error", stage="error", error=str(exc), error_detail=detail,
               error_code=code, error_album=failed, finished=time.time(),
               errors=sum(1 for a in albums if a.get("state") == "error"))
    log(job_id, f"ERROR[{code}]: {exc}")


def export_job(job_id: str, volume: str, albums: list[dict]) -> None:
    """Copy the selection, then fix the card up for the player."""
    vol = Path(volume)
    try:
        vol = resolve_target_volume(volume, albums)
        if not copy_selection(job_id, albums, vol):
            job_update(job_id, state="cancelled", stage="cancelled", finished=time.time())
            log(job_id, "Cancelled by user")
            return
        if not fix_card(job_id, vol):
            job_update(job_id, state="cancelled", stage="cancelled", finished=time.time())
            log(job_id, "Cancelled by user")
            return
        done = sum(1 for a in albums if a.get("state") == "done")
        job_update(job_id, state="done", stage="done", finished=time.time(), current=None,
                   errors=sum(1 for a in albums if a.get("state") == "error"))
        log(job_id, f"Done: {done} album(s) exported to {vol}")
    except Exception as exc:
        record_failure(job_id, exc, albums, vol)


def load_manifest_safe() -> dict:
    try:
        return load_manifest()
    except Exception:
        return {"albums": []}


def build_albums(paths: list[str], manifest: dict) -> list[dict]:
    """Turn selected paths into job albums, filling gaps from the folder name."""
    by_path = {a["path"]: a for a in manifest.get("albums", [])}
    albums = []
    for raw in paths:
        rel = str(raw or "").strip().strip("/")
        if rel not in by_path:
            # unknown or traversing paths never reach tar in the library
            continue
        src = by_path[rel]
        albums.append({
            "path": rel,
            "artist": src.get("artist") or rel.split("/")[0],
            "display_title": src.get("album") or rel.rsplit("/", 1)[-1],
            "tracks": src.get("tracks", 0),
            "size_bytes": src.get("size_bytes", 0),
            "state": "pending",
            "bytes_copied": 0,
        })
    return albums


@app.post("/api/export")
def api_export():
    payload = request.get_json(force=True, silent=True) or {}
    volume = payload.get("volume", "")
    paths = payload.get("paths", [])
    if not volume or not paths:
        return jsonify({"error": "volume and paths are required"}), 400
    albums = build_albums(paths, load_manifest_safe())
    if not albums:
        return jsonify({"error": "no path belongs to the library"}), 400
    job_id = uuid.uuid4().hex[:8]
    JOBS[job_id] = {
        "state": "running", "stage": "checking", "log": [], "copied": 0,
        "total": len(albums), "total_bytes": sum(a["size_bytes"] for a in albums),
        "done_bytes": 0, "current": None, "albums": albums,
        "started": time.time(), "cancel_requested": False,
        "errors": 0, "error_code": None, "error_album": None, "error": None,
    }
    threading.Thread(target=export_job, args=(job_id, volume, albums), daemon=True).start()
    return jsonify({"job": job_id})


@app.post("/api/job/<job_id>/cancel")
def api_job_cancel(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "unknown job"}), 404
    job_update(job_id, cancel_requested=True, paused=False)
    return jsonify({"ok": True, "cancel_requested": True})


@app.post("/api/job/<job_id>/pause")
def api_job_pause(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "unknown job"}), 404
    paused = bool((request.get_json(force=True, silent=True) or {}).get("paused"))
    job_update(job_id, paused=paused)
    return jsonify({"ok": True, "paused": paused})


def eject_targets(items: list[dict], player: dict, volume: str) -> list[str]:
    """Everything that goes when the user asks to remove the card."""
    player_paths = {path for path in (player.get("card"), player.get("internal")) if path}
    if player["present"] and volume in player_paths:
        return sorted(player_paths)
    # another removable volume is not part of the player: leave the player alone
    return [volume]


@app.post("/api/eject")
def api_eject():
    """Eject the whole player: the card and its internal memory together.

    Ejecting one volume of a two-LUN device leaves the other mounted and the
    player half-attached, so every mounted volume of that player goes at once.
    """
    payload = request.get_json(force=True, silent=True) or {}
    volume = payload.get("volume", "")
    if not volume.startswith("/Volumes/"):
        return jsonify({"error": "only /Volumes paths can be ejected"}), 400
    items = volumes()
    known = {item["path"] for item in items}
    if volume not in known:
        return jsonify({"error": "that volume is not mounted"}), 404
    player = player_state(items)
    targets = eject_targets(items, player, volume)
    ejected, failed = [], []
    for path in targets:
        res = run(["diskutil", "eject", path])
        if res.returncode == 0:
            ejected.append(path)
        else:
            failed.append({"path": path, "error": (res.stderr or res.stdout).strip()[:200]})
    if not ejected:
        return jsonify({"error": "nothing was ejected", "failed": failed}), 500
    return jsonify({"ok": True, "ejected": ejected, "failed": failed,
                    "player": player["present"]})


@app.get("/api/job/<job_id>")
def api_job(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "unknown job"}), 404
    with _lock:
        payload = dict(job)
    eta = estimate_eta(payload)
    if eta is not None:
        payload["eta_seconds"] = eta
        payload["eta_at"] = time.time() + eta if job.get("state") == "running" else None
    return jsonify(payload)


def main() -> None:
    import webbrowser
    port = int(os.environ.get("EXPORT_UI_PORT", "8777"))
    threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}/")).start()
    app.run(host="127.0.0.1", port=port, threaded=True)


if __name__ == "__main__":
    main()
