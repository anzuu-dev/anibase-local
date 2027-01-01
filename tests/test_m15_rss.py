"""Regression tests for the isolated M15 RSS replay."""
import json
import threading
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.request import urlopen

from tests.m15_rss import replay_feed, replay_server, sample_xml


class BatchARssTests(unittest.TestCase):
    def setUp(self):
        data = json.loads(Path(__file__).with_name("m15_mapping.json").read_text("utf-8"))
        self.catalog = data["catalog"]
        self.root = ET.fromstring(sample_xml(data["releases"]))
        for item in self.root.findall("./channel/item"):
            ET.SubElement(item, "link").text = "https://example.invalid/original"

    def test_loopback_replay(self):
        xml = ET.tostring(self.root)
        raw = ET.fromstring(replay_feed(xml, self.catalog, normalize=False))
        self.assertEqual(len(raw.findall("./channel/item")), 18)
        with replay_server(xml, self.catalog) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/replay"
                with urlopen(url, timeout=3) as response:
                    payload = response.read()
                with urlopen(url, timeout=3) as response:
                    self.assertEqual(payload, response.read())
            finally:
                server.shutdown()
                worker.join()
        self.assertNotIn(b"example.invalid", payload)
        items = ET.fromstring(payload).findall("./channel/item")
        self.assertEqual(len(items), 10)
        self.assertEqual(len({i.findtext("guid") for i in items}), 10)
        titles = [i.findtext("title") for i in items]
        self.assertTrue(any("Ace of Diamond S04E24" in t for t in titles))
        self.assertTrue(any("Black Clover S02E12" in t for t in titles))
        for item in items:
            self.assertRegex(item.findtext("link"), r"^magnet:\?xt=urn:btih:[0-9a-f]{40}$")
            self.assertEqual(item.findtext("{https://subsplease.org/rss}size"), "1.25 GiB")
            self.assertEqual(item.findtext("pubDate"), "Mon, 21 Dec 2026 06:31:42 GMT")

    def test_reject_duplicates_missing_size_and_wrong_resolution(self):
        channel = self.root.find("channel")
        items = channel.findall("item")
        channel.extend(items)
        self.assertEqual(len(self.replay()), 10)
        for item in items:
            item.remove(item.find("{https://subsplease.org/rss}size"))
        self.assertEqual(self.replay(), [])
        for item in items:
            ET.SubElement(item, "{https://subsplease.org/rss}size").text = "1.25 GiB"
            title = item.find("title")
            title.text = title.text.replace("1080p", "720p")
        self.assertEqual(self.replay(), [])

    def replay(self):
        payload = replay_feed(ET.tostring(self.root), self.catalog)
        return ET.fromstring(payload).findall("./channel/item")


class WeeklyRssAuditTests(unittest.TestCase):
    """M15.1 Batch B. Lab-only metadata from December 25–31, 2026."""

    @classmethod
    def setUpClass(cls):
        cls.week = json.loads(Path(__file__).with_name("m15_1_week.json").read_text("utf-8"))

    def test_weekly_mapping_and_out_of_catalog_controls(self):
        from tests.test_m15_mapping import resolve

        catalog = self.week["catalog"]
        self.assertEqual(len({target[0] for _, _, target in self.week["targets"]}), 13)
        unresolved = set()
        for name, number, target in self.week["targets"]:
            hit = resolve(name, number, catalog)
            if hit is None:
                unresolved.add(name)
            else:
                self.assertEqual(hit, tuple(target), name)
        self.assertEqual(unresolved, {"Tantei wa Mou, Shindeiru. S2", "Zombie Sagashitemasu"})
        for name, number in self.week["controls"]:
            self.assertIsNone(resolve(name, number, catalog), name)

    def test_both_resolutions_map_to_the_same_episode_and_packs_score_below_zero(self):
        import re
        from anibase.integrations.sonarr import _RELEASE_FORMATS
        from tests.test_m15_mapping import canonical_title, resolve

        catalog = self.week["catalog"]
        shows = {show["id"]: show for show in catalog}
        for resolution in (720, 1080):
            for pack in self.week["packs"]:
                title = f"[Group] {pack} ({resolution}p) [Sub Indo]"
                score = sum(points for _, kind, rule, points in _RELEASE_FORMATS
                            if (resolution == rule if kind == "ResolutionSpecification" else re.search(rule, title)))
                self.assertLess(score, 0, pack)
            for name, number, target in self.week["targets"]:
                hit = resolve(name, number, catalog)
                if hit:
                    self.assertEqual(hit, tuple(target))
                    release = f"[SubsPlease] {name} - {number} ({resolution}p) [AABBCCDD].mkv"
                    title = canonical_title(shows[hit[0]], *hit[1:], release)
                    self.assertIn(f"S{hit[1]:02d}E{hit[2]:02d} ({resolution}p)", title)

    def test_new_alias_requires_unambiguous_scope(self):
        from tests.test_m15_mapping import resolve

        show = {"id": 1, "aliases": [["謎の星 第2部", 2], ["Star Part II", 2]],
                "episodes": [[1, 2, 2], [2, 2, 14]]}
        self.assertIsNone(resolve("Star Part II", 2, [show]))
        self.assertIsNone(resolve("謎の星 第2部", 2, [show]))
        self.assertIsNone(resolve("Star S02", 2, [show]))
        show["aliases"].append(["Star Second Season", 2])
        self.assertEqual(resolve("Star S02", 2, [show]), (1, 2, 2))
        self.assertEqual(resolve("Star II", 2, [show]), (1, 2, 2))
        show["aliases"].append(["Star S02", 1])
        self.assertIsNone(resolve("Star S02", 2, [show]))

    def test_weekly_replay_excludes_packs_and_unresolved_items(self):
        singles = [(name, number) for name, number, _ in self.week["targets"]]
        singles.extend((name, number) for name, number in self.week["controls"])
        self.assertEqual(len(set(singles)), 27)
        titles = [f"[SubsPlease] {name} - {number:02d} (1080p) [1234ABCD].mkv"
                  for name, number in singles]
        packs = [f"[SubsPlease] {name} (1080p) [Batch]" for name in self.week["packs"]]
        self.assertEqual(len(packs), 11)
        feed = replay_feed(sample_xml(titles + packs), self.week["catalog"])
        output = [item.findtext("title") for item in ET.fromstring(feed).findall("./channel/item")]
        self.assertEqual(len(output), 11)
        self.assertEqual(len(set(output)), 11)
        self.assertFalse(any("[Batch]" in title for title in output))
        self.assertTrue(any("Detective Conan S34E39" in title for title in output))
        self.assertTrue(any("Ace of Diamond S04E25" in title for title in output))
        self.assertTrue(any("Black Clover S02E13" in title for title in output))
