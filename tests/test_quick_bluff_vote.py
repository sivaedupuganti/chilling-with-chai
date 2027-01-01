"""Unit tests for Quick Bluff (prompt-vote) viewer-scoped vote confirmation."""

import unittest

from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    create_room,
    enter_reveal,
    enter_voting,
    serialize_room_for_client,
    start_round,
    submit_answer,
    submit_vote,
)


def _setup_voting_room():
    room = create_room(
        "BLUF",
        "host-1",
        game_config={
            "id": "quick-bluff",
            "title": "Quick Bluff",
            "template": "prompt-vote",
            "content": {
                "prompts": [{"id": "qb1", "text": "What would a secret tea society do?"}],
            },
        },
    )
    add_or_reconnect_player(room, "p1", "Maya")
    add_or_reconnect_player(room, "p2", "Leo")
    add_or_reconnect_player(room, "p3", "Sam")

    start_round(room)
    submit_answer(room, "p1", "A secret tea society")
    submit_answer(room, "p2", "Unicorn tax auditors")
    submit_answer(room, "p3", "Time-traveling baristas")
    enter_voting(room)
    return room


class TestQuickBluffVoteConfirmation(unittest.TestCase):
    def test_voted_by_me_is_viewer_scoped_and_preserves_anonymity(self):
        room = _setup_voting_room()
        self.assertEqual(room["phase"], Phases.VOTING)

        entry_by_author = {e["playerId"]: e["id"] for e in room["voteEntries"]}
        p1_entry = entry_by_author["p1"]
        p2_entry = entry_by_author["p2"]
        p3_entry = entry_by_author["p3"]

        # Before any votes, votedByMe is False everywhere and votes/authors stay hidden.
        for viewer in ("p1", "p2", "p3", "host-1", ""):
            view = serialize_room_for_client(room, viewer)
            for entry in view["voteEntries"]:
                self.assertFalse(entry["votedByMe"])
                self.assertEqual(entry["playerId"], "")
                self.assertEqual(entry["votes"], 0)

        # Self-vote must be rejected.
        self.assertFalse(submit_vote(room, "p1", p1_entry))

        # p1 votes for p2's entry.
        self.assertTrue(submit_vote(room, "p1", p2_entry))

        view_p1 = serialize_room_for_client(room, "p1")
        p1_entries = {e["id"]: e for e in view_p1["voteEntries"]}
        self.assertTrue(p1_entries[p2_entry]["votedByMe"])
        self.assertFalse(p1_entries[p1_entry]["votedByMe"])
        self.assertFalse(p1_entries[p3_entry]["votedByMe"])
        # Anonymity invariants still hold during voting.
        for e in view_p1["voteEntries"]:
            self.assertEqual(e["playerId"], "")
            self.assertEqual(e["votes"], 0)

        # Other players, host, and anonymous TV display must NOT see p1's vote.
        for other_viewer in ("p2", "p3", "host-1", ""):
            other_view = serialize_room_for_client(room, other_viewer)
            for e in other_view["voteEntries"]:
                self.assertFalse(e["votedByMe"])
                self.assertEqual(e["playerId"], "")
                self.assertEqual(e["votes"], 0)

        # Switching vote moves votedByMe cleanly to the newly selected entry.
        self.assertTrue(submit_vote(room, "p1", p3_entry))
        view_p1_updated = serialize_room_for_client(room, "p1")
        p1_entries_updated = {e["id"]: e for e in view_p1_updated["voteEntries"]}
        self.assertFalse(p1_entries_updated[p2_entry]["votedByMe"])
        self.assertTrue(p1_entries_updated[p3_entry]["votedByMe"])

        # After voting ends, authors and vote counts are revealed and votedByMe stays accurate.
        self.assertTrue(submit_vote(room, "p2", p1_entry))
        self.assertTrue(submit_vote(room, "p3", p1_entry))
        enter_reveal(room)
        view_p1_reveal = serialize_room_for_client(room, "p1")
        reveal_entries = {e["id"]: e for e in view_p1_reveal["voteEntries"]}
        self.assertTrue(reveal_entries[p3_entry]["votedByMe"])
        self.assertFalse(reveal_entries[p1_entry]["votedByMe"])
        self.assertEqual(reveal_entries[p1_entry]["playerId"], "p1")
        self.assertEqual(reveal_entries[p1_entry]["votes"], 2)

    def test_voting_view_does_not_pair_names_with_answers(self):
        room = _setup_voting_room()
        for viewer in ("p1", "host-1", ""):
            for player in serialize_room_for_client(room, viewer)["players"]:
                if player["id"] != viewer:
                    self.assertEqual(player["answer"], "")
        ids = [e["id"] for e in room["voteEntries"]]
        self.assertEqual(len(set(ids)), 3)
        self.assertFalse(set(ids) & {"v-1", "v-2", "v-3", "v-4"})


if __name__ == "__main__":
    unittest.main()
