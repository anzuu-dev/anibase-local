"""Check that the Neko + Maru artwork works offline across AniBase surfaces."""

import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from anibase.web import create_app


ROOT = Path(__file__).resolve().parents[1]
KIT = "/static/assets/AniBase-Neko-Maru"


class BrandingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.app.testing = True

    def test_brand_and_icons_in_rendered_pages(self):
        with self.app.test_request_context("/"):
            for page in ("base", "setup", "setup_loading", "project-overview", "anime", "player"):
                with self.subTest(page=page):
                    template = self.app.jinja_env.get_template(f"{page}.html")
                    html = template.render(settings={}, player_shortcuts={})
                    self.assertIn(f"{KIT}/Web/favicon.svg", html)
                    self.assertIn(f"{KIT}/Web/apple-touch-icon.png", html)
                    self.assertIn("/static/manifest.json", html)
                    logo = f"{KIT}/Logo/horizontal/anibase-horizontal-white.svg"
                    self.assertEqual(html.count(logo), 0 if page in ("anime", "player") else 1)
                    if page == "project-overview":
                        self.assertIn(f"{KIT}/Logo/wordmark/anibase-wordmark-white.svg", html)
                        self.assertIn(f"{KIT}/LOGO-LICENSE.txt", html)

    def test_manifest_uses_installed_png_sizes(self):
        client = self.app.test_client()
        with client.get("/static/manifest.json") as response:
            icons = response.get_json()["icons"]
        self.assertEqual(
            {(icon["purpose"], icon["sizes"]) for icon in icons},
            {(purpose, size) for purpose in ("any", "maskable") for size in ("192x192", "512x512")},
        )
        for icon in icons:
            with client.get(icon["src"]) as response:
                self.assertEqual(response.mimetype, "image/png")
                width, height = struct.unpack(">II", response.data[16:24])
                self.assertEqual(icon["sizes"], f"{width}x{height}")

    def test_desktop_and_web_use_the_same_neko_icon(self):
        import tray_ui

        assets = ROOT / KIT.lstrip("/")
        with self.app.test_client().get("/favicon.ico") as response:
            self.assertEqual(response.data, (assets / "Windows/AniBase-cobalt.ico").read_bytes())
        with patch.object(tray_ui, "RESOURCE_DIR", str(ROOT)):
            self.assertEqual(Path(tray_ui._get_tray_png_icon_path()), assets / "Linux/cobalt/anibase-512.png")

    def test_linux_notification_uses_bundled_png(self):
        from anibase.desktop import updater

        expected = ROOT / KIT.lstrip("/") / "Linux/cobalt/anibase-512.png"
        with patch.object(updater.os, "name", "posix"), \
             patch.object(updater.shutil, "which", return_value="/usr/bin/notify-send"), \
             patch.object(updater.subprocess, "run") as run, \
             patch.object(updater.threading, "Thread") as thread:
            updater.send_desktop_notification("AniBase", "Ready")
            thread.call_args.kwargs["target"]()
            self.assertIn(f"--icon={expected}", run.call_args.args[0])
