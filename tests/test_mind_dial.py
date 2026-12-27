"""Mind Dial: the secret spot, zones, teams, turns and the card bank."""

import copy
import json
import unittest

from server import mind_dial, store as store_mod
from server.builder import check_kids_friendly
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    all_active_players_locked,
    create_room,
    enter_reveal,
    finalize_round_scores,
    mind_dial_give_clue,
    mind_dial_set_mode,
    remove_player,
    reset_game,
    serialize_room_for_client,
    skip_prompt,
    start_round,
    submit_answer,
    switch_room_game,
    trivia_set_team,
    unlock_answer,
)
from server.mind_dial_bank import MIND_DIAL_CARDS, MIND_DIAL_PACKS
from server.room_persistence import RoomSnapshotStore
from server.theme_packs import theme_packs_for_game
from tests.frontend import PUBLIC

GAMES = {g["id"]: g["live"] for g in store_mod._default_games()}


def new_room(players=4, rounds=4, teams=False):
    room = create_room("DIAL", "tv", game_config=copy.deepcopy(GAMES["mind-dial"]))
    room["settings"]["roundCount"] = rounds
    for i in range(players):
        add_or_reconnect_player(room, f"p{i}", f"Player {i:02d}")
    if teams:
        mind_dial_set_mode(room, "team")
    start_round(room)
    return room


def play(room, dials, target=50):
    """The clue giver gives a clue, the others turn their dials."""
    room["mindDial"]["target"] = target
    assert not mind_dial_give_clue(room, room["mindDial"]["clueGiverId"], "Toast")
    for pid, value in dials.items():
        assert submit_answer(room, pid, str(value))
    enter_reveal(room)


def scores(room):
    return {p["id"]: p["score"] for p in room["players"]}


