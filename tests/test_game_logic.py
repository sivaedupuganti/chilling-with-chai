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
        self.assertEqual(room["settings"].pop("greatMindsScoring"), "pairs")
        # Snapshots written before the scoring toggle still use Pairs.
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

        # Round 2 triggers win at 6 via manual host merge of distinct synonyms
        start_round(room)
        submit_answer(room, "p1", "Couch")
        submit_answer(room, "p2", "Sofa")
        submit_answer(room, "p3", "Red")
        submit_answer(room, "p4", "Blue")
        enter_reveal(room)

        couch_g = next(g for g in room["groups"] if g["label"] == "COUCH")
        sofa_g = next(g for g in room["groups"] if g["label"] == "SOFA")
        self.assertTrue(merge_groups(room, sofa_g["id"], couch_g["id"]))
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

    def test_herd_scoring_matches_reveal_after_group_edits(self):
        room = create_room("HERD", "host-1")
        room["settings"]["greatMindsScoring"] = "herd"
        for pid in ("p1", "p2", "p3", "p4", "p5"):
            add_or_reconnect_player(room, pid, pid)
        start_round(room)
        for player, answer in zip(room["players"], ("Choclate", "Chocolate", "Chocolate", "Pizza", "Pizza")):
            submit_answer(room, player["id"], answer)
        enter_reveal(room)

        def reveal_points():
            return {g["label"]: g["points"] for g in serialize_room_for_client(room, "p1")["groups"]}

        self.assertEqual(reveal_points(), {"CHOCOLATE": 1, "PIZZA": 0})
        chocolate = next(g for g in room["groups"] if g["label"] == "CHOCOLATE")
        self.assertTrue(split_player_from_group(room, chocolate["id"], "p1"))
        self.assertTrue(all(points == 0 for points in reveal_points().values()))

        single = next(g for g in room["groups"] if g["playerIds"] == ["p1"])
        self.assertTrue(merge_groups(room, single["id"], chocolate["id"]))
        self.assertEqual(reveal_points(), {"CHOCOLATE": 1, "PIZZA": 0})
        self.assertTrue(finalize_round_scores(room))
        self.assertEqual([p["score"] for p in room["players"]], [1, 1, 1, 0, 0])

    def test_herd_tie_awards_no_points(self):
        room = create_room("TIED", "host-1")
        room["settings"]["greatMindsScoring"] = "herd"
        for pid in ("p1", "p2", "p3", "p4"):
            add_or_reconnect_player(room, pid, pid)
        start_round(room)
        for player, answer in zip(room["players"], ("Sun", "Sun", "Moon", "Moon")):
            submit_answer(room, player["id"], answer)
        enter_reveal(room)
        self.assertEqual([g["points"] for g in serialize_room_for_client(room, "p1")["groups"]], [0, 0])
        self.assertTrue(finalize_round_scores(room))
        self.assertEqual([p["score"] for p in room["players"]], [0, 0, 0, 0])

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

    def test_auto_spell_fix_groups_misspellings_and_variants(self):
        room = create_room("SPEL", "host-1")
        add_or_reconnect_player(room, "p1", "Maya")
        add_or_reconnect_player(room, "p2", "Leo")
        add_or_reconnect_player(room, "p3", "Sam")
        add_or_reconnect_player(room, "p4", "Zoe")
        add_or_reconnect_player(room, "p5", "Ava")
        add_or_reconnect_player(room, "p6", "Eli")
        add_or_reconnect_player(room, "p7", "Max")

        start_round(room)
        # Two different misspellings of the same word -> fixed to CHOCOLATE & grouped (+3)
        submit_answer(room, "p1", "Choclate")
        submit_answer(room, "p2", "Chocolat")
        # US / UK spelling variants -> auto-grouped (+3)
        submit_answer(room, "p3", "Color")
        submit_answer(room, "p4", "Colour")
        # Compound spacing + plural -> auto-grouped (+3)
        submit_answer(room, "p5", "Ice cream")
        submit_answer(room, "p6", "Icecream")
        # Solo misspelled answer -> spell-fixed on its own card
        submit_answer(room, "p7", "Strawbery")

        enter_reveal(room)
        by_label = {g["label"]: g for g in room["groups"]}
        self.assertIn("CHOCOLATE", by_label)
        self.assertEqual(set(by_label["CHOCOLATE"]["playerIds"]), {"p1", "p2"})
        self.assertTrue(by_label["CHOCOLATE"]["spellFixed"])
        self.assertEqual(by_label["CHOCOLATE"]["corrections"], {"p1": "Choclate", "p2": "Chocolat"})

        self.assertIn("COLOR", by_label)
        self.assertEqual(set(by_label["COLOR"]["playerIds"]), {"p3", "p4"})
        self.assertEqual(by_label["COLOR"]["corrections"], {"p4": "Colour"})

        self.assertIn("ICE CREAM", by_label)
        self.assertEqual(set(by_label["ICE CREAM"]["playerIds"]), {"p5", "p6"})

        self.assertIn("STRAWBERRY", by_label)
        self.assertEqual(by_label["STRAWBERRY"]["playerIds"], ["p7"])
        self.assertTrue(by_label["STRAWBERRY"]["spellFixed"])
        self.assertEqual(by_label["STRAWBERRY"]["corrections"], {"p7": "Strawbery"})

        # Serialized reveal exposes corrections and spellFixed
        view = serialize_room_for_client(room, "host-1")
        choc_out = next(g for g in view["groups"] if g["label"] == "CHOCOLATE")
        self.assertTrue(choc_out["spellFixed"])
        self.assertEqual(choc_out["corrections"]["p1"], "Choclate")

        # Host can still split a spell-merged group
        self.assertTrue(split_player_from_group(room, by_label["COLOR"]["id"], "p4"))
        labels_after = {g["label"] for g in room["groups"]}
        self.assertIn("COLOUR", labels_after)

    def test_spell_fix_oov_and_no_false_merges(self):
        room = create_room("SAFE", "host-1")
        add_or_reconnect_player(room, "p1", "A")
        add_or_reconnect_player(room, "p2", "B")
        add_or_reconnect_player(room, "p3", "C")
        add_or_reconnect_player(room, "p4", "D")
        add_or_reconnect_player(room, "p5", "E")
        add_or_reconnect_player(room, "p6", "F")
        add_or_reconnect_player(room, "p7", "G")
        add_or_reconnect_player(room, "p8", "H")

        start_round(room)
        # Distinct valid 1-edit words MUST NOT merge
        submit_answer(room, "p1", "House")
        submit_answer(room, "p2", "Mouse")
        submit_answer(room, "p3", "Night")
        submit_answer(room, "p4", "Light")
        # Distinct short valid cultural word MUST NOT be altered
        submit_answer(room, "p5", "Chai")
        # OOV proper noun + typo SHOULD merge
        submit_answer(room, "p6", "Pikachu")
        submit_answer(room, "p7", "Pikachuu")
        # Regular plural matches singular (Cookie / Cookies)
        submit_answer(room, "p8", "Cookies")

        enter_reveal(room)
        by_label = {g["label"]: g for g in room["groups"]}
        self.assertEqual(by_label["HOUSE"]["playerIds"], ["p1"])
        self.assertEqual(by_label["MOUSE"]["playerIds"], ["p2"])
        self.assertEqual(by_label["NIGHT"]["playerIds"], ["p3"])
        self.assertEqual(by_label["LIGHT"]["playerIds"], ["p4"])
        self.assertEqual(by_label["CHAI"]["playerIds"], ["p5"])
        self.assertFalse(by_label["CHAI"]["spellFixed"])
        self.assertEqual(set(by_label["PIKACHU"]["playerIds"]), {"p6", "p7"})
        self.assertTrue(by_label["PIKACHU"]["spellFixed"])
        self.assertEqual(by_label["COOKIES"]["playerIds"], ["p8"])

        # Round 2: Cookie and Cookies auto-group together
        start_round(room)
        submit_answer(room, "p1", "Cookie")
        submit_answer(room, "p2", "Cookies")
        submit_answer(room, "p3", "Café")
        submit_answer(room, "p4", "Cafe")
        enter_reveal(room)
        by_label2 = {g["label"]: g for g in room["groups"]}
        self.assertEqual(set(by_label2["COOKIE"]["playerIds"]), {"p1", "p2"})
        self.assertEqual(set(by_label2["CAFE"]["playerIds"]), {"p3", "p4"})


if __name__ == "__main__":
    unittest.main()
