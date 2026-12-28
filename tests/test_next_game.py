"""The end of a game offers one next game that the people in the room can play."""

import unittest

from server import app as server_app
from server.game_logic import Phases, add_or_reconnect_player, create_room, switch_room_game


def finished_room(players):
    room = create_room("NEXT", "host-1")
    for i in range(players):
        add_or_reconnect_player(room, f"p{i}", f"Player {i}")
    room["phase"] = Phases.FINISHED
    return room


class TestNextGame(unittest.TestCase):
    def test_suggestion_fits_the_room_and_is_not_the_game_just_played(self):
        for players in (2, 3, 6):
            room = finished_room(players)
            pick = server_app.suggest_next_game(room)
            config = server_app.store.get_game(pick["id"])["live"]
            self.assertNotEqual(pick["id"], room["gameId"])
            self.assertLessEqual(config.get("minPlayers", 2), players)
            self.assertFalse(pick["id"].startswith("telugu-"))

    def test_recent_games_are_not_offered_again(self):
        room = finished_room(6)
        first = server_app.suggest_next_game(room)
        previous = room["gameId"]
        switch_room_game(room, server_app.store.get_game(first["id"])["live"])
        self.assertNotIn(server_app.suggest_next_game(room)["id"], (first["id"], previous))

    def test_only_the_host_of_a_finished_game_gets_it(self):
        room = finished_room(3)
        self.assertIn("nextGame", server_app.room_view(room, "host-1"))
        self.assertNotIn("nextGame", server_app.room_view(room, "p0"))
        room["phase"] = Phases.LOBBY
        self.assertNotIn("nextGame", server_app.room_view(room, "host-1"))


if __name__ == "__main__":
    unittest.main()
