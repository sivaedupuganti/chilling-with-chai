"""Unit tests for Blue/Green zero-downtime deployment support:
- Per-room atomic snapshot serialization/deserialization (including Starshot sets & caches)
- Simulated Blue -> Green cutover with graceful drain & SSE reconnect hint
- Lazy room hydration on Green without dropping players, scores, or mid-round state
- Health check endpoint payload & stale snapshot expiration
"""

import queue
import tempfile
import time
import unittest
from pathlib import Path

import server.app as app_mod
from server.game_logic import Phases, create_room, start_round, submit_answer
from server.room_persistence import ROOM_TTL_MS, RoomSnapshotStore


class TestBlueGreenDeployment(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.snap_store = RoomSnapshotStore(Path(self._tmp.name) / "rooms")
        self._orig_store = app_mod.room_snapshots
        self._orig_draining = app_mod.is_draining
        app_mod.room_snapshots = self.snap_store
        app_mod.is_draining = False

    def tearDown(self):
        app_mod.room_snapshots = self._orig_store
        app_mod.is_draining = self._orig_draining
        self._tmp.cleanup()

    def test_starshot_room_snapshot_roundtrip(self):
        room = create_room("SNAP", "host-1", game_config={"id": "starshot", "template": "starshot", "title": "Shooting Stars"})
        room["starshotInFlight"].add((1, "p1", "quokka"))
        room["starshotLiveCache"][("p1", "quokka")] = {"valid": True, "canonical": "Quokka", "tier": "lunar"}

        self.assertTrue(self.snap_store.save_room(room))
        loaded = self.snap_store.load_room("SNAP")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["code"], "SNAP")
        self.assertIsInstance(loaded["starshotInFlight"], set)
        self.assertEqual(len(loaded["starshotInFlight"]), 0)
        self.assertEqual(loaded["starshotLiveCache"][("p1", "quokka")]["canonical"], "Quokka")

    def test_blue_to_green_mid_game_handoff_and_health(self):
        # 1. Blue revision creates a room, joins players, starts a round, and scores a point
        st, created = app_mod.handle_action({"type": "create_room", "clientId": "host-bg", "gameId": "great-minds"})
        self.assertEqual(st, 200)
        code = created["code"]
        q_client = queue.Queue(maxsize=10)
        try:
            app_mod.handle_action({"type": "join_room", "clientId": "p1", "code": code, "name": "Maya"})
            app_mod.handle_action({"type": "join_room", "clientId": "p2", "code": code, "name": "Leo"})
            app_mod.handle_action({"type": "start_game", "clientId": "host-bg", "code": code})
            app_mod.handle_action({"type": "submit_answer", "clientId": "p1", "code": code, "answer": "Chocolate"})
            app_mod.rooms[code]["players"][0]["score"] = 9
            app_mod.subscribers[code] = [("p1", q_client)]

            health = app_mod.get_health_payload()
            self.assertEqual(health["status"], "ok")
            self.assertFalse(health["draining"])
            self.assertGreaterEqual(health["activeRooms"], 1)
            self.assertGreaterEqual(health["activePlayers"], 2)

            # 2. Blue receives SIGTERM -> flushes room snapshot & sends SSE reconnect hint
            saved = app_mod.begin_graceful_drain()
            self.assertGreaterEqual(saved, 1)
            self.assertTrue(app_mod.get_health_payload()["draining"])
            self.assertEqual(q_client.get_nowait(), {"type": "reconnect"})

            # 3. Simulate Green booting with completely empty in-memory rooms
            app_mod.rooms.pop(code, None)
            app_mod.subscribers.pop(code, None)
            app_mod.is_draining = False

            # 4. Player 2 submits answer on Green -> Green lazily hydrates room seamlessly!
            st_sub, resp_sub = app_mod.handle_action(
                {"type": "submit_answer", "clientId": "p2", "code": code, "answer": "Choclate"}
            )
            self.assertEqual(st_sub, 200)
            self.assertTrue(resp_sub.get("ok"))

            # Both players' scores, prompt, and auto-spell-matched Reveal survive cutover intact!
            restored = app_mod.rooms.get(code)
            self.assertIsNotNone(restored)
            self.assertEqual(restored["phase"], Phases.REVEAL)
            p1_after = next(p for p in restored["players"] if p["id"] == "p1")
            self.assertEqual(p1_after["score"], 9)
            self.assertEqual(restored["groups"][0]["label"], "CHOCOLATE")
            self.assertEqual(set(restored["groups"][0]["playerIds"]), {"p1", "p2"})
        finally:
            app_mod.rooms.pop(code, None)
            app_mod.subscribers.pop(code, None)

    def test_expired_room_snapshot_not_resurrected(self):
        room = create_room("OLD1", "host-old")
        room["updatedAt"] = int(time.time() * 1000) - ROOM_TTL_MS - 60_000
        self.assertTrue(self.snap_store.save_room(room))
        self.assertIsNone(self.snap_store.load_room("OLD1"))
        self.assertFalse((self.snap_store.rooms_dir / "OLD1.json").exists())

    def test_empty_room_cleaned_up_on_last_leave_and_excluded_from_active_rooms(self):
        before = app_mod.get_health_payload()["activeRooms"]
        st, created = app_mod.handle_action(
            {"type": "create_room", "clientId": "host-empty", "gameId": "great-minds", "joinAsPlayer": True, "name": "Host"}
        )
        self.assertEqual(st, 200)
        code = created["code"]
        try:
            self.assertEqual(app_mod.get_health_payload()["activeRooms"], before + 1)
            # Leaving as the last player with no SSE subscribers removes the empty room immediately
            st_leave, _ = app_mod.handle_action({"type": "leave_room", "clientId": "host-empty", "code": code})
            self.assertEqual(st_leave, 200)
            self.assertNotIn(code, app_mod.rooms)
            self.assertEqual(app_mod.get_health_payload()["activeRooms"], before)

            # Even if an empty room exists in memory with 0 players and 0 SSE, activeRooms must not count it
            ghost = create_room("GHST", "host-ghost")
            app_mod.rooms["GHST"] = ghost
            self.assertEqual(app_mod.get_health_payload()["activeRooms"], before)
        finally:
            app_mod.rooms.pop(code, None)
            app_mod.rooms.pop("GHST", None)
            app_mod.subscribers.pop(code, None)
            app_mod.subscribers.pop("GHST", None)


if __name__ == "__main__":
    unittest.main()
