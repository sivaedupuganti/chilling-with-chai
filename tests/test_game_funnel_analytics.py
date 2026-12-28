"""Unit & integration tests for Issue #191: Per-game funnel, party size, game switches & drop-off analytics."""

import io
import json
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.game_logic import Phases
from server.room_persistence import ROOM_TTL_MS, RoomSnapshotStore
from server.store import STATS_RETENTION_DAYS, ArcadeStore, party_size_bucket


class TestGameFunnelAnalytics(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store_path = Path(self._tmp.name) / "arcade.json"
        self.test_store = ArcadeStore(self.store_path)
        self.snapshots = RoomSnapshotStore(Path(self._tmp.name) / "rooms")
        self._orig_store = app_mod.store
        self._orig_snapshots = app_mod.room_snapshots
        self._orig_invite = app_mod.ADMIN_INVITE_CODE
        self._orig_google_id = app_mod.GOOGLE_CLIENT_ID
        app_mod.store = self.test_store
        app_mod.room_snapshots = self.snapshots
        app_mod.ADMIN_INVITE_CODE = "CHAI-FUNNEL-191"
        app_mod.GOOGLE_CLIENT_ID = ""
        self._created_codes = []

    def tearDown(self):
        with app_mod.state_lock:
            for code in self._created_codes:
                app_mod.rooms.pop(code, None)
                app_mod.subscribers.pop(code, None)
        app_mod.store = self._orig_store
        app_mod.room_snapshots = self._orig_snapshots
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

    def _create_room(self, game_id="great-minds", client_id="host-1", **extra):
        st, res = app_mod.handle_action(
            {"type": "create_room", "clientId": client_id, "gameId": game_id, **extra}
        )
        self.assertEqual(st, 200, res)
        code = res["code"]
        self._created_codes.append(code)
        return code, res

    def test_party_size_bucket_boundaries(self):
        self.assertEqual(party_size_bucket(0), "")
        self.assertEqual(party_size_bucket(1), "")
        self.assertEqual(party_size_bucket(2), "2")
        self.assertEqual(party_size_bucket(3), "3-4")
        self.assertEqual(party_size_bucket(4), "3-4")
        self.assertEqual(party_size_bucket(5), "5-8")
        self.assertEqual(party_size_bucket(8), "5-8")
        self.assertEqual(party_size_bucket(9), "9+")
        self.assertEqual(party_size_bucket(40), "9+")

    def test_per_game_funnel_math_7d_and_30d_and_zero_denominators(self):
        today = date(2026, 12, 28)
        old_in_30d = today - timedelta(days=12)
        recent_in_7d = today - timedelta(days=2)

        # Older (30d only): great-minds had 2 rooms, 1 activated (4 players, 4 rounds), 1 completed, 0 replays
        self.test_store.record_game_funnel_delta(
            "great-minds",
            rooms_created=2,
            activated_rooms=1,
            completed_games=1,
            rounds_played=4,
            activated_players=4,
            today=old_in_30d,
        )
        self.test_store.record_room_dropoff("great-minds", "lobby", today=old_in_30d)
        self.test_store.record_room_dropoff("great-minds", "finished", today=old_in_30d)

        # Recent (7d & 30d): great-minds had 4 rooms, 3 activated (12 players, 15 rounds), 2 completed, 1 replay
        self.test_store.record_game_funnel_delta(
            "great-minds",
            rooms_created=4,
            activated_rooms=3,
            completed_games=2,
            replays=1,
            rounds_played=15,
            activated_players=12,
            today=recent_in_7d,
        )
        self.test_store.record_room_dropoff("great-minds", "lobby", today=recent_in_7d)
        self.test_store.record_room_dropoff("great-minds", "round1", today=recent_in_7d)
        self.test_store.record_room_dropoff("great-minds", "finished", today=recent_in_7d)
        self.test_store.record_room_dropoff("great-minds", "finished", today=recent_in_7d)

        # Room with created=1, activated=0 -> zero denominator for completion, replay, avgRounds, avgPlayers
        self.test_store.record_game_funnel_delta("starshot", rooms_created=1, today=today)
        self.test_store.record_room_dropoff("starshot", "lobby", today=today)

        growth = self.test_store.get_growth_analytics(days=30, today=today)

        gm7 = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "great-minds")
        self.assertEqual(gm7["roomsCreated"], 4)
        self.assertEqual(gm7["activatedRooms"], 3)
        self.assertEqual(gm7["completedGames"], 2)
        self.assertEqual(gm7["replays"], 1)
        self.assertEqual(gm7["activationRatePct"], 75.0)
        self.assertEqual(gm7["completionRatePct"], 66.7)
        self.assertEqual(gm7["replayRatePct"], 50.0)
        self.assertEqual(gm7["avgRounds"], 5.0)
        self.assertEqual(gm7["avgPlayers"], 4.0)
        self.assertEqual(gm7["dropOff"]["total"], 4)
        self.assertEqual(gm7["dropOff"]["lobby"], 1)
        self.assertEqual(gm7["dropOff"]["round1"], 1)
        self.assertEqual(gm7["dropOff"]["midGame"], 0)
        self.assertEqual(gm7["dropOff"]["finished"], 2)
        self.assertEqual(gm7["dropOff"]["finishedPct"], 50.0)

        gm30 = next(r for r in growth["gameFunnel30d"] if r["gameId"] == "great-minds")
        self.assertEqual(gm30["roomsCreated"], 6)
        self.assertEqual(gm30["activatedRooms"], 4)
        self.assertEqual(gm30["completedGames"], 3)
        self.assertEqual(gm30["replays"], 1)
        self.assertEqual(gm30["activationRatePct"], 66.7)
        self.assertEqual(gm30["completionRatePct"], 75.0)
        self.assertEqual(gm30["replayRatePct"], 33.3)
        self.assertEqual(gm30["avgRounds"], 4.8)  # 19 / 4 = 4.75 -> 4.8
        self.assertEqual(gm30["avgPlayers"], 4.0)  # 16 / 4 = 4.0
        self.assertEqual(gm30["dropOff"]["total"], 6)
        self.assertEqual(gm30["dropOff"]["lobby"], 2)
        self.assertEqual(gm30["dropOff"]["finished"], 3)

        ss7 = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "starshot")
        self.assertEqual(ss7["roomsCreated"], 1)
        self.assertEqual(ss7["activationRatePct"], 0.0)
        self.assertIsNone(ss7["completionRatePct"])
        self.assertIsNone(ss7["replayRatePct"])
        self.assertIsNone(ss7["avgRounds"])
        self.assertIsNone(ss7["avgPlayers"])

        # Game with zero rooms in window -> all rates and averages are None
        qb7 = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "quick-bluff")
        self.assertEqual(qb7["roomsCreated"], 0)
        self.assertIsNone(qb7["activationRatePct"])
        self.assertIsNone(qb7["completionRatePct"])
        self.assertIsNone(qb7["replayRatePct"])
        self.assertIsNone(qb7["avgRounds"])
        self.assertIsNone(qb7["avgPlayers"])
        self.assertIsNone(qb7["dropOff"]["lobbyPct"])

    def test_party_sizes_and_switches_aggregation_and_retention_pruning(self):
        today = date(2026, 12, 28)
        expired_day = today - timedelta(days=STATS_RETENTION_DAYS + 5)
        old_30d = today - timedelta(days=15)

        # Write expired data first, then write today's data -> expired data must be pruned
        self.test_store.record_game_funnel_delta("great-minds", rooms_created=9, today=expired_day)
        self.test_store.record_party_size(4, today=expired_day)
        self.test_store.record_game_switch("great-minds", "starshot", today=expired_day)

        self.test_store.record_party_size(2, today=old_30d)
        self.test_store.record_party_size(6, today=today)
        self.test_store.record_party_size(10, today=today)
        # Move one room from 2 -> 3-4 on today
        b1 = self.test_store.record_party_size(2, today=today)
        b2 = self.test_store.record_party_size(4, prev_bucket=b1, today=today)
        self.assertEqual((b1, b2), ("2", "3-4"))

        # Record 12 distinct game switch pairs to verify top-10 cap + share denominator
        published_ids = [
            "great-minds", "starshot", "quick-bluff", "trivia-showdown",
            "flag-quest", "melody-movie-maestro", "english-codenames",
            "telugu-codenames", "imposter-word", "most-likely-to", "mind-dial",
        ]
        with self.test_store.batch_save():
            # Top pair: great-minds -> quick-bluff (4 times today, 1 time in 30d window)
            for _ in range(4):
                self.test_store.record_game_switch("great-minds", "quick-bluff", today=today)
            self.test_store.record_game_switch("great-minds", "quick-bluff", today=old_30d)
            # 11 other pairs (1 time each today)
            for idx in range(len(published_ids) - 1):
                src = published_ids[idx]
                dst = published_ids[idx + 1]
                if (src, dst) == ("great-minds", "quick-bluff"):
                    continue
                self.test_store.record_game_switch(src, dst, today=today)
            self.test_store.record_game_switch("mind-dial", "great-minds", today=today)
            # Self-switch must be ignored
            self.assertFalse(self.test_store.record_game_switch("great-minds", "great-minds", today=today))

            # Trigger game funnel pruning on today
            self.test_store.record_game_funnel_delta("great-minds", rooms_created=1, today=today)

        # Verify expired day was pruned on disk
        reloaded = ArcadeStore(self.store_path)
        raw_growth = reloaded.data["growthAnalytics"]
        self.assertNotIn(expired_day.isoformat(), raw_growth.get("dailyGameFunnel", {}))
        self.assertNotIn(expired_day.isoformat(), raw_growth.get("dailyPartySizes", {}))
        self.assertNotIn(expired_day.isoformat(), raw_growth.get("dailyGameSwitches", {}))

        growth = reloaded.get_growth_analytics(days=30, today=today)
        # Party sizes: 7d has 3 rooms (0 in '2', 1 in '3-4', 1 in '5-8', 1 in '9+')
        ps7 = growth["partySizes7d"]
        self.assertEqual(ps7["total"], 3)
        self.assertEqual(ps7["counts"], {"2": 0, "3-4": 1, "5-8": 1, "9+": 1})
        # 30d adds the 2-player room from old_30d -> total 4 (25% each)
        ps30 = growth["partySizes30d"]
        self.assertEqual(ps30["total"], 4)
        self.assertEqual(ps30["counts"], {"2": 1, "3-4": 1, "5-8": 1, "9+": 1})
        self.assertEqual([b["sharePct"] for b in ps30["buckets"]], [25.0, 25.0, 25.0, 25.0])
        self.assertEqual(len(growth["partySizesDaily"]), 30)
        self.assertEqual(growth["partySizesDaily"][-1]["total"], 3)

        # Game switches: top 10 cap, total includes all switches
        sw7 = growth["gameSwitches7d"]
        self.assertEqual(len(sw7["pairs"]), 10)
        self.assertEqual(sw7["total"], 15)  # 4 + 10 + 1
        self.assertEqual(sw7["pairs"][0]["fromGameId"], "great-minds")
        self.assertEqual(sw7["pairs"][0]["toGameId"], "quick-bluff")
        self.assertEqual(sw7["pairs"][0]["count"], 4)
        self.assertEqual(sw7["pairs"][0]["sharePct"], 26.7)  # 4 / 15 * 100

        sw30 = growth["gameSwitches30d"]
        self.assertEqual(sw30["total"], 16)
        self.assertEqual(sw30["pairs"][0]["count"], 5)

    def test_end_to_end_room_lifecycle_switches_party_growth_dropoff_and_privacy(self):
        # Room A: starts with 2 players, grows to 5 mid-game, finishes, replays, switches to quick-bluff, leaves in lobby
        code_a, create_resp = self._create_room("great-minds", client_id="host-secret-A")
        # Internal tracking fields must never leak to clients
        for key in create_resp["room"]:
            self.assertFalse(key.startswith("_"), f"Leaked internal key: {key}")

        app_mod.handle_action({"type": "join_room", "clientId": "p1", "code": code_a, "name": "Priya-Secret"})
        app_mod.handle_action({"type": "join_room", "clientId": "p2", "code": code_a, "name": "Rohan-Secret"})
        app_mod.handle_action({"type": "update_settings", "clientId": "host-secret-A", "code": code_a, "targetScore": 3})
        app_mod.handle_action({"type": "start_game", "clientId": "host-secret-A", "code": code_a})

        # Initially bucketed into "2"
        g1 = self.test_store.get_growth_analytics(days=30)
        self.assertEqual(g1["partySizes7d"]["counts"], {"2": 1, "3-4": 0, "5-8": 0, "9+": 0})

        # 3 more players join during round 1 -> moves cleanly from "2" to "5-8" (still 1 activated room)
        for pid, pname in (("p3", "Asha"), ("p4", "Dev"), ("p5", "Neha")):
            app_mod.handle_action({"type": "join_room", "clientId": pid, "code": code_a, "name": pname})

        # Simulate Blue/Green snapshot handoff mid-game
        with app_mod.state_lock:
            self.assertTrue(self.snapshots.save_room(app_mod.rooms.pop(code_a)))

        # Finish round 1 (all 5 match "CHAI" -> +4 each >= targetScore 3 -> FINISHED!)
        for pid in ("p1", "p2", "p3", "p4", "p5"):
            app_mod.handle_action({"type": "submit_answer", "clientId": pid, "code": code_a, "answer": "CHAI"})
        app_mod.handle_action({"type": "lock_scores", "clientId": "host-secret-A", "code": code_a})

        with app_mod.state_lock:
            self.assertEqual(app_mod.rooms[code_a]["phase"], Phases.FINISHED)

        # Replay great-minds (reset_game) and play 1 more round without finishing again
        app_mod.handle_action({"type": "reset_game", "clientId": "host-secret-A", "code": code_a})
        app_mod.handle_action({"type": "start_game", "clientId": "host-secret-A", "code": code_a})

        # Switch to quick-bluff via REST endpoint -> records great-minds -> quick-bluff and starts new session
        st_sw, raw_sw, _ = self._invoke(
            "POST",
            f"/api/rooms/{code_a}/switch-game",
            body={"clientId": "host-secret-A", "gameId": "quick-bluff"},
        )
        self.assertEqual(st_sw, 200, raw_sw)

        # Everyone leaves quick-bluff while still in lobby -> records dropOffLobby for quick-bluff
        for pid in ("p1", "p2", "p3", "p4", "p5", "host-secret-A"):
            app_mod.handle_action({"type": "leave_room", "clientId": pid, "code": code_a})

        # Room B: plays 1 round of starshot, then goes idle (30+ min) -> dropOffRound1
        code_b, _ = self._create_room("starshot", client_id="host-B")
        app_mod.handle_action({"type": "join_room", "clientId": "b1", "code": code_b, "name": "Sam"})
        app_mod.handle_action({"type": "join_room", "clientId": "b2", "code": code_b, "name": "Tara"})
        app_mod.handle_action({"type": "start_game", "clientId": "host-B", "code": code_b})
        with app_mod.state_lock:
            app_mod.rooms[code_b]["updatedAt"] = int(time.time() * 1000) - (40 * 60 * 1000)
        app_mod.cleanup_idle_rooms()
        # Running cleanup again and later evicting must NOT double-count dropOffRound1
        app_mod.cleanup_idle_rooms()
        with app_mod.state_lock:
            app_mod.rooms[code_b]["updatedAt"] = int(time.time() * 1000) - (7 * 60 * 60 * 1000)
        self.assertEqual(app_mod.cleanup_idle_rooms(), 1)

        # Room C: plays 2 rounds of trivia-showdown, then snapshot expires on disk -> dropOffMidGame
        code_c, _ = self._create_room("trivia-showdown", client_id="host-C")
        app_mod.handle_action({"type": "join_room", "clientId": "c1", "code": code_c, "name": "Ira"})
        app_mod.handle_action({"type": "join_room", "clientId": "c2", "code": code_c, "name": "Jay"})
        app_mod.handle_action({"type": "join_room", "clientId": "c3", "code": code_c, "name": "Kiran"})
        app_mod.handle_action({"type": "start_game", "clientId": "host-C", "code": code_c})
        app_mod.handle_action({"type": "reveal_now", "clientId": "host-C", "code": code_c})
        app_mod.handle_action({"type": "lock_scores", "clientId": "host-C", "code": code_c})
        app_mod.handle_action({"type": "next_round", "clientId": "host-C", "code": code_c})
        with app_mod.state_lock:
            room_c = app_mod.rooms.pop(code_c)
            room_c["updatedAt"] = int(time.time() * 1000) - (ROOM_TTL_MS + 60_000)
            self.snapshots.save_room(room_c)
        app_mod.cleanup_idle_rooms()

        # Verify all aggregated analytics via authenticated /api/analytics/overview
        st_unauth, _, _ = self._invoke("GET", "/api/analytics/overview?days=30")
        self.assertEqual(st_unauth, 401)

        with patch.object(app_mod, "fetch_staging_health", return_value={}), \
             patch.object(app_mod.feedback_service, "list_open_issues", return_value={"issues": [], "total": 0}), \
             patch.object(app_mod.feedback_service, "list_closed_issues", return_value={"issues": [], "rejectedIssues": []}), \
             patch.object(app_mod.feedback_service, "list_open_pull_requests", return_value={"pullRequests": []}), \
             patch.object(app_mod.feedback_service, "list_merged_pull_requests", return_value={"pullRequests": []}), \
             patch.object(app_mod.feedback_service, "list_release_runs", return_value=[]):
            st_login, raw_login, _ = self._invoke("POST", "/api/analytics/login", body={"code": "CHAI-FUNNEL-191"})
            self.assertEqual(st_login, 200)
            token = json.loads(raw_login)["token"]

            st_ov, raw_ov, _ = self._invoke(
                "GET", "/api/analytics/overview?days=30", headers={"Authorization": f"Bearer {token}"}
            )
        self.assertEqual(st_ov, 200)
        growth = json.loads(raw_ov)["growth"]

        gm = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "great-minds")
        self.assertEqual(gm["roomsCreated"], 1)
        self.assertEqual(gm["activatedRooms"], 1)
        self.assertEqual(gm["completedGames"], 1)
        self.assertEqual(gm["replays"], 1)
        self.assertEqual(gm["roundsPlayed"], 2)
        self.assertEqual(gm["activatedPlayers"], 5)
        self.assertEqual(gm["activationRatePct"], 100.0)
        self.assertEqual(gm["completionRatePct"], 100.0)
        self.assertEqual(gm["replayRatePct"], 100.0)
        self.assertEqual(gm["avgRounds"], 2.0)
        self.assertEqual(gm["avgPlayers"], 5.0)
        self.assertEqual(gm["dropOff"]["total"], 1)
        self.assertEqual(gm["dropOff"]["finished"], 1)

        qb = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "quick-bluff")
        self.assertEqual(qb["roomsCreated"], 1)
        self.assertEqual(qb["activatedRooms"], 0)
        self.assertEqual(qb["dropOff"]["total"], 1)
        self.assertEqual(qb["dropOff"]["lobby"], 1)

        ss = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "starshot")
        self.assertEqual(ss["roomsCreated"], 1)
        self.assertEqual(ss["activatedRooms"], 1)
        self.assertEqual(ss["dropOff"]["total"], 1)
        self.assertEqual(ss["dropOff"]["round1"], 1)

        ts = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "trivia-showdown")
        self.assertEqual(ts["roomsCreated"], 1)
        self.assertEqual(ts["activatedRooms"], 1)
        self.assertEqual(ts["avgRounds"], 2.0)
        self.assertEqual(ts["avgPlayers"], 3.0)
        self.assertEqual(ts["dropOff"]["total"], 1)
        self.assertEqual(ts["dropOff"]["midGame"], 1)

        # Party sizes: Room A (5-8), Room B (2), Room C (3-4)
        self.assertEqual(growth["partySizes7d"]["total"], 3)
        self.assertEqual(growth["partySizes7d"]["counts"], {"2": 1, "3-4": 1, "5-8": 1, "9+": 0})

        # Game switches: great-minds -> quick-bluff (1)
        self.assertEqual(growth["gameSwitches7d"]["total"], 1)
        self.assertEqual(growth["gameSwitches7d"]["pairs"][0]["fromGameId"], "great-minds")
        self.assertEqual(growth["gameSwitches7d"]["pairs"][0]["toGameId"], "quick-bluff")
        self.assertEqual(growth["gameSwitches7d"]["pairs"][0]["count"], 1)

        # Privacy check: arcade.json must never contain room codes, player names, answers, host IDs, or IPs
        raw_disk = self.store_path.read_text(encoding="utf-8")
        for forbidden in (code_a, code_b, code_c, "Priya-Secret", "Rohan-Secret", "host-secret-A", "127.0.0.1"):
            self.assertNotIn(forbidden, raw_disk)

    def test_idle_room_waking_up_to_finish_moves_dropoff_without_double_count(self):
        code, _ = self._create_room("great-minds", client_id="host-w")
        app_mod.handle_action({"type": "join_room", "clientId": "w1", "code": code, "name": "A"})
        app_mod.handle_action({"type": "join_room", "clientId": "w2", "code": code, "name": "B"})
        app_mod.handle_action({"type": "update_settings", "clientId": "host-w", "code": code, "targetScore": 3})
        app_mod.handle_action({"type": "start_game", "clientId": "host-w", "code": code})

        # Room goes idle for 35 min -> recorded as round1 drop-off
        with app_mod.state_lock:
            app_mod.rooms[code]["updatedAt"] = int(time.time() * 1000) - (35 * 60 * 1000)
        app_mod.cleanup_idle_rooms()
        gm_idle = next(r for r in self.test_store.get_growth_analytics()["gameFunnel7d"] if r["gameId"] == "great-minds")
        self.assertEqual(gm_idle["dropOff"]["round1"], 1)
        self.assertEqual(gm_idle["dropOff"]["finished"], 0)

        # Players come back and finish the game -> moves cleanly from round1 to finished
        for round_idx in range(3):
            if round_idx > 0:
                app_mod.handle_action({"type": "next_round", "clientId": "host-w", "code": code})
            app_mod.handle_action({"type": "submit_answer", "clientId": "w1", "code": code, "answer": "TEA"})
            app_mod.handle_action({"type": "submit_answer", "clientId": "w2", "code": code, "answer": "TEA"})
            app_mod.handle_action({"type": "lock_scores", "clientId": "host-w", "code": code})

        gm_done = next(r for r in self.test_store.get_growth_analytics()["gameFunnel7d"] if r["gameId"] == "great-minds")
        self.assertEqual(gm_done["dropOff"]["total"], 1)
        self.assertEqual(gm_done["dropOff"]["round1"], 0)
        self.assertEqual(gm_done["dropOff"]["finished"], 1)

    def test_test_and_preview_rooms_excluded_from_all_new_metrics(self):
        before = self.store_path.read_text(encoding="utf-8")

        # 1. Marked test room goes through full lifecycle + switch + leave
        code_t, _ = self._create_room("great-minds", client_id="host-t", testRoom=True)
        app_mod.handle_action({"type": "join_room", "clientId": "t1", "code": code_t, "name": "T1"})
        app_mod.handle_action({"type": "join_room", "clientId": "t2", "code": code_t, "name": "T2"})
        app_mod.handle_action({"type": "update_settings", "clientId": "host-t", "code": code_t, "targetScore": 3})
        app_mod.handle_action({"type": "start_game", "clientId": "host-t", "code": code_t})
        for _ in range(3):
            app_mod.handle_action({"type": "submit_answer", "clientId": "t1", "code": code_t, "answer": "TEA"})
            app_mod.handle_action({"type": "submit_answer", "clientId": "t2", "code": code_t, "answer": "TEA"})
            app_mod.handle_action({"type": "lock_scores", "clientId": "host-t", "code": code_t})
            if app_mod.rooms[code_t]["phase"] != Phases.FINISHED:
                app_mod.handle_action({"type": "next_round", "clientId": "host-t", "code": code_t})
        app_mod.handle_action({"type": "reset_game", "clientId": "host-t", "code": code_t})
        app_mod.handle_action({"type": "switch_game", "clientId": "host-t", "code": code_t, "gameId": "quick-bluff"})
        for pid in ("t1", "t2", "host-t"):
            app_mod.handle_action({"type": "leave_room", "clientId": pid, "code": code_t})

        # 2. Preview room (isPreview=True) must also be completely excluded
        with app_mod.state_lock:
            from server.game_logic import create_room
            prev = create_room("PREV", "host-p", game_config=self.test_store.get_game("starshot")["live"])
            prev["isPreview"] = True
            prev["updatedAt"] = int(time.time() * 1000) - (7 * 60 * 60 * 1000)
            app_mod.rooms["PREV"] = prev
        self._created_codes.append("PREV")
        app_mod.cleanup_idle_rooms()

        self.assertEqual(self.store_path.read_text(encoding="utf-8"), before)
        growth = self.test_store.get_growth_analytics(days=30)
        self.assertEqual(sum(r["roomsCreated"] for r in growth["gameFunnel30d"]), 0)
        self.assertEqual(sum(r["dropOff"]["total"] for r in growth["gameFunnel30d"]), 0)
        self.assertEqual(growth["partySizes30d"]["total"], 0)
        self.assertEqual(growth["gameSwitches30d"]["total"], 0)

    def test_codenames_dropoff_classifies_clue_turns(self):
        code, _ = self._create_room("english-codenames", client_id="host-cn")
        for idx, (pid, team, role) in enumerate(
            (("r1", "red", "spymaster"), ("r2", "red", "operative"), ("b1", "blue", "spymaster"), ("b2", "blue", "operative"))
        ):
            app_mod.handle_action({"type": "join_room", "clientId": pid, "code": code, "name": f"P{idx}"})
            app_mod.handle_action({"type": "cn_set_role", "clientId": "host-cn", "code": code, "playerId": pid, "team": team, "cnRole": role})
        app_mod.handle_action({"type": "start_game", "clientId": "host-cn", "code": code})

        with app_mod.state_lock:
            room = app_mod.rooms[code]
            self.assertEqual(app_mod._classify_room_dropoff_phase(room), "round1")
            room["codenames"]["log"] = [
                {"type": "clue", "team": "red", "text": "WATER · 2"},
                {"type": "clue", "team": "blue", "text": "SKY · 2"},
            ]
            self.assertEqual(app_mod._classify_room_dropoff_phase(room), "midGame")

    def test_flushed_snapshots_never_double_count_dropoff_for_4h_6h_eviction_or_active_subscribers(self):
        import queue as _queue

        now_ms = int(time.time() * 1000)

        # (a) Room idle 5h (4h < idle < 6h), no subscribers, with unflushed stale snapshot on disk
        code_5h, _ = self._create_room("great-minds", client_id="host-5h")
        app_mod.handle_action({"type": "join_room", "clientId": "a1", "code": code_5h, "name": "A1"})
        app_mod.handle_action({"type": "join_room", "clientId": "a2", "code": code_5h, "name": "A2"})
        app_mod.handle_action({"type": "start_game", "clientId": "host-5h", "code": code_5h})
        with app_mod.state_lock:
            app_mod.rooms[code_5h]["updatedAt"] = now_ms - (5 * 60 * 60 * 1000)
            self.snapshots.save_room(app_mod.rooms[code_5h])

        # (b) Room idle 7h (> 6h eviction), no subscribers, with stale snapshot on disk
        code_7h, _ = self._create_room("starshot", client_id="host-7h")
        with app_mod.state_lock:
            app_mod.rooms[code_7h]["updatedAt"] = now_ms - (7 * 60 * 60 * 1000)
            self.snapshots.save_room(app_mod.rooms[code_7h])

        # (c) Room idle 5h WITH an active SSE subscriber (e.g. TV screen), with stale snapshot on disk
        code_sub, _ = self._create_room("quick-bluff", client_id="host-sub")
        with app_mod.state_lock:
            app_mod.rooms[code_sub]["updatedAt"] = now_ms - (5 * 60 * 60 * 1000)
            self.snapshots.save_room(app_mod.rooms[code_sub])
            app_mod.subscribers[code_sub] = [("host-sub", _queue.Queue())]

        # (d) Disk-only expired room (>4h) accessed via get_or_restore_room
        code_disk, _ = self._create_room("flag-quest", client_id="host-disk")
        with app_mod.state_lock:
            r_disk = app_mod.rooms.pop(code_disk)
            r_disk["updatedAt"] = now_ms - (ROOM_TTL_MS + 60_000)
            self.snapshots.save_room(r_disk)

        # First cleanup: evicts code_7h (deletes its snapshot), marks code_5h idle drop-off, skips code_sub
        evicted = app_mod.cleanup_idle_rooms(now_ms=now_ms)
        self.assertEqual(evicted, 1)
        self.assertFalse(self.snapshots._path_for(code_7h).exists())
        self.assertTrue(self.snapshots._path_for(code_sub).exists())

        # Second cleanup: still no double-counting for code_5h or code_sub
        app_mod.cleanup_idle_rooms(now_ms=now_ms)

        # Now evict code_5h at 7h -> still only counted once
        with app_mod.state_lock:
            app_mod.rooms[code_5h]["updatedAt"] = now_ms - (7 * 60 * 60 * 1000)
        self.assertEqual(app_mod.cleanup_idle_rooms(now_ms=now_ms), 1)

        # Disconnect subscriber on code_sub and let it evict -> counted once
        with app_mod.state_lock:
            app_mod.subscribers.pop(code_sub, None)
            app_mod.rooms[code_sub]["updatedAt"] = now_ms - (7 * 60 * 60 * 1000)
        self.assertEqual(app_mod.cleanup_idle_rooms(now_ms=now_ms), 1)

        # Also test load_room expiring a disk-only room directly
        code_rejoin, _ = self._create_room("mind-dial", client_id="host-rj")
        with app_mod.state_lock:
            r_rj = app_mod.rooms.pop(code_rejoin)
            r_rj["updatedAt"] = now_ms - (ROOM_TTL_MS + 60_000)
            self.snapshots.save_room(r_rj)
        self.assertIsNone(app_mod.get_or_restore_room(code_rejoin))

        growth = self.test_store.get_growth_analytics(days=30)
        by_id = {r["gameId"]: r for r in growth["gameFunnel7d"]}
        self.assertEqual(by_id["great-minds"]["dropOff"]["total"], 1)
        self.assertEqual(by_id["great-minds"]["dropOff"]["round1"], 1)
        self.assertEqual(by_id["starshot"]["dropOff"]["total"], 1)
        self.assertEqual(by_id["starshot"]["dropOff"]["lobby"], 1)
        self.assertEqual(by_id["quick-bluff"]["dropOff"]["total"], 1)
        self.assertEqual(by_id["quick-bluff"]["dropOff"]["lobby"], 1)
        self.assertEqual(by_id["flag-quest"]["dropOff"]["total"], 1)
        self.assertEqual(by_id["mind-dial"]["dropOff"]["total"], 1)

    def test_mid_round_resets_and_solo_rooms_do_not_inflate_per_game_replays(self):
        # 1. Activated 2-player room resets mid-round 1 (never finished) -> replays must remain 0
        code_mid, _ = self._create_room("great-minds", client_id="host-mid")
        app_mod.handle_action({"type": "join_room", "clientId": "m1", "code": code_mid, "name": "M1"})
        app_mod.handle_action({"type": "join_room", "clientId": "m2", "code": code_mid, "name": "M2"})
        app_mod.handle_action({"type": "start_game", "clientId": "host-mid", "code": code_mid})
        app_mod.handle_action({"type": "reset_game", "clientId": "host-mid", "code": code_mid})

        # 2. Solo 1-player Flag Quest room reaches FINISHED and resets -> never activated, so completed & replays stay 0
        code_solo, _ = self._create_room("flag-quest", client_id="host-solo", joinAsPlayer=True, name="Solo")
        app_mod.handle_action({"type": "update_settings", "clientId": "host-solo", "code": code_solo, "targetScore": 3})
        app_mod.handle_action({"type": "start_game", "clientId": "host-solo", "code": code_solo})
        with app_mod.state_lock:
            ans_idx = app_mod.rooms[code_solo]["currentPrompt"]["answerIndex"]
        app_mod.handle_action({"type": "submit_answer", "clientId": "host-solo", "code": code_solo, "answer": str(ans_idx)})
        app_mod.handle_action({"type": "lock_scores", "clientId": "host-solo", "code": code_solo})
        with app_mod.state_lock:
            self.assertEqual(app_mod.rooms[code_solo]["phase"], Phases.FINISHED)
        app_mod.handle_action({"type": "reset_game", "clientId": "host-solo", "code": code_solo})

        growth = self.test_store.get_growth_analytics(days=30)
        gm = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "great-minds")
        self.assertEqual(gm["activatedRooms"], 1)
        self.assertEqual(gm["completedGames"], 0)
        self.assertEqual(gm["replays"], 0)
        self.assertIsNone(gm["replayRatePct"])

        fq = next(r for r in growth["gameFunnel7d"] if r["gameId"] == "flag-quest")
        self.assertEqual(fq["activatedRooms"], 0)
        self.assertEqual(fq["completedGames"], 0)
        self.assertEqual(fq["replays"], 0)
        self.assertIsNone(fq["replayRatePct"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_admin_frontend_renders_funnel_party_size_dropoff_switches_and_preserves_state(self):
        js = Path(app_mod.__file__).parent.parent / "public" / "admin.js"
        css = (Path(app_mod.__file__).parent.parent / "public" / "admin.css").read_text(encoding="utf-8")
        self.assertIn("minmax(min(100%, 310px), 1fr)", css)
        self.assertIn("min-width: 0;", css)
        self.assertIn("min-height: 44px;", css)
        self.assertIn(":focus-visible", css)
        self.assertIn("var(--coral)", css)
        self.assertIn("var(--gold)", css)
        self.assertIn("var(--success)", css)

        harness = r"""
            const assert = require("node:assert/strict");
            const fs = require("node:fs");
            const vm = require("node:vm");
            const source = fs.readFileSync(process.argv[1], "utf8");
            const response = (data) => ({ ok: true, status: 200, json: async () => data });

            function makeOverview(empty) {
              const emptyFunnel = [{
                gameId: "great-minds", title: "Think Alike", icon: "🧠", published: true,
                roomsCreated: 0, activatedRooms: 0, completedGames: 0, replays: 0,
                roundsPlayed: 0, activatedPlayers: 0,
                activationRatePct: null, completionRatePct: null, replayRatePct: null,
                avgRounds: null, avgPlayers: null,
                dropOff: { total: 0, lobby: 0, round1: 0, midGame: 0, finished: 0, lobbyPct: null, round1Pct: null, midGamePct: null, finishedPct: null }
              }];
              const populated7d = [
                {
                  gameId: "great-minds", title: "Think Alike", icon: "🧠", published: true,
                  roomsCreated: 4, activatedRooms: 3, completedGames: 2, replays: 1,
                  roundsPlayed: 12, activatedPlayers: 12,
                  activationRatePct: 75.0, completionRatePct: 66.7, replayRatePct: 50.0,
                  avgRounds: 4.0, avgPlayers: 4.0,
                  dropOff: { total: 4, lobby: 1, round1: 1, midGame: 0, finished: 2, lobbyPct: 25.0, round1Pct: 25.0, midGamePct: 0.0, finishedPct: 50.0 }
                },
                {
                  gameId: "starshot", title: "Shooting Stars", icon: "🌠", published: true,
                  roomsCreated: 1, activatedRooms: 0, completedGames: 0, replays: 0,
                  roundsPlayed: 0, activatedPlayers: 0,
                  activationRatePct: 0.0, completionRatePct: null, replayRatePct: null,
                  avgRounds: null, avgPlayers: null,
                  dropOff: { total: 0, lobby: 0, round1: 0, midGame: 0, finished: 0, lobbyPct: null, round1Pct: null, midGamePct: null, finishedPct: null }
                }
              ];
              return {
                generatedAt: Date.now(),
                health: { status: "ok", activePlayers: 0, activeRooms: 0, activeSse: 0, uniqueLiveIps: 0, uptimeSeconds: 10 },
                summary: { allTimePlays: 0, publishedGames: 1, today: {}, last7d: {}, last30d: {} },
                limits: {},
                liveRooms: [],
                games: [],
                timeline: [],
                ranking: { date: "2026-12-28", windowDays: 14 },
                feedback: { total: 0, bugs: 0, features: 0 },
                deployment: {},
                growth: {
                  today: {}, last7d: {}, last30d: {}, rates7d: {}, rates30d: {},
                  healthBadges7d: [], healthBadges30d: [],
                  attribution7d: [], attribution30d: [],
                  gameFunnel7d: empty ? emptyFunnel : populated7d,
                  gameFunnel30d: empty ? emptyFunnel : populated7d,
                  partySizes7d: empty
                    ? { total: 0, counts: { "2": 0, "3-4": 0, "5-8": 0, "9+": 0 }, buckets: [] }
                    : {
                        total: 3,
                        counts: { "2": 1, "3-4": 1, "5-8": 1, "9+": 0 },
                        buckets: [
                          { key: "2", label: "2 players", count: 1, sharePct: 33.3 },
                          { key: "3-4", label: "3–4 players", count: 1, sharePct: 33.3 },
                          { key: "5-8", label: "5–8 players", count: 1, sharePct: 33.3 },
                          { key: "9+", label: "9+ players", count: 0, sharePct: 0.0 },
                        ]
                      },
                  partySizes30d: empty
                    ? { total: 0, counts: { "2": 0, "3-4": 0, "5-8": 0, "9+": 0 }, buckets: [] }
                    : {
                        total: 3,
                        counts: { "2": 1, "3-4": 1, "5-8": 1, "9+": 0 },
                        buckets: [
                          { key: "2", label: "2 players", count: 1, sharePct: 33.3 },
                          { key: "3-4", label: "3–4 players", count: 1, sharePct: 33.3 },
                          { key: "5-8", label: "5–8 players", count: 1, sharePct: 33.3 },
                          { key: "9+", label: "9+ players", count: 0, sharePct: 0.0 },
                        ]
                      },
                  partySizesDaily: empty ? [] : [{ date: "2026-12-28", "2": 1, "3-4": 1, "5-8": 1, "9+": 0, total: 3 }],
                  gameSwitches7d: empty ? { total: 0, pairs: [] } : {
                    total: 2,
                    pairs: [{ fromGameId: "great-minds", fromTitle: "Think Alike", fromIcon: "🧠", toGameId: "quick-bluff", toTitle: "Quick Bluff", toIcon: "🎭", count: 2, sharePct: 100.0 }]
                  },
                  gameSwitches30d: empty ? { total: 0, pairs: [] } : {
                    total: 2,
                    pairs: [{ fromGameId: "great-minds", fromTitle: "Think Alike", fromIcon: "🧠", toGameId: "quick-bluff", toTitle: "Quick Bluff", toIcon: "🎭", count: 2, sharePct: 100.0 }]
                  },
                },
              };
            }

            async function run(empty) {
              const container = {};
              const listeners = {};
              const fakeEls = (selector) => {
                if (selector === "[data-game-funnel-range]") {
                  return [
                    { dataset: { gameFunnelRange: "7" }, addEventListener: (_, fn) => { listeners.range7 = fn; } },
                    { dataset: { gameFunnelRange: "30" }, addEventListener: (_, fn) => { listeners.range30 = fn; } },
                  ];
                }
                if (selector === "[data-party-daily]") {
                  const el = { open: false, addEventListener: (_, fn) => { listeners.toggleDaily = () => { el.open = true; fn(); }; } };
                  return [el];
                }
                if (selector === "[data-gf-sort]") {
                  const th = {
                    dataset: { gfSort: "activation" },
                    addEventListener: (ev, fn) => {
                      if (ev === "keydown") listeners.sortKeydown = fn;
                    },
                  };
                  return [th];
                }
                return [];
              };
              const context = vm.createContext({
                window: { location: { hash: "", search: "", pathname: "/admin" } },
                URLSearchParams,
                document: {
                  getElementById: (id) => (id === "admin-analytics-root" ? container : null),
                  querySelectorAll: fakeEls,
                  visibilityState: "visible",
                },
                setInterval: () => 1,
                clearInterval: () => {},
                fetch: async (url) => response(url === "/api/analytics/config" ? { authenticated: true, user: { email: "admin@test" } } : makeOverview(empty)),
              });
              vm.runInContext(source, context);
              context.window.ChaiAdmin.setActiveTab("analytics", { silent: true });
              context.window.ChaiAdmin.mountFullView();
              for (let i = 0; i < 6; i++) await new Promise(setImmediate);
              return { html: container.innerHTML, listeners, getHtml: () => container.innerHTML };
            }

            (async () => {
              // 1. Empty state messages match design note
              const emptyRes = await run(true);
              assert.ok(emptyRes.html.includes("Per-Game Funnel &amp; Drop-off"));
              assert.ok(emptyRes.html.includes("No non-test rooms recorded in this window yet."));
              assert.ok(emptyRes.html.includes("No ended or idle rooms recorded in this window yet."));
              assert.ok(emptyRes.html.includes("No activated rooms (2+ players, 1+ round) in this window yet."));
              assert.ok(emptyRes.html.includes("No game switches recorded in this window yet."));

              // 2. Populated state renders metrics, em-dash for zero denominators, and preserves 7d + Daily breakdown open state
              const popRes = await run(false);
              assert.ok(popRes.html.includes("Think Alike"));
              assert.ok(popRes.html.includes("75.0%"));
              assert.ok(popRes.html.includes("66.7%"));
              assert.ok(popRes.html.includes("50.0%"));
              assert.ok(popRes.html.includes("4.0"));
              assert.ok(popRes.html.includes("Room Drop-off by Phase"));
              assert.ok(popRes.html.includes("Party Size Distribution"));
              assert.ok(popRes.html.includes("3–4 players"));
              assert.ok(popRes.html.includes("Top Game Switches"));
              assert.ok(popRes.html.includes("2 back-to-back switches in the same room (last 30 days, UTC)"));
              assert.ok(popRes.html.includes("Quick Bluff"));
              assert.ok(!popRes.html.includes("NaN"));
              assert.ok(!popRes.html.includes("Infinity"));

              // Toggle Daily breakdown open, sort via keyboard Enter, & switch to 7d -> verify all persist across repaint
              assert.ok(popRes.html.includes('aria-pressed="true">30d</button>'));
              assert.ok(popRes.html.includes('data-gf-sort="rooms" tabindex="0" aria-sort="descending"'));
              popRes.listeners.toggleDaily();
              popRes.listeners.sortKeydown({ key: "Enter", preventDefault: () => {} });
              popRes.listeners.range7();
              const afterToggle = popRes.getHtml();
              assert.ok(afterToggle.includes("last 7 days, UTC"));
              assert.ok(afterToggle.includes('aria-pressed="true">7d</button>'));
              assert.ok(afterToggle.includes('data-gf-sort="activation" tabindex="0" aria-sort="descending"'));
              assert.match(afterToggle, /<details class="admin-party-daily" data-party-daily open>/);
            })().catch((err) => { console.error(err); process.exitCode = 1; });
        """
        result = subprocess.run(["node", "-e", harness, str(js)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
