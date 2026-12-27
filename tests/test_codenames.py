"""Unit tests for Code Rush game logic and catalog setup."""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from server.app import handle_action, rooms
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    codenames_assign_role,
    codenames_end_turn,
    codenames_give_clue,
    codenames_guess_card,
    codenames_request_hint,
    codenames_spymaster_hints,
    codenames_validate_start,
    create_room,
    serialize_room_for_client,
    start_round,
)
from server.english_words import ENGLISH_CODENAMES_WORDS
from server.store import ADMIN_EMAIL, ArcadeStore, store
from server.telugu_clues import CLUE_THEMES
from server.telugu_words import TELUGU_CODENAMES_WORDS


def _make_codenames_room():
    cfg = {
        "id": "telugu-codenames",
        "title": "తెలుగు Codenames",
        "template": "codenames",
        "content": {"words": list(TELUGU_CODENAMES_WORDS)},
    }
    room = create_room("TGLU", "p1", game_config=cfg)
    add_or_reconnect_player(room, "p1", "Siva")
    add_or_reconnect_player(room, "p2", "Anu")
    add_or_reconnect_player(room, "p3", "Ravi")
    add_or_reconnect_player(room, "p4", "Lakshmi")
    codenames_assign_role(room, "p1", "red", "spymaster")
    codenames_assign_role(room, "p2", "red", "operative")
    codenames_assign_role(room, "p3", "blue", "spymaster")
    codenames_assign_role(room, "p4", "blue", "operative")
    return room


