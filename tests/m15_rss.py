"""Batch A lab only. Replay local RSS metadata with inert magnet identifiers."""
import hashlib
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import xml.etree.ElementTree as ET

from tests.test_m15_mapping import canonical_title, resolve


def sample_xml(releases):
    """Reconstruct the recorded titles with synthetic metadata for offline runs."""
    root = ET.Element("rss")
    channel = ET.SubElement(root, "channel")
    for index, title in enumerate(releases):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = title
        ET.SubElement(item, "guid").text = f"input-{index}"
        ET.SubElement(item, "pubDate").text = "Mon, 21 Dec 2026 06:31:42 GMT"
        ET.SubElement(item, "{https://subsplease.org/rss}size").text = "1.25 GiB"
    return ET.tostring(root)


def replay_feed(xml, catalog, *, normalize=True):
    """Build a closed 1080p test feed. Never forward upstream links."""
    channel = ET.Element("channel")
    ET.SubElement(channel, "title").text = "M15 RSS replay"
    seen = set()
    for item in ET.fromstring(xml).findall("./channel/item"):
        release = item.findtext("title", "")
        match = re.fullmatch(
            r"\[SubsPlease\] (.+) - (\d+) \(1080p\) \[[0-9A-F]{8}\]\.mkv", release
        )
        guid = item.findtext("guid")
        date = item.findtext("pubDate")
        size = item.findtext("{https://subsplease.org/rss}size")
        if not (match and date and guid and size) or guid in seen:
            continue
        if normalize:
            hit = resolve(match[1], int(match[2]), catalog)
            if not hit:
                continue
            tvdb, season, episode = hit
            show = next(s for s in catalog if s["id"] == tvdb)
            release = canonical_title(show, season, episode, release)
        seen.add(guid)
        token = hashlib.sha256(("m15-test:" + guid).encode()).hexdigest()[:40]
        output = ET.SubElement(channel, "item")
        ET.SubElement(output, "title").text = release
        ET.SubElement(output, "guid", isPermaLink="false").text = token
        ET.SubElement(output, "link").text = "magnet:?xt=urn:btih:" + token
        ET.SubElement(output, "pubDate").text = date
        ET.SubElement(output, "{https://subsplease.org/rss}size").text = size
    root = ET.Element("rss", version="2.0")
    root.append(channel)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def replay_server(xml, catalog, *, normalize=True, port=0):
    payload = replay_feed(xml, catalog, normalize=normalize)

    class ReplayHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/replay":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/rss+xml")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return ThreadingHTTPServer(("127.0.0.1", port), ReplayHandler)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, nargs="?")
    parser.add_argument("--raw", action="store_true", help="Keep original 1080p titles")
    args = parser.parse_args()
    data = json.loads(Path(__file__).with_name("m15_mapping.json").read_text("utf-8"))
    xml = args.snapshot.read_bytes() if args.snapshot else sample_xml(data["releases"])
    with replay_server(xml, data["catalog"], normalize=not args.raw, port=18383) as server:
        server.serve_forever()
