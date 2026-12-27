"""Most Likely To: secret votes, ties, titles and the question bank."""

import copy
import json
import unittest

from server import most_likely, store as store_mod
from server.builder import check_kids_friendly
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    all_active_players_locked,
    create_room,
    enter_reveal,
    finalize_round_scores,
    remove_player,
    rename_player,
    reset_game,
    serialize_room_for_client,
    skip_prompt,
    start_round,
    submit_answer,
    switch_room_game,
)
from server.most_likely_bank import MOST_LIKELY_PACKS, MOST_LIKELY_PROMPTS
from server.room_persistence import RoomSnapshotStore

GAMES = {g["id"]: g["live"] for g in store_mod._default_games()}


class TestMostLikely(unittest.TestCase):
    def _room(self, players=3, rounds=5):
        room = create_room("LIKE", "p0", game_config=copy.deepcopy(GAMES["most-likely-to"]))
        room["settings"]["roundCount"] = rounds
        for i in range(players):
            add_or_reconnect_player(room, f"p{i}", f"Player {i:02d}")
        start_round(room)
        return room

    def _vote(self, room, votes):
        for voter, target in votes.items():
            self.assertTrue(submit_answer(room, voter, target))
        enter_reveal(room)

    def _scores(self, room):
        return [p["score"] for p in room["players"]]

    def test_picking_the_favorite_scores_and_votes_are_forgotten(self):
        room = self._room(4)
        self._vote(room, {"p0": "p2", "p1": "p2", "p2": "p2", "p3": "p0"})
        self.assertEqual(self._scores(room), [1, 1, 1, 0])
        self.assertEqual([(t["playerId"], t["votes"]) for t in room["mostLikely"]["result"]["totals"]], [("p2", 3), ("p0", 1)])
        self.assertFalse(any(p["vote"] or p["answer"] for p in room["players"]))

    def test_nobody_receives_someone_elses_vote_or_what_gives_it_away(self):
        room = self._room(4)
        for voter, target in (("p0", "p2"), ("p1", "p2"), ("p2", "p3")):
            submit_answer(room, voter, target)
        for viewer in ("p0", "p3", "tv"):
            out = serialize_room_for_client(room, viewer)
            self.assertEqual(out["mostLikely"]["myVote"], {"p0": "p2"}.get(viewer, ""))
            self.assertIsNone(out["mostLikely"]["result"])
        enter_reveal(room)
        for viewer in ("p0", "p3", "tv"):
            out = serialize_room_for_client(room, viewer)
            for p in out["players"]:
                if p["id"] != viewer:
                    self.assertEqual((p["score"], p["lastDelta"], p["answer"]), (0, 0, ""))
            self.assertEqual([p["id"] for p in out["players"]], ["p0", "p1", "p2", "p3"])
        mine = next(p for p in serialize_room_for_client(room, "p0")["players"] if p["id"] == "p0")
        self.assertEqual((mine["score"], mine["lastDelta"]), (1, 1))

    def test_a_single_vote_is_not_shown(self):
        room = self._room(3)
        self._vote(room, {"p0": "p2"})
        result = room["mostLikely"]["result"]
        self.assertEqual((result["votesCast"], result["topIds"], result["totals"]), (1, [], []))
        self.assertEqual(self._scores(room), [0, 0, 0])

    def test_a_tie_shares_the_title_and_the_point(self):
        room = self._room(5)
        self._vote(room, {"p0": "p1", "p1": "p1", "p2": "p3", "p3": "p3", "p4": "p0"})
        self.assertEqual(set(room["mostLikely"]["result"]["topIds"]), {"p1", "p3"})
        self.assertEqual(self._scores(room), [1, 1, 1, 1, 0])
        self.assertEqual({t["playerId"] for t in room["mostLikely"]["titles"]}, {"p1", "p3"})

    def test_last_round_shows_its_votes_then_scores_and_titles(self):
        room = self._room(3, rounds=2)
        self._vote(room, {"p0": "p1", "p1": "p1", "p2": "p0"})
        self.assertEqual(room["phase"], Phases.SCORED)
        self.assertFalse(finalize_round_scores(room))
        start_round(room)
        self._vote(room, {"p0": "p1", "p1": "p2", "p2": "p1"})
        self.assertEqual(room["phase"], Phases.REVEAL)
        self.assertEqual(serialize_room_for_client(room, "tv")["mostLikely"]["titles"], [])
        self.assertTrue(finalize_round_scores(room))
        out = serialize_room_for_client(room, "tv")
        self.assertEqual((out["phase"], [w["id"] for w in out["winners"]]), ("finished", ["p0"]))
        self.assertEqual({p["id"]: p["score"] for p in out["players"]}, {"p0": 2, "p1": 1, "p2": 1})
        self.assertFalse(any(p["lastDelta"] for p in out["players"]))
        titles = out["mostLikely"]["titles"]
        self.assertEqual([(t["playerId"], len(t["titles"])) for t in titles], [("p1", 2), ("p0", 0), ("p2", 0)])

    def test_a_player_who_leaves_frees_the_votes_for_them(self):
        room = self._room(4)
        submit_answer(room, "p0", "p3")
        submit_answer(room, "p1", "p2")
        remove_player(room, "p3")
        self.assertEqual([p["locked"] for p in room["players"]], [False, True, False])
        self.assertFalse(submit_answer(room, "p0", "p3"))
        submit_answer(room, "p0", "p2")
        submit_answer(room, "p2", "p2")
        self.assertTrue(all_active_players_locked(room))
        enter_reveal(room)
        remove_player(room, "p2")
        self.assertEqual(room["mostLikely"]["titles"], [])

    def test_a_vote_can_change_and_a_skip_clears_it(self):
        room = self._room(3)
        submit_answer(room, "p0", "p1")
        submit_answer(room, "p0", "p2")
        self.assertEqual(serialize_room_for_client(room, "p0")["mostLikely"]["myVote"], "p2")
        card = room["currentPrompt"]["id"]
        skip_prompt(room)
        self.assertNotEqual(room["currentPrompt"]["id"], card)
        self.assertEqual(room["round"], 1)
        self.assertEqual(serialize_room_for_client(room, "p0")["mostLikely"]["myVote"], "")

    def test_forty_players(self):
        room = self._room(40)
        self._vote(room, {f"p{i}": f"p{i % 3}" for i in range(40)})
        self.assertEqual(sum(t["votes"] for t in room["mostLikely"]["result"]["totals"]), 40)
        self.assertEqual(sum(self._scores(room)), 14)

    def test_new_name_shows_in_the_result(self):
        room = self._room(3)
        self._vote(room, {"p0": "p1", "p1": "p1", "p2": "p1"})
        rename_player(room, "p1", "Priya")
        self.assertEqual(room["mostLikely"]["result"]["totals"][0]["name"], "Priya")

    def test_reset_switch_and_snapshot(self):
        room = self._room(3)
        self._vote(room, {"p0": "p1", "p1": "p1", "p2": "p1"})
        saved = RoomSnapshotStore.deserialize_room(json.loads(json.dumps(RoomSnapshotStore.serialize_room(room))))
        self.assertEqual(saved["mostLikely"], room["mostLikely"])
        reset_game(room)
        self.assertIsNone(room["mostLikely"])
        self.assertEqual(self._scores(room), [0, 0, 0])
        start_round(room)
        switch_room_game(room, copy.deepcopy(GAMES["quick-bluff"]))
        self.assertIsNone(serialize_room_for_client(room, "p0")["mostLikely"])
        switch_room_game(room, copy.deepcopy(GAMES["most-likely-to"]))
        self.assertEqual(serialize_room_for_client(room, "p0")["mostLikely"]["totalRounds"], most_likely.DEFAULT_ROUNDS)


class TestMostLikelyBank(unittest.TestCase):
    CARDS = MOST_LIKELY_PROMPTS + [c for pack in MOST_LIKELY_PACKS.values() for c in pack]

    def test_big_enough_unique_and_themed(self):
        self.assertGreaterEqual(len(self.CARDS), 150)
        self.assertEqual(set(MOST_LIKELY_PACKS), {"kids", "holiday", "desi"})
        for field in ("id", "text", "title"):
            values = [c[field].lower() for c in self.CARDS]
            self.assertEqual(sorted({v for v in values if values.count(v) > 1}), [], field)

    def test_kind_and_kid_safe(self):
        unkind = ("ugly", "pretty", "weight", "rich", "money", "marry", "boyfriend", "girlfriend", "crush", "cheat", "stupid", "lazy")
        for card in self.CARDS:
            text = f'{card["text"]} {card["title"]}'
            self.assertTrue(check_kids_friendly(text)[0], text)
            self.assertFalse([w for w in unkind if w in text.lower().replace("?", " ").split()], text)


if __name__ == "__main__":
    unittest.main()