class TestTeluguCodenames(unittest.TestCase):
    def test_word_bank_size_and_format(self):
        self.assertGreaterEqual(len(TELUGU_CODENAMES_WORDS), 500)
        seen = set()
        for item in TELUGU_CODENAMES_WORDS:
            en = item.get("en", "")
            self.assertTrue(en)
            self.assertTrue(item.get("te"))
            self.assertNotIn("_", en)
            self.assertNotIn(en.upper(), seen, f"Duplicate word: {en}")
            seen.add(en.upper())

    def test_no_repeated_words_across_consecutive_games(self):
        room = _make_codenames_room()
        seen = set()
        for _ in range(10):
            start_round(room)
            board_words = {c["word"] for c in room["codenames"]["board"]}
            self.assertEqual(len(board_words), 25)
            overlap = seen.intersection(board_words)
            self.assertEqual(overlap, set(), f"Repeated words across games: {overlap}")
            seen.update(board_words)

    def test_board_distribution_and_view_privacy(self):
        room = _make_codenames_room()
        start_round(room)
        cn = room["codenames"]
        self.assertEqual(len(cn["board"]), 25)
        roles = [c["role"] for c in cn["board"]]
        starting = cn["startingTeam"]
        other = "blue" if starting == "red" else "red"
        self.assertEqual(roles.count(starting), 9)
        self.assertEqual(roles.count(other), 8)
        self.assertEqual(roles.count("neutral"), 7)
        self.assertEqual(roles.count("assassin"), 1)

        # Spymaster sees full key
        spy_view = serialize_room_for_client(room, "p1")["codenames"]
        self.assertTrue(spy_view["viewerCanSeeKey"])
        self.assertTrue(spy_view["viewerIsSpymaster"])
        self.assertNotIn("hidden", [c["role"] for c in spy_view["board"]])

        # Operative MUST NOT see any unrevealed card roles
        op_view = serialize_room_for_client(room, "p2")["codenames"]
        self.assertFalse(op_view["viewerCanSeeKey"])
        self.assertFalse(op_view["viewerIsSpymaster"])
        self.assertTrue(all(c["role"] == "hidden" for c in op_view["board"]))

    def test_clue_guess_and_turn_switching(self):
        room = _make_codenames_room()
        start_round(room)
        cn = room["codenames"]
        turn = cn["turn"]
        other = "blue" if turn == "red" else "red"
        spy_id = "p1" if turn == "red" else "p3"
        op_id = "p2" if turn == "red" else "p4"
        wrong_spy = "p3" if turn == "red" else "p1"

        # Wrong team's spymaster cannot give clue
        self.assertFalse(codenames_give_clue(room, wrong_spy, "PANDAGA", 2))
        # Right spymaster gives clue -> 3 guesses allowed (2 + 1)
        self.assertTrue(codenames_give_clue(room, spy_id, "pandaga", 2))
        self.assertEqual(cn["turnPhase"], "guess")
        self.assertEqual(cn["clue"]["word"], "PANDAGA")
        self.assertEqual(cn["guessesLeft"], 3)

        # Spymaster cannot guess cards
        own_idx = next(c["index"] for c in cn["board"] if c["role"] == turn)
        self.assertIsNone(codenames_guess_card(room, spy_id, own_idx))

        # Operative guesses own card -> stays on turn
        self.assertEqual(codenames_guess_card(room, op_id, own_idx), turn)
        self.assertEqual(cn["turn"], turn)
        self.assertEqual(cn["guessesLeft"], 2)

        # Operative now sees the revealed card's role, others remain hidden
        op_view = serialize_room_for_client(room, op_id)["codenames"]
        revealed_cards = [c for c in op_view["board"] if c["revealed"]]
        hidden_cards = [c for c in op_view["board"] if not c["revealed"]]
        self.assertEqual(len(revealed_cards), 1)
        self.assertEqual(revealed_cards[0]["role"], turn)
        self.assertTrue(all(c["role"] == "hidden" for c in hidden_cards))

        # Guessing neutral ends turn immediately
        neutral_idx = next(c["index"] for c in cn["board"] if c["role"] == "neutral")
        self.assertEqual(codenames_guess_card(room, op_id, neutral_idx), "neutral")
        self.assertEqual(cn["turn"], other)
        self.assertEqual(cn["turnPhase"], "clue")

    def test_assassin_ends_game_and_reveals_board(self):
        room = _make_codenames_room()
        start_round(room)
        cn = room["codenames"]
        turn = cn["turn"]
        other = "blue" if turn == "red" else "red"
        spy_id = "p1" if turn == "red" else "p3"
        op_id = "p2" if turn == "red" else "p4"

        self.assertTrue(codenames_give_clue(room, spy_id, "BAYAM", 1))
        assassin_idx = next(c["index"] for c in cn["board"] if c["role"] == "assassin")
        self.assertEqual(codenames_guess_card(room, op_id, assassin_idx), "assassin")
        self.assertEqual(room["phase"], Phases.FINISHED)
        self.assertEqual(cn["winner"], other)
        self.assertEqual(cn["winReason"], "assassin")

        # After game ends, operatives see the full board
        op_view = serialize_room_for_client(room, op_id)["codenames"]
        self.assertTrue(op_view["viewerCanSeeKey"])
        self.assertTrue(all(c["revealed"] for c in op_view["board"]))

    def test_end_turn_and_single_spymaster_per_team(self):
        room = _make_codenames_room()
        # Assigning p2 as red spymaster should demote p1 to operative
        self.assertTrue(codenames_assign_role(room, "p2", "red", "spymaster"))
        p1 = next(p for p in room["players"] if p["id"] == "p1")
        p2 = next(p for p in room["players"] if p["id"] == "p2")
        self.assertEqual(p1["cnRole"], "operative")
        self.assertEqual(p2["cnRole"], "spymaster")

        # End turn flow
        start_round(room)
        cn = room["codenames"]
        turn = cn["turn"]
        other = "blue" if turn == "red" else "red"
        spy_id = "p2" if turn == "red" else "p3"
        op_id = "p1" if turn == "red" else "p4"
        self.assertTrue(codenames_give_clue(room, spy_id, "AATA", 2))
        self.assertTrue(codenames_end_turn(room, op_id))
        self.assertEqual(cn["turn"], other)

    def test_spymaster_hints_and_privacy(self):
        room = _make_codenames_room()
        start_round(room)
        cn = room["codenames"]
        # Force red to go first with known words & POOVU as the sole assassin
        cn["turn"] = "red"
        for c in cn["board"][6:]:
            if c["role"] == "assassin":
                c["role"] = "neutral"
        cn["board"][0]["word"] = "LADDU"
        cn["board"][0]["role"] = "red"
        cn["board"][1]["word"] = "PAYASAM"
        cn["board"][1]["role"] = "red"
        cn["board"][2]["word"] = "JILEBI"
        cn["board"][2]["role"] = "red"
        cn["board"][3]["word"] = "MALLI"
        cn["board"][3]["role"] = "red"
        cn["board"][4]["word"] = "GULABI"
        cn["board"][4]["role"] = "red"
        cn["board"][5]["word"] = "POOVU"
        cn["board"][5]["role"] = "assassin"

        # Hints are EMPTY by default (last resort!) with 2/2 remaining
        spy_view = serialize_room_for_client(room, "p1")["codenames"]
        self.assertEqual(spy_view["hints"], [])
        self.assertEqual(spy_view["hintsLeft"], 2)
        self.assertEqual(spy_view["hintsLimit"], 2)

        # Operative MUST NOT be able to request hints or see them
        self.assertIsNone(codenames_request_hint(room, "p2"))
        op_view = serialize_room_for_client(room, "p2")["codenames"]
        self.assertEqual(op_view["hints"], [])
        self.assertEqual(op_view["hintsLeft"], 0)

        # Hint #1 requested by red spymaster (p1)
        hints_1 = codenames_request_hint(room, "p1")
        self.assertIsNotNone(hints_1)
        spy_view = serialize_room_for_client(room, "p1")["codenames"]
        self.assertEqual(spy_view["hintsLeft"], 1)
        clues = [h["clue"] for h in spy_view["hints"]]
        self.assertIn("SWEET", clues)
        self.assertNotIn("FLOWER", clues)  # POOVU is assassin!
        sweet_hint = next(h for h in spy_view["hints"] if h["clue"] == "SWEET")
        self.assertGreaterEqual(sweet_hint["count"], 3)
        self.assertIn("LADDU", sweet_hint["words"])

        # Double-clicking in same turn doesn't double-charge
        self.assertIsNotNone(codenames_request_hint(room, "p1"))
        self.assertEqual(serialize_room_for_client(room, "p1")["codenames"]["hintsLeft"], 1)

        # Submitting clue clears active hints
        self.assertTrue(codenames_give_clue(room, "p1", "SWEET", 2))
        self.assertEqual(serialize_room_for_client(room, "p1")["codenames"]["hints"], [])

        # Pass turn to blue and back to red for round 2 -> hint #2 works
        self.assertTrue(codenames_end_turn(room, "p2"))
        self.assertTrue(codenames_give_clue(room, "p3", "TEST", 1))
        self.assertTrue(codenames_end_turn(room, "p4"))
        self.assertIsNotNone(codenames_request_hint(room, "p1"))
        self.assertEqual(serialize_room_for_client(room, "p1")["codenames"]["hintsLeft"], 0)

        # Round 3 -> 3rd hint request is REJECTED (max 2 per game!)
        self.assertTrue(codenames_give_clue(room, "p1", "GIFT", 1))
        self.assertTrue(codenames_end_turn(room, "p2"))
        self.assertTrue(codenames_give_clue(room, "p3", "NEXT", 1))
        self.assertTrue(codenames_end_turn(room, "p4"))
        self.assertIsNone(codenames_request_hint(room, "p1"))

    def test_clue_themes_cover_all_words_and_avoid_assassin(self):
        word_set = {w["en"].upper() for w in TELUGU_CODENAMES_WORDS}
        all_theme_words = set().union(*CLUE_THEMES.values())
        self.assertEqual(word_set - all_theme_words, set())
        self.assertEqual(all_theme_words - word_set, set())

        room = _make_codenames_room()
        for _ in range(100):
            start_round(room)
            cn = room["codenames"]
            assassin_words = {c["word"].upper() for c in cn["board"] if c["role"] == "assassin"}
            for team in ("red", "blue"):
                hints = codenames_spymaster_hints(room, team)
                self.assertTrue(hints, f"Expected non-empty hints for {team}")
                for h in hints:
                    self.assertFalse(CLUE_THEMES[h["clue"]] & assassin_words)

    def test_empty_hint_does_not_spend_charge(self):
        room = _make_codenames_room()
        start_round(room)
        cn = room["codenames"]
        cn["turn"] = "blue"
        cn["turnPhase"] = "clue"
        # Replace all blue words with unknown tokens so no theme can match
        for card in cn["board"]:
            if card["role"] == "blue":
                card["word"] = "ZZZZ_UNKNOWN"
        hints = codenames_request_hint(room, "p3")
        self.assertEqual(hints, [])
        self.assertEqual(serialize_room_for_client(room, "p3")["codenames"]["hintsLeft"], 2)

    def test_published_live_in_arcade(self):
        public_games = {g["id"]: g for g in store.list_public_games()}
        self.assertIn("telugu-codenames", public_games)
        self.assertEqual(public_games["telugu-codenames"]["minPlayers"], 4)
        studio_games = store.list_studio_games({"email": ADMIN_EMAIL, "role": "admin"})
        game = next((g for g in studio_games if g["id"] == "telugu-codenames"), None)
        self.assertIsNotNone(game)
        self.assertEqual(game["stage"], "live")
        self.assertTrue(game["published"])
        self.assertEqual(game["template"], "codenames")
        self.assertEqual(store.get_game(game["id"])["live"]["minPlayers"], 4)


