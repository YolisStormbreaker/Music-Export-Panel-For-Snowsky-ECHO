import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "nas"))

import cue_tracks  # noqa: E402


CUE = """REM GENRE Rock
REM DATE 1993
PERFORMER "Morphine"
TITLE "Cure for Pain"
FILE "album.flac" WAVE
  TRACK 01 AUDIO
    TITLE "Dawna"
    PERFORMER "Morphine"
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    TITLE "Buena"
    PERFORMER "Morphine"
    INDEX 01 00:43:70
  TRACK 03 AUDIO
    TITLE "I'm Free Now"
    INDEX 01 04:03:45
"""


def test_parse_reads_tracks_and_album():
    sheet = cue_tracks.parse(CUE)
    assert sheet["title"] == "Cure for Pain"
    assert sheet["performer"] == "Morphine"
    assert sheet["file"] == "album.flac"
    assert [t["title"] for t in sheet["tracks"]] == ["Dawna", "Buena", "I'm Free Now"]
    assert sheet["tracks"][1]["start_ms"] == 43933


def test_segments_end_at_next_start_and_file_end():
    sheet = cue_tracks.parse(CUE)
    parts = cue_tracks.segments(sheet, 270000)
    assert [start for _, start, _ in parts] == [0, 43933, 243600]
    assert [end for _, _, end in parts] == [43933, 243600, 270000]


def test_cp1251_cue_decodes_russian_titles():
    text = CUE.replace("Dawna", "Рассвет").replace("Buena", "Буэна")
    sheet = cue_tracks.parse(cue_tracks.decode(text.encode("cp1251")))
    assert sheet["tracks"][0]["title"] == "Рассвет"
    assert sheet["tracks"][1]["title"] == "Буэна"


def test_multiple_files_are_refused():
    text = CUE.replace('FILE "album.flac" WAVE', 'FILE "a.flac" WAVE\nFILE "b.flac" WAVE')
    assert cue_tracks.parse(text) is None


def test_find_requires_one_audio_and_matching_name(tmp_path):
    (tmp_path / "album.cue").write_text(CUE, encoding="utf-8")
    (tmp_path / "album.flac").write_bytes(b"")
    sheet = cue_tracks.find(str(tmp_path), ["album.flac"])
    assert sheet is not None and sheet["cue"] == "album.cue"

    (tmp_path / "second.flac").write_bytes(b"")
    assert cue_tracks.find(str(tmp_path), ["album.flac", "second.flac"]) is None


def test_cue_pointing_elsewhere_is_ignored(tmp_path):
    (tmp_path / "x.cue").write_text(CUE, encoding="utf-8")
    (tmp_path / "other.flac").write_bytes(b"")
    assert cue_tracks.find(str(tmp_path), ["other.flac"]) is None
