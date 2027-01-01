"""Identity foundation uses isolated databases and temporary directories."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from anibase import db, library_folders, library_identity, scanner
from anibase.web import create_app
from tests.test_data_sync_b3 import _IsolatedScannerBase


class IdentityTests(unittest.TestCase):
    def test_upgrade_preserves_legacy_rows_and_supports_multiple_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            database = str(Path(temp) / 'library.db')
            db.init_db(database)
            with db.db_connection(database) as conn:
                conn.execute("DROP TABLE library_files")
                conn.execute("DROP TABLE library_sources")
                conn.execute("DROP TABLE library_series")
                conn.execute("PRAGMA user_version = 3")
                conn.execute("INSERT INTO anime_library (name, episodes) VALUES ('86', 2)")
                conn.execute("INSERT INTO watch_history (history_key, episode, updated_at, last_seconds) "
                             "VALUES ('86', '01.mkv', '2027-01-01', 42)")
            db.init_db(database)
            with db.db_connection(database) as conn:
                first = library_identity.create_series(conn, '86')
                second = library_identity.create_series(conn, '86')
                self.assertNotEqual(first, second)
                library_identity.add_source(conn, first, temp, 'Action/86')
                library_identity.add_source(conn, first, temp, 'Archive/86')
                with self.assertRaises(sqlite3.IntegrityError):
                    library_identity.add_source(conn, second, temp, 'Action/86')
            db.init_db(database)
            with db.db_connection(database) as conn:
                self.assertEqual(conn.execute('SELECT name, episodes FROM anime_library').fetchall(), [('86', 2)])
                self.assertEqual(conn.execute("SELECT last_seconds FROM watch_history WHERE history_key = '86'")
                                 .fetchone()[0], 42)
                self.assertEqual(conn.execute('SELECT count(*) FROM library_sources WHERE series_id = ?', (first,)).fetchone()[0], 2)
                self.assertEqual(conn.execute('SELECT count(*) FROM library_series').fetchone()[0], 2)

    def test_rejects_paths_outside_root_and_unknown_series(self):
        with tempfile.TemporaryDirectory() as temp:
            database = str(Path(temp) / 'library.db')
            db.init_db(database)
            with db.db_connection(database) as conn:
                series = library_identity.create_series(conn, 'Example')
                for invalid in ('../outside', '/absolute', 'a/../outside', 'C:/outside', 'a\\b', 'a\x00b'):
                    with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                        library_identity.add_source(conn, series, temp, invalid)
                with self.assertRaises(ValueError):
                    library_identity.add_source(conn, 'missing', temp, 'Anime')


class IndexedLibraryTests(_IsolatedScannerBase):
    def test_scan_lists_mixed_files_and_versions_and_streams_by_id(self):
        root = Path(self.library_a)
        for filename in (
            'Downloads/[Group] Dandadan - 01 [720p].mkv',
            'Downloads/[Group] Dandadan - 01 [1080p].mkv',
            'Downloads/86 - 07.mkv',
            'Downloads/01.mkv',
            'Action/Shared [anilist-101]/Season 01/01.mkv',
            'Archive/Shared [anilist-101]/Season 01/02.mkv',
            'Action/Namesake/01.mkv',
            'Archive/Namesake/01.mkv',
        ):
            path = root / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(filename.encode())

        self.assertTrue(scanner.sync_all_library(enrich_metadata=False)['ok'])
        self.assertFalse(library_folders.safe_to_delete(str(root / 'Downloads')))
        with db.db_connection() as conn:
            shared = conn.execute("SELECT id FROM library_series WHERE anilist_id = 101").fetchall()
            self.assertEqual(len(shared), 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM library_sources WHERE series_id = ?",
                                          shared[0]).fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT count(*) FROM library_series WHERE title = 'Namesake'").fetchone()[0], 2)
            series = conn.execute("SELECT id FROM library_series WHERE title = 'Dandadan'").fetchone()[0]
            file_id = conn.execute("SELECT id FROM library_files WHERE relative_path LIKE '%720p%'").fetchone()[0]
            self.assertEqual(conn.execute("SELECT relative_path FROM library_files WHERE source_id IS NULL").fetchall(),
                             [('Downloads/01.mkv',)])

        with patch('anibase.web.helpers.is_setup_complete', return_value=True):
            client = create_app().test_client()
            listing = client.get('/library/sources')
            self.assertEqual(listing.status_code, 200)
            self.assertIn(b'Unmatched Files', listing.data)
            detail = client.get(f'/library/series/{series}')
            self.assertEqual(detail.status_code, 200)
            self.assertEqual(detail.data.count(b'<strong>Episode 1</strong>'), 1)
            self.assertIn(b'720p', detail.data)
            self.assertIn(b'1080p', detail.data)
            self.assertEqual(client.get(f'/library/file/{file_id}').status_code, 200)
            url = f'/library/file/{file_id}/stream'
            with client.get(url, headers={'Range': 'bytes=0-8'}) as response:
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.data, b'Downloads')
            self.assertEqual(client.get('/library/file/unindexed/stream').status_code, 404)
            (root / 'Downloads/[Group] Dandadan - 01 [720p].mkv').unlink()
            (root / 'Downloads/86 - 07.mkv').unlink()
            with client.get(url) as response:
                self.assertEqual(response.status_code, 404)
            self.assertTrue(scanner.sync_all_library(enrich_metadata=False)['ok'])
            with db.db_connection() as conn:
                self.assertEqual(conn.execute("SELECT id FROM library_series WHERE title = 'Dandadan'").fetchone()[0], series)
                self.assertEqual(conn.execute("""
                    SELECT COUNT(*) FROM library_files f JOIN library_sources s ON f.source_id = s.id
                    WHERE s.series_id = ? AND f.available = 1
                """, (series,)).fetchone()[0], 1)
                self.assertEqual(conn.execute("SELECT available FROM library_files WHERE id = ?",
                                              (file_id,)).fetchone()[0], 0)
            with patch("anibase.settings.get_action_token", return_value="fixture"):
                denied = client.post("/api/anime/delete", json={"anime_name": "Downloads"},
                                     headers={"X-Action-Token": "fixture"})
            self.assertEqual(denied.status_code, 409)
            self.assertTrue((root / 'Downloads/01.mkv').is_file())