class TestEnglishCodenames(unittest.TestCase):
    def _make_english_room(self):
        cfg = {
            "id": "english-codenames",
            "title": "English Codenames",
            "template": "codenames",
            "content": {"words": [{"en": w, "te": ""} for w in ENGLISH_CODENAMES_WORDS]},
        }
        room = create_room("ENG1", "p1", game_config=cfg)
        add_or_reconnect_player(room, "p1", "Alice")
        add_or_reconnect_player(room, "p2", "Bob")
        add_or_reconnect_player(room, "p3", "Carol")
        add_or_reconnect_player(room, "p4", "Dave")
        codenames_assign_role(room, "p1", "red", "spymaster")
        codenames_assign_role(room, "p2", "red", "operative")
        codenames_assign_role(room, "p3", "blue", "spymaster")
        codenames_assign_role(room, "p4", "blue", "operative")
        return room

    def test_word_bank_size_and_uniqueness(self):
        self.assertGreaterEqual(len(ENGLISH_CODENAMES_WORDS), 500)
        seen = set()
        for word in ENGLISH_CODENAMES_WORDS:
            self.assertTrue(word)
            self.assertEqual(word, word.strip().upper())
            self.assertNotIn("_", word)
            self.assertNotIn(word, seen, f"Duplicate word: {word}")
            seen.add(word)

    def test_no_repeated_words_across_twenty_games(self):
        room = self._make_english_room()
        seen = set()
        for _ in range(20):
            start_round(room)
            board_words = {c["word"] for c in room["codenames"]["board"]}
            self.assertEqual(len(board_words), 25)
            self.assertEqual(seen.intersection(board_words), set())
            seen.update(board_words)

    def test_english_spymaster_hints_avoid_assassin(self):
        room = self._make_english_room()
        start_round(room)
        cn = room["codenames"]
        cn["turn"] = "red"
        for c in cn["board"][6:]:
            if c["role"] == "assassin":
                c["role"] = "neutral"
            elif c["role"] == "blue":
                c["word"] = f"MISC{c['index']}"
        cn["board"][0]["word"], cn["board"][0]["role"] = "OCEAN", "red"
        cn["board"][1]["word"], cn["board"][1]["role"] = "WHALE", "red"
        cn["board"][2]["word"], cn["board"][2]["role"] = "SHARK", "red"
        cn["board"][3]["word"], cn["board"][3]["role"] = "PLANET", "red"
        cn["board"][4]["word"], cn["board"][4]["role"] = "COMET", "red"
        cn["board"][5]["word"], cn["board"][5]["role"] = "STAR", "assassin"

        hints = codenames_request_hint(room, "p1")
        self.assertIsNotNone(hints)
        clues = [h["clue"] for h in hints]
        self.assertIn("OCEAN", clues)
        self.assertNotIn("SPACE", clues)  # STAR is assassin!

    def test_published_live_in_arcade(self):
        public_games = {g["id"]: g for g in store.list_public_games()}
        self.assertIn("english-codenames", public_games)
        self.assertEqual(public_games["english-codenames"]["minPlayers"], 4)
        studio_games = store.list_studio_games({"email": ADMIN_EMAIL, "role": "admin"})
        game = next((g for g in studio_games if g["id"] == "english-codenames"), None)
        self.assertIsNotNone(game)
        self.assertEqual(game["stage"], "live")
        self.assertTrue(game["published"])
        self.assertEqual(game["template"], "codenames")
        self.assertEqual(store.get_game(game["id"])["live"]["minPlayers"], 4)


