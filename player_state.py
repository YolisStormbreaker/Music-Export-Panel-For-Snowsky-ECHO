"""Server-side player state, so a page reload does not lose the queue.

The panel is a single-user tool on one Mac, so the state is a small JSON file
next to the app: the queue with its entries, the current index, the position in
seconds, volume, repeat mode and shuffle. Writes go through a temporary file and
an atomic replace, so a crash mid-write cannot leave a half-written queue.

Pure helpers live here; Flask only wraps them.
"""
from __future__ import annotations

import json
import os
import threading
import time

REPEAT_MODES = ("off", "one", "all")
MAX_QUEUE = 20000


def empty_state() -> dict:
    return {
        "queue": [],
        "index": -1,
        "position": 0.0,
        "volume": 0.72,
        "muted": False,
        "repeat": "off",
        "shuffle": False,
        "updated_at": 0,
    }


def _track(value) -> dict | None:
    """One queue entry: a path is the only hard requirement."""
    if not isinstance(value, dict):
        return None
    path = value.get("path")
    if not isinstance(path, str) or not path.strip():
        return None
    entry = {"path": path.strip().lstrip("/")}
    for key in ("title", "artist", "album", "format", "codec"):
        item = value.get(key)
        if isinstance(item, str) and item:
            entry[key] = item[:300]
    entry["duration"] = _number(value.get("duration"), 0.0, None, 0.0)
    # a cue track is a window into one file; losing these on reload would send
    # the player back to the start of the image
    for key in ("start", "end"):
        if value.get(key) is not None:
            entry[key] = _number(value.get(key), 0.0, None, 0.0)
    if value.get("virtual") is True:
        entry["virtual"] = True
    return entry


def _number(value, low: float, high, fallback: float) -> float:
    """A float within [low, high], or the fallback when it is not a number."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if high is not None:
        number = min(high, number)
    return max(low, number)


def _clean_queue(items) -> list[dict]:
    queue = []
    for item in items[:MAX_QUEUE]:
        entry = _track(item)
        if entry:
            queue.append(entry)
    return queue


def _clean_index(value, size: int) -> int:
    try:
        index = int(value)
    except (TypeError, ValueError):
        return -1
    return index if 0 <= index < size else -1


def _clean_flags(state, base: dict) -> dict:
    """Only a real boolean or a known mode replaces what is stored."""
    flags = {}
    for key in ("muted", "shuffle"):
        if isinstance(state.get(key), bool):
            flags[key] = state[key]
    if state.get("repeat") in REPEAT_MODES:
        flags["repeat"] = state["repeat"]
    return flags


def normalize(state, previous: dict | None = None) -> dict:
    """A valid state built from whatever the client sent.

    Unknown keys are dropped rather than rejected: the panel is the only client,
    and a stale tab should not be able to poison the file.
    """
    base = dict(previous or empty_state())
    if not isinstance(state, dict):
        return base
    if isinstance(state.get("queue"), list):
        base["queue"] = _clean_queue(state["queue"])
    if "index" in state:
        base["index"] = _clean_index(state["index"], len(base["queue"]))
    else:
        # a patch that touches only position must not leave an index that no
        # longer exists after a shorter queue was written
        base["index"] = _clean_index(base["index"], len(base["queue"]))
    if "position" in state:
        base["position"] = _number(state["position"], 0.0, None, base["position"])
    if "volume" in state:
        base["volume"] = _number(state["volume"], 0.0, 1.0, base["volume"])
    base.update(_clean_flags(state, base))
    return base


def _fail(message: str):
    raise ValueError(message)


def _check_entry(entry) -> None:
    if not isinstance(entry, dict):
        _fail("every queue entry needs a path")
    path = entry.get("path")
    if not isinstance(path, str) or not path:
        _fail("every queue entry needs a path")


def _check_queue(queue) -> None:
    if not isinstance(queue, list):
        _fail("queue must be a list")
    for entry in queue:
        _check_entry(entry)


def _check_index(index, size: int) -> None:
    if isinstance(index, bool) or not isinstance(index, int):
        _fail("index must be an integer")
    if index != -1 and not 0 <= index < size:
        _fail("index outside the queue")


def _bad_number(value) -> bool:
    return isinstance(value, bool) or not isinstance(value, (int, float))


def _check_numbers(position, volume) -> None:
    if _bad_number(position) or position < 0:
        _fail("position must be a number >= 0")
    if _bad_number(volume) or not 0 <= volume <= 1:
        _fail("volume must be within 0..1")


def _check_flags(repeat, shuffle, muted) -> None:
    if repeat not in REPEAT_MODES:
        _fail("unknown repeat mode")
    if not isinstance(shuffle, bool):
        _fail("shuffle must be a boolean")
    if not isinstance(muted, bool):
        _fail("muted must be a boolean")


def validate(state) -> None:
    """Refuse a state the player cannot work with; raises ValueError.

    `normalize` is for data coming from a client and repairs what it can. This
    is the last gate before the file is written: a mutation that produces an
    illegal state fails loudly and leaves the stored queue untouched.
    """
    if not isinstance(state, dict):
        _fail("state must be an object")
    queue = state.get("queue")
    _check_queue(queue)
    _check_index(state.get("index"), len(queue))
    _check_numbers(state.get("position"), state.get("volume"))
    _check_flags(state.get("repeat"), state.get("shuffle"), state.get("muted"))


class PlayerStore:
    """Reads and writes the state file; one lock per process."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()

    def load(self) -> dict:
        with self._lock:
            return self._load()

    def _load(self) -> dict:
        try:
            with open(self.path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return empty_state()
        return normalize(data, empty_state())

    def patch(self, patch: dict) -> dict:
        """Merge a client patch over the current state and persist it."""
        with self._lock:
            merged = normalize(patch, self._load())
            return self._commit(merged)

    def mutate(self, change) -> dict:
        """Read, change and write under one lock.

        A caller that reads, decides and writes in two calls loses the other
        writer's change between them; queue edits go through here instead.
        """
        with self._lock:
            state = self._load()
            change(state)
            validate(state)
            return self._commit(state)

    def _commit(self, state: dict) -> dict:
        state["updated_at"] = int(time.time() * 1000)
        self._write(state)
        return state

    def _write(self, state: dict) -> None:
        directory = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(directory, exist_ok=True)
        part = "%s.part" % self.path
        with open(part, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=1)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(part, self.path)
