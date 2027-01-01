"""Check the same subscription cutoff for native Sonarr matches in Custom RSS."""

import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

from anibase.desktop import custom_rss
from anibase.utils import safe_provider_get


def feed(entries):
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    for number, (title, date) in enumerate(entries, start=1):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = title
        ET.SubElement(item, "pubDate").text = date
        ET.SubElement(item, "guid").text = str(number)
        ET.SubElement(item, "enclosure", url=f"magnet:?xt=urn:btih:{number:040x}", length="20971520")
    return ET.tostring(root)


class CustomRssTests(unittest.TestCase):
    def setUp(self):
        path = str(Path.cwd() / "Fixture Station")
        self.link = {"phase": "active", "series_id": 1, "tvdb_id": 701, "season": 1,
                     "since": "2026-12-28T00:00:00Z", "path": path}
        self.series = {"id": 1, "tvdbId": 701, "seriesType": "anime", "seasonFolder": True,
                       "path": path, "title": "Fixture Station", "monitored": True,
                       "seasons": [{"seasonNumber": 1, "monitored": True}]}
        self.episodes = {
            1: self.episode(1, "2026-12-27T00:00:00Z"),
            2: self.episode(2, "2026-12-29T00:00:00Z"),
            3: self.episode(3, "2026-12-31T00:00:00Z"),
        }
        self.parsed = {f"new-{number}": self.parsed_episode(number) for number in self.episodes}

    def episode(self, number, air):
        return {"id": number, "episodeNumber": number, "seriesId": 1, "seasonNumber": 1,
                "airDateUtc": air, "monitored": True, "hasFile": False}

    def parsed_episode(self, number, **overrides):
        return {"series": {"id": 1}, "episodes": [{"id": number, "seriesId": 1, "seasonNumber": 1}],
                "parsedEpisodeInfo": {"episodeNumbers": [number], **overrides}}

    def call(self, path, query=None):
        if path == "series":
            return [self.series]
        if path == "episode":
            self.assertEqual(query, {"seriesId": 1, "seasonNumber": 1})
            return list(self.episodes.values())
        self.assertEqual(path, "parse")
        return self.parsed.get(query["title"], {})

    def render(self, entries):
        releases = custom_rss.read_items(feed(entries))
        rendered = custom_rss.render(releases, [self.link], self.call)
        return ET.fromstring(rendered).findall("channel/item")

    def test_metadata_backfill_and_resubscribe_keep_only_next_episode(self):
        published = "Thu, 31 Dec 2026 12:00:00 +0000"
        entries = [("new-1", published), ("new-2", "Tue, 29 Dec 2026 12:00:00 +0000"), ("new-3", published)]
        self.assertEqual([item.findtext("title") for item in self.render(entries)], ["new-2", "new-3"])
        self.link["phase"] = "inactive"
        self.assertEqual(self.render(entries)[0].findtext("guid"), "anibase-no-matches")
        self.link.update(phase="active", since="2026-12-30T00:00:00Z")
        items = self.render(entries)
        self.assertEqual([item.findtext("title") for item in items], ["new-3"])
        self.assertEqual(items[0].findtext("guid"), "3")
        self.assertEqual(items[0].find("enclosure").get("url"), f"magnet:?xt=urn:btih:{3:040x}")

    def test_old_publication_pack_and_stale_parser_result_are_skipped(self):
        self.parsed["pack"] = self.parsed_episode(2, fullSeason=True)
        self.parsed["range"] = self.parsed_episode(2, episodeNumbers=[2, 3])
        self.episodes[3]["hasFile"] = True
        latest = "Thu, 31 Dec 2026 12:00:00 +0000"
        entries = [("new-2", "Sun, 27 Dec 2026 12:00:00 +0000"), ("pack", latest), ("range", latest), ("new-3", latest)]
        self.assertEqual([item.findtext("guid") for item in self.render(entries)], ["anibase-no-matches"])

    def test_missing_publication_and_invalid_torrent_links_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "dated torrent"):
            custom_rss.read_items(feed([("new-3", "")]))
        rss = feed([("new-3", "Thu, 31 Dec 2026 12:00:00 +0000")])
        with self.assertRaisesRegex(ValueError, "dated torrent"):
            custom_rss.read_items(rss.replace(f"magnet:?xt=urn:btih:{1:040x}".encode(), b"https://127.0.0.1/private"))

    def test_https_feed_redirects_are_bounded_without_http_downgrade(self):
        initial = "https://example.com/feed"
        redirect = Mock(status_code=302, headers={"Location": "https://cdn.example.com/feed"})
        final = Mock(status_code=200)
        with patch("anibase.utils.validate_external_provider_url", side_effect=lambda url, **_: (True, url, "")):
            requester = Mock(side_effect=[redirect, final])
            self.assertIs(safe_provider_get(initial, requester=requester, https_only=True), final)
            self.assertEqual(requester.call_args.args[0], "https://cdn.example.com/feed")
            redirect.headers["Location"] = "http://cdn.example.com/feed"
            requester = Mock(return_value=redirect)
            with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                safe_provider_get(initial, requester=requester, https_only=True)
            requester.assert_called_once()
