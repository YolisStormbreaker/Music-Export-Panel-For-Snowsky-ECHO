"""Canonical genres for the export panel.

Sources (Deezer, Discogs, MusicBrainz, whatever the rip carried) write the same
idea as "Alt. Rock", "Alternative" and "Alternative Rock / Experimental". The
panel groups by genre, so it needs one spelling per family. This module is the
single place that decides.

It is imported by `manifest.py` on the NAS (deployed next to it in /config) and
tested here.
"""
import re

CANONICAL = [
    "Rock", "Indie", "Electronic", "Hip-Hop", "Jazz", "Classical", "Soundtrack",
    "Pop", "Folk", "Metal", "Punk", "Soul/Funk", "Ambient", "Experimental",
    "R&B", "Reggae", "Country", "Blues", "World", "Other",
]

# First match wins, so the narrower families come before the broad ones.
RULES = [
    (r"\bhip[- ]?hop\b|\brap\b|\btrap\b|\bgrime\b|\bdrill\b|\brusrap\b|\bрэп\b|\bхип-хоп\b", "Hip-Hop"),
    (r"\bsoundtrack\b|\bscore\b|\bgamerip\b|original motion picture|\bost\b|video game|game music|музыка из игры|film soundtrack|саундтрек", "Soundtrack"),
    (r"\bclassical\b|\bclassica\b|\bclássica\b|\bneoclassical\b|классик|\borchestra\b|\bopera\b|\bchamber\b|\bbaroque\b", "Classical"),
    (r"\bmetal\b|\bметалл?\b|\bthrash\b|\bdeathcore\b|\bdoom\b|\bsludge\b", "Metal"),
    (r"\bpunk\b|\bпанк\b|\bemo\b|\bhardcore\b", "Punk"),
    (r"\bjazz\b|\bbebop\b|\bswing\b|\bnu-jazz\b|\bbossa\b|\bfusion\b|\bджаз\b", "Jazz"),
    (r"\bambient\b|\bэмбиент\b|\bdrone\b|\bnew age\b", "Ambient"),
    (r"\bexperimental\b|\bavant\b|\bnoise\b|\bindustrial\b", "Experimental"),
    (r"\bR&B\b|\brnb\b|\bsoul\b|\bfunk\b|\bneo[- ]soul\b|\bmotown\b", "Soul/Funk"),
    (r"\breggae\b|\bрегги\b|\bdub\b|\bska\b|\bdancehall\b", "Reggae"),
    (r"\bcountry\b|\bbluegrass\b|\bamericana\b|\bwestern\b|\bкантри\b", "Country"),
    (r"\bblues\b|\bблюз\b|\bboogie\b|\bdelta\b", "Blues"),
    (r"\bfolk\b|\bфолк\b|\bacoustic\b|\bsinger[- ]songwriter\b|\bceltic\b", "Folk"),
    (r"\brock\b|\bclassic rock\b|\bhard rock\b|\balt\.? rock\b|\balternative\b|\bрок\b|\bgrunge\b|"
     r"\bstoner\b|\bpsychedelic\b|\bshoegaze\b|\bpost[- ]rock\b", "Rock"),
    (r"\bindie\b|\blo[- ]fi\b|\bbedroom\b", "Indie"),
    (r"\btechno\b|\bhouse\b|\btrance\b|\belectro|\bedm\b|\bdrum and bass\b|"
     r"\bdnb\b|\bdrum[- ]n[- ]bass\b|\bbreakbeat\b|\bidm\b|\bgarage\b|\bchillwave\b|\bdowntempo\b|\bclub\b|\bsynthwave\b|электрон|"
     r"\bsynth\b|\btrip[- ]hop\b|\bfootwork\b|\bjuke\b|\bglitch\b", "Electronic"),
    (r"\bpop\b|\bchart\b|\bdisco\b|\bпоп\b", "Pop"),
    (r"\bworld\b|\bafrobeat\b|\bflamenco\b|\blatin\b|\btango\b|\bмузыка народов\b", "World"),
]


def canonical_genre(text: str) -> str:
    """One canonical genre for a free-form tag; the first part wins on "A / B"."""
    if not text:
        return ""
    head = str(text).split("/")[0]
    head = head.split("|")[0].split(";")[0]
    low = head.strip().lower()
    if not low:
        return ""
    for pattern, name in RULES:
        if re.search(pattern, low):
            return name
    return "Other"
