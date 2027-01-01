"""The host can end a game partway (#337)."""

import unittest

from server import app as app_mod

HOST, ASHA = ("host-000000000000", "asha-000000000000")


class EndGameTests(unittest.TestCase):
    def setUp(self):
        _, created = app_mod.handle_action({"type": "create_room", "gameId": "great-minds", "clientId": HOST, "testRoom": True})
        self.code = created["code"]
        self.addCleanup(app_mod.rooms.pop, self.code, None)
        self._act("join_room", ASHA, name="Asha")
        self._act("join_as_player", HOST, name="Ben")
        self._act("start_game", HOST)
        self.room = app_mod.rooms[self.code]

    def _act(self, action, client, **extra):
        return app_mod.handle_action({"type": action, "code": self.code, "clientId": client, **extra})

    def test_the_host_ends_a_game_partway(self):
        self.assertNotEqual(self.room["phase"], "lobby")
        self.room["players"][0]["score"] = 3
        self.assertEqual(self._act("end_game", HOST)[0], 200)
        self.assertEqual((self.room["phase"], self.room["round"]), ("lobby", 0))
        self.assertEqual({p["score"] for p in self.room["players"]}, {0})

    def test_a_paused_game_can_be_ended(self):
        self.room["waitingForPlayers"] = True
        self.assertEqual(self._act("end_game", HOST)[0], 200)
        self.assertEqual(self.room["phase"], "lobby")

    def test_only_the_host_can_end_it(self):
        phase = self.room["phase"]
        self.assertEqual(self._act("end_game", ASHA)[0], 403)
        self.assertEqual(self.room["phase"], phase)


if __name__ == "__main__":
    unittest.main()
