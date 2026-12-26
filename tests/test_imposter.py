"""Unit and HTTP integration tests for Imposter Word (Issue #29)."""

import tempfile
import unittest
from pathlib import Path

from server.app import handle_action, rooms, state_lock
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    create_room,
    enter_reveal,
    imposter_add_local_player,
    imposter_advance_speaker,
    imposter_cast_vote,
    imposter_finish_voting,
    imposter_group_accuse,
    imposter_last_chance_guess,
    imposter_pass_next,
    imposter_pass_peek,
    imposter_pass_vote,
    imposter_skip_guess,
    imposter_start_voting,
    imposter_submit_clue,
    imposter_update_settings,
    imposter_validate_start,
    reset_game,
    serialize_room_for_client,
    start_round,
)
from server.imposter_bank import IMPOSTER_PACKS, get_all_imposter_words, get_imposter_packs, get_words_for_pack
from server.store import ArcadeStore


class TestImposterBank(unittest.TestCase):
    def test_word_bank_has_at_least_250_unique_words_across_6_packs(self):
        self.assertGreaterEqual(len(IMPOSTER_PACKS), 6)
        all_words = get_all_imposter_words()
        self.assertGreaterEqual(len(all_words), 250)
        normalized = [w["word"].strip().lower() for w in all_words]
        self.assertEqual(len(normalized), len(set(normalized)), "Duplicate words found in IMPOSTER_PACKS")
        packs = get_imposter_packs()
        pack_ids = {p["id"] for p in packs}
        self.assertTrue({"mix", "everyday", "food", "movies", "animals", "holiday", "desi"}.issubset(pack_ids))
        for p in IMPOSTER_PACKS:
            pack_words = get_words_for_pack(p["id"])
            self.assertEqual(len(pack_words), len(p["words"]))
            self.assertGreaterEqual(len(pack_words), 40)


class TestImposterStoreRegistration(unittest.TestCase):
    def test_imposter_word_is_published_in_arcade_store(self):
        with tempfile.TemporaryDirectory() as td:
            store = ArcadeStore(Path(td) / "arcade.json")
            game = store.get_game("imposter-word")
            self.assertIsNotNone(game)
            self.assertTrue(game["published"])
            self.assertEqual(game["live"]["template"], "imposter")
            self.assertEqual(game["live"]["minPlayers"], 3)
            self.assertEqual(game["live"]["maxPlayers"], 40)
            self.assertGreaterEqual(len(game["live"]["content"]["words"]), 250)


