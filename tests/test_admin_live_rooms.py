"""The admin view counts only people who are really playing (issue #372)."""
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.store import ArcadeStore

ROOT = Path(__file__).resolve().parents[1]
MINUTE_MS = 60 * 1000


class LiveRoomPayloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in (
            ("store", ArcadeStore(Path(tmp.name) / "arcade.json")),
            ("rooms", {}),
            ("subscribers", {}),
        ):
            patcher = patch.object(app_mod, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _room(self, minutes_ago, connected=True, test_room=False):
        status, made = app_mod.handle_action({
            "type": "create_room", "gameId": "great-minds", "clientId": "host",
            "joinAsPlayer": True, "name": "Maya", "testRoom": test_room,
        })
        self.assertEqual(status, 200)
        room = app_mod.rooms[made["code"]]
        room["updatedAt"] = int(time.time() * 1000) - minutes_ago * MINUTE_MS
        room["players"][0]["connected"] = connected
        return made["code"]

    def test_only_real_connected_recent_rooms_are_active(self):
        expected = {
            self._room(1): (True, False),
            self._room(120): (False, False),  # a forgotten tab: connected, and nothing happens
            self._room(1, connected=False): (False, False),
            self._room(1, test_room=True): (False, True),
        }
        payload = app_mod.build_admin_analytics_payload()
        got = {r["code"]: (r["activeNow"], r["isTest"]) for r in payload["liveRooms"]}
        self.assertEqual(got, expected)
        game = next(g for g in payload["games"] if g["id"] == "great-minds")
        self.assertEqual((game["liveRooms"], game["livePlayers"]), (1, 1))


class LiveRoomPanelTests(unittest.TestCase):
    def test_time_filter_and_folds(self):
        script = r"""
        const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
        const room = (code, phase, playerCount, connectedCount, idleSeconds, extra = {}) => ({
          code, phase, playerCount, connectedCount, idleSeconds, gameTitle: "Game", gameIcon: "", round: 1,
          sseCount: 1, maxPlayers: 40, isTest: false, activeNow: false, ...extra,
        });
        const overview = {
          health: { activePlayers: 99, activeRooms: 99 }, games: [],
          liveRooms: [
            room("PLAY", "writing", 4, 3, 60, { activeNow: true }),
            room("LOBB", "lobby", 2, 2, 60, { activeNow: true }),
            room("HALF", "writing", 5, 0, 1500),
            room("HOUR", "finished", 6, 0, 3000),
            room("IDLE", "lobby", 1, 1, 7560),
            room("TEST", "writing", 3, 3, 60, { isTest: true }),
            room("GONE", "scored", 0, 0, 60),
          ],
        };
        const container = {}, clicks = {}, toggles = {};
        const context = vm.createContext({
          window: { location: { pathname: "/admin", hash: "", search: "" } },
          document: {
            getElementById: (id) => (id === "admin-analytics-root" ? container : null),
            querySelectorAll: (sel) => {
              if (sel === "[data-room-window]") return ["now", "30m", "1h"].map((key) => ({
                dataset: { roomWindow: key }, addEventListener: (_, fn) => { clicks[key] = fn; } }));
              if (sel === "[data-version-ids]") return ["rooms-idle"].map((key) => ({
                open: true, dataset: { versionIds: key }, addEventListener: (_, fn) => { toggles[key] = fn; } }));
              return [];
            },
          },
          URLSearchParams, setInterval: () => 1, clearInterval: () => {},
          fetch: async (url) => ({ ok: true, status: 200, json: async () =>
            (url === "/api/analytics/config" ? { authenticated: true } : overview) }),
        });
        vm.runInContext(fs.readFileSync("public/admin.js", "utf8"), context);
        const admin = context.window.ChaiAdmin;
        admin.setActiveTab("analytics", { silent: true });
        admin.mountFullView();
        const codes = (html) => [...html.matchAll(/admin-room-code">(\w+)</g)].map((m) => m[1]);
        const parts = () => {
          const html = container.innerHTML;
          const [main, ...folds] = html.slice(html.indexOf("<h2>Rooms</h2>")).split("<details");
          return { html, main: codes(main), idle: codes(folds[0]), other: codes(folds[1]) };
        };
        (async () => {
          for (let i = 0; i < 5; i++) await new Promise(setImmediate);
          let p = parts();
          assert.match(p.html, /Live Right Now<\/div>\s*<div class="admin-kpi-val">5 /);
          assert.match(p.html, /Last 30 min: 11 · Last hour: 17/);
          assert.match(p.html, /● 1 game in progress/);
          assert.deepEqual(p.main, ["PLAY", "LOBB"]);
          assert.deepEqual(p.idle, ["HALF", "HOUR", "IDLE"]);
          assert.deepEqual(p.other, ["TEST", "GONE"]);
          assert.match(p.html, /3 idle rooms open/);
          assert.match(p.html, /2 test or empty rooms/);

          toggles["rooms-idle"]();
          clicks["30m"]();
          assert.deepEqual(parts().main, ["PLAY", "LOBB", "HALF"]);
          clicks["1h"]();
          p = parts();
          assert.deepEqual(p.main, ["PLAY", "LOBB", "HALF", "HOUR"]);
          assert.deepEqual(p.idle, ["IDLE"]);
          assert.match(p.html, /1 idle room open/);
          assert.match(p.html, /data-room-window="1h" aria-pressed="true"/);
          assert.match(p.html, /data-version-ids="rooms-idle" open/);
        })().catch((e) => { console.error(e); process.exit(1); });
        """
        done = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
