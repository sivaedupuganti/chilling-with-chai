"""Rough player locations: totals only, never an address or a browser (issue #185)."""

import contextlib
import io
import json
import os
import socket
import struct
import tempfile
import threading
import unittest
import urllib.request
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from server import app, geo, places, store as store_module
from server.security import AbuseGuard

PUBLIC_IP = "8.8.8.8"
DAY = date(2026, 12, 1)


def _value(item) -> bytes:
    """A string or a map in the MaxMind DB format (short ones only, plus the integers of the metadata)."""
    if isinstance(item, str):
        raw = item.encode()
        return bytes([0x40 | len(raw)]) + raw
    if isinstance(item, int):
        raw = item.to_bytes(4, "big")
        return bytes([0xC4]) + raw
    return bytes([0xE0 | len(item)]) + b"".join(_value(k) + _value(v) for k, v in item.items())


def write_database(folder: str, record: dict) -> None:
    """A database of one node: addresses that start with a 0 bit have `record`, the others nothing."""
    tree = (1 + 16).to_bytes(3, "big") + (1).to_bytes(3, "big")
    meta = {"node_count": 1, "record_size": 24, "ip_version": 4}
    data = tree + bytes(16) + _value(record) + geo._METADATA_MARK + _value(meta)
    Path(folder, geo.FILES[4]).write_bytes(data)


class LookupTests(unittest.TestCase):
    def test_public_address_is_placed_and_others_are_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            write_database(folder, {"country_code": "US", "state1": "California", "city": "Fremont"})
            with mock.patch.dict(os.environ, {"GEO_DATA_DIR": folder}):
                self.assertEqual(geo.lookup(PUBLIC_IP), ("US", "California", "Fremont"))
                for ip in ("200.1.1.1", "10.0.0.1", "127.0.0.1", "", "nonsense"):
                    self.assertEqual(geo.lookup(ip), geo.UNKNOWN)

    def test_a_neighbourhood_is_counted_as_its_city(self):
        with tempfile.TemporaryDirectory() as folder:
            write_database(folder, {"country_code": "GB", "city": "London (Shadwell)"})
            with mock.patch.dict(os.environ, {"GEO_DATA_DIR": folder}):
                self.assertEqual(geo.lookup(PUBLIC_IP), ("GB", "", "London"))

    def test_missing_or_broken_database_is_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {"GEO_DATA_DIR": folder}):
                self.assertEqual(geo.lookup(PUBLIC_IP), geo.UNKNOWN)
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, geo.FILES[4]).write_bytes(b"broken")
            with mock.patch.dict(os.environ, {"GEO_DATA_DIR": folder}):
                self.assertEqual(geo.lookup(PUBLIC_IP), geo.UNKNOWN)


class TotalsTests(unittest.TestCase):
    def test_small_places_go_into_other(self):
        days = {}
        places.add(days, "2026-12-01", ("US", "California", "Fremont"), "", visits=6, devices=5, rooms=1)
        places.add(days, "2026-12-01", ("US", "California", "Tiny"), "", visits=2, devices=1)
        places.add(days, "2026-12-01", ("US", "Ohio", "Small"), "", visits=1, devices=1)
        tables = places.report(days, ["2026-12-01"])["periods"]["30d"]
        self.assertEqual([(r["city"], r["devices"]) for r in tables["cities"]], [("Fremont", 5), ("Other", 2)])
        self.assertEqual([(r["region"], r["devices"]) for r in tables["regions"]], [("California", 6), ("Other", 1)])
        self.assertEqual([(r["country"], r["devices"]) for r in tables["countries"]], [("US", 7)])
        self.assertNotIn("Tiny", json.dumps(places.report(days, ["2026-12-01"])))

    def test_one_household_on_many_days_stays_in_other(self):
        days = {}
        keys = [f"2026-12-0{n}" for n in range(1, 8)]
        for day in keys:
            places.add(days, day, ("US", "Ohio", "Home"), "", visits=1, devices=1)
        tables = places.report(days, keys)["periods"]["7d"]
        self.assertEqual([r["city"] for r in tables["cities"]], ["Other"])

    def test_a_small_city_without_a_region_is_hidden(self):
        days = {}
        places.add(days, "2026-12-01", ("US", "", "Tiny"), "", devices=1)
        self.assertNotIn("Tiny", json.dumps(places.report(days, ["2026-12-01"])))

    def test_unknown_and_old_days(self):
        days = {"2026-01-01": {"US||": {"visits": 1}}}
        places.add(days, "2026-12-01", geo.UNKNOWN, "2026-11-02", visits=1)
        self.assertEqual(list(days), ["2026-12-01"])
        self.assertEqual(places.report(days, ["2026-12-01"])["periods"]["7d"]["cities"][0]["country"], "Unknown")


