"""Regression tests for the Batch A import gate."""
import unittest

from tests.m15_rename import Rename, hold_add, reconcile


class FakeClient:
    def __init__(self):
        self.category = "m15-hold"
        self.name = "Folder"
        self.progress = 1
        self.paths = {"Folder/raw.mkv": 12, "Folder/raw.en.srt": 2, "Folder/readme.txt": 1}
        self.writes = []

    def __call__(self, endpoint, form=None):
        if endpoint.startswith("torrents/info?"):
            return [{"progress": self.progress, "category": self.category, "name": self.name}]
        if endpoint.startswith("torrents/files?"):
            return [{"name": p, "size": n, "progress": 1} for p, n in self.paths.items()]
        self.writes.append(endpoint)
        if endpoint == "torrents/renameFile":
            self.paths[form["newPath"]] = self.paths.pop(form["oldPath"])
        elif endpoint == "torrents/renameFolder":
            old, new = form["oldPath"], form["newPath"]
            self.paths = {new + p[len(old):]: n for p, n in self.paths.items()}
        elif endpoint == "torrents/rename":
            self.name = form["name"]
        elif endpoint == "torrents/setCategory":
            self.category = form["category"]


class BatchARenameTests(unittest.TestCase):
    def test_add_goes_to_hold_and_preserves_magnet(self):
        magnet = b"magnet%3A%3Fxt%3Durn%3Abtih%3Atest"
        form_type = "application/x-www-form-urlencoded"
        self.assertEqual(
            hold_add(form_type, b"category=m15-ready&urls=" + magnet),
            b"category=m15-hold&urls=" + magnet,
        )
        multipart = b'--abc\r\nContent-Disposition: form-data; name="category"\r\n\r\nm15-ready\r\n--abc--\r\n'
        self.assertEqual(
            hold_add("multipart/form-data; boundary=abc", multipart),
            multipart.replace(b"m15-ready", b"m15-hold"),
        )
        with self.assertRaises(ValueError):
            hold_add(form_type, b"category=other")

    def setUp(self):
        self.client = FakeClient()
        self.inventory = tuple(self.client.paths)
        self.plan = [
            Rename("Folder/raw.mkv", "Folder/Show S02E12.mkv", 12),
            Rename("Folder/raw.en.srt", "Folder/Show S02E12.en.srt", 2),
        ]

    def tick(self, **kwargs):
        return reconcile(self.client, "fixture-hash", self.plan, self.inventory, **kwargs)

    def test_restart_reconciles_partial_rename_before_promotion(self):
        self.assertFalse(self.tick(operation_limit=1))
        self.assertEqual(self.client.category, "m15-hold")
        self.assertFalse(self.tick())
        self.assertEqual(self.client.category, "m15-hold")
        self.assertFalse(self.tick())
        self.assertTrue(self.tick())
        self.assertEqual(self.client.writes, [
            "torrents/renameFile", "torrents/renameFile", "torrents/setCategory",
        ])

    def test_incomplete_or_unexpected_payload_stays_held(self):
        self.client.progress = 0.5
        self.assertFalse(self.tick())
        self.client.progress = 1
        self.client.paths["Folder/other.mkv"] = 12
        with self.assertRaisesRegex(ValueError, "Unexpected"):
            self.tick()
        self.assertEqual(self.client.category, "m15-hold")
        self.assertEqual(self.client.writes, [])

    def test_both_source_and_destination_stay_held(self):
        self.client.paths["Folder/Show S02E12.mkv"] = 12
        with self.assertRaisesRegex(ValueError, "conflicting destination"):
            self.tick()
        self.assertEqual(self.client.writes, [])

    def test_multifile_folder_requires_its_own_verification_pass(self):
        folder = ("Folder", "Show S02E12")
        self.assertFalse(self.tick(folder=folder))
        self.assertFalse(self.tick(folder=folder))
        self.assertEqual(self.client.category, "m15-hold")
        self.assertFalse(self.tick(folder=folder))
        self.assertFalse(self.tick(folder=folder))
        self.assertTrue(self.tick(folder=folder))
        self.assertEqual(self.client.writes[-3:], [
            "torrents/renameFolder", "torrents/rename", "torrents/setCategory",
        ])
        self.assertIn("Show S02E12/readme.txt", self.client.paths)
