"""Filter selected torrent RSS releases through Sonarr's episode parser."""

import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import format_datetime
from xml.etree import ElementTree as ET

from anibase.desktop.rss_matching import _catalog, eligible_release, magnet_hash, publication_date, read_rss_items
from anibase.integrations.sonarr import _records
from anibase.utils import validate_external_provider_url

_MIN_SIZE = 2 * 1024 * 1024  # Sonarr's Torrent RSS parser detection threshold.
_MAX_SIZE = 2**63
_SIZE = re.compile(r"(\d{1,12}(?:\.\d{1,6})?)\s*([KMGT]i?B|bytes?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Release:
    title: str
    guid: str
    url: str
    size: int
    published: datetime
    digest: bytes | None
    seeders: str


def _size_bytes(value):
    value = value.strip()
    if value.isascii() and value.isdecimal() and len(value) <= 19:
        return int(value)
    match = _SIZE.fullmatch(value)
    if not match:
        return 0
    unit = match[2].lower()
    if unit.startswith("byte"):
        return int(float(match[1]))
    return int(float(match[1]) * (1024 ** ("kmgt".index(unit[0]) + 1)))


def _release(item):
    title = item.findtext("title", "").strip()
    published = publication_date(item)
    if (not 0 < len(title) <= 512 or any(ord(char) < 32 for char in title) or published is None):
        return None
    enclosure = item.find("enclosure")
    url = (enclosure.get("url", "").strip() if enclosure is not None else "") or item.findtext("link", "").strip()
    digest = magnet_hash(url, preset=False)
    if digest is None and (not url.startswith(("http://", "https://")) or len(url) > 4096
                           or "\\" in url or any(char.isspace() for char in url)
                           or not validate_external_provider_url(url, resolve_dns=False)[0]):
        return None
    guid = item.findtext("guid", "").strip() or (digest.hex() if digest else url)
    if len(guid) > 4096 or any(ord(char) < 32 for char in guid):
        return None
    description = item.findtext("description", "")
    sizes = [enclosure.get("length", "") if enclosure is not None else ""]
    sizes.extend(node.text or "" for node in item if node.tag.rsplit("}", 1)[-1].lower() == "size")
    if described := re.search(r"(?i)\bsize\s*:\s*" + _SIZE.pattern, description):
        sizes.append(described[1] + described[2])
    size = next((size for value in sizes if _MIN_SIZE <= (size := _size_bytes(value)) < _MAX_SIZE), 0)
    if not size:
        return None
    seeders = next((node.text or "" for node in item if node.tag.rsplit("}", 1)[-1].lower() == "seeders"), "")
    if not seeders and (count := re.search(r"(?i)\bseeders\s*:\s*([0-9]{1,9})\b", description)):
        seeders = count[1]
    seeders = seeders.strip()
    return Release(title, guid, url, size, published, digest,
                   seeders if re.fullmatch(r"[0-9]{1,9}", seeders) else "")


def read_items(xml):
    releases = [release for item in read_rss_items(xml) if (release := _release(item))]
    if not releases:
        raise ValueError("Custom RSS needs a dated torrent item with a download link and size.")
    return releases


def _single_episode(parsed):
    if not isinstance(parsed, dict):
        return None
    info, series, episodes = (parsed.get(name) for name in ("parsedEpisodeInfo", "series", "episodes"))
    if not isinstance(info, dict) or not isinstance(series, dict) or not isinstance(episodes, list) or len(episodes) != 1:
        return None
    if any(info.get(name) for name in ("fullSeason", "isMultiSeason", "isPartialSeason", "isSeasonExtra", "isSplitEpisode")):
        return None
    for key in ("episodeNumbers", "absoluteEpisodeNumbers", "specialAbsoluteEpisodeNumbers"):
        numbers = info.get(key) or []
        if not isinstance(numbers, list) or len(numbers) > 1:
            return None
    episode = episodes[0]
    if (not isinstance(episode, dict) or type(series.get("id")) is not int
            or series["id"] != episode.get("seriesId") or type(episode.get("id")) is not int):
        return None
    return episode


def _matching_releases(releases, links, call):
    _, active = _catalog(call, links)
    if not active:
        return
    earliest = min(since for _, since in active.values())
    parsed_titles = {}
    seen = set()
    episodes = {}
    for release in releases:
        key = release.digest or release.url
        if release.published < earliest or key in seen or release.guid in seen:
            continue
        if release.title not in parsed_titles:
            parsed_titles[release.title] = _single_episode(call("parse", query={"title": release.title}))
        parsed = parsed_titles[release.title]
        if not parsed:
            continue
        sid, season = parsed.get("seriesId"), parsed.get("seasonNumber")
        if type(season) is not int or season <= 0 or (sid, season) not in active:
            continue
        if (sid, season) not in episodes:
            episodes[sid, season] = {row.get("id"): row for row in _records(call("episode", query={
                "seriesId": sid, "seasonNumber": season,
            })) if row.get("seriesId") == sid and row.get("seasonNumber") == season}
        row = episodes[sid, season].get(parsed["id"])
        if (row and type(row.get("episodeNumber")) is int and row["episodeNumber"] > 0
                and eligible_release(row, active[sid, season][1], release.published)):
            seen.update((key, release.guid))
            yield release


def render(releases, links, call):
    root = ET.Element("rss", version="2.0")
    channel = ET.SubElement(root, "channel")
    ET.SubElement(channel, "title").text = "AniBase Custom RSS"
    matches = list(_matching_releases(releases, links, call))
    if not matches:
        matches.append(Release("AniBase RSS - No matching releases", "anibase-no-matches",
                               "https://anibase.invalid/no-matches", _MIN_SIZE, releases[0].published, None, ""))
    for release in matches:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = release.title
        ET.SubElement(item, "link").text = release.url
        ET.SubElement(item, "guid", isPermaLink="false").text = release.guid
        ET.SubElement(item, "pubDate").text = format_datetime(release.published)
        ET.SubElement(item, "enclosure", url=release.url, length=str(release.size), type="application/x-bittorrent")
        if release.seeders:
            ET.SubElement(item, "description").text = f"Seeders: {release.seeders}"
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