class TestImposterGameLogicAndPrivacy(unittest.TestCase):
    def _make_room(self, player_count: int = 4, **setting_overrides):
        cfg = {
            "id": "imposter-word",
            "title": "Imposter Word",
            "icon": "🤫",
            "template": "imposter",
            "theme": "coral",
            "maxPlayers": 40,
            "settings": {
                "targetScore": 10,
                "timerSeconds": 120,
                "imposterPack": "food",
                "imposterCount": 1,
                "imposterHint": True,
                "passAndPlay": False,
                **setting_overrides,
            },
        }
        room = create_room("IMP1", "host-tv", cfg)
        for i in range(player_count):
            add_or_reconnect_player(room, f"p{i+1}", f"Player {i+1}")
        return room

    def test_requires_at_least_3_players_to_start(self):
        room = self._make_room(player_count=2)
        ok, err = imposter_validate_start(room)
        self.assertFalse(ok)
        self.assertIn("3 players", err)

        add_or_reconnect_player(room, "p3", "Player 3")
        ok2, _ = imposter_validate_start(room)
        self.assertTrue(ok2)

    def test_strict_viewer_scoped_privacy_for_tv_crew_and_imposter(self):
        room = self._make_room(player_count=5, imposterCount=2, imposterHint=True)
        start_round(room)
        imp = room["imposter"]
        self.assertEqual(len(imp["imposterIds"]), 2)
        secret = imp["secretWord"]
        self.assertTrue(secret)

        # 1. TV / Non-playing Host NEVER sees secretWord, categoryName, or imposterIds!
        tv_view = serialize_room_for_client(room, "host-tv")["imposter"]
        self.assertEqual(tv_view["viewerRole"], "spectator")
        self.assertEqual(tv_view["secretWord"], "")
        self.assertEqual(tv_view["categoryName"], "")
        self.assertEqual(tv_view["imposterIds"], [])
        self.assertEqual(len(tv_view["speakingOrder"]), 5)
        self.assertEqual(tv_view["startPlayerId"], tv_view["speakingOrder"][0])

        # 2. Imposter NEVER sees secretWord or imposterIds, but DOES see category hint when enabled
        imp_id = imp["imposterIds"][0]
        imp_view = serialize_room_for_client(room, imp_id)["imposter"]
        self.assertEqual(imp_view["viewerRole"], "imposter")
        self.assertEqual(imp_view["secretWord"], "")
        self.assertEqual(imp_view["categoryName"], "Food & Treats")
        self.assertEqual(imp_view["imposterIds"], [])

        # 3. Crewmate sees secretWord + category, NEVER imposterIds
        crew_id = next(p["id"] for p in room["players"] if p["id"] not in imp["imposterIds"])
        crew_view = serialize_room_for_client(room, crew_id)["imposter"]
        self.assertEqual(crew_view["viewerRole"], "crew")
        self.assertEqual(crew_view["secretWord"], secret)
        self.assertEqual(crew_view["categoryName"], "Food & Treats")
        self.assertEqual(crew_view["imposterIds"], [])

        # 4. Category hint OFF hides categoryName from imposter
        room_no_hint = self._make_room(player_count=4, imposterCount=1, imposterHint=False)
        start_round(room_no_hint)
        imp_id2 = room_no_hint["imposter"]["imposterIds"][0]
        imp_view2 = serialize_room_for_client(room_no_hint, imp_id2)["imposter"]
        self.assertEqual(imp_view2["secretWord"], "")
        self.assertEqual(imp_view2["categoryName"], "")

    def test_clues_voting_last_chance_steal_and_crew_win(self):
        room = self._make_room(player_count=4, imposterCount=1)
        start_round(room)
        imp = room["imposter"]
        imp_id = imp["imposterIds"][0]
        crew_ids = [p["id"] for p in room["players"] if p["id"] != imp_id]
        secret = imp["secretWord"]

        # Optional 1-word clue trims to single word
        self.assertTrue(imposter_submit_clue(room, crew_ids[0], "tasty slice"))
        self.assertEqual(room["imposter"]["clues"][crew_ids[0]], "tasty")

        # Advance speaker (host only)
        self.assertFalse(imposter_advance_speaker(room, crew_ids[0]))
        self.assertTrue(imposter_advance_speaker(room, "host-tv"))

        # Enter voting
        self.assertTrue(imposter_start_voting(room, "host-tv"))
        self.assertEqual(room["phase"], Phases.VOTING)

        # Self-vote rejected
        self.assertFalse(imposter_cast_vote(room, crew_ids[0], crew_ids[0]))

        # All crew vote for the imposter; imposter votes for crew_ids[0]
        for cid in crew_ids:
            self.assertTrue(imposter_cast_vote(room, cid, imp_id))
        self.assertTrue(imposter_cast_vote(room, imp_id, crew_ids[0]))

        # Imposter is caught -> enters last_chance subPhase; secret word STILL hidden from imposter & TV!
        self.assertEqual(room["imposter"]["subPhase"], "last_chance")
        self.assertEqual(room["imposter"]["caughtImposterId"], imp_id)
        self.assertEqual(serialize_room_for_client(room, imp_id)["imposter"]["secretWord"], "")
        self.assertEqual(serialize_room_for_client(room, "host-tv")["imposter"]["secretWord"], "")

        # Crewmate cannot submit last-chance guess
        self.assertFalse(imposter_last_chance_guess(room, crew_ids[0], secret))

        # Imposter guesses secret word correctly (case-insensitive) -> steals the win!
        self.assertTrue(imposter_last_chance_guess(room, imp_id, secret.upper()))
        self.assertEqual(room["phase"], Phases.REVEAL)
        self.assertEqual(room["imposter"]["winnerSide"], "imposter")
        self.assertEqual(room["imposter"]["winReason"], "imposter_stole_win")
        imp_player = next(p for p in room["players"] if p["id"] == imp_id)
        self.assertEqual(imp_player["score"], 4)

        # Now TV & everyone can see secretWord and imposterIds in result phase
        tv_after = serialize_room_for_client(room, "host-tv")["imposter"]
        self.assertEqual(tv_after["secretWord"], secret)
        self.assertEqual(tv_after["imposterIds"], [imp_id])

        # Next round: wrong last-chance guess -> Crew wins!
        start_round(room)
        imp2_id = room["imposter"]["imposterIds"][0]
        crew2_ids = [p["id"] for p in room["players"] if p["id"] != imp2_id]
        imposter_start_voting(room, "host-tv")
        for cid in crew2_ids:
            imposter_cast_vote(room, cid, imp2_id)
        imposter_cast_vote(room, imp2_id, crew2_ids[0])
        self.assertEqual(room["imposter"]["subPhase"], "last_chance")
        self.assertTrue(imposter_last_chance_guess(room, imp2_id, "completely-wrong-word-xyz"))
        self.assertEqual(room["imposter"]["winnerSide"], "crew")
        self.assertEqual(room["imposter"]["winReason"], "imposter_caught")

    def test_pass_and_play_privacy_curtain_and_group_accuse(self):
        room = self._make_room(player_count=0, passAndPlay=True, imposterPack="animals")
        self.assertIsNotNone(imposter_add_local_player(room, "Asha"))
        self.assertIsNotNone(imposter_add_local_player(room, "Dev"))
        self.assertIsNotNone(imposter_add_local_player(room, "Maya"))
        self.assertEqual(len(room["players"]), 3)

        start_round(room)
        self.assertEqual(room["imposter"]["subPhase"], "pass_reveal")
        # Before host taps peek, passCard is None (zero secret in payload)
        pre_peek = serialize_room_for_client(room, "host-tv")["imposter"]
        self.assertIsNone(pre_peek["passCard"])
        self.assertEqual(pre_peek["secretWord"], "")

        # Tap peek -> host receives ONLY current player's card
        self.assertTrue(imposter_pass_peek(room, "host-tv"))
        peeking = serialize_room_for_client(room, "host-tv")["imposter"]
        self.assertIsNotNone(peeking["passCard"])
        self.assertEqual(peeking["passCard"]["playerId"], room["imposter"]["speakingOrder"][0])

        # Advance through all 3 players -> moves to clues with zero spoilers on shared screen!
        for _ in range(3):
            self.assertTrue(imposter_pass_next(room, "host-tv"))
        self.assertEqual(room["imposter"]["subPhase"], "clues")
        clues_view = serialize_room_for_client(room, "host-tv")["imposter"]
        self.assertIsNone(clues_view["passCard"])
        self.assertEqual(clues_view["secretWord"], "")
        self.assertEqual(clues_view["imposterIds"], [])

        # Voting via pass_vote and group_accuse
        self.assertTrue(imposter_start_voting(room, "host-tv"))
        imp_id = room["imposter"]["imposterIds"][0]
        self.assertTrue(imposter_group_accuse(room, "host-tv", imp_id))
        self.assertEqual(room["imposter"]["subPhase"], "last_chance")
        self.assertTrue(imposter_skip_guess(room, "host-tv"))
        self.assertEqual(room["imposter"]["winnerSide"], "crew")

        # Reset back to lobby
        reset_game(room)
        self.assertEqual(room["phase"], Phases.LOBBY)
        self.assertIsNone(room["imposter"])

    def test_timer_expiry_enter_reveal_transitions_cleanly_to_voting(self):
        room = self._make_room(player_count=4, timerSeconds=60)
        start_round(room)
        self.assertEqual(room["phase"], Phases.WRITING)
        self.assertEqual(room["imposter"]["subPhase"], "clues")
        self.assertIsNotNone(room["roundEndsAt"])

        # Simulate background_ticker calling enter_reveal(room) when discussion timer expires
        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.VOTING)
        self.assertEqual(room["imposter"]["subPhase"], "voting")
        self.assertIsNone(room["roundEndsAt"])
        # Privacy still intact during voting
        tv_view = serialize_room_for_client(room, "host-tv")["imposter"]
        self.assertEqual(tv_view["secretWord"], "")
        self.assertEqual(tv_view["imposterIds"], [])

        # Calling enter_reveal again in voting/pass_reveal does not corrupt state
        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.VOTING)
        self.assertEqual(room["imposter"]["subPhase"], "voting")

    def test_handle_action_end_to_end_imposter_flow(self):
        status, created = handle_action({"type": "create_room", "gameId": "imposter-word", "clientId": "host-1"})
        self.assertEqual(status, 200)
        code = created["room"]["code"]
        try:
            st, _ = handle_action({"type": "imp_update_settings", "code": code, "clientId": "host-1", "pack": "desi", "imposterCount": 1})
            self.assertEqual(st, 200)
            for idx in range(3):
                s, _ = handle_action({"type": "join_room", "code": code, "clientId": f"u{idx}", "name": f"Player {idx}"})
                self.assertEqual(s, 200)
            st_start, _ = handle_action({"type": "start_game", "code": code, "clientId": "host-1"})
            self.assertEqual(st_start, 200)
            with state_lock:
                room = rooms[code]
                tv = serialize_room_for_client(room, "host-1")["imposter"]
                self.assertEqual(tv["secretWord"], "")
                self.assertEqual(tv["imposterIds"], [])
        finally:
            with state_lock:
                rooms.pop(code, None)


if __name__ == "__main__":
    unittest.main()
