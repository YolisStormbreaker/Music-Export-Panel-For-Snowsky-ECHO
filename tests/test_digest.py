import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "nas"))

import digest  # noqa: E402


def _album(folder: Path, payload: bytes):
    folder.mkdir()
    (folder / "01.flac").write_bytes(payload)
    return digest.album_digest(str(folder), ["01.flac"])


def test_digest_is_stable_and_content_sensitive(tmp_path):
    first = _album(tmp_path / "a", b"x" * 5000)
    same = _album(tmp_path / "b", b"x" * 5000)
    other = _album(tmp_path / "c", b"y" * 5000)
    assert first == same
    assert first != other