class TestMindDial(unittest.TestCase):
    def test_zones(self):
        got = [mind_dial.points_for_distance(d) for d in (0, 4, 5, 10, 11, 17, 18, 90)]
        self.assertEqual(got, [4, 4, 3, 3, 2, 2, 0, 0])

    def test_only_the_clue_giver_gets_the_spot(self):
        room = new_room()
        for step in ("clue", "dial"):
            if step == "dial":
                self.assertEqual(mind_dial_give_clue(room, "p0", "Toast"), "")
                submit_answer(room, "p1", "73")
            for viewer in ("p0", "p1", "p2", "tv"):
                out = serialize_room_for_client(room, viewer)
                self.assertEqual(out["mindDial"]["secretTarget"], room["mindDial"]["target"] if viewer == "p0" else None)
                self.assertIsNone(out["mindDial"]["result"])
                answers = {p["id"]: p["answer"] for p in out["players"] if p["answer"]}
                self.assertEqual(answers, {"p1": "73"} if (step, viewer) == ("dial", "p1") else {})
        enter_reveal(room)
        out = serialize_room_for_client(room, "tv")["mindDial"]
        self.assertEqual((out["secretTarget"], out["result"]["target"]), (None, room["mindDial"]["target"]))

    def test_scoring_and_clue_giver_bonus(self):
        room = new_room()
        play(room, {"p1": 51, "p2": 41, "p3": 90})
        self.assertEqual(scores(room), {"p0": 2, "p1": 4, "p2": 3, "p3": 0})
        self.assertEqual(room["phase"], Phases.SCORED)

    def test_an_unlocked_dial_counts_and_an_untouched_one_does_not(self):
        room = new_room()
        room["mindDial"]["target"] = 50
        mind_dial_give_clue(room, "p0", "")
        self.assertTrue(mind_dial.set_dial(room, room["players"][1], 50, lock=False))
        self.assertFalse(all_active_players_locked(room))
        enter_reveal(room)
        self.assertEqual([p["playerId"] for p in room["mindDial"]["result"]["pins"]], ["p1"])
        self.assertEqual(scores(room), {"p0": 4, "p1": 4, "p2": 0, "p3": 0})

    def test_steps_and_bad_input(self):
        room = new_room()
        self.assertIsNone(room["roundEndsAt"])
        self.assertFalse(submit_answer(room, "p1", "50"))
        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.WRITING)
        self.assertTrue(mind_dial_give_clue(room, "p1", "Toast"))
        self.assertTrue(mind_dial_give_clue(room, "p0", " 73 % "))
        self.assertEqual(mind_dial_give_clue(room, "p0", "తీపి"), "")
        self.assertIsNotNone(room["roundEndsAt"])
        for bad in ("", "-1", "101", "x", None, "1e1"):
            self.assertFalse(submit_answer(room, "p1", bad), bad)
        self.assertFalse(submit_answer(room, "p0", "50"))
        self.assertFalse(unlock_answer(room, "p0"))
        for pid in ("p1", "p2", "p3"):
            submit_answer(room, pid, "50")
        self.assertTrue(all_active_players_locked(room))

    def test_everyone_gets_a_turn_and_a_new_spot(self):
        room = new_room(players=3, rounds=8)
        givers = []
        for _ in range(6):
            givers.append(room["mindDial"]["clueGiverId"])
            play(room, {})
            start_round(room)
        self.assertEqual(sorted(givers), ["p0", "p0", "p1", "p1", "p2", "p2"])

    def test_pass_skip_and_leave(self):
        room = new_room()
        self.assertTrue(mind_dial.pass_clue(room))
        self.assertEqual(room["mindDial"]["clueGiverId"], "p1")
        remove_player(room, "p1")
        self.assertEqual(room["mindDial"]["clueGiverId"], "p0")
        mind_dial_give_clue(room, "p0", "Toast")
        self.assertFalse(mind_dial.pass_clue(room))
        submit_answer(room, "p2", "10")
        card = room["currentPrompt"]["id"]
        skip_prompt(room)
        self.assertNotEqual(room["currentPrompt"]["id"], card)
        self.assertEqual((room["mindDial"]["step"], room["mindDial"]["clue"], room["roundEndsAt"]), ("clue", "", None))
        self.assertFalse(any(p["answer"] or p["locked"] for p in room["players"]))
        play(room, {"p2": 50, "p3": 50})
        remove_player(room, "p2")
        out = serialize_room_for_client(room, "tv")
        self.assertEqual([p["playerId"] for p in out["mindDial"]["result"]["pins"]], ["p3"])
        for pid in ("p0", "p3"):
            remove_player(room, pid)
        self.assertEqual(serialize_room_for_client(room, "tv")["mindDial"]["clueGiverId"], "")

    def test_teams_score_with_their_middle_and_can_steal(self):
        room = new_room(teams=True)  # red: p0, p2; blue: p1, p3
        self.assertEqual((room["mindDial"]["team"], room["mindDial"]["clueGiverId"]), ("red", "p0"))
        play(room, {"p2": 58, "p1": 20, "p3": 80})
        self.assertEqual(room["mindDial"]["teamScores"], {"red": 3, "blue": 1})
        self.assertEqual(scores(room), {"p0": 3, "p2": 3, "p1": 1, "p3": 1})
        start_round(room)
        self.assertEqual((room["mindDial"]["team"], room["mindDial"]["clueGiverId"]), ("blue", "p1"))
        play(room, {"p3": 50, "p0": 50, "p2": 50})
        self.assertEqual(room["mindDial"]["teamScores"], {"red": 3, "blue": 5})
        self.assertFalse(trivia_set_team(room, "p0", "blue"))
        late = add_or_reconnect_player(room, "p9", "Late")
        self.assertEqual(late["score"], room["mindDial"]["teamScores"][late["team"]])

    def test_teams_need_two_players_each(self):
        room = new_room(players=3, teams=True)
        self.assertTrue(mind_dial.start_problem(room))
        add_or_reconnect_player(room, "p3", "Four")
        self.assertEqual(mind_dial.start_problem(room), "")

    def test_last_round_and_winners(self):
        room = new_room(rounds=4, teams=True)
        for number in range(4):
            play(room, {p["id"]: 50 for p in room["players"] if p["id"] != room["mindDial"]["clueGiverId"]})
            if number < 3:
                self.assertFalse(finalize_round_scores(room))
                start_round(room)
        self.assertEqual(room["phase"], Phases.REVEAL)
        self.assertTrue(finalize_round_scores(room))
        self.assertEqual((room["phase"], room["winningTeams"], len(room["winners"])), (Phases.FINISHED, ["red", "blue"], 4))

    def test_reset_switch_and_snapshot(self):
        room = new_room(teams=True)
        play(room, {"p2": 50})
        saved = RoomSnapshotStore.deserialize_room(json.loads(json.dumps(RoomSnapshotStore.serialize_room(room))))
        self.assertEqual(saved["mindDial"], room["mindDial"])
        reset_game(room)
        self.assertEqual(serialize_room_for_client(room, "tv")["teamScores"], {"red": 0, "blue": 0})
        start_round(room)
        switch_room_game(room, copy.deepcopy(GAMES["quick-bluff"]))
        self.assertIsNone(serialize_room_for_client(room, "p0")["mindDial"])

    def test_forty_players(self):
        room = new_room(players=40)
        play(room, {f"p{i}": i for i in range(1, 40)}, target=20)
        self.assertEqual(len(room["mindDial"]["result"]["pins"]), 39)


class TestTeamLobby(unittest.TestCase):
    def test_team_buttons_work_in_the_shared_lobby(self):
        """Trivia and Mind Dial draw the team buttons in renderLobby, so bindRoomEvents must connect them."""
        bind = (PUBLIC / "room.js").read_text(encoding="utf-8").split("function bindRoomEvents(", 1)[1]
        lobby = bind.split('if (phase === "lobby") {', 1)[1].split('if (phase === "writing") {', 1)[0]
        self.assertIn("bindTeamLobbyEvents();", lobby)


class TestMindDialBank(unittest.TestCase):
    CARDS = MIND_DIAL_CARDS + [c for pack in MIND_DIAL_PACKS.values() for c in pack]

    def test_big_enough_unique_and_themed(self):
        self.assertGreaterEqual(len(self.CARDS), 150)
        self.assertEqual([p["id"] for p in theme_packs_for_game("mind-dial")], ["classic", "holiday", "kids", "pop"])
        for field in ("id", "text"):
            values = [c[field].lower() for c in self.CARDS]
            self.assertEqual(sorted({v for v in values if values.count(v) > 1}), [], field)

    def test_kid_safe_and_short(self):
        for card in self.CARDS:
            self.assertTrue(check_kids_friendly(card["text"])[0], card["text"])
            self.assertLessEqual(max(len(card["left"]), len(card["right"])), 48, card["text"])


if __name__ == "__main__":
    unittest.main()
