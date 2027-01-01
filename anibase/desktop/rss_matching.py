"""Normalize unambiguous single releases from the opt-in SubsPlease presets."""

import base64
import re
from collections import defaultdict
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs
from xml.etree import ElementTree as ET

from anibase.desktop.subscription_matching import season_qualified, split_cour, title_key
from anibase.desktop.subscriptions import SubscriptionError, _future, _owned, _season_flags
from anibase.integrations.sonarr import _records

MAX_BYTES = 1024 * 1024
_SIZE = "{https://subsplease.org/rss}size"
_RELEASE = re.compile(
    r"\[SubsPlease\] (.{1,240}) - (\d{1,5})(v[1-9]\d?)?( \((720|1080)p\) \[[A-Fa-f0-9]{8}\]\.mkv)"
)
_HASH = re.compile(r"urn:btih:([A-Z2-7]{32}|[A-F0-9]{40})", re.I)


def _info_hash(item):
    link = item.findtext("link", "")
    guid = item.findtext("guid", "")
    size = item.findtext(_SIZE, "")
    if (not link.startswith("magnet:?") or len(link) > 8192 or not 0 < len(guid) <= 256
            or not re.fullmatch(r"\d{1,6}(?:\.\d+)? [MGT]iB", size)):
        return None
    date = publication_date(item)
    return magnet_hash(link) if date else None


def publication_date(item):
    try:
        date = parsedate_to_datetime(item.findtext("pubDate", ""))
    except (ValueError, OverflowError):
        return None
    return date if date.tzinfo is not None else None


def magnet_hash(link, *, preset=True):
    if not link.startswith("magnet:?") or len(link) > 8192 or any(ord(char) < 32 for char in link):
        return None
    try:
        fields = parse_qs(link[8:], max_num_fields=80, keep_blank_values=True)
    except ValueError:
        return None
    if len(fields.get("xt", [])) != 1 or (preset and fields.keys() - {"xt", "dn", "xl", "tr"}):
        return None
    match = _HASH.fullmatch(fields["xt"][0])
    if not match:
        return None
    value = match[1].upper()
    return base64.b32decode(value) if len(value) == 32 else bytes.fromhex(value)


def read_rss_items(xml):
    if len(xml) > MAX_BYTES or b"\0" in xml or b"<!DOCTYPE" in xml.upper():
        raise ValueError("Invalid RSS document.")
    root = ET.fromstring(xml.decode("utf-8-sig"))
    items = root.findall("channel/item")
    if root.tag != "rss" or not 0 < len(items) <= 200:
        raise ValueError("Unexpected RSS format.")
    return items


def read_items(xml):
    valid = [(item, digest) for item in read_rss_items(xml) if (digest := _info_hash(item))]
    if not valid:
        raise ValueError("No valid RSS entries.")
    return valid


def _catalog(call, links):
    by_series = defaultdict(list)
    for link in links:
        if link["phase"] == "active" and link.get("series_id"):
            by_series[link["series_id"]].append(link)
    aliases = defaultdict(set)
    active = {}
    if by_series:
        for series in _records(call("series")):
            sid = series["id"]
            aliases[title_key(series["title"])].add((sid, None))
            for alias in series.get("alternateTitles") or []:
                season = alias.get("seasonNumber")
                if season != 0:
                    scope = season if isinstance(season, int) and season > 0 else None
                    aliases[title_key(alias.get("title"))].add((sid, scope))
            for link in by_series[sid]:
                try:
                    _owned(series, link)
                except SubscriptionError:
                    continue
                season = link["season"]
                names = link.get("aliases", [])
                if not isinstance(names, list):
                    continue
                for title in names:
                    aliases[title_key(title)].add((sid, season if season_qualified(title) else None))
                if series.get("monitored") and _season_flags(series).get(season):
                    try:
                        since = datetime.fromisoformat(link.get("since", ""))
                    except (ValueError, TypeError):
                        continue
                    if since.tzinfo is None:
                        continue
                    if (sid, season) not in active or since < active[sid, season][1]:
                        active[sid, season] = (series, since)
    return aliases, active


