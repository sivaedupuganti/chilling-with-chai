"""Unit tests for Great Minds game logic."""

import unittest

from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    all_active_players_locked,
    create_room,
    enter_reveal,
    finalize_round_scores,
    merge_groups,
    normalize_answer,
    rename_player,
    score_for_group_size,
    serialize_room_for_client,
    split_player_from_group,
    start_round,
    submit_answer,
)


class TestGreatMindsLogic(unittest.TestCase):
    def test_normalize_answer(self):
        self.assertEqual(normalize_answer("  Ice-Cream! "), "ice cream")
        self.assertEqual(normalize_answer("FOOTBALL"), "football")

    def test_scoring_rules(self):
        self.assertEqual(score_for_group_size(1), 0)
        self.assertEqual(score_for_group_size(2), 3)
        self.assertEqual(score_for_group_size(3), 1)
        self.assertEqual(score_for_group_size(5), 1)

    def test_full_round_and_privacy(self):
        room = create_room("ABCD", "host-1")
        room["settings"]["targetScore"] = 6
        add_or_reconnect_player(room, "p1", "Maya")
        add_or_reconnect_player(room, "p2", "Leo")
        add_or_reconnect_player(room, "p3", "Sam")
        add_or_reconnect_player(room, "p4", "Zoe")

        start_round(room)
        self.assertEqual(room["phase"], Phases.WRITING)
        self.assertIsNotNone(room["currentPrompt"])

        submit_answer(room, "p1", "Base")
        submit_answer(room, "p2", "  base! ")
        submit_answer(room, "p3", "Foot")

        # Privacy check: p1 cannot see p2/p3 answers while writing
        view_p1 = serialize_room_for_client(room, "p1")
        answers_seen = {p["id"]: p["answer"] for p in view_p1["players"]}
        self.assertEqual(answers_seen["p1"], "Base")
        self.assertEqual(answers_seen["p2"], "")
        self.assertEqual(answers_seen["p3"], "")

        self.assertFalse(all_active_players_locked(room))
        submit_answer(room, "p4", "Basket")
        self.assertTrue(all_active_players_locked(room))

        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.REVEAL)
        self.assertEqual(len(room["groups"]), 3)

        # Pair should sort first and score 3
        pair_group = room["groups"][0]
        self.assertEqual(len(pair_group["playerIds"]), 2)
        self.assertTrue(finalize_round_scores(room))
        self.assertEqual(room["phase"], Phases.SCORED)

        scores = {p["id"]: p["score"] for p in room["players"]}
        self.assertEqual(scores["p1"], 3)
        self.assertEqual(scores["p2"], 3)
        self.assertEqual(scores["p3"], 0)
        self.assertEqual(scores["p4"], 0)

        # Round 2 triggers win at 6
        start_round(room)
        submit_answer(room, "p1", "Color")
        submit_answer(room, "p2", "Colour")
        submit_answer(room, "p3", "Red")
        submit_answer(room, "p4", "Blue")
        enter_reveal(room)

        color_g = next(g for g in room["groups"] if g["label"] == "COLOR")
        colour_g = next(g for g in room["groups"] if g["label"] == "COLOUR")
        self.assertTrue(merge_groups(room, colour_g["id"], color_g["id"]))
        self.assertTrue(finalize_round_scores(room))
        self.assertEqual(room["phase"], Phases.FINISHED)
        self.assertEqual(len(room["winners"]), 2)

    def test_split_player(self):
        room = create_room("WXYZ", "host-1")
        add_or_reconnect_player(room, "p1", "A")
        add_or_reconnect_player(room, "p2", "B")
        start_round(room)
        submit_answer(room, "p1", "Sun")
        submit_answer(room, "p2", "sun")
        enter_reveal(room)
        self.assertEqual(len(room["groups"]), 1)
        gid = room["groups"][0]["id"]
        self.assertTrue(split_player_from_group(room, gid, "p2"))
        self.assertEqual(len(room["groups"]), 2)

    def test_rename_player_mid_game(self):
        room = create_room("NAME", "host-1")
        add_or_reconnect_player(room, "p1", "Maya")
        add_or_reconnect_player(room, "p2", "Leo")
        room["players"][0]["score"] = 6
        start_round(room)
        submit_answer(room, "p1", "Cake")

        self.assertIsNone(rename_player(room, "p1", "   "))
        updated = rename_player(room, "p1", "  Maya B.  ")
        self.assertIsNotNone(updated)
        self.assertEqual(updated["name"], "Maya B.")
        self.assertEqual(updated["score"], 6)
        self.assertTrue(updated["locked"])
        self.assertEqual(updated["answer"], "Cake")


if __name__ == "__main__":
    unittest.main()
