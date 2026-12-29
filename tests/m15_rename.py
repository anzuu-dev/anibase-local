"""Batch A experiment for promoting a completed torrent after verified renames."""

from dataclasses import dataclass
from pathlib import PurePosixPath
import re


def hold_add(content_type, body):
    """Divert Sonarr's lab client Add request before qBittorrent admits it."""
    if "multipart/form-data" in content_type:
        pattern = rb'(name="category"\r\n(?:[^\r\n]+\r\n)*\r\n)m15-ready(?=\r\n)'
    elif "application/x-www-form-urlencoded" in content_type:
        pattern = rb"((?:^|&)category=)m15-ready(?=&|$)"
    else:
        raise ValueError("Unsupported Add request")
    rewritten, count = re.subn(pattern, rb"\g<1>m15-hold", body)
    if count != 1:
        raise ValueError("Expected exactly one ready category")
    return rewritten


@dataclass(frozen=True)
class Rename:
    original: str
    destination: str
    size: int


def reconcile(cmd, info_hash, rules, inventory, *, folder=None, operation_limit=None):
    """Resume an immutable plan keyed by infohash, with the category as the gate.

    cmd accepts a qBittorrent API path and optional form fields and returns JSON
    for reads. Repeated calls handle asynchronous rename acknowledgements.
    """
    torrent, = cmd(f"torrents/info?hashes={info_hash}")
    if torrent["category"] not in ("m15-hold", "m15-ready"):
        raise ValueError("Unexpected category")
    if torrent["progress"] != 1:
        return False

    entries = cmd(f"torrents/files?hash={info_hash}")
    files = {entry["name"]: entry for entry in entries}
    if len(files) != len(entries):
        raise ValueError("Duplicate paths")
    folder_pending = False
    title_pending = False
    if folder:
        old_folder, new_folder = folder
        if (old_folder.casefold() == new_folder.casefold()
                or any(not p or p in (".", "..") or p.endswith((" ", "."))
                       or any(c in p for c in '<>:"/\\|?*') for p in folder)):
            raise ValueError("Invalid folder rename")
        if not all(p.startswith(old_folder + "/") for p in inventory):
            raise ValueError("Inventory does not share the expected folder")
        prefixes = {p.split("/", 1)[0] for p in files}
        if prefixes == {new_folder}:
            files = {old_folder + p[len(new_folder):]: f for p, f in files.items()}
        elif prefixes == {old_folder}:
            folder_pending = True
        else:
            raise ValueError("Unexpected torrent folder")
        if torrent["name"] not in (old_folder, new_folder):
            raise ValueError("Unexpected torrent title")
        title_pending = torrent["name"] == old_folder
    permitted = set(inventory)
    sources = {rule.original for rule in rules}
    if not rules or len(sources) != len(rules) or not sources <= permitted:
        raise ValueError("Invalid rename plan")
    destinations = {rule.destination.casefold() for rule in rules}
    if len(destinations) != len(rules) or destinations & {p.casefold() for p in permitted}:
        raise ValueError("Conflicting destinations")
    pending = []
    for rule in rules:
        original = PurePosixPath(rule.original)
        destination = PurePosixPath(rule.destination)
        if (original.is_absolute() or destination.is_absolute()
                or ".." in original.parts or ".." in destination.parts
                or original.parent != destination.parent
                or original.name == destination.name):
            raise ValueError("Expected a rename in the same directory")
        for part in destination.parts:
            if any(c in part for c in '<>:"\\|?*') or part.endswith((" ", ".")):
                raise ValueError("Invalid destination")
        if (rule.original in files) == (rule.destination in files):
            raise ValueError("Missing source or conflicting destination")
        path = rule.original if rule.original in files else rule.destination
        permitted.add(rule.destination)
        if files[path]["size"] != rule.size or files[path]["progress"] != 1:
            return False
        if path == rule.original:
            pending.append(rule)
    if files.keys() - permitted or set(inventory) - sources - files.keys():
        raise ValueError("Unexpected torrent payload")
    if any(f["progress"] != 1 for f in files.values()):
        return False
    if torrent["category"] == "m15-ready":
        if pending or folder_pending or title_pending:
            raise ValueError("Ready torrent no longer matches its plan")
        return True
    if pending:
        # The next pass must observe the new names before promotion.
        for rule in pending[:operation_limit]:
            cmd("torrents/renameFile", {
                "hash": info_hash, "oldPath": rule.original, "newPath": rule.destination,
            })
        return False
    if folder_pending:
        cmd("torrents/renameFolder", {
            "hash": info_hash, "oldPath": old_folder, "newPath": new_folder,
        })
        return False
    if title_pending:
        cmd("torrents/rename", {"hash": info_hash, "name": new_folder})
        return False
    cmd("torrents/setCategory", {"hashes": info_hash, "category": "m15-ready"})
    return False
