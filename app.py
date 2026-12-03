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
import threading
import time
import unicodedata
import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file

BASE = Path(__file__).resolve().parent
CACHE = BASE / "manifest-cache.json"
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
    """EXPORT_DEV=1 brings back the review aids (state switcher, simulated failure)."""
    dev = os.environ.get("EXPORT_DEV") == "1"
    return render_template("index.html", dev=dev)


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


AUDIO_SUFFIXES = {".flac", ".mp3", ".m4a", ".wav"}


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


def card_albums(root: Path) -> list[dict]:
    """Album folders on the card at any depth, plus their size and track count."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in CARD_SKIP and not d.startswith(".")]
        audio = [f for f in files
                 if Path(f).suffix.lower() in AUDIO_SUFFIXES and not disposable(f)]
        if not audio:
            continue
        found.append({"path": unicodedata.normalize(
            "NFC", Path(folder).relative_to(root).as_posix()),
                      "card_size_bytes": audio_bytes(folder, audio),
                      "card_tracks": len(audio)})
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
              and source.get("tracks") == item["card_tracks"]):
            row["status"] = "same"
            totals["same"] += 1
        else:
            row["status"] = "differs"
            row["source_size_bytes"] = source.get("size_bytes")
            row["source_tracks"] = source.get("tracks")
            totals["differs"] += 1
        totals["all"] += 1
        rows.append(row)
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
    if target.exists():
        shutil.rmtree(target)
    if kind == "refresh":
        ok, detail = stream_album(rel, root)
        if not ok:
            raise OSError(detail or "tar failed")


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
        refresh_covers(job_id, root)
    job_update(job_id, state="done", stage="done", current=None,
               error_code="card-operation-failed" if JOBS[job_id].get("errors") else None)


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


@app.post("/api/card/delete")
def api_card_delete():
    payload = request.get_json(silent=True) or {}
    root = volume_root(payload.get("volume", ""))
    if root is None:
        return jsonify({"error": "volume not mounted", "deleted": [], "failed": []}), 404
    paths = [rel for rel in payload.get("paths", []) if safe_target(root, rel)]
    if not paths:
        return jsonify({"error": "nothing to delete"}), 400
    return jsonify({"job": start_card_job("delete", root, paths),
                    "covers_stale": True})


@app.post("/api/card/refresh")
def api_card_refresh():
    payload = request.get_json(silent=True) or {}
    root = volume_root(payload.get("volume", ""))
    if root is None:
        return jsonify({"error": "volume not mounted", "refreshed": [], "failed": []}), 404
    paths = [rel for rel in payload.get("paths", []) if safe_target(root, rel)]
    if not paths:
        return jsonify({"error": "nothing to refresh"}), 400
    return jsonify({"job": start_card_job("refresh", root, paths),
                    "covers_stale": True})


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


def pump_stream(src, dst, parser, chunk_size: int = 65536) -> None:
    """Copy the tar stream through, reporting progress on the way."""
    while True:
        chunk = src.read(chunk_size)
        if not chunk:
            return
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
            if last_speed[0]:
                dt = now - last_speed[0]
                delta = JOBS[job_id]["done_bytes"] - last_speed[1]
                if dt > 0.05 and delta > 0:
                    inst = delta / dt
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


def copy_album(job_id: str, rel: str, vol: Path) -> None:
    """Stream one album from the NAS with tar over ssh (no rsync dependency)."""
    ssh, untar = start_copy_processes(rel, vol)
    assert ssh.stdout is not None and untar.stdin is not None
    parser = TarProgress(progress_callback(job_id))
    album_dir = vol / rel
    try:
        pump_stream(ssh.stdout, untar.stdin, parser)
    finally:
        try:
            untar.stdin.close()
        except Exception:
            pass
    out, err = untar.communicate()
    ssh_err = ssh.stderr.read().decode(errors="replace") if ssh.stderr else ""
    rc_ssh = ssh.wait()
    report_copy_end(job_id, rel, vol, album_dir, rc_ssh, untar.returncode, ssh_err, err)
    for line in (out or b"").decode(errors="replace").splitlines():
        if line.strip():
            log(job_id, line)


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


def copy_one(job_id: str, idx: int, total: int, album: dict, vol: Path) -> None:
    """Copy one album and move the job's counters."""
    rel = album["path"].strip("/")
    log(job_id, f"[{idx}/{total}] {rel}")
    job_update(job_id, stage="copying", index=idx,
               current={"path": rel, "artist": album.get("artist", ""),
                        "display_title": album.get("display_title", rel),
                        "tracks": album.get("tracks", 0),
                        "size_bytes": album.get("size_bytes", 0),
                        "state": "copying", "bytes_copied": 0})
    album["state"] = "copying"
    copy_album(job_id, rel, vol)
    album["state"] = "done"
    album["bytes_copied"] = album.get("size_bytes", 0)


def copy_selection(job_id: str, albums: list[dict], vol: Path) -> bool:
    """Copy every album; False when the user cancelled."""
    total, copied = len(albums), 0
    for idx, album in enumerate(albums, 1):
        if wait_while_paused(job_id):
            return False
        if not vol.exists():
            raise RuntimeError("target volume disappeared")
        copy_one(job_id, idx, total, album, vol)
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


def fix_card(job_id: str, vol: Path) -> None:
    """Permissions, FAT order, macOS junk: the three passes after the copy."""
    job_update(job_id, stage="chmod", current=None)
    log(job_id, "Normalising permissions…")
    run_and_log(job_id, ["chmod", "-R", "u+rwX,go+rX", str(vol)])

    job_update(job_id, stage="fat")
    log(job_id, "Copy finished, running FAT sorter…")
    rc = run_and_log(job_id, ["python3", str(FAT_SORTER), str(vol), "--no-progress"], stdin_text="\n")
    if rc != 0:
        log(job_id, f"fat-sorter exited with {rc}")

    refresh_covers(job_id, vol)

    job_update(job_id, stage="cleanup")
    log(job_id, "Cleaning macOS metadata…")
    rc = run_and_log(job_id, ["python3", str(VOLUME_CLEAN), str(vol), "-y"])
    if rc != 0:
        log(job_id, f"macos-volume-clean exited with {rc}")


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
        fix_card(job_id, vol)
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
        rel = raw.strip().strip("/")
        src = by_path.get(rel, {})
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
    if player["present"]:
        return [item["path"] for item in items if item.get("role") in ("card", "internal")]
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
