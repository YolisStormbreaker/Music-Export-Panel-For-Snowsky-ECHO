from player_state import normalize


def test_cue_window_survives_a_reload():
    state = normalize({
        "queue": [{
            "path": "Morphine/Album/album.flac",
            "title": "Buena", "duration": 199.7,
            "start": 43.933, "end": 243.6, "virtual": True,
        }],
        "index": 0,
    })
    entry = state["queue"][0]
    assert entry["start"] == 43.933
    assert entry["end"] == 243.6
    assert entry["virtual"] is True
    assert entry["title"] == "Buena"


def test_index_is_clamped_when_the_queue_gets_shorter():
    state = normalize({"queue": [
        {"path": "A/a.flac", "duration": 1},
        {"path": "A/b.flac", "duration": 1},
    ], "index": 1})
    shorter = normalize({"queue": [{"path": "A/a.flac", "duration": 1}]}, state)
    assert shorter["index"] == -1
