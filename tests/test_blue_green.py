"""Unit tests for Blue/Green zero-downtime deployment support:
- Per-room atomic snapshot serialization/deserialization (including Starshot sets & caches)
- Simulated Blue -> Green cutover with graceful drain & SSE reconnect hint
- Lazy room hydration on Green without dropping players, scores, or mid-round state
- Health check endpoint payload & stale snapshot expiration
"""

import copy
import http.client
import os
import queue
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    create_room,
    enter_reveal,
    finalize_round_scores,
    reset_game,
    serialize_room_for_client,
    start_round,
    submit_answer,
)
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

    def test_same_answer_keeps_legacy_scoring_until_replay(self):
        for code, old_mode, expected in (
            ("PAIR", "pairs", 3), ("HERD", "herd", 1), ("OLDG", None, 3),
        ):
            with self.subTest(old_mode=old_mode):
                active = create_room(code, "host")
                active.update(gameTitle="Great Minds", gameTagline="Old tagline")
                active["settings"]["greatMindsScoring"] = old_mode
                if old_mode is None:
                    active["settings"].pop("greatMindsScoring")
                for player in ("p1", "p2"):
                    add_or_reconnect_player(active, player, player)
                start_round(active)
                for player in ("p1", "p2"):
                    submit_answer(active, player, "Apple")
                enter_reveal(active)
                self.assertTrue(self.snap_store.save_room(active))
                self.addCleanup(app_mod.rooms.pop, code, None)

                restored = app_mod.get_or_restore_room(code)
                view = serialize_room_for_client(restored, "p1")
                self.assertEqual(view["gameTitle"], "Same Answer")
                self.assertEqual(view["gamePage"], "/games/great-minds")
                self.assertIn("largest" if old_mode == "herd" else "Pairs", view["gameTagline"])
                self.assertEqual(view["groups"][0]["points"], expected)
                self.assertTrue(finalize_round_scores(restored))
                self.assertEqual([player["score"] for player in restored["players"]], [expected, expected])

                reset_game(restored)
                self.assertEqual(restored["settings"]["greatMindsScoring"], "matches")
                self.assertIn("1 point for each other player", restored["gameTagline"])
                self.assertEqual([player["score"] for player in restored["players"]], [0, 0])
                start_round(restored)
                for player in ("p1", "p2"):
                    submit_answer(restored, player, "Apple")
                enter_reveal(restored)
                self.assertEqual(serialize_room_for_client(restored, "p1")["groups"][0]["points"], 1)

    def test_restored_unused_same_answer_lobby_uses_new_scoring(self):
        lobby = create_room("OLDL", "host")
        lobby.update(gameTitle="Great Minds", gameTagline="Old tagline")
        lobby["settings"].update(greatMindsScoring="herd", timerSeconds=30)
        self.assertTrue(self.snap_store.save_room(lobby))
        self.addCleanup(app_mod.rooms.pop, "OLDL", None)

        restored = app_mod.get_or_restore_room("OLDL")
        self.assertEqual(restored["gameTitle"], "Same Answer")
        self.assertIn("1 point for each other player", restored["gameTagline"])
        self.assertEqual(restored["settings"]["greatMindsScoring"], "matches")
        self.assertEqual(restored["settings"]["timerSeconds"], 30)

    def test_renamed_code_rush_rooms_resume_mid_round_with_the_same_board(self):
        for code, game_id, old_title, new_title, game_page in (
            ("CRUE", "english-codenames", "English Codenames", "Code Rush", "/games/code-rush"),
            ("CRUT", "telugu-codenames", "తెలుగు Codenames", "తెలుగు Code Rush", "/games/telugu-code-rush"),
        ):
            with self.subTest(game_id=game_id):
                cfg = app_mod.store.get_game(game_id)["live"]
                cfg.update(title=old_title, tagline="Old tagline")
                room = create_room(code, "host", cfg)
                player = add_or_reconnect_player(room, "spy", "Spy")
                start_round(room)
                player.update(team=room["codenames"]["turn"], cnRole="spymaster", score=4)
                original_board = copy.deepcopy(room["codenames"]["board"])
                self.assertTrue(self.snap_store.save_room(room))
                self.addCleanup(app_mod.rooms.pop, code, None)

                status, _ = app_mod.handle_action(
                    {"type": "cn_give_clue", "clientId": "spy", "code": code, "word": "HINT", "count": 1}
                )
                self.assertEqual(status, 200)
                resumed = app_mod.rooms[code]
                self.assertEqual(resumed["codenames"]["board"], original_board)
                self.assertEqual(resumed["codenames"]["clue"]["word"], "HINT")
                self.assertEqual(resumed["players"][0]["score"], 4)

                payload = serialize_room_for_client(resumed, "spy")
                self.assertEqual((payload["gameId"], payload["gameTitle"], payload["gamePage"]),
                                 (game_id, new_title, game_page))
                self.assertEqual(payload["gameTagline"], "One-word clues. Race to find your team’s words.")
                self.assertEqual(payload["phase"], Phases.WRITING)

    def test_rooms_move_to_the_live_version_and_back_after_a_rollback(self):
        _, created = app_mod.handle_action(
            {"type": "create_room", "clientId": "host-mv", "gameId": "great-minds", "joinAsPlayer": True, "name": "Maya"}
        )
        code = created["code"]
        q_client = queue.Queue(maxsize=10)
        app_mod.subscribers[code] = [("host-mv", q_client)]
        try:
            self.snap_store.flush_dirty(dict(app_mod.rooms))
            # The new version is live, has the room and already saved a newer score.
            newer = self.snap_store.load_room(code)
            newer["players"][0]["score"] = 7
            self.snap_store.save_room(newer)

            self.assertGreaterEqual(app_mod.hand_off_rooms(), 1)
            self.assertEqual(q_client.get_nowait(), {"type": "reconnect"})
            self.assertNotIn(code, app_mod.rooms)
            app_mod.begin_graceful_drain()  # shutting down must not save an old copy either
            self.assertEqual(app_mod.get_or_restore_room(code)["players"][0]["score"], 7)
        finally:
            app_mod.rooms.pop(code, None)
            app_mod.subscribers.pop(code, None)

    def test_only_a_version_that_was_live_hands_off_its_rooms(self):
        def handoffs(*seen):
            answers, calls = iter(seen), []

            def live():
                answer = next(answers, None)
                if answer is None:
                    raise StopIteration
                return answer

            with patch.dict(os.environ, {"K_REVISION": "blue"}), patch.dict(app_mod.rooms, {"ABCD": {}}), \
                    patch.object(app_mod.time, "sleep", lambda _s: None), patch.object(app_mod, "live_revision", live), \
                    patch.object(app_mod, "hand_off_rooms", lambda: calls.append(1) or 0):
                with self.assertRaises(StopIteration):
                    app_mod.watch_live_revision()
            return len(calls)

        self.assertEqual(handoffs("blue", "blue", "green", "green"), 2)
        self.assertEqual(handoffs("other", "other"), 0)  # still being tested on its own address
        self.assertEqual(handoffs("blue", "", "blue"), 0)  # an unreadable answer changes nothing
        self.assertEqual(handoffs("blue", "green", "blue", "blue"), 1)

    def test_a_broken_answer_does_not_stop_the_watcher(self):
        for error in (http.client.BadStatusLine("x"), http.client.IncompleteRead(b""), OSError()):
            with patch.object(app_mod.urllib.request, "urlopen", side_effect=error):
                self.assertEqual(app_mod.live_revision(), "")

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