def eligible_release(row, since, published):
    return (row.get("monitored") is True and not row.get("hasFile")
            and _future(row, since) and (published is None or published >= since))


def _resolve(matches, number, rows):
    seasons = {season for _, season in matches if season is not None}
    if len(seasons) > 1:
        return None
    candidates = []
    for row in rows:
        season, episode = row["seasonNumber"], row["episodeNumber"]
        if season <= 0 or episode <= 0:
            continue
        if seasons:
            if season in seasons and episode == number:
                candidates.append(row)
        elif row.get("absoluteEpisodeNumber") == number:
            candidates.append(row)
    return candidates[0] if len(candidates) == 1 else None


class ReleaseMatcher:
    """Use the same current catalog and numbering rules for RSS and import retries."""

    def __init__(self, call, links, resolution):
        self.call = call
        self.aliases, self.active = _catalog(call, links)
        self.eligible = {sid for sid, _ in self.active}
        self.episodes = {}
        self.resolution = resolution

    def resolve(self, original, *, published=None):
        match = _RELEASE.fullmatch(original)
        if not match or split_cour(match[1]) or not int(match[2]):
            return None
        if self.resolution and match[5] != self.resolution:
            return None
        key = title_key(match[1])
        hits = self.aliases.get(key, set())
        ids = {sid for sid, _ in hits}
        if not key or len(ids) != 1 or not ids <= self.eligible:
            return None
        sid = ids.pop()
        if sid not in self.episodes:
            self.episodes[sid] = _records(self.call("episode", query={"seriesId": sid}))
        row = _resolve(hits, int(match[2]), self.episodes[sid])
        if not row or row.get("seriesId") != sid or (sid, row["seasonNumber"]) not in self.active:
            return None
        season, episode = row["seasonNumber"], row["episodeNumber"]
        series, since = self.active[sid, season]
        if not eligible_release(row, since, published):
            return None
        title = f"[SubsPlease] {series['title']} S{season:02}E{episode:02}{match[3] or ''}{match[4]}"
        # Sonarr's own parser must independently agree on exactly one episode.
        parsed = self.call("parse", query={"title": title})
        found = parsed.get("episodes") or []
        if ((parsed.get("series") or {}).get("id") != sid or len(found) != 1
                or found[0].get("id") != row["id"]):
            return None
        return title, row, match[5]


def _releases(items, links, call, resolution):
    matcher = ReleaseMatcher(call, links, resolution)
    seen = set()
    for item, info_hash in items:
        guid = item.findtext("guid")
        if guid in seen or info_hash in seen:
            continue
        result = matcher.resolve(item.findtext("title", ""), published=publication_date(item))
        if result:
            title, row, quality = result
            identity = (row["seriesId"], row["seasonNumber"], row["episodeNumber"], quality)
            if identity not in seen:
                seen.update((identity, guid, info_hash))
                yield title, item, info_hash.hex(), row


def render(items, links, call, *, resolution=None, matches=None):
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    ET.SubElement(channel, "title").text = "AniBase"
    for title, source, info_hash, row in _releases(items, links, call, resolution):
        if matches is not None:
            matches[info_hash] = {
                "original": source.findtext("title"), "canonical": title,
                "series": row["seriesId"], "episode": row["id"],
            }
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = title
        for name in ("link", "guid", "pubDate", _SIZE):
            ET.SubElement(item, name).text = source.findtext(name)
    if channel.find("item") is None:
        # Torrent RSS detection requires a sample including a size, even before
        # the first subscription. Never expose a real unmatched download.
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = "AniBase RSS - No matching releases"
        ET.SubElement(item, "link").text = "https://anibase.invalid/no-matches"
        ET.SubElement(item, "guid").text = "anibase-no-matches"
        for name in ("pubDate", _SIZE):
            ET.SubElement(item, name).text = items[0][0].findtext(name)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
