import copy
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from server import keep_one, store as store_mod
from server.game_logic import (
    Phases,
    add_bot_players,
    add_or_reconnect_player,
    all_voters_done,
    auto_play_bots_for_phase,
    create_room,
    enter_reveal,
    finalize_round_scores,
    remove_player,
    reset_game,
    serialize_room_for_client,
    start_round,
    submit_answer,
    submit_vote,
)

GAME = {g["id"]: g["live"] for g in store_mod._default_games()}["keep-one"]


def make_room(players=3):
    room = create_room("KEEP", "tv", game_config=copy.deepcopy(GAME))
    for i in range(players):
        add_or_reconnect_player(room, f"p{i}", f"Player {i}")
    start_round(room)
    return room


def player(room, pid):
    return next(p for p in room["players"] if p["id"] == pid)


def seat(view, pid):
    return next(s for s in view["keepOne"]["players"] if s["id"] == pid)


def play(room, shown, kept):
    for pid, cards in shown.items():
        submit_answer(room, pid, cards)
    enter_reveal(room)
    for pid, card in kept.items():
        submit_vote(room, pid, card)
    finalize_round_scores(room)


class KeepOneTest(unittest.TestCase):
    def test_hand_grows_with_the_room(self):
        self.assertEqual([keep_one.hand_size(n) for n in (3, 8, 9, 16, 17, 40)], [8, 8, 12, 12, 20, 20])

    def test_only_two_different_cards_from_the_hand(self):
        room = make_room()
        for bad in ("", "1", "1,1", "0,2", "1,9", "1,2,3", "x,2", "-1,2", "²,3"):
            self.assertFalse(submit_answer(room, "p0", bad), bad)
        self.assertTrue(submit_answer(room, "p0", "5, 2"))
        self.assertEqual(player(room, "p0")["answer"], "2,5")

    def test_cards_are_hidden_while_picking_and_the_kept_card_while_keeping(self):
        room = make_room()
        submit_answer(room, "p0", "1,2")
        for viewer in ("p1", "tv"):
            view = serialize_room_for_client(room, viewer)
            self.assertEqual(seat(view, "p0")["shownCards"], [])
            self.assertTrue(seat(view, "p0")["submitted"])
        self.assertEqual(serialize_room_for_client(room, "p0")["keepOne"]["myCards"], [1, 2])
        submit_answer(room, "p1", "3,4")
        submit_answer(room, "p2", "5,6")
        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.VOTING)
        self.assertTrue(submit_vote(room, "p0", "2"))
        self.assertFalse(submit_vote(room, "p1", "2"), "not one of their cards")
        for viewer in ("p1", "tv"):
            view = serialize_room_for_client(room, viewer)
            self.assertEqual(seat(view, "p0")["shownCards"], [1, 2])
            self.assertIsNone(seat(view, "p0")["keptCard"])
            self.assertNotIn("vote", view["players"][0])
        self.assertEqual(seat(serialize_room_for_client(room, "p0"), "p0")["keptCard"], 2)

    def test_lowest_unique_card_scores(self):
        room = make_room(4)
        play(room, {"p0": "1,2", "p1": "1,3", "p2": "4,5", "p3": "6,7"}, {"p0": "1", "p1": "1", "p2": "4", "p3": "6"})
        self.assertEqual([player(room, f"p{i}")["score"] for i in range(4)], [0, 0, 1, 0])
        self.assertEqual(room["phase"], Phases.SCORED)

    def test_total_collision_scores_nothing(self):
        room = make_room()
        play(room, {p: "1,2" for p in ("p0", "p1", "p2")}, {p: "1" for p in ("p0", "p1", "p2")})
        self.assertEqual(serialize_room_for_client(room, "tv")["keepOne"]["result"]["winningCard"], 0)

    def test_a_player_without_cards_does_not_hold_up_the_round(self):
        room = make_room()
        submit_answer(room, "p0", "1,2")
        submit_answer(room, "p1", "3,4")
        enter_reveal(room)
        submit_vote(room, "p0", "1")
        self.assertFalse(all_voters_done(room))
        submit_vote(room, "p1", "3")
        self.assertTrue(all_voters_done(room))

    def test_nobody_picking_goes_to_the_result(self):
        room = make_room()
        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.SCORED)

    def test_leaving_finishing_and_reset(self):
        room = make_room(4)
        remove_player(room, "p3")
        for number in range(1, 8):
            if number > 1:
                start_round(room)
            play(room, {"p0": "1,2", "p1": "3,4", "p2": "5,6"}, {"p0": "1", "p1": "3", "p2": "5"})
        self.assertEqual(room["phase"], Phases.REVEAL)
        finalize_round_scores(room)
        self.assertEqual(room["phase"], Phases.FINISHED)
        self.assertEqual([w["id"] for w in room["winners"]], ["p0"])
        reset_game(room)
        self.assertEqual((room["phase"], room["keepOne"]), (Phases.LOBBY, None))

    def test_simulated_players_play_both_steps(self):
        room = create_room("KEEP", "tv", game_config=copy.deepcopy(GAME))
        add_bot_players(room, count=4)
        start_round(room)
        auto_play_bots_for_phase(room)
        enter_reveal(room)
        auto_play_bots_for_phase(room)
        self.assertTrue(all_voters_done(room))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TestKeepOneButtons(unittest.TestCase):
    """A crowded phone pins one button only, so the host's never covers their own."""

    def actions(self, players, pin, is_host=True, wait=False):
        source = (Path(__file__).resolve().parents[1] / "public" / "keep-one.js").read_text()
        start = source.index("function keepOneActions")
        function = source[start:source.index("\n}\n", start) + 3]
        room = {"players": [{}] * players, "isHost": is_host}
        script = f"{function}console.log(keepOneActions({json.dumps(room)}, 'MINE', {json.dumps(pin)}, 'HOSTS', {json.dumps(wait)}))"
        return subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout

    def test_players_button_is_pinned_above_the_hosts(self):
        html = self.actions(17, True)
        self.assertEqual(html.count("host-controls-sticky"), 1)
        self.assertLess(html.index("host-controls-sticky"), html.index("MINE"))
        self.assertLess(html.index("MINE"), html.index("HOSTS"))

    def test_hosts_button_is_pinned_once_the_player_is_done(self):
        html = self.actions(17, False)
        self.assertEqual(html.count("host-controls-sticky"), 1)
        self.assertNotIn("MINE", html)

    def test_hosts_button_can_be_held_back(self):
        self.assertIn("disabled", self.actions(17, False, wait=True))
        self.assertNotIn("disabled", self.actions(17, False))

    def test_result_button_waits_too(self):
        source = (Path(__file__).resolve().parents[1] / "public" / "keep-one.js").read_text()
        result = source[source.index("function renderKeepOneResult"):]
        result = result[: result.index("\n}\n")]
        self.assertIn("keepOneGuard(`${room.code}|${room.round}|result`)", result)
        self.assertIn('${wait ? "disabled" : ""}', result)

    def test_hosts_button_waits_after_each_change(self):
        source = (Path(__file__).resolve().parents[1] / "public" / "keep-one.js").read_text()
        start = source.index('let keepOneStep')
        guard = source[start:source.index("\n}\n", start) + 3]
        script = (
            "let now = 0; Date.now = () => now; const render = () => {}; global.setTimeout = () => {};"
            f"{guard}const seen = [];"
            "for (const [at, step] of [[0, 'pick|'], [2000, 'pick|'], [2100, 'pick|1,2'], [3500, 'pick|1,2'], [3700, 'pick|1,2']])"
            " { now = at; seen.push(keepOneGuard(step)); }"
            "console.log(JSON.stringify(seen))"
        )
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [True, False, True, True, False])

    def test_small_room_pins_nothing(self):
        self.assertNotIn("host-controls-sticky", self.actions(12, False))
        self.assertEqual(self.actions(12, False, is_host=False).strip(), "")


if __name__ == "__main__":
    unittest.main()
