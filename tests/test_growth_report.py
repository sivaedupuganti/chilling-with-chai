"""Issue #113: a scheduled check reads growth totals with its own key, and that key does nothing else."""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.store import ArcadeStore

KEY = "growth-test-key-0123456789-0123456789"


class TestGrowthReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ArcadeStore(Path(tmp.name) / "arcade.json")
        for patcher in (
            patch.object(app_mod, "store", self.store),
            patch.object(app_mod, "rate_limiter", type(app_mod.rate_limiter)()),
            patch.dict(os.environ, {"GROWTH_REPORT_KEY": KEY}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        server = app_mod.ArcadeHTTPServer(("127.0.0.1", 0), app_mod.GreatMindsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"

    def _call(self, path="/api/growth-report", headers=None, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base + path, data=data, headers={"User-Agent": "Mozilla/5.0", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                return answer.status, json.loads(answer.read())
        except urllib.error.HTTPError as refused:
            with refused:
                return refused.code, json.loads(refused.read())

    def test_right_key_returns_the_totals(self):
        source = {"utmSource": "instagram", "utmCampaign": "holiday"}
        for event in ("visit", "room_created", "room_activated"):
            self.store.record_funnel_event(event, attribution=source, game_id="great-minds", host_id="host-client-id")
        self.store.record_game_activity("great-minds", rooms=1, players=4, rounds=2)

        status, report = self._call(headers={"X-Growth-Key": KEY})

        self.assertEqual(status, 200)
        self.assertEqual(len(report["daily"]), 30)
        self.assertEqual(report["daily"][-1]["visits"], 1)
        self.assertEqual(report["totals"]["activatedRooms"], 1)
        self.assertEqual((report["sources"][0]["utmSource"], report["sources"][0]["roomsCreated"]), ("instagram", 1))
        game = next(g for g in report["games"] if g["id"] == "great-minds")
        self.assertEqual(game["last30d"], {"rooms": 1, "players": 4, "rounds": 2})

    def test_only_totals_are_in_the_answer(self):
        self.store.record_funnel_event("visit", attribution={"referrer": "http://192.168.1.20/x", "referrerHost": "192.168.1.20"})
        self.store.record_funnel_event("room_created", host_id="host-client-id")
        _, report = self._call(headers={"X-Growth-Key": KEY})

        self.assertEqual(set(report), {"from", "to", "uniqueDevicesSince", "daily", "totals", "sources", "games"})
        counts = {"visits", "roomsCreated", "activatedRooms", "completedGames", "replays", "shareClicks", "uniqueDevices"}
        self.assertEqual(set(report["totals"]), counts | {"repeatHosts"})
        for day in report["daily"]:
            self.assertEqual(set(day), counts | {"date", "repeatHosts"})
        for source in report["sources"]:
            self.assertEqual(set(source), counts | {"utmSource", "utmMedium", "utmCampaign", "referrerHost"})
        for game in report["games"]:
            self.assertEqual(set(game), {"id", "title", "last7d", "last30d"})
        self.assertNotIn("192.168.1.20", json.dumps(report))
        self.assertIn("ip-address", [source["referrerHost"] for source in report["sources"]])

    def test_wrong_or_missing_key_gets_nothing(self):
        for headers in ({}, {"X-Growth-Key": ""}, {"X-Growth-Key": KEY[:-1]}, {"X-Growth-Key": "\u00e9" * 40}, {"Authorization": f"Bearer {KEY}"}):
            status, answer = self._call(headers=headers)
            self.assertEqual((status, set(answer)), (401, {"error"}), headers)

    def test_it_is_off_without_a_long_enough_key(self):
        for value in ("", "short-key"):
            with patch.dict(os.environ, {"GROWTH_REPORT_KEY": value}):
                self.assertEqual(self._call(headers={"X-Growth-Key": value})[0], 404)

    def test_the_key_opens_and_changes_nothing_else(self):
        for headers in ({"X-Growth-Key": KEY}, {"Authorization": f"Bearer {KEY}"}, {"Cookie": f"chai_admin_session={KEY}"}):
            self.assertEqual(self._call("/api/analytics/overview", headers=headers)[0], 401)
            self.assertFalse(self._call("/api/analytics/config", headers=headers)[1]["authenticated"])
            self.assertEqual(self._call("/api/analytics/issue-priority", headers=headers, body={"issueNumber": 1})[0], 401)
        self.assertEqual(self._call(headers={"X-Growth-Key": KEY}, body={})[0], 404)

    def test_attempts_are_limited(self):
        statuses = [self._call(headers={"X-Growth-Key": "wrong"})[0] for _ in range(11)]
        self.assertEqual(statuses, [401] * 10 + [429])
        self.assertEqual(self._call(headers={"X-Growth-Key": KEY})[0], 429)


if __name__ == "__main__":
    unittest.main()
