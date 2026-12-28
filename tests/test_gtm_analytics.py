"""Unit tests for GTM Attribution, Funnel Conversion & Replay Tracking (Issue #25)."""

import io
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.game_logic import Phases
from server.room_persistence import RoomSnapshotStore
from server.store import ArcadeStore


class TestGtmAnalytics(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store_path = Path(self._tmp.name) / "arcade.json"
        self.test_store = ArcadeStore(self.store_path)
        self._orig_store = app_mod.store
        self._orig_invite = app_mod.ADMIN_INVITE_CODE
        self._orig_google_id = app_mod.GOOGLE_CLIENT_ID
        app_mod.store = self.test_store
        app_mod.ADMIN_INVITE_CODE = "CHAI-GTM-TEST-25"
        app_mod.GOOGLE_CLIENT_ID = ""

    def tearDown(self):
        app_mod.store = self._orig_store
        app_mod.ADMIN_INVITE_CODE = self._orig_invite
        app_mod.GOOGLE_CLIENT_ID = self._orig_google_id
        self._tmp.cleanup()

    def _invoke(self, method: str, path: str, body=None, headers=None):
        h = app_mod.GreatMindsHandler.__new__(app_mod.GreatMindsHandler)
        h.path = path
        h.headers = {"Host": "localhost:3000", "User-Agent": "Mozilla/5.0"}
        if headers:
            h.headers.update(headers)
        h.client_address = ("127.0.0.1", 12345)
        h._status = None
        h._resp_headers = {}
        h.wfile = io.BytesIO()
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            h.headers["Content-Length"] = str(len(raw))
            h.rfile = io.BytesIO(raw)
        else:
            h.rfile = io.BytesIO(b"")
        h.send_response = lambda code: setattr(h, "_status", code)
        h.send_header = lambda k, v: h._resp_headers.__setitem__(k, v)
        h.end_headers = lambda: None
        if method == "GET":
            h.do_GET()
        else:
            h.do_POST()
        return h._status, h.wfile.getvalue().decode("utf-8"), h._resp_headers

    def test_attribution_normalization_and_persistence(self):
        norm = self.test_store.normalize_attribution(
            {
                "utm_source": " WhatsApp ",
                "utm_medium": "Social Share",
                "utm_campaign": "Diwali_2026!",
                "referrer": "https://www.Reddit.com/r/familygames",
            }
        )
        self.assertEqual(norm["utmSource"], "whatsapp")
        self.assertEqual(norm["utmMedium"], "social-share")
        self.assertEqual(norm["utmCampaign"], "diwali_2026")
        self.assertEqual(norm["referrerHost"], "reddit.com")

        today = date(2026, 12, 26)
        self.test_store.record_funnel_event("visit", attribution=norm, today=today)
        self.test_store.record_funnel_event("room_created", attribution=norm, host_id="host-secret-id", today=today)

        # Reload store from disk to verify atomic persistence & privacy (no raw host_id on disk)
        raw_disk = self.store_path.read_text(encoding="utf-8")
        self.assertNotIn("host-secret-id", raw_disk)

        reloaded = ArcadeStore(self.store_path)
        growth = reloaded.get_growth_analytics(days=30, today=today)
        self.assertEqual(growth["today"]["visits"], 1)
        self.assertEqual(growth["today"]["roomsCreated"], 1)
        self.assertEqual(len(growth["attribution30d"]), 1)
        self.assertEqual(growth["attribution30d"][0]["utmSource"], "whatsapp")
        self.assertEqual(growth["attribution30d"][0]["referrerHost"], "reddit.com")

    def test_repeat_hosts_across_utc_days_and_health_badges(self):
        day1 = date(2026, 12, 24)
        day2 = date(2026, 12, 26)
        attr = {"utmSource": "instagram", "utmMedium": "reel", "utmCampaign": "chai-night"}

        # Day 1: same host creates 2 rooms -> 0 repeat hosts on Day 1
        for _ in range(4):
            self.test_store.record_funnel_event("visit", attribution=attr, today=day1)
        self.test_store.record_funnel_event("room_created", attribution=attr, host_id="host-A", today=day1)
        self.test_store.record_funnel_event("room_created", attribution=attr, host_id="host-A", today=day1)
        self.test_store.record_funnel_event("room_activated", attribution=attr, today=day1)
        self.test_store.record_funnel_event("game_completed", attribution=attr, today=day1)
        self.test_store.record_funnel_event("replay", attribution=attr, today=day1)
        self.test_store.record_funnel_event("share_click", attribution=attr, today=day1)

        # Day 2: same host returns -> counts 1 repeat host (and second room on same day doesn't double-count)
        self.test_store.record_funnel_event("room_created", attribution=attr, host_id="host-A", today=day2)
        self.test_store.record_funnel_event("room_created", attribution=attr, host_id="host-A", today=day2)
        self.test_store.record_funnel_event("room_activated", attribution=attr, today=day2)
        self.test_store.record_funnel_event("room_activated", attribution=attr, today=day2)
        self.test_store.record_funnel_event("game_completed", attribution=attr, today=day2)
        self.test_store.record_funnel_event("share_click", attribution=attr, today=day2)

        growth = self.test_store.get_growth_analytics(days=30, today=day2)
        self.assertEqual(growth["last7d"]["visits"], 4)
        self.assertEqual(growth["last7d"]["roomsCreated"], 4)
        self.assertEqual(growth["last7d"]["activatedRooms"], 3)
        self.assertEqual(growth["last7d"]["completedGames"], 2)
        self.assertEqual(growth["last7d"]["replays"], 1)
        self.assertEqual(growth["last7d"]["shareClicks"], 2)
        self.assertEqual(growth["last7d"]["repeatHosts"], 1)

        self.assertEqual(growth["rates7d"]["visitToRoomPct"], 100.0)
        self.assertEqual(growth["rates7d"]["roomToActivatedPct"], 75.0)
        self.assertEqual(growth["rates7d"]["activatedToCompletedPct"], 66.7)
        self.assertEqual(growth["rates7d"]["completedToReplayPct"], 50.0)
        self.assertEqual(growth["rates7d"]["repeatHostPct"], 25.0)

        badges = {b["id"]: b["status"] for b in growth["healthBadges7d"]}
        self.assertEqual(badges["activation"], "go")
        self.assertEqual(badges["completion"], "go")
        self.assertEqual(badges["replay"], "go")
        self.assertEqual(badges["share"], "go")
        self.assertEqual(badges["repeatHost"], "go")

    def test_track_endpoint_and_full_room_funnel_lifecycle(self):
        attr = {
            "utmSource": "whatsapp",
            "utmMedium": "invite",
            "utmCampaign": "family-friday",
            "referrerHost": "l.whatsapp.com",
        }

        # 1. Public /api/track endpoint accepts visit & share_click, rejects unknown events
        st_v, raw_v, _ = self._invoke("POST", "/api/track", body={"event": "visit", "attribution": attr})
        self.assertEqual(st_v, 200)
        self.assertTrue(json.loads(raw_v)["ok"])

        st_s, _, _ = self._invoke("POST", "/api/analytics/event", body={"event": "share_click", "attribution": attr})
        self.assertEqual(st_s, 200)

        st_bad, _, _ = self._invoke("POST", "/api/track", body={"event": "arbitrary_event"})
        self.assertEqual(st_bad, 400)

        # 2. Create room with attribution + 1 real player only -> starting adds bot, NOT activated!
        st_c1, r1 = app_mod.handle_action(
            {"type": "create_room", "clientId": "host-solo", "gameId": "great-minds", "attribution": attr}
        )
        self.assertEqual(st_c1, 200)
        code1 = r1["code"]
        try:
            app_mod.handle_action({"type": "join_room", "clientId": "solo-p1", "code": code1, "name": "Asha"})
            app_mod.handle_action({"type": "start_game", "clientId": "host-solo", "code": code1})
            g_mid = self.test_store.get_growth_analytics(days=30)
            self.assertEqual(g_mid["today"]["roomsCreated"], 1)
            self.assertEqual(g_mid["today"]["activatedRooms"], 0)
        finally:
            with app_mod.state_lock:
                app_mod.rooms.pop(code1, None)

        # 3. Create room with 2 real players -> activated -> finished -> replay
        st_c2, r2 = app_mod.handle_action(
            {"type": "create_room", "clientId": "host-fam", "gameId": "great-minds", "attribution": attr}
        )
        self.assertEqual(st_c2, 200)
        code2 = r2["code"]
        try:
            app_mod.handle_action({"type": "join_room", "clientId": "p1", "code": code2, "name": "Maya"})
            app_mod.handle_action({"type": "join_room", "clientId": "p2", "code": code2, "name": "Leo"})
            app_mod.handle_action({"type": "update_settings", "clientId": "host-fam", "code": code2, "targetScore": 3})
            app_mod.handle_action({"type": "start_game", "clientId": "host-fam", "code": code2})

            # Each player earns one point per matched pair. Three rounds reach the target.
            for round_number in range(3):
                if round_number:
                    app_mod.handle_action({"type": "next_round", "clientId": "host-fam", "code": code2})
                for player in ("p1", "p2"):
                    app_mod.handle_action({"type": "submit_answer", "clientId": player, "code": code2, "answer": "COFFEE"})
                app_mod.handle_action({"type": "lock_scores", "clientId": "host-fam", "code": code2})

            with app_mod.state_lock:
                self.assertEqual(app_mod.rooms[code2]["phase"], Phases.FINISHED)

            # Play again (reset_game) -> increments replays
            app_mod.handle_action({"type": "reset_game", "clientId": "host-fam", "code": code2})

            # Verify /api/analytics/overview exposes growth funnel & attribution breakdown
            st_login, login_raw, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-GTM-TEST-25"})
            self.assertEqual(st_login, 200)
            token = json.loads(login_raw)["token"]

            st_ov, ov_raw, _ = self._invoke(
                "GET", "/api/analytics/overview?days=30", headers={"Authorization": f"Bearer {token}"}
            )
            self.assertEqual(st_ov, 200)
            ov = json.loads(ov_raw)
            self.assertEqual(ov["testRoomsExcludedFrom"], self.test_store.data["testRoomsExcludedFrom"])
            growth = ov["growth"]
            self.assertEqual(growth["today"]["visits"], 1)
            self.assertEqual(growth["today"]["roomsCreated"], 2)
            self.assertEqual(growth["today"]["activatedRooms"], 1)
            self.assertEqual(growth["today"]["completedGames"], 1)
            self.assertEqual(growth["today"]["replays"], 1)
            self.assertEqual(growth["today"]["shareClicks"], 1)
            self.assertEqual(growth["attribution30d"][0]["utmSource"], "whatsapp")
            self.assertEqual(growth["attribution30d"][0]["utmCampaign"], "family-friday")
            self.assertEqual(growth["attribution30d"][0]["activatedRooms"], 1)
        finally:
            with app_mod.state_lock:
                app_mod.rooms.pop(code2, None)


    def test_test_room_mark_excludes_only_opted_in_rooms_from_analytics(self):
        snapshots = RoomSnapshotStore(self.store_path.parent / "rooms")
        for test_room in (None, "true", True):
            with self.subTest(test_room=test_room), patch.object(app_mod, "room_snapshots", snapshots):
                # Compare stored plays, activity, ranking inputs and funnel metrics.
                before = self.store_path.read_text(encoding="utf-8")
                baseline = self.test_store.get_analytics_summary()
                create = {
                    "type": "create_room",
                    "gameId": "great-minds",
                    "clientId": "qa-host",
                    "joinAsPlayer": True,
                    "name": "QA-Host",
                }
                if test_room is not None:
                    create["testRoom"] = test_room
                status, raw, _ = self._invoke("POST", "/api/action", body=create)
                self.assertEqual(status, 200, raw)
                response = json.loads(raw)
                code = response["code"]
                self.assertNotIn("_testRoom", response["room"])
                self.assertNotIn("testRoom", response["room"])

                def act(action, client_id="qa-host", expected_status=200, **payload):
                    status, result = app_mod.handle_action(
                        {"type": action, "clientId": client_id, "code": code, **payload}
                    )
                    self.assertEqual(status, expected_status, result)
                    return result

                try:
                    act("join_room", "guest", name="Guest", testRoom=test_room is not True)
                    act("join_as_player", "guest2", name="Guest 2")
                    act("start_game", "guest", expected_status=403)
                    act("update_settings", targetScore=3)
                    act("start_game")

                    # Resume from a persisted snapshot during play, as in a rollout.
                    with app_mod.state_lock:
                        self.assertTrue(snapshots.save_room(app_mod.rooms.pop(code)))
                    for client_id in ("qa-host", "guest", "guest2"):
                        act("submit_answer", client_id, answer="COFFEE")
                    act("lock_scores")
                    self.assertEqual([p["score"] for p in app_mod.rooms[code]["players"]], [2, 2, 2])
                    # A matched pair adds the last point needed to reach the target.
                    act("next_round")
                    act("submit_answer", "qa-host", answer="TEA")
                    act("submit_answer", "guest", answer="TEA")
                    act("submit_answer", "guest2", answer="COFFEE")
                    act("lock_scores")
                    self.assertEqual(app_mod.rooms[code]["phase"], Phases.FINISHED)
                    act("reset_game", testRoom=test_room is not True)
                    act("switch_game", gameId="quick-bluff", testRoom=test_room is not True)

                    if test_room is True:
                        self.assertEqual(self.store_path.read_text(encoding="utf-8"), before)
                    else:
                        after = self.test_store.get_analytics_summary()
                        today_before, today_after = baseline["summary"]["today"], after["summary"]["today"]
                        self.assertEqual(today_after["rooms"] - today_before["rooms"], 2)
                        self.assertEqual(today_after["players"] - today_before["players"], 6)
                        self.assertEqual(today_after["rounds"] - today_before["rounds"], 2)
                        self.assertEqual(after["summary"]["allTimePlays"] - baseline["summary"]["allTimePlays"], 2)
                        before_funnel, after_funnel = baseline["growth"]["today"], after["growth"]["today"]
                        for event, count in {
                            "roomsCreated": 1, "activatedRooms": 1, "completedGames": 1, "replays": 2,
                        }.items():
                            self.assertEqual(after_funnel[event] - before_funnel[event], count, event)
                finally:
                    for client_id in ("guest", "guest2", "qa-host"):
                        act("leave_room", client_id)
                    snapshots.delete_room(code)

    def test_legacy_store_reports_first_full_utc_day_without_test_rooms(self):
        legacy = self.test_store.data.copy()
        legacy.pop("testRoomsExcludedFrom")
        self.store_path.write_text(json.dumps(legacy), encoding="utf-8")
        with patch("server.store._utc_today", return_value=date(2026, 12, 31)):
            upgraded = ArcadeStore(self.store_path)
        self.assertEqual(upgraded.get_analytics_summary()["testRoomsExcludedFrom"], "2027-01-01")
        self.assertEqual(ArcadeStore(self.store_path).get_analytics_summary()["testRoomsExcludedFrom"], "2027-01-01")


if __name__ == "__main__":
    unittest.main()