class TestCodeRushCatalogRename(unittest.TestCase):
    def test_saved_catalog_and_version_history_keep_content_and_play_counts(self):
        renamed_games = (
            ("english-codenames", "English Codenames", "code-rush", "Code Rush"),
            ("telugu-codenames", "తెలుగు Codenames", "telugu-code-rush", "తెలుగు Code Rush"),
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "arcade.json"
            previous_store = ArcadeStore(path)
            saved_data = previous_store.data
            for game_id, old_title, _, _ in renamed_games:
                previous_store.increment_plays(game_id)
                game = next(item for item in saved_data["games"] if item["id"] == game_id)
                game["slug"] = game_id
                for cfg in (game["live"], game["draft"]):
                    cfg.update(slug=game_id, title=old_title, tagline="Old tagline")
                    cfg["settings"]["timerSeconds"] = 73
                game["history"] = [{"version": 1, "config": copy.deepcopy(game["live"])}]
            path.write_text(json.dumps(saved_data), encoding="utf-8")

            migrated = ArcadeStore(path)
            public_games = {game["id"]: game for game in migrated.list_public_games()}
            for game_id, _, slug, new_title in renamed_games:
                with self.subTest(game_id=game_id):
                    game = public_games[game_id]
                    self.assertEqual((game["slug"], game["title"], game["plays"]), (slug, new_title, 1))
                    before = previous_store.get_game(game_id)
                    after = migrated.get_game(game_id)
                    for cfg in (after["live"], after["draft"], after["history"][0]["config"]):
                        self.assertEqual((cfg["id"], cfg["slug"], cfg["title"]), (game_id, slug, new_title))
                        self.assertEqual(cfg["tagline"], "One-word clues. Race to find your team’s words.")
                        self.assertEqual(cfg["template"], "codenames")
                        self.assertEqual(cfg["content"], before["live"]["content"])
                        self.assertEqual(cfg["settings"]["timerSeconds"], 73)
            self.assertEqual(ArcadeStore(path).data, migrated.data)


class TestCodenamesStartRequirements(unittest.TestCase):
    def _assert_start_rules_for_game(self, game_id: str):
        st, created = handle_action(
            {"type": "create_room", "clientId": "h1", "gameId": game_id, "joinAsPlayer": True, "name": "Host"}
        )
        self.assertEqual(st, 200)
        code = created["code"]
        try:
            # 1 player -> rejected, and MUST NOT silently add bots
            st1, res1 = handle_action({"type": "start_game", "code": code, "clientId": "h1"})
            self.assertEqual(st1, 400)
            self.assertIn("4 players", res1.get("message", ""))
            self.assertEqual(len(rooms[code]["players"]), 1)

            # 3 players -> still rejected
            handle_action({"type": "join_room", "code": code, "clientId": "p2", "name": "P2"})
            handle_action({"type": "join_room", "code": code, "clientId": "p3", "name": "P3"})
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "h1", "team": "red", "cnRole": "spymaster"})
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "p2", "team": "red", "cnRole": "operative"})
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "p3", "team": "blue", "cnRole": "spymaster"})
            st3, res3 = handle_action({"type": "start_game", "code": code, "clientId": "h1"})
            self.assertEqual(st3, 400)
            self.assertIn("3/4", res3.get("message", ""))

            # 4 players, but missing Blue Spymaster (both blue players are operatives) -> rejected
            handle_action({"type": "join_room", "code": code, "clientId": "p4", "name": "P4"})
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "p3", "team": "blue", "cnRole": "operative"})
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "p4", "team": "blue", "cnRole": "operative"})
            ok_missing, msg_missing = codenames_validate_start(rooms[code])
            self.assertFalse(ok_missing)
            self.assertIn("Blue Spymaster", msg_missing)
            st_no_spy, res_no_spy = handle_action({"type": "start_game", "code": code, "clientId": "h1"})
            self.assertEqual(st_no_spy, 400)
            self.assertIn("Blue Spymaster", res_no_spy.get("message", ""))

            # 4 players, 3 on Red + 1 Spymaster on Blue (missing Blue Operative) -> rejected
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "p3", "team": "blue", "cnRole": "spymaster"})
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "p4", "team": "red", "cnRole": "operative"})
            st_no_op, res_no_op = handle_action({"type": "start_game", "code": code, "clientId": "h1"})
            self.assertEqual(st_no_op, 400)
            self.assertIn("Blue Operative", res_no_op.get("message", ""))

            # 4 players, 1 Spymaster + 1 Operative on both teams -> succeeds!
            handle_action({"type": "cn_set_role", "code": code, "clientId": "h1", "playerId": "p4", "team": "blue", "cnRole": "operative"})
            ok_ready, err_ready = codenames_validate_start(rooms[code])
            self.assertTrue(ok_ready, err_ready)
            st_ok, _ = handle_action({"type": "start_game", "code": code, "clientId": "h1"})
            self.assertEqual(st_ok, 200)
            self.assertEqual(rooms[code]["phase"], Phases.WRITING)

            # If a player leaves leaving < 4 players, next_round is also rejected
            handle_action({"type": "leave_room", "code": code, "clientId": "p4"})
            st_next, res_next = handle_action({"type": "next_round", "code": code, "clientId": "h1"})
            self.assertEqual(st_next, 400)
            self.assertIn("4 players", res_next.get("message", ""))
        finally:
            rooms.pop(code, None)

    def test_english_codenames_start_requirements(self):
        self._assert_start_rules_for_game("english-codenames")

    def test_telugu_codenames_start_requirements(self):
        self._assert_start_rules_for_game("telugu-codenames")


if __name__ == "__main__":
    unittest.main()
