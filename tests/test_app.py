"""Behaviour tests for the export panel backend.

These pin what the code does *today* so the refactor can be checked: every test
calls the module the way the Flask layer calls it and asserts what a user would
see in the JSON, not how it is computed.
"""
import io
import os
import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as panel  # noqa: E402


# ---------- helpers ----------
def tar_header(name: str, size: int) -> bytes:
    header = bytearray(512)
    header[0:len(name)] = name.encode()
    header[124:136] = f"{size:011o}\0".encode()
    header[156:157] = b"0"
    return bytes(header)


def pad(size: int) -> bytes:
    return b"\0" * (((size + 511) // 512) * 512)


# ---------- human sizes ----------
@pytest.mark.parametrize("value,expected", [
    (512, "512.0 B"),
    (1024, "1.0 KB"),
    (1024 ** 2, "1.0 MB"),
    (3 * 1024 ** 3, "3.0 GB"),
])
def test_human(value, expected):
    assert panel.human(value) == expected


# ---------- error classification ----------
class _Vol:
    def __init__(self, exists=True):
        self._exists = exists

    def exists(self):
        return self._exists

    def __str__(self):
        return "/Volumes/ECHO"


@pytest.mark.parametrize("message,exists,code", [
    ("anything", False, "card-removed"),
    ("OSError: [Errno 28] No space left on device", True, "no-space"),
    ("not enough space: need 10 bytes", True, "no-space"),
    ("tar: Permission denied", True, "permission"),
    ("tar: Cannot stat: No such file or directory", True, "source-missing"),
    ("ssh: connect to host nas port 22: Connection refused", True, "read-error"),
    ("something odd", True, "unknown"),
])
def test_classify_error(message, exists, code):
    code_out, detail = panel.classify_error(RuntimeError(message), _Vol(exists))
    assert code_out == code
    assert isinstance(detail, str) and detail


# ---------- estimate ----------
def running_job(**over):
    job = {
        "state": "running",
        "stage": "copying",
        "total_bytes": 100 * 1024 * 1024,
        "done_bytes": 40 * 1024 * 1024,
        "speed": 20 * 1024 * 1024,
        "albums": [{"tracks": 10}, {"tracks": 12}],
        "stage_started": 0,
    }
    job.update(over)
    return job


def test_estimate_is_zero_when_not_running():
    assert panel.estimate_eta({"state": "done", "stage": "done"}) == 0
    assert panel.estimate_eta({"state": "error", "stage": "error"}) == 0


def test_estimate_covers_the_following_stages():
    eta = panel.estimate_eta(running_job())
    copy_left = (100 - 40) * 1024 * 1024 / (20 * 1024 * 1024)
    budget = panel.stage_budget(running_job())
    assert eta >= copy_left + 1
    assert eta <= copy_left + budget["chmod"] + budget["fat"] + budget["covers"] + budget["cleanup"] + 2


def test_estimate_uses_a_guess_before_the_first_measurement():
    eta = panel.estimate_eta(running_job(speed=0, done_bytes=0))
    assert eta is not None and eta > 0


def test_estimate_inside_a_fix_up_stage_counts_the_rest():
    job = running_job(stage="fat", done_bytes=100 * 1024 * 1024, stage_started=0)
    eta = panel.estimate_eta(job)
    assert eta is not None and eta >= 1


# ---------- tar stream reader ----------
def test_tar_progress_reports_the_file_and_bytes():
    seen = []
    parser = panel.TarProgress(lambda name, total: seen.append((name, total)))
    parser.feed(tar_header("01 - Song.flac", 1024))
    parser.feed(b"x" * 1024)
    parser.feed(tar_header("02 - Next.flac", 0))
    assert [name for name, _ in seen] == ["01 - Song.flac", "02 - Next.flac"]
    assert seen[-1][1] >= 512 * 2


def test_tar_progress_handles_a_split_header():
    seen = []
    parser = panel.TarProgress(lambda name, total: seen.append(name))
    data = tar_header("half.flac", 0)
    parser.feed(data[:200])
    parser.feed(data[200:])
    assert seen == ["half.flac"]


# ---------- export payload ----------
def test_export_builds_albums_from_the_manifest(monkeypatch, tmp_path):
    manifest = {"albums": [
        {"path": "A/B", "artist": "A", "album": "B", "tracks": 3, "size_bytes": 300},
        {"path": "C/D", "artist": "C", "album": "D", "tracks": 4, "size_bytes": 400},
    ]}
    monkeypatch.setattr(panel, "load_manifest", lambda refresh=False: manifest)
    started = {}

    def fake_thread(target=None, args=(), daemon=None):
        started["args"] = args
        class T:
            def start(self):
                pass
        return T()

    monkeypatch.setattr(panel.threading, "Thread", fake_thread)
    client = panel.app.test_client()
    res = client.post("/api/export", json={"volume": "/Volumes/ECHO", "paths": ["C/D", "Z/Unknown"]})
    assert res.status_code == 200
    job_id = res.get_json()["job"]
    job = panel.JOBS[job_id]
    assert job["total"] == 2
    assert job["total_bytes"] == 400
    assert [a["path"] for a in job["albums"]] == ["C/D", "Z/Unknown"]
    # an unknown path still becomes an album, with the folder name as the title
    assert job["albums"][1]["display_title"] == "Unknown"
    assert job["albums"][1]["artist"] == "Z"


def test_export_requires_a_volume_and_paths():
    client = panel.app.test_client()
    assert client.post("/api/export", json={"paths": ["A/B"]}).status_code == 400
    assert client.post("/api/export", json={"volume": "/Volumes/ECHO"}).status_code == 400


def test_job_cancel_and_pause_flip_the_flags():
    panel.JOBS["t1"] = {"state": "running", "albums": []}
    client = panel.app.test_client()
    assert client.post("/api/job/t1/pause", json={"paused": True}).get_json()["paused"] is True
    assert panel.JOBS["t1"]["paused"] is True
    assert client.post("/api/job/t1/cancel").get_json()["cancel_requested"] is True
    assert panel.JOBS["t1"]["cancel_requested"] is True
    assert client.post("/api/job/nope/cancel").status_code == 404


# ---------- the pieces the export is built from ----------
def test_remote_tar_command_quotes_and_excludes():
    cmd = panel.remote_tar_command("A/B 'quoted'")
    assert cmd.startswith("tar -C ")
    assert "--exclude='@eaDir'" in cmd
    assert cmd.endswith("'A/B '\\''quoted'\\'''")


def test_remove_partial_album_only_inside_the_volume(tmp_path):
    vol = tmp_path / "card"
    album = vol / "A" / "B"
    album.mkdir(parents=True)
    (album / "x.flac").write_bytes(b"1")
    panel.remove_partial_album(album, vol, "A/B", "job")
    assert not album.exists()

    outside = tmp_path / "elsewhere"
    outside.mkdir()
    panel.remove_partial_album(outside, vol, "A/B", "job")
    assert outside.exists()   # never outside the target volume


def test_resolve_target_volume_rejects_a_missing_volume(monkeypatch, tmp_path):
    monkeypatch.setenv("EXPORT_TEST_ROOT", str(tmp_path))
    with pytest.raises(ValueError):
        panel.resolve_target_volume(str(tmp_path / "nope"), [])


def test_resolve_target_volume_rejects_a_path_outside_the_roots(tmp_path):
    with pytest.raises(ValueError):
        panel.resolve_target_volume("/etc", [])


def test_resolve_target_volume_refuses_when_space_is_short(monkeypatch, tmp_path):
    monkeypatch.setenv("EXPORT_TEST_ROOT", str(tmp_path))
    albums = [{"size_bytes": 10 ** 18}]
    with pytest.raises(RuntimeError) as err:
        panel.resolve_target_volume(str(tmp_path), albums)
    assert "not enough space" in str(err.value)


def test_copy_selection_stops_on_cancel(monkeypatch, tmp_path):
    copied = []
    monkeypatch.setattr(panel, "copy_album", lambda job, rel, vol: copied.append(rel))
    panel.JOBS["c1"] = {"state": "running", "log": [], "cancel_requested": False}
    albums = [{"path": "A/1", "size_bytes": 1, "state": "pending"},
              {"path": "A/2", "size_bytes": 1, "state": "pending"}]

    def cancel_after_first(job_id):
        panel.JOBS[job_id]["cancel_requested"] = True
        return True

    monkeypatch.setattr(panel, "wait_while_paused", cancel_after_first)
    assert panel.copy_selection("c1", albums, tmp_path) is False
    assert copied == []          # cancelled before the first album
    assert albums[0]["state"] == "pending"


def test_copy_selection_copies_everything_and_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(panel, "copy_album", lambda job, rel, vol: None)
    monkeypatch.setattr(panel, "wait_while_paused", lambda job: False)
    panel.JOBS["c2"] = {"state": "running", "log": [], "albums": []}
    albums = [{"path": "A/1", "size_bytes": 5, "state": "pending"},
              {"path": "A/2", "size_bytes": 7, "state": "pending"}]
    assert panel.copy_selection("c2", albums, tmp_path) is True
    assert [a["state"] for a in albums] == ["done", "done"]
    assert panel.JOBS["c2"]["copied"] == 2
    assert panel.JOBS["c2"]["done_bytes"] == 12


def test_fix_card_runs_the_three_passes_in_order(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(panel, "run_and_log", lambda job, cmd, **kw: calls.append(cmd[0] + " " + cmd[1]) or 0)
    panel.JOBS["f1"] = {"state": "running", "log": []}
    panel.fix_card("f1", tmp_path)
    assert calls[0].startswith("chmod -R")
    assert "fat-sorter.py" in calls[1]
    assert "macos-volume-clean.py" in calls[2]
    assert panel.JOBS["f1"]["stage"] == "cleanup"


def test_record_failure_marks_the_album_and_the_job(tmp_path):
    panel.JOBS["r1"] = {"state": "running", "log": []}
    albums = [{"path": "A/1", "state": "copying"}, {"path": "A/2", "state": "pending"}]
    panel.record_failure("r1", RuntimeError("tar: Cannot stat: No such file"), albums, tmp_path)
    job = panel.JOBS["r1"]
    assert job["state"] == "error" and job["error_code"] == "source-missing"
    assert job["error_album"] == "A/1"
    assert albums[0]["state"] == "error" and albums[1]["state"] == "pending"
    assert job["errors"] == 1


def test_scan_card_lists_album_folders_with_audio(tmp_path):
    (tmp_path / "Artist" / "Album").mkdir(parents=True)
    (tmp_path / "Artist" / "Album" / "01.flac").write_bytes(b"x" * 10)
    (tmp_path / "Artist" / "NotAnalbum").mkdir()
    (tmp_path / "Artist" / "NotAnalbum" / "notes.txt").write_text("x")
    (tmp_path / ".hidden" / "Album").mkdir(parents=True)
    result = panel.scan_card(tmp_path)
    assert result["albums"] == ["Artist/Album"]
    assert result["files"] == 1 and result["bytes"] == 10


def test_scan_card_reports_composed_names(tmp_path):
    # macOS stores decomposed names on the card ("и" + combining breve), the
    # manifest is composed - the card view only matches once both agree
    decomposed = "Даи\u0306те танк (!)"
    (tmp_path / decomposed / "Album").mkdir(parents=True)
    (tmp_path / decomposed / "Album" / "01.flac").write_bytes(b"x" * 10)
    result = panel.scan_card(tmp_path)
    assert result["albums"] == ["Дайте танк (!)/Album"]


def test_cover_key_changes_with_the_manifest_and_size():
    a = panel.cover_key("A/B", 1, 96)
    assert a == panel.cover_key("A/B", 1, 96)
    assert a != panel.cover_key("A/B", 2, 96)
    assert a != panel.cover_key("A/B", 1, 320)


# ---------- small surfaces that used to be untested ----------
def test_run_and_log_captures_stdout(monkeypatch):
    panel.JOBS["l1"] = {"state": "running", "log": []}
    rc = panel.run_and_log("l1", ["/bin/echo", "hello"])
    assert rc == 0
    assert any("hello" in line for line in panel.JOBS["l1"]["log"])


def test_is_removable_volume_reads_the_plist(monkeypatch):
    import plistlib
    info = {"Internal": False, "RemovableMedia": True, "Removable": True}
    monkeypatch.setattr(panel, "run", lambda cmd, **kw: type("R", (), {
        "returncode": 0, "stdout": plistlib.dumps(info).decode("latin-1"), "stderr": ""})())
    assert panel.is_removable_volume(Path("/Volumes/X")) is True


def test_is_removable_volume_rejects_internal_disks(monkeypatch):
    import plistlib
    info = {"Internal": True, "Removable": False}
    monkeypatch.setattr(panel, "run", lambda cmd, **kw: type("R", (), {
        "returncode": 0, "stdout": plistlib.dumps(info).decode("latin-1"), "stderr": ""})())
    assert panel.is_removable_volume(Path("/Volumes/Macintosh HD")) is False


def test_volumes_skips_non_removable(monkeypatch, tmp_path):
    rooted = tmp_path / "Volumes"
    (rooted / "ECHO").mkdir(parents=True)
    (rooted / "Macintosh HD").mkdir()
    monkeypatch.setattr(panel.Path, "__new__", panel.Path.__new__)  # noop, keep type
    monkeypatch.setattr(panel, "is_removable_volume", lambda p: p.name == "ECHO")
    real_root = panel.Path("/Volumes")
    if not real_root.exists():
        pytest.skip("no /Volumes on this machine")
    names = [v["name"] for v in panel.volumes()]
    assert "Macintosh HD" not in names


def test_job_endpoint_returns_the_eta(monkeypatch):
    panel.JOBS["j1"] = {"state": "running", "stage": "copying", "total_bytes": 100,
                        "done_bytes": 10, "speed": 10, "albums": [], "log": []}
    client = panel.app.test_client()
    data = client.get("/api/job/j1").get_json()
    assert "eta_seconds" in data and data["eta_seconds"] is not None


def test_load_manifest_uses_the_cache_then_refetches(monkeypatch, tmp_path):
    cache = tmp_path / "manifest.json"
    cache.write_text(json.dumps({"albums": [{"cover_file": "cover.jpg", "path": "A/B"}]}), encoding="utf-8")
    monkeypatch.setattr(panel, "CACHE", cache)
    monkeypatch.setattr(panel, "fetch_manifest", lambda: {"albums": [{"cover_file": "fresh", "path": "C/D"}]})
    assert panel.load_manifest()["albums"][0]["path"] == "A/B"
    # an old cache without cover_file is refetched once
    cache.write_text(json.dumps({"albums": [{"path": "A/B"}]}), encoding="utf-8")
    assert panel.load_manifest()["albums"][0]["path"] == "C/D"


def test_eject_only_accepts_volumes_paths():
    client = panel.app.test_client()
    assert client.post("/api/eject", json={"volume": "/tmp/somewhere"}).status_code == 400


# ---------- the copy pipeline with fake processes ----------
class FakeProc:
    def __init__(self, stdout=b"", rc=0, stderr=b"", stdin=None):
        self.stdout = io.BytesIO(stdout)
        self.stderr = io.BytesIO(stderr)
        self.stdin = stdin if stdin is not None else io.BytesIO()
        self.returncode = rc

    def wait(self):
        return self.returncode

    def communicate(self, input=None):
        return (b"", b"")


class FakeStdin(io.BytesIO):
    def close(self):
        pass


def test_copy_album_streams_and_logs(monkeypatch, tmp_path):
    payload = tar_header("01 - Song.flac", 1024) + b"x" * 1024
    panel.JOBS["ca1"] = {"state": "running", "log": [], "current": {"size_bytes": 1024}, "albums": []}
    monkeypatch.setattr(panel, "start_copy_processes",
                        lambda rel, vol: (FakeProc(payload), FakeProc(rc=0, stdin=FakeStdin())))
    panel.copy_album("ca1", "A/B", tmp_path)
    assert not any("removed partial album" in line for line in panel.JOBS["ca1"]["log"])


def test_copy_album_raises_and_removes_a_partial_album(monkeypatch, tmp_path):
    vol = tmp_path / "card"
    album = vol / "A" / "B"
    album.mkdir(parents=True)
    (album / "half.flac").write_bytes(b"x")
    panel.JOBS["ca2"] = {"state": "running", "log": [], "current": {"size_bytes": 10}, "albums": []}
    monkeypatch.setattr(panel, "start_copy_processes",
                        lambda rel, vol: (FakeProc(b"", stderr=b"tar: boom"), FakeProc(rc=2, stdin=FakeStdin())))
    with pytest.raises(RuntimeError):
        panel.copy_album("ca2", "A/B", vol)
    assert not album.exists()
    assert any("removed partial album" in line for line in panel.JOBS["ca2"]["log"])


def test_progress_callback_updates_bytes_and_speed(monkeypatch):
    panel.JOBS["pc1"] = {"state": "running", "log": [], "current": {"size_bytes": 1000}, "albums": []}
    clock = [100.0]
    monkeypatch.setattr(panel.time, "time", lambda: clock[0])
    cb = panel.progress_callback("pc1")
    cb("a.flac", 100)
    clock[0] += 1.0
    cb("b.flac", 400)
    assert panel.JOBS["pc1"]["current"]["file"] == "b.flac"
    assert panel.JOBS["pc1"]["current"]["bytes_copied"] == 400
    assert panel.JOBS["pc1"]["speed"] > 0


# ---------- covers ----------
def test_fetch_cover_caches_and_resizes(monkeypatch, tmp_path):
    monkeypatch.setattr(panel, "COVERS", tmp_path)
    monkeypatch.setattr(panel, "download_cover", lambda rel, f, key: b"jpegbytes")

    def fake_resize(raw, out, size):
        out.write_bytes(b"thumb")
        return True

    monkeypatch.setattr(panel, "resize_cover", fake_resize)
    first = panel.fetch_cover("A/B", "cover.jpg", 5, 96)
    assert first and first.read_bytes() == b"thumb"
    calls = []
    monkeypatch.setattr(panel, "download_cover", lambda *a: calls.append(a) or None)
    second = panel.fetch_cover("A/B", "cover.jpg", 5, 96)
    assert second == first and not calls     # served from the cache


def test_fetch_cover_returns_none_without_art(monkeypatch, tmp_path):
    monkeypatch.setattr(panel, "COVERS", tmp_path)
    monkeypatch.setattr(panel, "download_cover", lambda *a: None)
    assert panel.fetch_cover("A/B", "cover.jpg", 1, 96) is None


def test_cover_endpoint_serves_a_file(monkeypatch, tmp_path):
    img = tmp_path / "x.jpg"
    img.write_bytes(b"jpeg")
    monkeypatch.setattr(panel, "fetch_cover", lambda rel, f, g, s: img)
    monkeypatch.setattr(panel, "load_manifest", lambda refresh=False: {"albums": [
        {"path": "A/B", "cover_file": "cover.jpg"}]})
    resp = panel.app.test_client().get("/api/cover?path=A/B&size=96")
    assert resp.status_code == 200 and resp.data == b"jpeg"


def test_cover_endpoint_explains_the_misses(monkeypatch):
    client = panel.app.test_client()
    assert client.get("/api/cover").status_code == 400
    monkeypatch.setattr(panel, "load_manifest", lambda refresh=False: {"albums": []})
    assert client.get("/api/cover?path=X/Y").status_code == 404


def test_export_job_reports_done_with_the_counts(monkeypatch, tmp_path):
    panel.JOBS["ej1"] = {"state": "running", "log": [], "albums": []}
    albums = [{"path": "A/1", "size_bytes": 1, "state": "pending"}]
    monkeypatch.setattr(panel, "resolve_target_volume", lambda v, a: tmp_path)
    monkeypatch.setattr(panel, "copy_album", lambda job, rel, vol: None)
    monkeypatch.setattr(panel, "wait_while_paused", lambda job: False)
    monkeypatch.setattr(panel, "fix_card", lambda job, vol: None)
    panel.export_job("ej1", str(tmp_path), albums)
    job = panel.JOBS["ej1"]
    assert job["state"] == "done" and job["copied"] == 1 and job["errors"] == 0


def test_export_job_records_a_failure(monkeypatch, tmp_path):
    panel.JOBS["ej2"] = {"state": "running", "log": [], "albums": []}
    albums = [{"path": "A/1", "size_bytes": 1, "state": "pending"}]

    def boom(job, rel, vol):
        albums[0]["state"] = "copying"
        raise RuntimeError("tar: Cannot stat: No such file")

    monkeypatch.setattr(panel, "resolve_target_volume", lambda v, a: tmp_path)
    monkeypatch.setattr(panel, "copy_album", boom)
    monkeypatch.setattr(panel, "wait_while_paused", lambda job: False)
    panel.export_job("ej2", str(tmp_path), albums)
    assert panel.JOBS["ej2"]["state"] == "error"
    assert panel.JOBS["ej2"]["error_code"] == "source-missing"


def test_export_job_honours_cancel(monkeypatch, tmp_path):
    panel.JOBS["ej3"] = {"state": "running", "log": [], "albums": []}
    monkeypatch.setattr(panel, "resolve_target_volume", lambda v, a: tmp_path)
    monkeypatch.setattr(panel, "wait_while_paused", lambda job: True)
    panel.export_job("ej3", str(tmp_path), [{"path": "A/1", "state": "pending"}])
    assert panel.JOBS["ej3"]["state"] == "cancelled"


def test_list_volumes_skips_internal_disks(monkeypatch, tmp_path):
    (tmp_path / "ECHO").mkdir()
    (tmp_path / "Macintosh HD").mkdir()
    monkeypatch.setattr(panel, "is_removable_volume", lambda p: p.name == "ECHO")
    names = [v["name"] for v in panel.list_volumes(tmp_path)]
    assert names == ["ECHO"]


def test_list_volumes_of_a_missing_root_is_empty(tmp_path):
    assert panel.list_volumes(tmp_path / "nope") == []


# ---------- exact behaviour, written to kill mutants ----------
def test_build_albums_shape_and_fallbacks():
    manifest = {"albums": [{"path": "A/B", "artist": "A", "album": "B", "tracks": 3, "size_bytes": 30}]}
    albums = panel.build_albums(["A/B/", " X /Y "], manifest)
    assert albums[0] == {"path": "A/B", "artist": "A", "display_title": "B",
                         "tracks": 3, "size_bytes": 30, "state": "pending", "bytes_copied": 0}
    # an unknown path keeps what the folder name says and nothing else
    assert albums[1] == {"path": "X /Y", "artist": "X ", "display_title": "Y",
                         "tracks": 0, "size_bytes": 0, "state": "pending", "bytes_copied": 0}


def test_stage_budget_without_history_scales_with_size(monkeypatch):
    monkeypatch.setattr(panel, "_STAGE_HISTORY", {"chmod": [], "fat": [], "cleanup": []})
    small = panel.stage_budget({"total_bytes": 100 * 1024 * 1024})
    assert small["chmod"] == 1.0          # 100 MB -> floor of 1 s
    assert small["fat"] == 2.0            # 100/60 = 1.67 -> floor of 2 s
    big = panel.stage_budget({"total_bytes": 1200 * 1024 * 1024})
    assert big["chmod"] == 2.4 and big["fat"] == 20.0


def test_stage_budget_uses_measured_history(monkeypatch):
    monkeypatch.setattr(panel, "_STAGE_HISTORY", {"chmod": [4.0, 6.0], "fat": [10.0], "cleanup": []})
    budget = panel.stage_budget({"total_bytes": 0})
    assert budget["chmod"] == 5.0 and budget["fat"] == 10.0


def test_record_stage_keeps_the_last_eight(monkeypatch):
    hist = {"fat": []}
    monkeypatch.setattr(panel, "_STAGE_HISTORY", hist)
    for i in range(12):
        panel.record_stage("fat", float(i + 1))
    assert hist["fat"] == [5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 11.0, 12.0]
    panel.record_stage("fat", 0)          # ignored
    panel.record_stage("fat", 5000)       # ignored
    panel.record_stage("other", 1.0)      # unknown stage ignored
    assert len(hist["fat"]) == 8


def test_copy_seconds_left_uses_measured_speed_then_the_guess():
    job = {"total_bytes": 100, "done_bytes": 40, "speed": 20}
    assert panel.copy_seconds_left(job) == 3.0
    guessed = panel.copy_seconds_left({"total_bytes": 100, "done_bytes": 0, "speed": 0})
    assert guessed == 100 / panel.DEFAULT_SPEED


def test_stage_seconds_left_adds_the_following_stages(monkeypatch):
    monkeypatch.setattr(panel.time, "time", lambda: 100.0)
    budget = {"chmod": 2.0, "fat": 10.0, "cleanup": 3.0}
    job = {"stage_started": 99.0}          # 1 s spent of chmod
    assert panel.stage_seconds_left(job, "chmod", budget) == 1.0 + 10.0 + 3.0
    assert panel.stage_seconds_left(job, "cleanup", budget) == 2.0


def test_copy_one_sets_the_current_item_and_the_counter(monkeypatch):
    panel.JOBS["co1"] = {"state": "running", "log": [], "copied": 0, "done_bytes": 0,
                         "albums": [{"path": "A/1", "size_bytes": 10, "state": "pending"}]}
    called = []
    monkeypatch.setattr(panel, "copy_album", lambda job, rel, vol: called.append(rel))
    album = {"path": "A/1", "artist": "A", "display_title": "One", "tracks": 2,
             "size_bytes": 10, "state": "pending"}
    panel.copy_one("co1", 1, 1, album, Path("/Volumes/X"))
    assert called == ["A/1"]
    assert album["state"] == "done" and album["bytes_copied"] == 10
    assert panel.JOBS["co1"]["current"]["display_title"] == "One"
    assert panel.JOBS["co1"]["index"] == 1
    assert any("[1/1] A/1" in line for line in panel.JOBS["co1"]["log"])


def test_progress_callback_throttles_and_clamps(monkeypatch):
    panel.JOBS["pc2"] = {"state": "running", "log": [], "current": {"size_bytes": 500}, "albums": []}
    clock = [10.0]
    monkeypatch.setattr(panel.time, "time", lambda: clock[0])
    cb = panel.progress_callback("pc2")
    cb("a", 100)
    assert panel.JOBS["pc2"]["done_bytes"] == 100
    clock[0] += 0.1                      # too soon: ignored
    cb("b", 200)
    assert panel.JOBS["pc2"]["current"]["file"] == "a"
    clock[0] += 1.0
    cb("b", 900)                         # clamped to the album size
    assert panel.JOBS["pc2"]["current"]["bytes_copied"] == 500
    assert panel.JOBS["pc2"]["done_bytes"] == 500
    assert panel.JOBS["pc2"]["speed"] > 0


def test_wait_while_paused_returns_when_cancelled(monkeypatch):
    panel.JOBS["w1"] = {"state": "running", "paused": True, "cancel_requested": True}
    assert panel.wait_while_paused("w1") is True
    panel.JOBS["w2"] = {"state": "running", "paused": False}
    assert panel.wait_while_paused("w2") is False


def test_start_copy_processes_wires_ssh_and_tar(monkeypatch, tmp_path):
    seen = []

    class P:
        def __init__(self, cmd, **kw):
            seen.append((cmd, kw))
            self.stdout = io.BytesIO(b"")
            self.stdin = io.BytesIO()
            self.stderr = io.BytesIO()

    monkeypatch.setattr(panel.subprocess, "Popen", P)
    panel.start_copy_processes("A/B", tmp_path)
    assert seen[0][0][0] == "ssh" and seen[0][0][-1] == panel.remote_tar_command("A/B")
    assert seen[1][0] == ["tar", "-C", str(tmp_path), "-xf", "-", "--no-xattrs"]


def test_job_update_stamps_only_on_stage_change(monkeypatch):
    panel.JOBS["ju1"] = {"state": "running", "log": [], "stage": "copying", "stage_started": 100.0}
    monkeypatch.setattr(panel, "_STAGE_HISTORY", {"chmod": [], "fat": [], "cleanup": []})
    clock = [105.0]
    monkeypatch.setattr(panel.time, "time", lambda: clock[0])
    panel.job_update("ju1", stage="fat")
    assert panel.JOBS["ju1"]["stage_started"] == 105.0
    panel.job_update("ju1", copied=3)      # not a stage change
    assert "copied" in panel.JOBS["ju1"] and panel.JOBS["ju1"]["stage_started"] == 105.0


def test_card_endpoint_reports_a_missing_volume():
    client = panel.app.test_client()
    res = client.get("/api/card")
    assert res.status_code == 404
    body = res.get_json()
    assert body["albums"] == [] and body["count"] == 0 and body["error"]


def test_card_endpoint_returns_the_scan(tmp_path):
    (tmp_path / "A" / "B").mkdir(parents=True)
    (tmp_path / "A" / "B" / "01.flac").write_bytes(b"x" * 5)
    client = panel.app.test_client()
    body = client.get(f"/api/card?volume={tmp_path}").get_json()
    assert body == {"volume": str(tmp_path), "albums": ["A/B"], "count": 1, "files": 1, "bytes": 5}


def test_progress_callback_boundary_is_quarter_of_a_second(monkeypatch):
    panel.JOBS["pc3"] = {"state": "running", "log": [], "current": {"size_bytes": 100}, "albums": []}
    clock = [10.0]      # the first sample always passes; 0.0 would look "too soon"
    monkeypatch.setattr(panel.time, "time", lambda: clock[0])
    cb = panel.progress_callback("pc3")
    cb("first", 10)
    clock[0] = 10.24
    cb("second", 50)
    assert panel.JOBS["pc3"]["current"]["file"] == "first"      # still throttled
    clock[0] = 10.26
    cb("third", 60)
    assert panel.JOBS["pc3"]["current"]["file"] == "third"      # past the threshold


def test_progress_callback_speed_is_a_weighted_average(monkeypatch):
    panel.JOBS["pc4"] = {"state": "running", "log": [], "current": {"size_bytes": 10_000}, "albums": []}
    clock = [10.0]
    monkeypatch.setattr(panel.time, "time", lambda: clock[0])
    cb = panel.progress_callback("pc4")
    cb("a", 1000)                    # first sample: no speed yet
    assert "speed" not in panel.JOBS["pc4"]
    clock[0] = 11.0
    cb("b", 3000)                    # 2000 B/s
    assert panel.JOBS["pc4"]["speed"] == 2000
    clock[0] = 12.0
    cb("c", 9000)                    # 6000 B/s -> 0.6*2000 + 0.4*6000
    assert panel.JOBS["pc4"]["speed"] == 3600


def test_copy_one_logs_the_original_path(monkeypatch):
    panel.JOBS["co2"] = {"state": "running", "log": [], "albums": []}
    monkeypatch.setattr(panel, "copy_album", lambda job, rel, vol: None)
    album = {"path": "/A/1/", "artist": "A", "display_title": "One", "tracks": 1,
             "size_bytes": 1, "state": "pending"}
    panel.copy_one("co2", 3, 7, album, Path("/Volumes/X"))
    assert panel.JOBS["co2"]["log"] == ["[3/7] A/1"]
    assert panel.JOBS["co2"]["current"]["path"] == "A/1"
    assert panel.JOBS["co2"]["current"]["state"] == "copying"
    assert panel.JOBS["co2"]["current"]["bytes_copied"] == 0
    assert panel.JOBS["co2"]["stage"] == "copying"


# ---------- cover cache refresh (echo-sync) ----------
def test_refresh_covers_is_skipped_without_echo_sync(monkeypatch):
    monkeypatch.delenv("MUSIC_EXPORT_ECHO_SYNC", raising=False)
    panel.JOBS["cv1"] = {"state": "running", "log": [], "stage": "fat"}
    panel.refresh_covers("cv1", Path("/tmp"))
    assert panel.JOBS["cv1"]["stage"] == "fat"          # no stage change
    assert any("echo-sync not configured" in line for line in panel.JOBS["cv1"]["log"])


def test_refresh_covers_runs_the_tool_and_reports_its_tail(tmp_path, monkeypatch):
    tool = tmp_path / "echo_sync.py"
    tool.write_text("print('Finding album covers...')\nprint('Done in 200 s.')\n")
    monkeypatch.setenv("MUSIC_EXPORT_ECHO_SYNC", str(tool))
    monkeypatch.setenv("MUSIC_EXPORT_ECHO_PYTHON", sys.executable)
    panel.JOBS["cv2"] = {"state": "running", "log": [], "stage": "fat"}
    panel.refresh_covers("cv2", tmp_path)
    job = panel.JOBS["cv2"]
    assert job["stage"] == "covers"
    assert any("Done in 200 s." in line for line in job["log"])


def test_refresh_covers_reports_a_failing_tool(tmp_path, monkeypatch):
    tool = tmp_path / "echo_sync.py"
    tool.write_text("import sys\nsys.exit(3)\n")
    monkeypatch.setenv("MUSIC_EXPORT_ECHO_SYNC", str(tool))
    monkeypatch.setenv("MUSIC_EXPORT_ECHO_PYTHON", sys.executable)
    panel.JOBS["cv3"] = {"state": "running", "log": [], "stage": "fat"}
    panel.refresh_covers("cv3", tmp_path)
    assert any("echo-sync exited with 3" in line for line in panel.JOBS["cv3"]["log"])


# ---------- what is on the card ----------
def _album(root: Path, rel: str, files: int = 2, size: int = 100) -> Path:
    folder = root / rel
    folder.mkdir(parents=True, exist_ok=True)
    for index in range(files):
        (folder / f"{index:02d}.flac").write_bytes(b"x" * size)
    return folder


def test_compare_card_marks_same_differs_and_card_only(tmp_path, monkeypatch):
    _album(tmp_path, "A/Same", files=2, size=100)
    _album(tmp_path, "A/Differs", files=3, size=100)
    _album(tmp_path, "A/Only", files=1, size=50)
    monkeypatch.setattr(panel, "load_manifest", lambda: {"albums": [
        {"path": "A/Same", "size_bytes": 200, "tracks": 2},
        {"path": "A/Differs", "size_bytes": 999, "tracks": 9},
    ]})
    body = panel.app.test_client().get(f"/api/card/compare?volume={tmp_path}").get_json()
    statuses = {row["path"]: row["status"] for row in body["albums"]}
    assert statuses == {"A/Differs": "differs", "A/Only": "card-only", "A/Same": "same"}
    assert body["totals"] == {"all": 3, "same": 1, "differs": 1, "card_only": 1}


def test_delete_endpoint_starts_a_job_and_the_job_removes_the_folder(tmp_path):
    folder = _album(tmp_path, "A/Gone")
    body = panel.app.test_client().post(
        "/api/card/delete", json={"volume": str(tmp_path), "paths": ["A/Gone"]}).get_json()
    assert body["job"] and body["covers_stale"] is True
    for _ in range(50):
        if panel.JOBS[body["job"]]["state"] != "running":
            break
        time.sleep(0.02)
    assert not folder.exists()
    assert panel.JOBS[body["job"]]["state"] == "done"


def test_delete_endpoint_refuses_traversal_only(tmp_path):
    body = panel.app.test_client().post(
        "/api/card/delete", json={"volume": str(tmp_path), "paths": ["../outside"]})
    assert body.status_code == 400


def test_refresh_job_replaces_the_folder_with_the_nas_copy(tmp_path, monkeypatch):
    folder = _album(tmp_path, "A/Album", files=1, size=10)

    def fake_stream(rel, root):
        target = root / rel / "new.flac"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"y" * 5)
        return True, ""

    monkeypatch.setattr(panel, "stream_album", fake_stream)
    body = panel.app.test_client().post(
        "/api/card/refresh", json={"volume": str(tmp_path), "paths": ["A/Album"]}).get_json()
    for _ in range(50):
        if panel.JOBS[body["job"]]["state"] != "running":
            break
        time.sleep(0.02)
    assert sorted(p.name for p in folder.iterdir()) == ["new.flac"]


# ---------- player versus a lone card ----------
def _volume(root: Path, name: str, markers: tuple[str, ...]) -> Path:
    folder = root / name
    (folder / ".gnarlyr").mkdir(parents=True, exist_ok=True)
    for marker in markers:
        (folder / ".gnarlyr" / marker).write_bytes(b"x")
    return folder


def test_volume_role_tells_the_card_from_the_player_memory(tmp_path):
    card = _volume(tmp_path, "Card", ("library.db", "scan.bin"))
    internal = _volume(tmp_path, "Internal", ("music_gen.bin", "library.db"))
    assert panel.volume_role(card) == "card"
    assert panel.volume_role(internal) == "internal"


def test_player_is_present_only_when_both_volumes_are_mounted(tmp_path):
    assert panel.player_state([{"path": "/Volumes/A", "role": "card"}])["present"] is False
    both = [{"path": "/Volumes/A", "role": "card"}, {"path": "/Volumes/B", "role": "internal"}]
    state = panel.player_state(both)
    assert state == {"present": True, "card": "/Volumes/A", "internal": "/Volumes/B"}


def test_eject_takes_the_whole_player(monkeypatch):
    ejected = []
    monkeypatch.setattr(panel, "volumes", lambda: [
        {"path": "/Volumes/FineStuff", "role": "card"},
        {"path": "/Volumes/Gnarlyr", "role": "internal"},
    ])
    monkeypatch.setattr(panel, "run", lambda cmd, **kw: ejected.append(cmd[-1]) or type(
        "R", (), {"returncode": 0, "stdout": "", "stderr": ""})())
    body = panel.app.test_client().post(
        "/api/eject", json={"volume": "/Volumes/FineStuff"}).get_json()
    assert ejected == ["/Volumes/FineStuff", "/Volumes/Gnarlyr"]
    assert body["ok"] is True and body["player"] is True


def test_refresh_finishes_with_fat_order_and_cleanup(tmp_path, monkeypatch):
    _album(tmp_path, "A/Album", files=1, size=10)
    calls = []

    def fake_stream(rel, root):
        target = root / rel / "new.flac"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"y")
        return True, ""

    monkeypatch.setattr(panel, "stream_album", fake_stream)
    monkeypatch.setattr(panel, "run_and_log",
                        lambda job_id, cmd, stdin_text=None: calls.append(cmd) or 0)
    job = {"path": "A/Album", "size_bytes": 5, "state": "pending"}
    panel.JOBS["fin1"] = {"state": "running", "log": [], "stage": "copying",
                          "errors": 0, "cancel_requested": False}
    panel.run_card_job("fin1", "refresh", tmp_path, [job])
    assert [c[1] for c in calls] == [str(panel.FAT_SORTER), str(panel.VOLUME_CLEAN)]
    assert calls[0][-2] == str(tmp_path / "A/Album")      # the album folder itself
    assert calls[1][-2] == str(tmp_path)                  # the cleaner sweeps the card
    assert panel.JOBS["fin1"]["state"] == "done"


def test_delete_does_not_run_the_finishers(tmp_path, monkeypatch):
    _album(tmp_path, "A/Gone", files=1, size=10)
    calls = []
    monkeypatch.setattr(panel, "run_and_log",
                        lambda job_id, cmd, stdin_text=None: calls.append(cmd) or 0)
    job = {"path": "A/Gone", "size_bytes": 5, "state": "pending"}
    panel.JOBS["fin2"] = {"state": "running", "log": [], "stage": "deleting",
                          "errors": 0, "cancel_requested": False}
    panel.run_card_job("fin2", "delete", tmp_path, [job])
    assert calls == []


# ---------- edges of the card code ----------
def test_volume_root_rejects_a_missing_path(tmp_path):
    assert panel.volume_root("") is None
    assert panel.volume_root(str(tmp_path / "nope")) is None
    assert panel.volume_root(str(tmp_path)) == tmp_path.resolve()


def test_safe_target_refuses_absolute_and_parent_paths(tmp_path):
    assert panel.safe_target(tmp_path, "/etc/passwd") is None
    assert panel.safe_target(tmp_path, "../outside") is None
    assert panel.safe_target(tmp_path, "A/Album") == (tmp_path / "A/Album").resolve()


def test_compare_endpoint_reports_a_missing_volume(tmp_path):
    res = panel.app.test_client().get(f"/api/card/compare?volume={tmp_path / 'nope'}")
    assert res.status_code == 404 and res.get_json()["totals"] == {}


def test_card_album_size_counts_audio_only(tmp_path):
    folder = _album(tmp_path, "A/Album", files=2, size=10)
    (folder / "cover.jpg").write_bytes(b"x" * 99)
    assert panel.card_album_size(tmp_path, "A/Album") == 20


def test_card_one_album_rejects_a_bad_path(tmp_path):
    with pytest.raises(OSError):
        panel.card_one_album("../outside", tmp_path, "delete")


def test_card_one_album_reports_a_failed_copy(tmp_path, monkeypatch):
    _album(tmp_path, "A/Album")
    monkeypatch.setattr(panel, "stream_album", lambda rel, root: (False, "boom"))
    with pytest.raises(OSError):
        panel.card_one_album("A/Album", tmp_path, "refresh")


def test_run_card_job_counts_errors_and_marks_the_job(tmp_path):
    panel.JOBS["err1"] = {"state": "running", "log": [], "stage": "copying", "errors": 0,
                          "cancel_requested": False}
    panel.run_card_job("err1", "refresh", tmp_path, [{"path": "../outside", "size_bytes": 1,
                                                      "state": "pending"}])
    job = panel.JOBS["err1"]
    assert job["errors"] == 1 and job["error_code"] == "card-operation-failed"
    assert any("ошибка" in line for line in job["log"])


def test_run_card_job_stops_when_cancelled(tmp_path):
    _album(tmp_path, "A/Album")
    panel.JOBS["can1"] = {"state": "running", "log": [], "stage": "copying", "errors": 0,
                          "cancel_requested": True}
    panel.run_card_job("can1", "delete", tmp_path, [{"path": "A/Album", "size_bytes": 1,
                                                     "state": "pending"}])
    assert (tmp_path / "A/Album").exists()          # untouched
    assert panel.JOBS["can1"]["state"] == "done"


def test_finish_card_copy_logs_a_failing_tool(tmp_path, monkeypatch):
    _album(tmp_path, "A/Album")
    panel.JOBS["fin3"] = {"state": "running", "log": [], "stage": "fat", "errors": 0,
                          "cancel_requested": False}
    monkeypatch.setattr(panel, "run_and_log", lambda *a, **k: 7)
    panel.finish_card_copy("fin3", tmp_path, [{"path": "A/Album", "state": "done"}])
    log = " ".join(panel.JOBS["fin3"]["log"])
    assert "fat-sorter exited with 7" in log and "macos-volume-clean exited with 7" in log


def test_stream_album_returns_the_tar_exit_state(tmp_path, monkeypatch):
    class Proc:
        def __init__(self, returncode, out=b"", err=b""):
            self.returncode = returncode
            self.err = err
            self.stdout = io.BytesIO(out)
            self.stderr = io.BytesIO(err)
            self.stdin = io.BytesIO()

        def communicate(self):
            return b"", self.err

        def wait(self):
            return self.returncode

    monkeypatch.setattr(panel.subprocess, "Popen",
                        lambda cmd, **kw: Proc(0) if cmd[0] == "ssh" else Proc(2, err=b"tar: bad"))
    ok, detail = panel.stream_album("A/Album", tmp_path)
    assert ok is False and "tar: bad" in detail


def test_safe_target_refuses_a_symlink_that_leads_out(tmp_path):
    outside = tmp_path.parent / "outside-target"
    outside.mkdir(exist_ok=True)
    (tmp_path / "link").symlink_to(outside)
    assert panel.safe_target(tmp_path, "link") is None


def test_card_album_size_survives_an_unreadable_file(tmp_path, monkeypatch):
    _album(tmp_path, "A/Album", files=2, size=10)
    real = os.path.getsize
    seen = {"n": 0}

    def flaky(path):
        seen["n"] += 1
        if seen["n"] == 1:
            raise OSError("gone")
        return real(path)

    monkeypatch.setattr(panel.os.path, "getsize", flaky)
    assert panel.card_album_size(tmp_path, "A/Album") == 10


def test_finish_card_copy_skips_a_folder_that_vanished(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(panel, "run_and_log", lambda job_id, cmd, **k: calls.append(cmd) or 0)
    panel.JOBS["fin4"] = {"state": "running", "log": [], "stage": "fat", "errors": 0,
                          "cancel_requested": False}
    panel.finish_card_copy("fin4", tmp_path, [{"path": "A/Missing", "state": "done"}])
    assert [c[1] for c in calls] == [str(panel.VOLUME_CLEAN)]   # only the sweep runs


def test_refresh_rebuilds_the_cover_cache(tmp_path, monkeypatch):
    _album(tmp_path, "A/Album")
    called = []
    monkeypatch.setattr(panel, "stream_album", lambda rel, root: (True, ""))
    monkeypatch.setattr(panel, "run_and_log", lambda *a, **k: 0)
    monkeypatch.setattr(panel, "refresh_covers", lambda job_id, vol: called.append(vol))
    panel.JOBS["cov1"] = {"state": "running", "log": [], "stage": "copying", "errors": 0,
                          "cancel_requested": False}
    panel.run_card_job("cov1", "refresh", tmp_path,
                       [{"path": "A/Album", "size_bytes": 1, "state": "pending"}])
    assert called == [tmp_path]
    assert panel.JOBS["cov1"]["state"] == "done"
