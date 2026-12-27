"""Issue #131: count each browser once, whether it visits, hosts or joins."""

import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.store import MAX_DEVICES_PER_DAY, ArcadeStore
from tests.frontend import PUBLIC

INSTAGRAM = {"utmSource": "instagram"}


class TestUniqueUsers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "arcade.json"
        self.store = ArcadeStore(self.path)
        patcher = patch.object(app_mod, "store", self.store)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _act(self, action, client, **extra):
        return app_mod.handle_action({"type": action, "clientId": client, **extra})[1]

    def _room(self, host="browser-host", **extra):
        code = self._act("create_room", host, gameId="great-minds", **extra)["code"]
        self.addCleanup(app_mod.rooms.pop, code, None)
        return code

    def _count(self):
        return self.store.get_growth_analytics()["last30d"]["uniqueDevices"]

    def test_visiting_twice_and_then_joining_counts_once(self):
        self.store.record_device("browser-anna")
        self.store.record_device("browser-anna")
        self.assertEqual(self._count(), 1)
        code = self._room(host="browser-anna")
        self._act("join_room", "browser-anna", code=code, name="Anna")
        self.assertEqual(self._count(), 1)
        self._act("join_room", "browser-ben", code=code, name="Ben")
        self.assertEqual(self._count(), 2)

    def test_two_browsers_count_as_two(self):
        self.store.record_device("browser-anna")
        self.store.record_device("browser-ben")
        self.assertEqual(self._count(), 2)

    def test_a_host_who_plays_on_the_same_screen_counts_once(self):
        code = self._room()
        self._act("join_as_player", "browser-host", code=code, name="Host")
        self.assertEqual(self._count(), 1)

    def test_test_rooms_are_left_out(self):
        code = self._room(testRoom=True)
        self._act("join_room", "browser-qa", code=code, name="QA")
        self.assertEqual(self._count(), 0)

    def test_days_overlap_but_the_month_counts_each_browser_once(self):
        today = date(2026, 12, 27)
        for days_ago, browsers in ((40, ("old",)), (29, ("anna",)), (3, ("anna", "ben")), (0, ("ben", "carl"))):
            for name in browsers:
                self.store.record_device(f"browser-{name}", today=today - timedelta(days=days_ago))
        growth = self.store.get_growth_analytics(today=today)
        self.assertEqual([growth[k]["uniqueDevices"] for k in ("today", "last7d", "last30d")], [2, 3, 3])
        self.assertEqual({d["date"]: d["uniqueDevices"] for d in growth["timeline"] if d["uniqueDevices"]},
                         {"2026-11-28": 1, "2026-12-24": 2, "2026-12-27": 2})
        self.assertEqual(growth["uniqueDevicesSince"], "2026-11-17")
        self.assertNotIn("2026-11-17", self.store.data["growthAnalytics"]["dailyDevices"])

    def test_sources_add_up_to_the_total(self):
        today = date(2026, 12, 27)
        self.store.record_device("browser-anna", INSTAGRAM, today=today - timedelta(days=2))
        self.store.record_device("browser-anna", today=today)
        self.store.record_device("browser-ben", today=today)
        self.store.record_funnel_event("visit", attribution={"utmSource": "invite"}, today=today)
        growth = self.store.get_growth_analytics(today=today)
        found = {row["source"]: (row["utmSource"], row["uniqueDevices"]) for row in growth["attribution30d"]}
        self.assertEqual(found, {"instagram": ("instagram", 1), "direct": ("", 1), "invite": ("invite", 0)})

    def test_only_a_hash_is_kept(self):
        self.store.record_device("browser-anna", INSTAGRAM)
        self.assertNotIn("browser-anna", self.path.read_text(encoding="utf-8"))

    def test_bad_ids_and_floods_are_ignored(self):
        for bad in (None, "", "short", "x" * 121, {"a": 1}, 12345678):
            self.store.record_device(bad)
        self.assertEqual(self._count(), 0)
        with patch.object(self.store, "_save_locked"):
            for i in range(MAX_DEVICES_PER_DAY + 5):
                self.store.record_device(f"browser-{i}")
        self.assertEqual(self._count(), MAX_DEVICES_PER_DAY)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_browser_keeps_one_id_and_sends_it_with_the_visit(self):
        harness = r"""
            const vm = require("node:vm");
            const box = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)) }; };
            const local = box(), sent = [];
            const visit = () => {
              const page = vm.createContext({ URLSearchParams, crypto: { randomUUID: () => "id-" + Math.random() }, localStorage: local,
                sessionStorage: box(), document: { referrer: "" }, location: { search: "" }, fetch: async (_, o) => { sent.push(JSON.parse(o.body)); } });
              vm.runInContext("window = globalThis", page);
              vm.runInContext(globalThis.code, page);
              page.trackSessionVisit();
            };
            globalThis.code = require("node:fs").readFileSync(process.argv[1], "utf8");
            local.setItem("great_minds_session_v1", JSON.stringify({ lastName: "Anna" }));
            visit(); visit();
            console.log(JSON.stringify([sent.map(s => s.visitorId), JSON.parse(local.getItem("great_minds_session_v1"))]));
        """
        out = subprocess.run(["node", "-e", harness, str(PUBLIC / "growth.js")], input="", capture_output=True, text=True, timeout=10)
        self.assertEqual(out.returncode, 0, out.stderr)
        ids, session = json.loads(out.stdout)
        self.assertEqual(len(ids), 2)
        self.assertEqual(set(ids), {session["clientId"]})
        self.assertEqual(session["lastName"], "Anna")


if __name__ == "__main__":
    unittest.main()
