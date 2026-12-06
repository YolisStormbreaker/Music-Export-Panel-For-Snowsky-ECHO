from player import m3u
from playlists import entries_hash, parse_m3u_entries


def test_cue_segment_survives_an_m3u_roundtrip():
    text = m3u([{
        "path": "Morphine/Album/album.flac",
        "title": "Buena", "artist": "Morphine", "duration": 200,
        "start": 43.933, "end": 243.6,
    }], "Mix", "id")
    assert "#GNARLYR-START:43933" in text
    entries = parse_m3u_entries(text)
    assert entries[0]["path"] == "Morphine/Album/album.flac"
    assert entries[0]["start"] == 43.933
    assert entries[0]["end"] == 243.6


def test_hash_distinguishes_two_windows_of_one_file():
    first = {"path": "A/a.flac", "start": 10, "end": 20}
    second = {"path": "A/a.flac", "start": 30, "end": 40}
    assert entries_hash([first]) != entries_hash([second])
