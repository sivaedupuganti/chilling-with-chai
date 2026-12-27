import os
import unittest
from pathlib import Path
from unittest import mock

from server import app as app_mod


class TestMinimumPlayers(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"APP_ENV": "production", "K_SERVICE": ""})
        env.start()
        self.addCleanup(env.stop)

    def _room(self, game_id, players=1):
        _, created = app_mod.handle_action({"type": "create_room", "gameId": game_id, "clientId": "mp-0"})
        self.code = created["code"]
        self.addCleanup(app_mod.rooms.pop, self.code, None)
        for i in range(players):
            self._act("join_room", f"mp-{i}", name=f"P{i}")
        return app_mod.rooms[self.code]

    def _act(self, action, client="mp-0", **extra):
        return app_mod.handle_action({"type": action, "code": self.code, "clientId": client, **extra})

    def test_one_player_plays_a_whole_round_without_bots(self):
        for game_id in ("melody-movie-maestro", "flag-quest"):
            with self.subTest(game_id):
                room = self._room(game_id)
                self.assertEqual(self._act("rejoin")[1]["room"]["minPlayers"], 1)
                self.assertEqual(self._act("start_game")[0], 200)
                self.assertEqual([p["name"] for p in room["players"]], ["P0"])
                self._act("submit_answer", answer=str(room["currentPrompt"]["answerIndex"]))
                self.assertNotEqual(room["phase"], "writing")
                self._act("lock_scores")
                self.assertGreater(room["players"][0]["score"], 0)

    def test_production_never_fills_up_with_bots(self):
        for game_id, players, needed in (("great-minds", 1, 2), ("starshot", 1, 2), ("quick-bluff", 2, 3), ("flag-quest", 0, 1)):
            with self.subTest(game_id):
                room = self._room(game_id, players)
                status, reply = self._act("start_game")
                self.assertEqual(status, 400)
                self.assertIn(f"at least {needed} player", reply["message"])
                self.assertEqual((room["phase"], len(room["players"])), ("lobby", players))

    def test_staging_still_fills_up_with_bots(self):
        room = self._room("quick-bluff")
        with mock.patch.dict(os.environ, {"APP_ENV": "staging"}):
            self.assertEqual(self._act("start_game")[0], 200)
        self.assertEqual(len(room["players"]), 3)

    def test_team_play_needs_two(self):
        self._room("trivia-showdown")
        self._act("update_settings", playMode="team")
        self.assertEqual(self._act("rejoin")[1]["room"]["minPlayers"], 2)

    def test_a_game_waits_when_too_few_are_left_and_goes_on_when_one_joins(self):
        room = self._room("great-minds", 2)
        self.assertEqual(self._act("start_game")[0], 200)
        room["players"][0]["score"] = 3
        self._act("leave_room", "mp-1")
        self.assertTrue(self._act("rejoin")[1]["room"]["waitingForPlayers"])
        self.assertIsNone(room["roundEndsAt"])
        for action in ("submit_answer", "reveal_now", "next_round"):
            self.assertEqual(self._act(action, answer="PIE")[0], 400, action)
        self._act("join_room", "mp-2", name="New")
        self.assertNotIn("waitingForPlayers", room)
        self.assertEqual((room["phase"], room["round"], room["players"][0]["score"]), ("writing", 1, 3))
        self.assertEqual(self._act("submit_answer", "mp-2", answer="PIE")[0], 200)

    def test_every_game_takes_a_newcomer_after_waiting(self):
        for game_id, players in (("imposter-word", 3), ("english-codenames", 4), ("mind-dial", 2), ("most-likely-to", 3)):
            with self.subTest(game_id):
                room = self._room(game_id, players)
                if game_id == "english-codenames":
                    for i, p in enumerate(room["players"]):
                        p["team"], p["cnRole"] = ("red", "blue")[i % 2], "spymaster" if i < 2 else "operative"
                self.assertEqual(self._act("start_game")[0], 200)
                while not room.get("waitingForPlayers"):
                    self._act("kick_player", playerId=room["players"][0]["id"])
                for i in range(players - len(room["players"])):
                    self._act("join_room", f"late-{i}", name=f"Late{i}")
                self.assertNotIn("waitingForPlayers", room)
                self.assertEqual(room["round"], 1)
                self.assertEqual(len(room["players"]), players)

    def test_switching_games_leaves_the_pause_behind(self):
        room = self._room("quick-bluff", 3)
        self.assertEqual(self._act("start_game")[0], 200)
        self._act("leave_room", "mp-2")
        self.assertTrue(room["waitingForPlayers"])
        self.assertEqual(self._act("switch_game", gameId="great-minds")[0], 200)
        self.assertNotIn("waitingForPlayers", room)
        self.assertEqual(self._act("start_game")[0], 200)

    def test_the_rocket_launch_does_not_hide_the_pause(self):
        app_js = (Path(__file__).resolve().parent.parent / "public" / "app.js").read_text(encoding="utf-8")
        self.assertIn('phase === "reveal" && !state.room.waitingForPlayers', app_js)


if __name__ == "__main__":
    unittest.main()
