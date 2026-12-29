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