class ServerTests(unittest.TestCase):
    """Over HTTP, with the request coming from a public address as it does behind the hosting proxy."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        write_database(folder.name, {"country_code": "US", "state1": "California", "city": "Fremont"})
        patcher = mock.patch.dict(os.environ, {"GEO_DATA_DIR": folder.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        data = store_module.store.data
        before = data.pop("growthAnalytics", None)
        self.addCleanup(lambda: data.__setitem__("growthAnalytics", before or {}))
        server = ThreadingHTTPServer(("127.0.0.1", 0), app.GreatMindsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_address[1]}"

    def _post(self, path, body, agent="Mozilla/5.0"):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "User-Agent": agent, "X-Forwarded-For": PUBLIC_IP},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)

    def _saved(self):
        return store_module.store.data["growthAnalytics"]

    def test_visits_devices_and_rooms_are_totals_only(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            for _ in range(2):
                self._post("/api/track", {"event": "visit", "visitorId": "visitor-one-123"})
            self._post("/api/action", {"type": "create_room", "clientId": "host-two-12345", "gameId": "great-minds"})
            with self.assertRaises(urllib.error.HTTPError):
                self._post("/api/nothing-here", {})
        (day,) = self._saved()["dailyPlaces"].values()
        self.assertEqual(day, {"US|California|Fremont": {"visits": 2, "devices": 2, "rooms": 1}})
        summary = store_module.store.get_analytics_summary()
        everything = json.dumps(store_module.store.data) + json.dumps(summary) + output.getvalue()
        payload = app.build_admin_analytics_payload()
        self.assertEqual(payload["places"]["periods"]["30d"]["countries"][0]["country"], "US")
        self.assertNotIn("Fremont", json.dumps(app.build_growth_report()))
        everything += json.dumps(payload)
        self.assertNotIn(PUBLIC_IP, everything)
        self.assertNotIn("127.0.0.1", output.getvalue())
        self.assertNotIn("visitor-one-123", everything)
        for device in self._saved()["dailyDevices"].values():
            self.assertNotIn("Fremont", json.dumps(device))

    def test_test_rooms_and_automatic_checks_are_left_out(self):
        self._post("/api/action", {"type": "create_room", "clientId": "host-test-1234", "gameId": "great-minds", "testRoom": True})
        self._post("/api/track", {"event": "visit", "visitorId": "robot-visitor-1"}, agent="HeadlessChrome/1")
        self.assertNotIn("dailyPlaces", store_module.store.data.get("growthAnalytics", {}))

    def test_health_checkers_are_left_out_and_a_cubot_phone_is_not(self):
        for agent in ("", "GoogleHC/1.0", "kube-probe/1.30", "Go-http-client/1.1", "Googlebot/2.1", "WhatsApp/2.2"):
            self.assertTrue(app._AUTOMATED_AGENT.search(agent), agent)
        self.assertFalse(app._AUTOMATED_AGENT.search("Mozilla/5.0 (Linux; Android 13; CUBOT P80) Chrome/120"))

    def test_a_ban_is_logged_without_the_address(self):
        output = io.StringIO()
        guard = AbuseGuard()
        with contextlib.redirect_stdout(output):
            for _ in range(50):
                guard.record_strike(PUBLIC_IP, weight=1)
        self.assertIn("temp-banned", output.getvalue())
        self.assertNotIn(PUBLIC_IP, output.getvalue())

    def test_privacy_page_says_what_is_counted(self):
        with urllib.request.urlopen(self.base + "/privacy", timeout=10) as response:
            page = response.read().decode()
        for words in ("What we count", "for 30 days", "for 90 days", "vote you cast", "db-ip.com"):
            self.assertIn(words, page)


if __name__ == "__main__":
    unittest.main()
