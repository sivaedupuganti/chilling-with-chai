"""Unit and handler tests for server-rendered SEO game & occasion landing pages (Issue #28)."""

import io
import json
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET

import server.app as app_mod
from server.seo_pages import (
    GAME_LANDING_PAGES,
    OCCASION_PAGES,
    list_seo_sitemap_paths,
    render_game_landing_page,
    render_occasion_landing_page,
    render_seo_landing_page,
)


REQUIRED_GAME_SLUGS = [
    "great-minds",
    "code-rush",
    "telugu-code-rush",
    "shooting-stars",
    "melody-maestro",
    "trivia-showdown",
    "flag-quest",
    "quick-bluff",
    "most-likely-to",
    "mind-dial",
    "hidden-artist",
]

REQUIRED_OCCASION_PATHS = [
    "/holiday-party-games",
    "/family-game-night",
    "/indian-family-party-games",
    "/sankranti-games",
]


class TestSeoLandingPages(unittest.TestCase):
    def _get(self, path: str, headers=None):
        h = app_mod.GreatMindsHandler.__new__(app_mod.GreatMindsHandler)
        h.path = path
        h.headers = {"Host": "chillinwithchai.fun", "User-Agent": "Googlebot/2.1"}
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

    def test_all_required_game_landing_pages_render_full_seo_html(self):
        for slug in REQUIRED_GAME_SLUGS:
            with self.subTest(slug=slug):
                status, headers, raw = self._get(f"/games/{slug}")
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("Content-Type"), "text/html; charset=utf-8")
                text = raw.decode("utf-8")

                # Semantic H1, rules, FAQ, CTA, canonical, meta tags
                self.assertIn("<main>", text)
                self.assertIn("<h1>", text)
                self.assertIn("How to Play &amp; Rules", text)
                self.assertIn("Frequently Asked Questions", text)
                self.assertIn("Start Free Room Now", text)
                self.assertIn(f'rel="canonical" href="https://chillinwithchai.fun/games/{slug}"', text)
                self.assertIn('name="description"', text)
                self.assertIn('property="og:title"', text)
                self.assertIn('property="og:description"', text)
                self.assertIn('name="twitter:card" content="summary_large_image"', text)
                self.assertNotIn('name="robots" content="noindex', text)

                # Dark mode CSS support
                self.assertIn('html[data-theme="dark"]', text)
                self.assertIn('<header class="topbar">', text)
                self.assertNotIn(">Dark Mode<", text)

                # Valid JSON-LD with FAQPage + VideoGame
                m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
                self.assertIsNotNone(m)
                ld = json.loads(m.group(1))
                types = {node.get("@type") for node in ld.get("@graph", [])}
                self.assertIn("FAQPage", types)
                self.assertIn("VideoGame", types)

                # Footer cross-links occasion hubs
                for occ_path in REQUIRED_OCCASION_PATHS:
                    self.assertIn(f'href="{occ_path}"', text)

                # Game ID wired to CTA button
                gid = GAME_LANDING_PAGES[slug]["gameId"]
                self.assertIn(f'data-start-game="{gid}"', text)

    def test_game_slug_aliases_resolve_to_canonical_url(self):
        for alias, canonical in (("starshot", "shooting-stars"), ("melody-movie-maestro", "melody-maestro")):
            status, _headers, raw = self._get(f"/games/{alias}")
            self.assertEqual(status, 200)
            text = raw.decode("utf-8")
            self.assertIn(f'rel="canonical" href="https://chillinwithchai.fun/games/{canonical}"', text)

    def test_old_code_rush_landing_urls_permanently_redirect_with_campaign_query(self):
        query = "utm_source=family%20chat&utm_campaign=sankranti&tag=a&tag=b"
        for game_id, slug, title in (
            ("english-codenames", "code-rush", "Code Rush"),
            ("telugu-codenames", "telugu-code-rush", "Telugu Code Rush"),
        ):
            with self.subTest(game_id=game_id):
                status, headers, raw = self._get(f"/games/{game_id}/?{query}")
                self.assertEqual(status, 301)
                self.assertEqual(headers["Location"], f"/games/{slug}?{query}")
                self.assertEqual(raw, b"")

                status, _, raw = self._get(headers["Location"])
                self.assertEqual(status, 200)
                self.assertIn(f'<meta property="og:title" content="Play {title}', raw.decode())
                self.assertIn(f'data-start-game="{game_id}"', raw.decode())
                self.assertIn("One-word clues. Race to find your team’s words.", raw.decode())
                self.assertNotIn("Codenames", raw.decode())

                # The arcade's launch route still uses the original game ID.
                status, _, raw = self._get(f"/game/{game_id}")
                self.assertEqual(status, 200)
                self.assertIn(f'rel="canonical" href="https://chillinwithchai.fun/games/{slug}"', raw.decode())

    def test_all_occasion_hub_pages_render_full_seo_html(self):
        for path in REQUIRED_OCCASION_PATHS:
            with self.subTest(path=path):
                status, headers, raw = self._get(path)
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("Content-Type"), "text/html; charset=utf-8")
                text = raw.decode("utf-8")

                self.assertIn("<main>", text)
                self.assertIn("<h1>", text)
                self.assertIn("Start Free Room Now", text)
                self.assertIn(f'rel="canonical" href="https://chillinwithchai.fun{path}"', text)
                self.assertIn('html[data-theme="dark"]', text)
                self.assertNotIn('name="robots" content="noindex', text)

                m = re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S)
                self.assertIsNotNone(m)
                ld = json.loads(m.group(1))
                types = {node.get("@type") for node in ld.get("@graph", [])}
                self.assertIn("FAQPage", types)
                self.assertIn("CollectionPage", types)

    def test_holiday_page_leads_with_hidden_artist_and_holiday_games(self):
        landing = render_occasion_landing_page("holiday-party-games")
        starts = re.findall(r'data-start-game="([^"]+)"', landing)
        # The hero launches the first game, which also has its own card.
        self.assertEqual(starts[:4], ["hidden-artist", "hidden-artist", "quick-bluff", "trivia-showdown"])
        self.assertNotIn("countdown", landing)

    def test_sankranti_page_lists_supported_games_and_hosting_guide(self):
        landing = render_occasion_landing_page("sankranti-games")
        self.assertEqual(set(re.findall(r'data-start-game="([^"]+)"', landing)), {
            "great-minds", "quick-bluff", "trivia-showdown",
        })
        self.assertIn('data-theme-pack="sankranti"', landing)
        self.assertIn("How to Host for 10 to 40 People", landing)
        self.assertIn("QR code", landing)
        indian_family = render_occasion_landing_page("indian-family-party-games")
        self.assertIn('<a href="/sankranti-games">Sankranti Games for Families</a>', indian_family.split("</main>")[0])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_landing_and_arcade_share_first_touch_and_visit_count(self):
        _, _, growth = self._get("/growth.js")
        _, _, app = self._get("/app.js")
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const { landing, growth, app, path, gameId, startsRoom } = JSON.parse(fs.readFileSync(0));
            const requests = [];
            const storage = () => {
              const items = new Map();
              return { getItem: key => items.get(key), setItem: (key, value) => items.set(key, value) };
            };
            const sessionStorage = storage();
            const localStorage = storage();
            const noop = () => {};
            let click;

            function loadPage(url, referrer, html) {
              const { pathname, search, hostname } = new URL("https://chillinwithchai.fun" + url);
              const location = { pathname, search, hostname };
              const cta = {
                addEventListener: (_, listener) => { click = listener; },
                getAttribute: () => html.match(/data-start-game="([^"]+)"/)[1],
                setAttribute: noop,
              };
              const document = {
                body: { dataset: {
                  landingGameId: html.match(/data-landing-game-id="([^"]*)"/)?.[1],
                  themePack: html.match(/data-theme-pack="([^"]*)"/)?.[1],
                } },
                referrer,
                getElementById: () => null,
                querySelectorAll: selector => selector === "[data-start-game]" ? [cta] : [],
                addEventListener: noop,
              };
              const context = vm.createContext({
                document, location, sessionStorage, localStorage, URL, URLSearchParams,
                fetch: async (endpoint, options) => {
                  requests.push([location.pathname, endpoint, JSON.parse(options.body)]);
                  return { ok: true, json: async () => ({ code: "ROOM" }) };
                },
                crypto: { randomUUID: () => "host" },
                addEventListener: noop, setInterval: noop, applyTheme: noop,
                getPreferredTheme: noop, state: {}, loadSession: () => ({ clientId: "host" }),
                saveSession: noop, soundFX: { setMuted: noop }, onVisibilityChange: noop,
                checkStream: noop, connectionLost: noop, startTimerLoop: noop,
                // Arcade analytics runs before its first API read, so pause the rest of init.
                apiFetch: () => new Promise(() => {}),
              });
              vm.runInContext("window = globalThis", context);
              return context;
            }

            const tags = "?utm_source=t&utm_medium=cpc&utm_campaign=x";
            const attribution = { utmSource: "t", utmMedium: "cpc", utmCampaign: "x", referrerHost: "example.org" };
            const page = loadPage(path + tags, "https://www.example.org/private/path", landing);
            for (const [, src, code] of landing.matchAll(/<script(?: src="([^"]+)")?>([\s\S]*?)<\/script>/g)) {
              vm.runInContext(src === "/growth.js" ? growth : code, page);
            }
            const expectedLandingPath = path.startsWith("/games/") ? `/game/${path.split("/")[2]}` : path;
            const expectedTz = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
            const clientCtx = { landingPath: expectedLandingPath, language: "", timeZone: expectedTz, viewMode: "" };
            const expected = [[path, "/api/track", { event: "visit", gameId, visitorId: "host", attribution, ...clientCtx }]];
            assert.deepEqual(requests, expected);
            if (startsRoom) {
              click({ preventDefault: noop });
              expected.push([path, "/api/action", {
                type: "create_room",
                gameId: landing.match(/data-start-game="([^"]+)"/)[1],
                clientId: "host",
                ...(path === "/sankranti-games" ? { themePack: "sankranti" } : {}),
                attribution,
                fromDaily: false,
                ...clientCtx,
              }]);
              assert.deepEqual(requests, expected);
            }

            const arcade = loadPage((startsRoom ? "/room/ROOM" : "/") + "?utm_source=second",
                                    "https://chillinwithchai.fun" + path, "");
            vm.runInContext(growth + "\n" + app, arcade);
            assert.deepEqual(requests, expected);
            assert.deepEqual(JSON.parse(vm.runInContext("JSON.stringify(getAttribution())", arcade)), attribution);
        """
        for path, game_id, starts_room in (
            ("/holiday-party-games", "", True),
            ("/games/shooting-stars", "starshot", True),
            ("/games/code-rush", "english-codenames", True),
            ("/games/telugu-code-rush", "telugu-codenames", True),
            ("/family-game-night", "", False),
            ("/sankranti-games", "", True),
        ):
            with self.subTest(path=path):
                status, _, landing = self._get(path + "?utm_source=t&utm_medium=cpc&utm_campaign=x")
                self.assertEqual(status, 200)
                inputs = {
                    "landing": landing.decode(),
                    "growth": growth.decode(),
                    "app": app.decode(),
                    "path": path,
                    "gameId": game_id,
                    "startsRoom": starts_room,
                }
                result = subprocess.run(
                    ["node", "-e", harness],
                    input=json.dumps(inputs),
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unknown_game_slug_returns_404(self):
        status, _headers, _raw = self._get("/games/does-not-exist")
        self.assertEqual(status, 404)

    def test_xss_safety_in_unknown_slug_and_json_ld(self):
        status, _headers, _raw = self._get('/games/%3Cscript%3Ealert(1)%3C/script%3E')
        self.assertEqual(status, 404)

        self.assertIsNone(render_game_landing_page("<script>alert(1)</script>"))
        self.assertIsNone(render_occasion_landing_page("holiday-party-games<script>"))
        self.assertIsNone(render_seo_landing_page("/games/bad/nested"))

    def test_sitemap_includes_all_seo_landing_pages(self):
        status, _headers, raw = self._get("/sitemap.xml")
        self.assertEqual(status, 200)
        root = ET.fromstring(raw.decode("utf-8"))
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = {el.text for el in root.findall("sm:url/sm:loc", ns)}

        for slug in REQUIRED_GAME_SLUGS:
            self.assertIn(f"https://chillinwithchai.fun/games/{slug}", locs)
        for former_slug in ("english-codenames", "telugu-codenames"):
            self.assertNotIn(f"https://chillinwithchai.fun/games/{former_slug}", locs)
            self.assertNotIn(f"https://chillinwithchai.fun/game/{former_slug}", locs)
        for path in REQUIRED_OCCASION_PATHS:
            self.assertIn(f"https://chillinwithchai.fun{path}", locs)
        for path, _cf, _pr in list_seo_sitemap_paths():
            self.assertIn(f"https://chillinwithchai.fun{path}", locs)

    def test_daily_cta_consumes_daily_origin_flag_without_double_counting_and_no_syntax_warning(self):
        # Verify server/seo_pages.py compiles cleanly with SyntaxWarning promoted to error.
        import py_compile
        import warnings
        from pathlib import Path

        seo_path = Path(__file__).resolve().parent.parent / "server" / "seo_pages.py"
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", SyntaxWarning)
            py_compile.compile(str(seo_path), doraise=True)
        self.assertEqual([w for w in caught if issubclass(w.category, SyntaxWarning)], [])

        if not shutil.which("node"):
            return
        status, _, landing = self._get("/daily")
        self.assertEqual(status, 200)
        growth = (Path(__file__).resolve().parent.parent / "public" / "growth.js").read_text(encoding="utf-8")
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const { landing, growth } = JSON.parse(fs.readFileSync(0));
            const items = new Map([["chai_from_daily_v1", "1"]]);
            const sessionStorage = {
              getItem: (k) => items.get(k) ?? null,
              setItem: (k, v) => items.set(k, String(v)),
              removeItem: (k) => items.delete(k),
            };
            const localMap = new Map();
            const localStorage = {
              getItem: (k) => localMap.get(k) ?? null,
              setItem: (k, v) => localMap.set(k, String(v)),
            };
            const actions = [];
            let click;
            const cta = {
              addEventListener: (_, fn) => { click = fn; },
              getAttribute: () => "starshot",
              setAttribute: () => {},
              removeAttribute: () => {},
            };
            const context = vm.createContext({
              URL, URLSearchParams, sessionStorage, localStorage,
              innerWidth: 1440,
              location: { pathname: "/daily", search: "", hostname: "chillinwithchai.fun", href: "" },
              document: {
                body: { dataset: { landingGameId: "starshot" } },
                referrer: "",
                getElementById: () => null,
                querySelectorAll: (sel) => (sel === "[data-start-game]" ? [cta] : []),
              },
              crypto: { randomUUID: () => "host-daily-1" },
              fetch: async (url, opts) => {
                if (url === "/api/action") actions.push(JSON.parse(opts.body));
                return { ok: true, json: async () => ({ code: "ROOM" }) };
              },
            });
            vm.runInContext("window = globalThis", context);
            for (const [, src, code] of landing.matchAll(/<script(?: src="([^"]+)")?>([\s\S]*?)<\/script>/g)) {
              if (src && src.startsWith("/growth.js")) vm.runInContext(growth, context);
              else if (!src && code.includes("data-start-game")) vm.runInContext(code, context);
            }
            click({ preventDefault: () => {} });
            assert.equal(actions.length, 1);
            assert.equal(actions[0].fromDaily, true);
            assert.equal(actions[0].viewMode, "", "1440px desktop host must not be forced to tv viewMode");
            assert.equal(sessionStorage.getItem("chai_from_daily_v1"), null, "chai_from_daily_v1 must be cleared on /daily click");
            assert.equal(context.window.ChaiConsumeDailyOrigin(), false);
            // A second click (or clicking without playing Daily first) must send fromDaily: false
            click({ preventDefault: () => {} });
            assert.equal(actions.length, 2);
            assert.equal(actions[1].fromDaily, false, "clicking on /daily without playing must not set fromDaily");
        """
        result = subprocess.run(
            ["node", "-e", harness],
            input=json.dumps({"landing": landing.decode("utf-8"), "growth": growth}),
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_privacy_page_accurately_documents_all_insights_and_storage(self):
        status, headers, raw = self._get("/privacy")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Type"), "text/html; charset=utf-8")
        page = raw.decode("utf-8")
        for expected in (
            "What we count",
            "we do not use analytics cookies or third-party tracking scripts",
            "Daily Challenge",
            "landing page",
            "without room codes or query strings",
            "UTC day of the week and hour",
            "iOS, Android, Desktop, or TV / Host Display",
            "without saving the raw User-Agent",
            "browser language and broad time-zone region",
            "never stored per browser",
            "below 5 browsers on a day",
            "Other",
            "reconnect counts",
            "planned server handoffs",
            "for 30 days",
            "for 90 days",
            "db-ip.com",
        ):
            self.assertIn(expected.lower(), page.lower(), f"Missing privacy disclosure: {expected!r}")


if __name__ == "__main__":
    unittest.main()
