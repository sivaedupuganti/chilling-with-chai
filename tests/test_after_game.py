"""After a game: guests start their own room, and the final screen of the old one stays intact."""

import unittest

from server import app as app_mod
from server.game_logic import Phases
from server.seo_pages import get_seo_landing_route


class TestAfterGame(unittest.TestCase):
    def setUp(self):
        _, created = app_mod.handle_action({"type": "create_room", "gameId": "flag-quest", "clientId": "ag-0", "testRoom": True})
        self.code = created["code"]
        self.addCleanup(app_mod.rooms.pop, self.code, None)
        for i in range(3):
            self._act("join_room", f"ag-{i}", name=f"P{i}")
        self.room = app_mod.rooms[self.code]

    def _act(self, action, client="ag-0", **extra):
        return app_mod.handle_action({"type": action, "code": self.code, "clientId": client, **extra})

    def _finish(self):
        self._act("start_game")
        self.room["settings"]["targetScore"] = 1
        for i in range(3):
            self._act("submit_answer", f"ag-{i}", answer=str(self.room["currentPrompt"]["answerIndex"]))
        self._act("lock_scores")
        self.assertEqual(self.room["phase"], Phases.FINISHED)

    def _names(self):
        return sorted(p["name"] for p in self._act("rejoin")[1]["room"]["players"])

    def test_result_keeps_guests_who_left_until_the_room_plays_again(self):
        for again in ("start_game", "next_round", "reset_game"):
            with self.subTest(again):
                self._finish()
                self.assertEqual(self._act("leave_room", "ag-2")[1]["type"], "left")
                self.assertEqual(self._names(), ["P0", "P1", "P2"])
                self._act(again)
                self.assertEqual(self._names(), ["P0", "P1"])
                self._act("reset_game")
                self._act("join_room", "ag-2", name="P2")

    def test_switching_games_drops_guests_who_left(self):
        self._finish()
        self._act("leave_room", "ag-2")
        self._act("switch_game", gameId="great-minds")
        self.assertEqual(self.room["gameId"], "great-minds")
        self.assertEqual(self._names(), ["P0", "P1"])

    def test_a_guest_who_comes_back_stays(self):
        self._finish()
        self._act("leave_room", "ag-2")
        self._act("join_room", "ag-2", name="P2")
        self._act("reset_game")
        self.assertEqual(self._names(), ["P0", "P1", "P2"])

    def test_room_closes_when_everyone_left(self):
        self._finish()
        for i in range(3):
            self._act("leave_room", f"ag-{i}")
        self.assertFalse(self.code in app_mod.rooms)

    def test_every_published_game_links_to_its_own_page(self):
        for game in app_mod.store.list_public_games():
            with self.subTest(game["id"]):
                _, made = app_mod.handle_action({"type": "create_room", "gameId": game["id"], "clientId": "ag-x", "testRoom": True})
                self.addCleanup(app_mod.rooms.pop, made["code"], None)
                self.assertEqual(get_seo_landing_route(made["room"]["gamePage"])[0], "game")


if __name__ == "__main__":
    unittest.main()
