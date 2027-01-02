"""Closed replay of the preset adapter. All release identifiers are synthetic."""

import json
import tempfile
import unittest
from contextlib import nullcontext
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from anibase.desktop import download_configuration as config, rss_bridge, rss_matching, rss_sources, subscriptions
from anibase.integrations.sonarr import SonarrDiagnosticError


def feed(*names):
    channel = ET.Element("channel")
    for index, name in enumerate(names, 1):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = f"[SubsPlease] {name} [ABCD1234].mkv"
        ET.SubElement(item, "link").text = f"magnet:?xt=urn:btih:{index:040X}"
        ET.SubElement(item, "guid").text = f"release-{index}"
        ET.SubElement(item, "pubDate").text = "Thu, 31 Dec 2026 22:36:35 +0000"
        ET.SubElement(item, "{https://subsplease.org/rss}size").text = "1.25 GiB"
    return b"<rss>" + ET.tostring(channel) + b"</rss>"


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.week = json.loads(Path(__file__).with_name("m15_1_week.json").read_text("utf-8"))
        # Representative AniList titles and synonyms on confirmed subscriptions.
        subscriptions = {
            397197: (2, ["Tantei wa Mou, Shindeiru. Season 2"]),
            273005: (4, ["Ace of the Diamond act II -Second Season-"]),
            456463: (2, ["Hotel Inhumans 2nd Season"]),
            472640: (1, ["Shinja Zero no Megami-sama to Hajimeru Isekai Kouryaku"]),
            459942: (1, ["Saikyosoubi"]),
            470961: (1, ["Meitantei Precure!"]),
            471316: (1, ["Kyoufu Collector"]),
            331753: (2, ["Black Clover 2nd Season"]),
            468324: (1, ["#Zombie Sagashitemasu"]),
            72454: (34, []),
        }
        self.shows = []
        self.links = []
        self.rows = {}
        self.parsed = {}
        for sid, show in enumerate(self.week["catalog"], 1):
            tvdb = show["id"]
            season, aliases = subscriptions.get(tvdb, (1, []))
            path = str(Path.cwd().resolve() / str(tvdb))
            self.shows.append(dict(id=sid, title=show["title"], tvdbId=tvdb, path=path,
                                   seriesType="anime", seasonFolder=True, monitored=True,
                                   seasons=[dict(seasonNumber=season, monitored=True)]))
            self.links.append(dict(series_id=sid, tvdb_id=tvdb, path=path, season=season, phase="active",
                                   since="2026-12-24T00:00:00+00:00", aliases=aliases))
            self.rows[sid] = []
            for n, (s, ep, absolute) in enumerate(show["episodes"], 1):
                row = dict(id=n, seriesId=sid, seasonNumber=s, episodeNumber=ep,
                           absoluteEpisodeNumber=absolute, monitored=True, airDateUtc="2026-12-31T00:00:00Z")
                self.rows[sid].append(row)
                self.parsed[f"{show['title']} S{s:02}E{ep:02}"] = dict(series={"id": sid}, episodes=[row])

    def call(self, path, query=None):
        if path == "series":
            return self.shows
        if path == "episode":
            return self.rows[query["seriesId"]]
        self.assertEqual(path, "parse")
        title = query["title"].removeprefix("[SubsPlease] ").rsplit(" (", 1)[0]
        return self.parsed.get(title, {})

    def render(self, *names):
        data = rss_matching.render(rss_matching.read_items(feed(*names)), self.links, self.call)
        return ET.fromstring(data).findall("channel/item")

    def test_week_both_resolutions_with_controls_and_packs(self):
        titles = {show["id"]: show["title"] for show in self.week["catalog"]}
        expected = []
        releases = []
        for quality in ("720p", "1080p"):
            for name, number, (tvdb, s, ep) in self.week["targets"]:
                releases.append(f"{name} - {number:02} ({quality})")
                expected.append(f"[SubsPlease] {titles[tvdb]} S{s:02}E{ep:02} ({quality}) [ABCD1234].mkv")
            releases.extend(f"{name} - {number:02} ({quality})" for name, number in self.week["controls"])
            releases.extend(f"{name} ({quality})" for name in self.week["packs"])
        self.assertEqual([i.findtext("title") for i in self.render(*releases)], expected)
        self.assertEqual(len(expected), 26)

    def test_no_guessing(self):
        def rejected():
            items = self.render("Tantei wa Mou, Shindeiru. S2 - 13 (1080p)")
            self.assertEqual([i.findtext("guid") for i in items], ["anibase-no-matches"])
            self.assertNotIn("magnet:", items[0].findtext("link"))

        link, show = self.links[0], self.shows[0]
        for target, overrides in (
            (link, {"phase": "inactive"}), (link, {"path": "wrong"}), (link, {"season": 1}),
            (link, {"aliases": []}), (show, {"monitored": False}),
            (show, {"alternateTitles": [dict(title=link["aliases"][0], seasonNumber=1)]}),
            (self.shows[-1], {"title": link["aliases"][0]}),
            (self.rows[1][-1], {"hasFile": True}), (self.rows[1][-1], {"monitored": False}),
            (self.rows[1][-1], {"airDateUtc": "2026-12-23T00:00:00Z"}),
        ):
            with self.subTest(overrides=overrides), patch.dict(target, overrides):
                rejected()
        with patch.dict(self.parsed, {}, clear=True):
            rejected()

    def test_duplicate_absolute_numbers_and_split_cours_are_skipped(self):
        self.rows[1].append(dict(self.rows[1][0], seasonNumber=1))
        self.links[0]["aliases"].append("Alias Part 2")
        items = self.render("The Detective Is Already Dead - 13 (720p)", "Alias Part 2 - 25 (720p)")
        self.assertEqual([i.findtext("guid") for i in items], ["anibase-no-matches"])

    def test_bad_subscription_date_cannot_interrupt_other_series(self):
        for invalid in (None, "bad date", "2026-12-30T10:00:00"):
            with self.subTest(invalid=invalid), patch.dict(self.links[0], since=invalid):
                items = self.render("Tantei wa Mou, Shindeiru. S2 - 13 (1080p)", "PSYREN - 10 (1080p)")
                self.assertEqual([item.findtext("guid") for item in items], ["release-2"])

    def test_undated_episode_requires_a_release_after_subscribing(self):
        row = self.rows[1][-1]
        row.pop("airDateUtc")
        name = "Tantei wa Mou, Shindeiru. S2 - 13 (1080p)"
        with patch.dict(self.links[0], since="2027-01-01T00:00:00+00:00"):
            self.assertEqual(self.render(name)[0].findtext("guid"), "anibase-no-matches")
        self.assertEqual(self.render(name)[0].findtext("guid"), "release-1")

    def test_published_before_subscribing_is_held_even_if_air_date_is_new(self):
        name = "Tantei wa Mou, Shindeiru. S2 - 13 (1080p)"
        with patch.dict(self.links[0], since="2027-01-01T00:00:00+00:00"), \
             patch.dict(self.rows[1][-1], airDateUtc="2027-01-02T00:00:00Z"):
            self.assertEqual(self.render(name)[0].findtext("guid"), "anibase-no-matches")

    def test_preserve_source_fields_and_deduplicate(self):
        name = "Black Clover - 183 (1080p)"
        items = self.render(name, name, "Black Clover - 183 (720p)")
        self.assertEqual([i.findtext("guid") for i in items], ["release-1", "release-3"])
        original = rss_matching.read_items(feed(name))[0][0]
        for key in ("link", "pubDate", "{https://subsplease.org/rss}size"):
            self.assertEqual(items[0].findtext(key), original.findtext(key))

    def test_resolution_and_magnet_identity(self):
        data = feed("PSYREN - 10 (720p)", "PSYREN - 10 (1080p)")
        items = rss_matching.read_items(data)
        result = rss_matching.render(items, self.links, self.call, resolution="1080")
        self.assertEqual(ET.fromstring(result).findtext("channel/item/guid"), "release-2")
        repeated = data.replace(b"2</link>", b"1</link>")
        result = rss_matching.render(rss_matching.read_items(repeated), self.links, self.call)
        self.assertEqual(len(ET.fromstring(result).findall("channel/item")), 1)

    def test_reject_invalid_or_unbounded_feed(self):
        xml = feed("PSYREN - 10 (720p)")
        for data in (b"<html/>", b"<rss/>", b"<!DOCTYPE rss>" + xml, b"x" * (rss_matching.MAX_BYTES + 1),
                     xml.replace(b"magnet:", b"file:"), xml.replace(b"btih:", b"btih:x"),
                     xml.replace(b"btih:", b"btih:&amp;xt=")):
            with self.assertRaises(ValueError):
                rss_matching.read_items(data)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.profile = Path(tmp.name)
        self.source = rss_sources.MANUAL_PRESETS[0]
        self.options = rss_sources.saved_options(self.source, {"rss_source": self.source.key}, {})
        config._write_state(self.profile, {"schema": 1, "options": self.options})
        (self.profile / "enabled.json").write_text('{"schema":1,"legal_notice_accepted":true}')
        port = patch.object(rss_bridge, "_PORT", 0)
        port.start()
        self.addCleanup(port.stop)
        self.url = urlsplit(rss_bridge.ensure(self.profile, 18982, "private-key", self.source))
        self.addCleanup(rss_bridge.stop)

    def request(self, suffix="", host=None):
        conn = HTTPConnection(self.url.hostname, self.url.port, timeout=4)
        try:
            conn.request("GET", self.url.path + suffix, headers={"Host": host or self.url.netloc})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_only_selected_preset_and_authorized_host_can_trigger_fetch(self):
        self.assertNotIn("private-key", self.url.path)
        with patch.object(rss_bridge, "_download", return_value=feed("PSYREN - 10 (1080p)")) as fetch:
            self.assertEqual(self.request("?url=another")[0], 404)
            self.assertEqual(self.request(host="example.invalid")[0], 404)
            fetch.assert_not_called()
            status, body = self.request()
            self.assertEqual(status, 200)
            self.assertNotIn(b"magnet:", body)
            self.assertEqual(self.request()[1], body)
            fetch.assert_called_once_with(self.source.url)
            config._write_state(self.profile, {"schema": 1, "options": {"rss_url": self.source.url}})
            self.assertEqual(self.request()[0], 404)

    def test_cached_feed_only_exposes_subscriptions_in_the_selected_library(self):
        first, second = self.profile / "First", self.profile / "Second"
        shows, links = [], []
        for sid, root in enumerate((first, second), 1):
            title = root.name
            path = root / title
            path.mkdir(parents=True)
            shows.append(dict(id=sid, title=title, path=str(path), seriesType="anime", tvdbId=sid,
                              seasonFolder=True, monitored=True, seasons=[dict(seasonNumber=1, monitored=True)]))
            links.append(dict(phase="active", keys=[title], series_id=sid, tvdb_id=sid, season=1,
                              title=title, path=str(path), since="2026-12-01T00:00:00+00:00"))
        subscriptions._save(self.profile, links)

        def sonarr(endpoint, query=None):
            if endpoint == "series":
                return shows
            if endpoint == "episode":
                sid = query["seriesId"]
                return [dict(id=sid, seriesId=sid, seasonNumber=1, episodeNumber=2,
                             absoluteEpisodeNumber=2, monitored=True, hasFile=False)]
            self.assertEqual(endpoint, "parse")
            sid = 1 if "First" in query["title"] else 2
            return dict(series={"id": sid}, episodes=[dict(id=sid, seriesId=sid, seasonNumber=1)],
                        parsedEpisodeInfo={"episodeNumbers": [2]})

        def read(options, library):
            config._write_state(self.profile, {"schema": 1, "options": {**options, "library_path": str(library)}})
            status, body = self.request()
            self.assertEqual(status, 200)
            return [item.text for item in ET.fromstring(body).findall("channel/item/guid")]

        with patch.object(rss_bridge, "_download", return_value=feed("First - 02 (720p)", "Second - 02 (720p)")) as fetch, \
             patch.object(rss_bridge, "series_api", side_effect=lambda *_: nullcontext(sonarr)):
            for options in (self.options, {"rss_url": "https://example.com/feed"}):
                source = rss_bridge.source_for(options)
                self.url = urlsplit(rss_bridge.ensure(self.profile, 18982, "private-key", source))
                self.assertEqual(read(options, first), ["release-1"])
                self.assertEqual(read(options, second), ["release-2"])
                self.assertEqual(read(options, self.profile / "Missing"), ["anibase-no-matches"])
            self.assertEqual(fetch.call_count, 2)

    def test_library_switch_during_fetch_discards_the_response(self):
        def change_library(_url):
            config._write_state(self.profile, {"schema": 1, "options": {
                **self.options, "library_path": str(self.profile / "Other"),
            }})
            return feed("Example - 02 (720p)")

        with patch.object(rss_bridge, "_download", side_effect=change_library):
            self.assertEqual(self.request()[0], 404)
            self.assertEqual(self.request()[0], 200)

    def test_rate_limit_blocks_immediate_retry(self):
        response = Mock(status_code=429, headers={"Retry-After": "1800"})
        with patch.object(rss_bridge, "safe_provider_get") as get:
            get.return_value.__enter__.return_value = response
            for _ in range(2):
                self.assertEqual(self.request()[0], 503)
            get.assert_called_once()
            self.assertEqual(get.call_args.kwargs["max_redirects"], 0)
            self.assertEqual(rss_bridge.last_issue(self.profile, self.options), "rate_limited")

    def test_feed_failure_is_scoped_and_clears_after_success_without_extra_requests(self):
        with patch.object(rss_bridge, "_download", side_effect=[OSError("private"), feed("PSYREN - 10 (720p)")]) as fetch:
            self.assertIsNone(rss_bridge.last_issue(self.profile, self.options))
            self.assertEqual(self.request()[0], 503)
            self.assertEqual(rss_bridge.last_issue(self.profile, self.options), "unavailable")
            self.assertIsNone(rss_bridge.last_issue(self.profile, {"rss_url": self.source.url}))
            self.assertIsNone(rss_bridge.last_issue(self.profile / "other", self.options))
            self.assertEqual(self.request()[0], 503)
            fetch.assert_called_once()
            rss_bridge._server.retry = 0
            self.assertEqual(self.request()[0], 200)
            self.assertIsNone(rss_bridge.last_issue(self.profile, self.options))
            self.assertEqual(fetch.call_count, 2)

    def test_sonarr_failure_is_visible_until_a_successful_cached_feed_check(self):
        library = self.profile / "Library"
        library.mkdir()
        options = {**self.options, "library_path": str(library)}
        config._write_state(self.profile, {"schema": 1, "options": options})
        subscriptions._save(self.profile, [dict(
            phase="active", series_id=1, tvdb_id=1, season=1, title="Example",
            keys=["anilist:1"], path=str(library / "Example"), since="2026-12-01T00:00:00+00:00",
        )])
        timeout = SonarrDiagnosticError("sonarr_setup_timeout")
        with patch.object(rss_bridge, "_download", return_value=feed("Example - 02 (720p)")) as fetch, \
             patch.object(rss_bridge, "series_api", side_effect=[timeout, nullcontext(lambda *_: [])]):
            status, body = self.request()
            self.assertEqual(status, 503)
            self.assertNotIn(str(timeout).encode(), body)
            self.assertEqual(rss_bridge.last_issue(self.profile, options), "matching_failed")
            self.assertIsNone(rss_bridge.last_issue(self.profile, {**options, "library_path": str(self.profile)}))
            self.assertEqual(self.request("?invalid=1")[0], 404)
            self.assertEqual(rss_bridge.last_issue(self.profile, options), "matching_failed")
            self.assertEqual(self.request()[0], 200)
            self.assertIsNone(rss_bridge.last_issue(self.profile, options))
            fetch.assert_called_once_with(self.source.url)

    def test_upgrade_existing_preset_once(self):
        config._write_state(self.profile, {"schema": 1, "options": self.options, "configured": True,
                                          "release_profile_revision": config.RELEASE_PROFILE_REVISION})
        with patch.object(config, "_RESUME_ATTEMPTED", False), patch.dict(config._STATE, state="idle"), \
                patch.object(config, "request_setup") as setup:
            config.resume_pending_setup(self.profile)
            config.resume_pending_setup(self.profile)
            setup.assert_called_once_with(self.options)

    def test_upgrade_existing_custom_source_once_and_keep_its_url(self):
        options = {"rss_url": "https://example.com/custom.xml"}
        config._write_state(self.profile, {"schema": 1, "options": options, "configured": True,
                                          "release_profile_revision": config.RELEASE_PROFILE_REVISION})
        with patch.object(config, "_RESUME_ATTEMPTED", False), patch.dict(config._STATE, state="idle"), \
             patch.object(config, "request_setup") as setup:
            config.resume_pending_setup(self.profile)
            config.resume_pending_setup(self.profile)
            setup.assert_called_once_with(options)
