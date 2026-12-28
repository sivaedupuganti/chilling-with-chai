"""Unit and in-process handler tests for Technical SEO, Open Graph, robots.txt, and sitemap.xml."""

import io
import json
import re
import struct
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import server.app as app_mod
from server.store import store

PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"


class TestSeoAndOpenGraph(unittest.TestCase):
    def _get(self, path: str, headers=None):
        h = app_mod.GreatMindsHandler.__new__(app_mod.GreatMindsHandler)
        h.path = path
        h.headers = {"Host": "chillinwithchai.fun", "User-Agent": "Mozilla/5.0 TestAgent"}
        if headers:
            h.headers.update(headers)
        h.client_address = ("127.0.0.1", 12345)
        h._status = None
        h._resp_headers = {}
        h.wfile = io.BytesIO()
        h.rfile = io.BytesIO(b"")
        h.send_response = lambda code: setattr(h, "_status", code)
        h.send_header = lambda k, v: h._resp_headers.__setitem__(k, v)
        h.end_headers = lambda: None
        h.send_error = lambda code, msg="": setattr(h, "_status", code)
        h.do_GET()
        return h._status, h._resp_headers, h.wfile.getvalue()

    def test_static_og_card_png_valid_1200x630(self):
        og_path = PUBLIC_DIR / "og-card.png"
        self.assertTrue(og_path.is_file(), "public/og-card.png must exist")
        data = og_path.read_bytes()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(data[12:16], b"IHDR")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (1200, 630))

        status, headers, body = self._get("/og-card.png")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "image/png")
        self.assertEqual(body, data)

    def test_manifest_and_favicon_served(self):
        status, headers, body = self._get("/manifest.json")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "application/json; charset=utf-8")
        manifest = json.loads(body.decode("utf-8"))
        self.assertEqual(manifest.get("short_name"), "Chilling with Chai")
        self.assertEqual(manifest.get("start_url"), "/")
        self.assertTrue(any(i.get("src") == "/og-card.png" for i in manifest.get("icons", [])))

        f_status, f_headers, f_body = self._get("/favicon.svg")
        self.assertEqual(f_status, 200)
        self.assertEqual(f_headers.get("Content-Type"), "image/svg+xml; charset=utf-8")
        self.assertIn(b"<svg", f_body)

    def test_index_html_default_seo_and_json_ld(self):
        status, headers, raw = self._get("/")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "text/html; charset=utf-8")
        text = raw.decode("utf-8")

        self.assertIn('name="description"', text)
        self.assertIn('rel="canonical" href="https://chillinwithchai.fun/"', text)
        self.assertIn('property="og:title"', text)
        self.assertIn('property="og:description"', text)
        self.assertIn('property="og:image" content="https://chillinwithchai.fun/og-card.png?v=3"', text)
        self.assertIn('name="twitter:card" content="summary_large_image"', text)
        self.assertNotIn('name="robots" content="noindex', text)

        m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
        self.assertIsNotNone(m, "JSON-LD script must be present")
        ld = json.loads(m.group(1))
        types = {node.get("@type") for node in ld.get("@graph", [])}
        self.assertIn("WebApplication", types)
        self.assertIn("VideoGame", types)

    def test_robots_txt(self):
        status, headers, raw = self._get("/robots.txt")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "text/plain; charset=utf-8")
        text = raw.decode("utf-8")
        self.assertIn("User-agent: *", text)
        self.assertIn("Disallow: /admin", text)
        self.assertIn("Disallow: /studio", text)
        self.assertIn("Disallow: /room/", text)
        self.assertIn("Disallow: /api/", text)
        self.assertIn("Sitemap: https://chillinwithchai.fun/sitemap.xml", text)

    def test_sitemap_xml(self):
        status, headers, raw = self._get("/sitemap.xml")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "application/xml; charset=utf-8")
        root = ET.fromstring(raw.decode("utf-8"))
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [el.text for el in root.findall("sm:url/sm:loc", ns)]

        self.assertIn("https://chillinwithchai.fun/", locs)
        public_ids = [g["id"] for g in store.list_public_games()]
        self.assertGreaterEqual(len(public_ids), 8)
        canonical_paths = {
            "english-codenames": "/games/code-rush",
            "telugu-codenames": "/games/telugu-code-rush",
        }
        for gid in public_ids:
            path = canonical_paths.get(gid, f"/game/{gid}")
            self.assertIn(f"https://chillinwithchai.fun{path}", locs)

        # Private/ephemeral routes must never appear in sitemap
        for loc in locs:
            self.assertNotIn("/admin", loc)
            self.assertNotIn("/studio", loc)
            self.assertNotIn("/room/", loc)

    def test_dynamic_og_injection_for_active_room_query_and_path(self):
        st, created = app_mod.handle_action(
            {
                "type": "create_room",
                "clientId": "seo-host-1",
                "gameId": "great-minds",
                "joinAsPlayer": True,
                "name": "SecretHostName",
            }
        )
        self.assertEqual(st, 200)
        code = created["code"]
        try:
            # 1. Query param /?room=CODE
            status, _headers, raw = self._get(f"/?room={code}")
            self.assertEqual(status, 200)
            html_out = raw.decode("utf-8")
            self.assertIn(f"Join Think Alike (Room {code}) — Chilling with Chai", html_out)
            self.assertIn("Join our family game of Think Alike on Chilling with Chai", html_out)
            self.assertIn(f'property="og:url" content="https://chillinwithchai.fun/?room={code}"', html_out)
            self.assertIn('<meta name="robots" content="noindex, nofollow" />', html_out)
            # Privacy check: never leak player names into OG metadata
            self.assertNotIn("SecretHostName", html_out)

            # 2. Path /room/CODE
            status2, _headers2, raw2 = self._get(f"/room/{code}")
            self.assertEqual(status2, 200)
            html_out2 = raw2.decode("utf-8")
            self.assertIn(f"Join Think Alike (Room {code}) — Chilling with Chai", html_out2)
            self.assertIn(f'property="og:url" content="https://chillinwithchai.fun/room/{code}"', html_out2)
            self.assertIn('<meta name="robots" content="noindex, nofollow" />', html_out2)
        finally:
            with app_mod.state_lock:
                app_mod.rooms.pop(code, None)

    def test_dynamic_og_injection_for_unknown_room_and_game_page(self):
        # Unknown/expired room still renders clean fallback card
        status, _headers, raw = self._get("/?room=ZZZZ")
        self.assertEqual(status, 200)
        html_out = raw.decode("utf-8")
        self.assertIn("Join Room ZZZZ — Chilling with Chai", html_out)
        self.assertIn('<meta name="robots" content="noindex, nofollow" />', html_out)

        # Public game page renders game-specific OG & remains indexable
        g_status, _g_headers, g_raw = self._get("/game/great-minds")
        self.assertEqual(g_status, 200)
        g_html = g_raw.decode("utf-8")
        self.assertIn('property="og:title" content="Think Alike — Chilling with Chai"', g_html)
        self.assertIn('property="og:url" content="https://chillinwithchai.fun/game/great-minds"', g_html)
        self.assertNotIn('name="robots" content="noindex', g_html)

    def test_room_code_sanitization_prevents_html_injection(self):
        status, _headers, raw = self._get('/?room=AB%22%3E%3Cscript%3E')
        self.assertEqual(status, 200)
        html_out = raw.decode("utf-8")
        self.assertNotIn("<script>alert", html_out)
        self.assertNotIn('AB"><script>', html_out)
        self.assertIn("Join Room ABSCRI — Chilling with Chai", html_out)


if __name__ == "__main__":
    unittest.main()
