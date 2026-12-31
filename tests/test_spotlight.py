import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import requests
from anibase import constants as _constants
from anibase import db as _db
from anibase.utils import safe_cache_name
from anibase.web import create_app


class SpotlightSearchApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)
        self.library_dir = os.path.join(self.tmp_dir.name, "library")
        self.movies_dir = os.path.join(self.tmp_dir.name, "movies")
        os.makedirs(os.path.join(self.library_dir, "Frieren"), exist_ok=True)
        os.makedirs(self.movies_dir, exist_ok=True)
        self.db_path = os.path.join(self.tmp_dir.name, "library.db")
        self.settings_path = os.path.join(self.tmp_dir.name, "settings.json")

        self._orig_constants = {
            "USER_DATA_DIR": _constants.USER_DATA_DIR,
            "DB_PATH": _constants.DB_PATH,
            "SETTINGS_FILE": _constants.SETTINGS_FILE,
            "ANIME_PATHS": list(_constants.ANIME_PATHS),
            "MOVIE_PATH": _constants.MOVIE_PATH,
            "METADATA_CACHE": _constants.METADATA_CACHE,
        }
        _constants.USER_DATA_DIR = self.tmp_dir.name
        _constants.DB_PATH = self.db_path
        _constants.SETTINGS_FILE = self.settings_path
        _constants.ANIME_PATHS = [self.library_dir]
        _constants.MOVIE_PATH = self.movies_dir
        _constants.METADATA_CACHE = os.path.join(self.tmp_dir.name, "metadata")
        _db.init_db()

        self.req_patcher = patch("requests.get", side_effect=requests.RequestException("No network in tests"))
        self.req_patcher.start()
        self.setup_patcher = patch("anibase.web.helpers.is_setup_complete", return_value=True)
        self.setup_patcher.start()
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()

    def tearDown(self):
        self.setup_patcher.stop()
        self.req_patcher.stop()
        for key, value in self._orig_constants.items():
            setattr(_constants, key, value)

    def test_spotlight_empty_query_returns_library_and_actions(self):
        response = self.client.get("/api/search/spotlight")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data.get("ok"))
        self.assertIn("results", data)
        self.assertIn("anime", data["results"])
        self.assertIn("movies", data["results"])
        self.assertIn("actions", data["results"])
        self.assertGreaterEqual(len(data["results"]["actions"]), 4)

    def test_spotlight_action_query_filtering(self):
        response = self.client.get("/api/search/spotlight?q=settings")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        actions = data["results"]["actions"]
        self.assertTrue(any("Settings" in a["title"] for a in actions))

    def test_spotlight_limit_parameter_is_respected(self):
        response = self.client.get("/api/search/spotlight?limit=2")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertLessEqual(len(data["results"]["anime"]), 2)

    def test_spotlight_nonexistent_query(self):
        response = self.client.get("/api/search/spotlight?q=zzxyqwe_not_found_123")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(len(data["results"]["anime"]), 0)
        self.assertEqual(len(data["results"]["movies"]), 0)

    def test_spotlight_preserves_japanese_substrings_aliases_and_tie_order(self):
        entries = [
            ("Alpha", "旅の魔法", ["Northern Light"]),
            ("Beta", "旅の魔法", ["Northern Light"]),
            ("Gamma", "魔法の旅", ["Light"]),
            ("Zeta", "別の物語", ["魔法"]),
        ]
        for name, title, aliases in entries:
            Path(_constants.METADATA_CACHE, safe_cache_name(name) + ".json").write_text(
                json.dumps({"title": title, "synonyms": aliases, "genres": []}), encoding="utf-8"
            )
        with _db.db_connection() as conn:
            conn.executemany(
                "INSERT INTO anime_library (name, episodes, status) VALUES (?, 12, 'FINISHED')",
                [(name,) for name, _, _ in reversed(entries)],
            )

        with patch("anibase.web.helpers.load_watch_status", return_value={}):
            for query, expected in (
                ("魔法", [("Gamma", 100), ("Alpha", 50), ("Beta", 50), ("Zeta", 0)]),
                ("の魔", [("Alpha", 50), ("Beta", 50)]),
                ("THERN LIGHT", [("Alpha", 0), ("Beta", 0)]),
            ):
                with self.subTest(query=query):
                    response = self.client.get("/api/search/spotlight", query_string={"q": query})
                    anime = response.get_json()["results"]["anime"]
                    self.assertEqual([(item["name"], item["relevance"]) for item in anime], expected)

    def test_spotlight_observes_replaced_and_removed_metadata(self):
        name = "Local folder"
        path = Path(_constants.METADATA_CACHE, safe_cache_name(name) + ".json")
        with _db.db_connection() as conn:
            conn.execute("INSERT INTO anime_library (name, episodes) VALUES (?, 12)", (name,))

        def search(query):
            return self.client.get("/api/search/spotlight", query_string={"q": query}).json["results"]["anime"]

        path.write_text(json.dumps({"title": "A long title", "synonyms": ["Night"]}), encoding="utf-8")
        self.assertEqual(search("Night")[0]["title"], "A long title")
        replacement = path.with_suffix(".tmp")
        replacement.write_text(json.dumps({"title": "A long title", "synonyms": ["Light"]}), encoding="utf-8")
        replacement.replace(path)
        self.assertEqual(search("Night"), [])
        self.assertEqual(search("Light")[0]["name"], name)
        path.unlink()
        self.assertEqual(search("Light"), [])
        self.assertEqual(search("Local folder")[0]["title"], name)

    def test_spotlight_templates_and_assets_integrated(self):
        import os
        from scripts.build_arch_linux import REQUIRED_ASSETS
        project_root = os.path.dirname(os.path.dirname(__file__))

        self.assertTrue(os.path.exists(os.path.join(project_root, "templates", "_spotlight.html")))
        self.assertTrue(os.path.exists(os.path.join(project_root, "static", "css/spotlight.css")))
        self.assertTrue(os.path.exists(os.path.join(project_root, "static", "js/spotlight.js")))

        self.assertIn("templates/_spotlight.html", REQUIRED_ASSETS)
        self.assertIn("static/css/spotlight.css", REQUIRED_ASSETS)
        self.assertIn("static/js/spotlight.js", REQUIRED_ASSETS)

        # Check base.html renders spotlight
        resp = self.client.get("/")
        html = resp.get_data(as_text=True)
        self.assertIn('id="spotlightOverlay"', html)
        self.assertIn('spotlight.css', html)
        self.assertIn('spotlight.js', html)


if __name__ == "__main__":
    unittest.main()

