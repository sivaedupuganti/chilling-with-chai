"""The admin view counts only people who are really playing (issue #372)."""
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.room_persistence import RoomSnapshotStore
from server.store import ArcadeStore

ROOT = Path(__file__).resolve().parents[1]
MINUTE_MS = 60 * 1000


class LiveRoomPayloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, value in (
            ("store", ArcadeStore(Path(tmp.name) / "arcade.json")),
            ("room_snapshots", RoomSnapshotStore(Path(tmp.name) / "rooms")),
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

    def _row(self, code):
        return next((r for r in app_mod.build_admin_analytics_payload()["liveRooms"] if r["code"] == code), None)

    def _act(self, kind, code, client, **more):
        self.assertEqual(app_mod.handle_action({"type": kind, "code": code, "clientId": client, **more})[0], 200)

    def test_room_that_everybody_left_stays_for_an_hour(self):
        code = self._room(0)
        self._act("join_room", code, "p1", name="Leo")
        self._act("leave_room", code, "p1")
        row = self._row(code)
        self.assertEqual((row["playerCount"], len(row["leftSecondsAgo"])), (1, 1))

        # Somebody who comes back has not left.
        self._act("join_room", code, "p1", name="Leo")
        self.assertEqual(self._row(code)["leftSecondsAgo"], [])

        self._act("leave_room", code, "p1")
        self._act("leave_room", code, "host")
        self.assertNotIn(code, app_mod.rooms)
        row = self._row(code)
        self.assertEqual((row["phase"], row["playerCount"], len(row["leftSecondsAgo"])), ("closed", 0, 2))
        self.assertFalse(row["activeNow"])
        saved = app_mod.room_snapshots._closed_path.read_text(encoding="utf-8")
        for private in ("Maya", "Leo", "host", "p1"):
            self.assertNotIn(f'"{private}"', saved)

        later = time.time() + 3601
        with patch.object(app_mod.time, "time", return_value=later):
            self.assertIsNone(self._row(code))

    def test_closed_test_room_is_not_remembered(self):
        code = self._room(0, test_room=True)
        self._act("leave_room", code, "host")
        self.assertIsNone(self._row(code))

    def test_room_nobody_reopened_after_a_release_is_still_listed(self):
        recent, old = self._room(20), self._room(90)
        app_mod.room_snapshots.flush_dirty(app_mod.rooms, force_all=True)
        app_mod.rooms.clear()
        row = self._row(recent)
        self.assertEqual((row["playerCount"], row["connectedCount"], row["activeNow"]), (1, 0, False))
        self.assertIsNone(self._row(old))
        self.assertEqual(app_mod.rooms, {})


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
            room("GONE", "scored", 0, 0, 120, { leftSecondsAgo: [120, 1700, 3000] }),
            room("SHUT", "closed", 0, 0, 2000, { leftSecondsAgo: [2000, 2100] }),
            room("OLDT", "scored", 0, 0, 5000, { isTest: true }),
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
          assert.match(p.html, /Last 30 min: 13 · Last hour: 22/);
          assert.match(p.html, /● 1 game in progress/);
          assert.deepEqual(p.main, ["PLAY", "LOBB"]);
          assert.deepEqual(p.idle, ["GONE", "HALF", "SHUT", "HOUR", "IDLE"]);
          assert.deepEqual(p.other, ["TEST"]);
          assert.match(p.html, /5 other rooms not active now/);
          assert.match(p.html, /1 test room in this time, 2 in all/);

          toggles["rooms-idle"]();
          clicks["30m"]();
          assert.deepEqual(parts().main, ["PLAY", "LOBB", "GONE", "HALF"]);
          assert.match(container.innerHTML, /\(0 connected · 2 left\)/);
          clicks["1h"]();
          p = parts();
          assert.deepEqual(p.main, ["PLAY", "LOBB", "GONE", "HALF", "SHUT", "HOUR"]);
          assert.deepEqual(p.idle, ["IDLE"]);
          assert.match(p.html, /1 other room idle for longer/);
          assert.match(p.html, /data-room-window="1h" aria-pressed="true"/);
          assert.match(p.html, /data-version-ids="rooms-idle" open/);
        })().catch((e) => { console.error(e); process.exit(1); });
        """
        done = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
