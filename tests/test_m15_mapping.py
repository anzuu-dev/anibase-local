"""M15 Batch A experiment only. No application or Sonarr state is modified."""
import json
import re
import unittest
from pathlib import Path


def alias_key(title):
    title = title.casefold()
    title = re.sub(r"\b(?:2nd season|second season|season 2)\b", "s2", title)
    title = re.sub(r"\bof the\b", "of", title)
    return "".join(c for c in title if c.isalnum())


def resolve(title, number, catalog):
    """Match a single anime release against the entire supplied TVDB catalog."""
    key = alias_key(title)
    if not key or type(number) is not int or number <= 0:
        return None
    hits = set()
    for show in catalog:
        for alias, season in show["aliases"]:
            if alias_key(alias) == key:
                hits.add((show["id"], season))
    ids = {tvdb for tvdb, _ in hits}
    if len(ids) != 1:
        return None
    tvdb = ids.pop()
    seasons = {season for _, season in hits if season is not None}
    if len(seasons) > 1:
        return None
    # A season-qualified alias uses TVDB season-relative numbering.
    # A bare series title uses absolute numbering, including across seasons.
    matches = set()
    for show in catalog:
        if show["id"] != tvdb:
            continue
        for season, episode, absolute in show["episodes"]:
            if season <= 0 or episode <= 0:
                continue
            if seasons:
                if season not in seasons or episode != number:
                    continue
            elif absolute != number:
                continue
            matches.add((tvdb, season, episode))
    return matches.pop() if len(matches) == 1 else None


def canonical_title(show, season, episode, release):
    suffix = re.search(r" \(1080p\) \[[0-9A-F]{8}\]\.mkv$", release)
    if not suffix:
        raise ValueError("Unexpected release suffix")
    return f"[SubsPlease] {show['title']} S{season:02}E{episode:02}{suffix.group()}"


class BatchAMappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        snapshot = json.loads(Path(__file__).with_name("m15_mapping.json").read_text("utf-8"))
        cls.catalog = snapshot["catalog"]
        cls.releases = snapshot["releases"]

    def test_december_sample(self):
        expected = {
            "PSYREN": (471609, 1, 9),
            "Dragon Ball Super - Beerus": (473154, 1, 11),
            "Black Clover": (331753, 2, 12),
            "Ao Ashi S2": (407840, 2, 12),
            "Hotel Inhumans S2": (456463, 2, 12),
            "Ace of Diamond Act II S2": (273005, 4, 24),
            "Kanata kara": (475628, 1, 12),
            "Kyoufu Collector": (471316, 1, 11),
            "Shinja Zero no Megami-sama to Hajimeru Isekai Kouryaku": (472640, 1, 11),
            "Saikyosoubi": (459942, 1, 12),
        }
        self.assertEqual(len(self.releases), 18)
        for release in self.releases:
            match = re.fullmatch(r"\[SubsPlease\] (.+) - (\d+) \(1080p\) .*", release)
            self.assertIsNotNone(match)
            title, number = match.groups()
            hit = resolve(title, int(number), self.catalog)
            self.assertEqual(hit, expected.pop(title, None), release)
            if hit:
                tvdb, season, episode = hit
                show = next(s for s in self.catalog if s["id"] == tvdb)
                normalized = canonical_title(show, season, episode, release)
                self.assertTrue(normalized.endswith(
                    f"S{season:02}E{episode:02} (1080p)" + release.split("(1080p)")[1]
                ))
        self.assertFalse(expected)

    def test_reject_unknown_or_ambiguous(self):
        for title, number in [("Ao Ashi S3", 12), ("PSYREN", 999), ("PSYREN", 0)]:
            self.assertIsNone(resolve(title, number, self.catalog))
        for tvdb, season in [(999, 2), (407840, 3)]:
            conflict = {"id": tvdb, "aliases": [["Ao Ashi S2", season]], "episodes": []}
            self.assertIsNone(resolve("Ao Ashi S2", 12, self.catalog + [conflict]))
        duplicate = {"id": 331753, "aliases": [], "episodes": [[3, 1, 182]]}
        self.assertIsNone(resolve("Black Clover", 182, self.catalog + [duplicate]))
