"""The genre table the manifest uses; kept honest by these cases."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).absolute().parents[1] / "tools"))

from genre_map import CANONICAL, canonical_genre  # noqa: E402


@pytest.mark.parametrize("raw,expected", [
    ("Rock", "Rock"),
    ("Alt. Rock", "Rock"),
    ("Alternative rock", "Rock"),
    ("alternative", "Rock"),
    ("Alternative Rock / Electronica / Experimental", "Rock"),
    ("Indie", "Indie"),
    ("Indie-pop", "Indie"),
    ("Indie Pop", "Indie"),
    ("Rap, Hip-Hop", "Hip-Hop"),
    ("Hip-Hop", "Hip-Hop"),
    ("Rap/Hip Hop", "Hip-Hop"),
    ("Instrumental Hip-Hop", "Hip-Hop"),
    ("Soundtrack", "Soundtrack"),
    ("Score", "Soundtrack"),
    ("Game Soundtrack", "Soundtrack"),
    ("Original Motion Picture Soundtrack", "Soundtrack"),
    ("Trip-Hop", "Electronic"),
    ("Electronic", "Electronic"),
    ("Downtempo / Trip-Hop / Electronica", "Electronic"),
    ("Nu-Jazz | Funk | Fusion", "Jazz"),
    ("Pop", "Pop"),
    ("Pop-Rock / Indie", "Rock"),   # the rock rule is tested first on purpose
    ("Acoustic", "Folk"),
    ("Classical", "Classical"),
    ("Punk", "Punk"),
    ("Metal", "Metal"),
    ("Soul", "Soul/Funk"),
    ("Ambient", "Ambient"),
    ("", ""),
    ("   ", ""),
    ("Something Newcore", "Other"),
])
def test_canonical_genre(raw, expected):
    assert canonical_genre(raw) == expected


def test_every_rule_targets_a_canonical_name():
    from genre_map import RULES
    allowed = set(CANONICAL)
    for _, name in RULES:
        assert name in allowed


def test_canonical_names_are_unique():
    assert len(CANONICAL) == len(set(CANONICAL))


def test_a_bare_string_is_not_invented():
    assert canonical_genre(None) == ""


@pytest.mark.parametrize("raw", ["Поп", "поп-музыка"])
def test_russian_pop(raw):
    assert canonical_genre(raw) == "Pop"


@pytest.mark.parametrize("raw,expected", [
    ("Рок", "Rock"), ("Классика", "Classical"), ("Саундтрек", "Soundtrack"),
    ("Метал", "Metal"), ("Панк", "Punk"), ("Фолк", "Folk"),
    ("Блюз", "Blues"), ("Регги", "Reggae"), ("Эмбиент", "Ambient"),
    ("Электронная музыка", "Electronic"), ("Электроника", "Electronic"),
    ("Rusrap", "Hip-Hop"), ("Neoclassical", "Classical"), ("Clássica", "Classical"),
    ("Film Soundtracks", "Soundtrack"), ("Video Game", "Soundtrack"),
    ("Fusion | Future Jazz | Funk", "Jazz"), ("Instrumental Western", "Country"),
    ("Club", "Electronic"), ("Synthwave", "Electronic"),
])
def test_the_stragglers_that_used_to_land_in_other(raw, expected):
    assert canonical_genre(raw) == expected
