"""Unit tests for Issue #26: 1-tap lobby invites & shareable post-game winner card."""

import re
import shutil
import subprocess
import unittest

from tests.frontend import CSS, JS, PUBLIC


class TestShareCardAndInvites(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = JS
        cls.css = CSS

    def test_lobby_invite_copy_and_channels(self):
        """Lobby share block provides 1-tap WhatsApp, Copy Link, and Native Share (no SMS button per #49)."""
        self.assertIn("function buildInviteMessage(room)", self.js)
        self.assertIn("We're playing ${gameName} on Chilling with Chai!", self.js)
        self.assertIn("free, no app needed: ${joinUrl}", self.js)
        self.assertIn('https://wa.me/?text=${encodeURIComponent(inviteText)}', self.js)
        self.assertNotIn('id="btn-share-sms"', self.js)
        self.assertNotIn('sms:?&body=', self.js)
        self.assertIn('id="btn-share-whatsapp"', self.js)
        self.assertIn('id="btn-copy-link"', self.js)
        self.assertIn('id="btn-share-link"', self.js)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_shared_links_keep_their_own_first_touch_source(self):
        scripts = ("growth.js", "hub.js", "winner.js", "qr.js")
        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const handlers = {};
            const storage = new Map();
            const requests = [];
            let copied, shared;
            const clickTarget = id => ({
              addEventListener: (event, fn) => { handlers[id + ":" + event] = fn; },
              classList: { add() {} },
            });
            const playButton = Object.assign(clickTarget("play"), {
              dataset: { playGame: "great-minds" },
            });
            const context = vm.createContext({
              URL, URLSearchParams, TextEncoder,
              document: {
                getElementById: id => ({
                  ...clickTarget(id), value: { "join-name": "Guest", "join-code": "JOIN" }[id],
                }),
                querySelectorAll: query => query === "[data-play-game]" ? [playButton] : [clickTarget("copy")],
              },
              navigator: {
                clipboard: { writeText: async text => { copied = text; } },
                share: async data => { shared = data; },
              },
              sessionStorage: {
                getItem: key => storage.get(key),
                setItem: (key, value) => storage.set(key, value),
              },
              fetch: async (_, options) => { requests.push(JSON.parse(options.body)); },
              state: { serverInfo: { baseUrl: "https://chillinwithchai.fun" } },
              esc: text => text,
              setTimeout() {},
              showToast() {},
              soundFX: { init() {} },
              saveSession() {},
              sendAction: data => { requests.push(data); },
            });
            vm.runInContext("window = globalThis", context);
            vm.runInContext(fs.readFileSync(0, "utf8"), context);
            (async () => {
              context.location = new URL("https://chillinwithchai.fun/");
              const room = { code: "JOIN", gameId: "great-minds", gameTitle: "Great Minds" };
              context.bindShareLinkEvents(room);
              await handlers["copy:click"]();
              await handlers["btn-share-link:click"]();
              const whatsapp = context.renderShareLinkBlock(room).match(/href="([^"]+)"/)[1];
              const inviteUrl = context.buildJoinUrl(room.code);
              room.gamePage = "/games/great-minds";
              const recapUrl = context.buildWinnerRecapText(room).split("\n").at(-1).split(" ").at(-1);
              const invite = new URL(inviteUrl);
              const recap = new URL(recapUrl);
              assert.deepEqual([...invite.searchParams], [["room", "JOIN"], ["utm_source", "invite"]]);
              assert.deepEqual([...recap.searchParams], [["utm_source", "recap"]]);
              assert.equal(recap.pathname, "/games/great-minds");
              assert.equal(copied, inviteUrl);
              assert.equal(shared.url, inviteUrl);
              assert(new URL(whatsapp).searchParams.get("text").endsWith(inviteUrl));
              assert(context.renderQRSvg(inviteUrl, 192).startsWith("<svg"));
              context.location = invite;
              assert.equal(vm.runInContext("extractRoomCodeFromLocation()", context), "JOIN");

              for (const [url, source] of [[invite, "invite"], [recap, "recap"]]) {
                storage.clear();
                requests.length = 0;
                context.location = url;
                context.trackSessionVisit();
                context.bindArcadeEvents();
                const expected = [["visit", source]];
                if (source === "invite") {
                  await handlers["join-form:submit"]({ preventDefault() {} });
                  expected.push(["join_room", source]);
                }
                context.location = new URL("https://chillinwithchai.fun/?utm_source=second");
                context.trackSessionVisit();
                await handlers["play:click"]();
                expected.push(["create_room", source]);
                assert.deepEqual(
                  requests.map(event => [event.event || event.type, event.attribution.utmSource]),
                  expected,
                );
              }
            })().catch(error => { console.error(error); process.exitCode = 1; });
        """
        result = subprocess.run(
            ["node", "-e", harness],
            input="\n".join((PUBLIC / name).read_text(encoding="utf-8") for name in scripts),
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_lobby_share_events_track_analytics(self):
        """Lobby invite buttons wire up defensive GTM/analytics share tracking."""
        self.assertIn("function trackShareEvent(channel, context, room)", self.js)
        self.assertIn('window.ChaiTrackEvent("share_click"', self.js)
        self.assertIn("window.dataLayer.push", self.js)
        self.assertIn('event: "cwc_share_click"', self.js)
        self.assertIn('trackShareEvent("whatsapp", "lobby", room)', self.js)
        self.assertNotIn('trackShareEvent("sms", "lobby", room)', self.js)

    def test_post_game_winner_card_canvas_and_recap(self):
        """Finished view renders a vanilla HTML5 Canvas winner card and Wordle-style copyable recap."""
        self.assertIn("function getWinnerCardSummary(room)", self.js)
        self.assertIn("function buildWinnerRecapText(room)", self.js)
        self.assertIn("function drawWinnerCardCanvas(canvas, room)", self.js)
        self.assertIn('canvas.getContext("2d")', self.js)
        self.assertIn("chillinwithchai.fun", self.js)
        self.assertIn('id="winner-card-canvas"', self.js)
        self.assertIn('id="winner-recap-preview"', self.js)
        self.assertIn('id="btn-share-result"', self.js)
        self.assertIn('id="btn-copy-recap"', self.js)
        self.assertIn('id="btn-download-card"', self.js)
        # Wordle-style podium bars + medals
        for token in ("🥇", "🥈", "🥉", "🟨", "🟧", "🟪"):
            self.assertIn(token, self.js)

    def test_post_game_share_result_web_share_and_fallback(self):
        """Share Result uses Web Share API with PNG file when supported, else downloads PNG + copies recap."""
        self.assertIn("function exportWinnerCardBlob(canvas)", self.js)
        self.assertIn("navigator.canShare({ files: [file] })", self.js)
        self.assertIn("await navigator.share({ title, text: recap, files: [file] })", self.js)
        self.assertIn("const saved = await downloadCardPng();", self.js)
        self.assertIn("const copied = await copyRecapText();", self.js)
        self.assertIn('trackShareEvent("winner_card_share", "post_game", finishedRoom)', self.js)
        self.assertIn('trackShareEvent("winner_recap_copy", "post_game", finishedRoom)', self.js)
        self.assertIn('trackShareEvent("winner_card_download", "post_game", finishedRoom)', self.js)

    def test_no_external_canvas_or_share_libraries(self):
        """Zero-dependency constraint: no html2canvas or external share scripts referenced."""
        self.assertNotRegex(self.js, re.compile(r"html2canvas|dom-to-image|cdn\.jsdelivr|unpkg\.com", re.I))

    def test_styles_cover_light_and_dark_themes(self):
        """Share buttons and winner card styles exist for both light mode and dark mode."""
        for selector in (
            ".btn-whatsapp",
            ".btn-sms",
            ".winner-share-card",
            ".winner-card-canvas",
            ".winner-recap-preview",
            ".winner-share-actions",
            'html[data-theme="dark"] .btn-whatsapp',
            'html[data-theme="dark"] .btn-sms',
            'html[data-theme="dark"] .winner-share-card',
            'html[data-theme="dark"] .winner-recap-preview',
        ):
            self.assertIn(selector, self.css)


if __name__ == "__main__":
    unittest.main()
