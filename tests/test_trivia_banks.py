"""Validation tests for Trivia Showdown, Flag Quest, Melody Maestro banks, and Solo/Team Blitz modes."""

import json
import tempfile
import unittest
from pathlib import Path

from server.flag_bank import FLAG_QUESTIONS
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    create_room,
    enter_reveal,
    finalize_round_scores,
    start_round,
    submit_answer,
    trivia_update_mode,
)
from server.melody_bank import MELODY_QUESTIONS
from server.security import check_kids_friendly
from server.store import ArcadeStore
from server.trivia_bank import TRIVIA_QUESTIONS


class TestTriviaBanks(unittest.TestCase):
    def _assert_valid_bank(self, bank, min_size: int, check_unique_text: bool = True):
        self.assertGreaterEqual(len(bank), min_size)
        seen_ids = set()
        seen_texts = set()
        for q in bank:
            qid = q["id"]
            self.assertNotIn(qid, seen_ids, f"Duplicate ID: {qid}")
            seen_ids.add(qid)
            if check_unique_text:
                low_text = q["text"].strip().lower()
                self.assertNotIn(low_text, seen_texts, f"Duplicate question text: {q['text']}")
                seen_texts.add(low_text)
            opts = q["options"]
            self.assertEqual(len(opts), 4, f"Expected 4 options in {qid}")
            self.assertEqual(len({o.strip().lower() for o in opts}), 4, f"Duplicate options in {qid}")
            self.assertIn(q["answerIndex"], (0, 1, 2, 3), f"Invalid answerIndex in {qid}")
            blob = f"{q['text']} {' '.join(opts)} {q.get('songTitle', '')} {q.get('artistName', '')}"
            ok, reason = check_kids_friendly(blob)
            self.assertTrue(ok, f"Non-kid-friendly content in {qid}: {reason}")

    def test_trivia_showdown_bank_size_and_quality(self):
        self._assert_valid_bank(TRIVIA_QUESTIONS, min_size=550)

    def test_flag_quest_bank_size_and_iso_codes(self):
        self._assert_valid_bank(FLAG_QUESTIONS, min_size=150, check_unique_text=False)
        codes = set()
        answers = set()
        for q in FLAG_QUESTIONS:
            code = q.get("flagCode", "")
            self.assertEqual(len(code), 2)
            self.assertTrue(code.isalpha() and code.islower(), f"Invalid ISO2 code: {code}")
            self.assertNotIn(code, codes)
            codes.add(code)
            self.assertTrue(q.get("flagEmoji"))
            ans = q["options"][q["answerIndex"]]
            self.assertNotIn(ans, answers)
            answers.add(ans)

    def test_melody_maestro_bank_size_and_itunes_urls(self):
        self._assert_valid_bank(MELODY_QUESTIONS, min_size=70, check_unique_text=False)
        urls = set()
        for q in MELODY_QUESTIONS:
            url = str(q.get("audioUrl") or "")
            self.assertTrue(
                url.startswith("https://audio-ssl.itunes.apple.com/"),
                f"Audio URL not whitelisted in {q['id']}: {url}",
            )
            self.assertNotIn(url, urls, f"Duplicate audioUrl in {q['id']}")
            urls.add(url)

    def test_store_seeds_8_published_games_stages_bubble_hop_and_upgrades_decks(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "arcade.json"
            fresh = ArcadeStore(p)
            public_games = fresh.list_public_games()
            ids = {g["id"] for g in public_games}
            expected = {
                "imposter-word",
                "starshot",
                "english-codenames",
                "telugu-codenames",
                "melody-movie-maestro",
                "flag-quest",
                "great-minds",
                "trivia-showdown",
                "quick-bluff",
                "most-likely-to",
                "keep-one",
                "mind-dial",
                "hidden-artist",
            }
            self.assertEqual(ids, expected)
            self.assertEqual(len(public_games), 13)
            for g in public_games:
                self.assertEqual(g["maxPlayers"], 40, f"{g['id']} should support 40 players")

            # Bubble Hop exists in staging (unpublished)
            bh = fresh.get_game("bubble-hop")
            self.assertIsNotNone(bh)
            self.assertFalse(bh["published"])
            self.assertEqual(bh.get("stage"), "staging")

            # Simulate an older production arcade.json with published bubble-hop, legacy trivia IDs & small decks
            raw = json.loads(p.read_text(encoding="utf-8"))
            raw["games"].append({"id": "trivia-pulse", "slug": "trivia-pulse", "published": True, "live": {}, "draft": {}})
            raw["games"].append({"id": "cosmic-creature-quiz", "slug": "lightning-trivia", "published": True, "live": {}, "draft": {}})
            for g in raw["games"]:
                if g["id"] == "bubble-hop":
                    g["published"] = True
                    g["featured"] = True
                    g["stage"] = "live"
                elif g["id"] == "trivia-showdown":
                    g["live"]["content"]["questions"] = g["live"]["content"]["questions"][:10]
                elif g["id"] == "flag-quest":
                    g["live"]["content"]["questions"] = g["live"]["content"]["questions"][:5]
                elif g["id"] == "melody-movie-maestro":
                    g["live"]["content"]["questions"] = g["live"]["content"]["questions"][:5]
                    g["live"]["maxPlayers"] = 12
            p.write_text(json.dumps(raw), encoding="utf-8")

            reloaded = ArcadeStore(p)
            self.assertIsNone(reloaded.get_game("trivia-pulse"))
            self.assertIsNone(reloaded.get_game("cosmic-creature-quiz"))
            self.assertEqual(len(reloaded.list_public_games()), 13)
            self.assertFalse(reloaded.get_game("bubble-hop")["published"])
            self.assertEqual(reloaded.get_game("bubble-hop").get("stage"), "staging")
            self.assertEqual(len(reloaded.get_game("trivia-showdown")["live"]["content"]["questions"]), len(TRIVIA_QUESTIONS))
            self.assertEqual(len(reloaded.get_game("flag-quest")["live"]["content"]["questions"]), len(FLAG_QUESTIONS))
            self.assertEqual(len(reloaded.get_game("melody-movie-maestro")["live"]["content"]["questions"]), len(MELODY_QUESTIONS))
            self.assertEqual(reloaded.get_game("melody-movie-maestro")["live"]["maxPlayers"], 40)

    def test_trivia_showdown_solo_sprint_and_team_blitz_equal_rounds(self):
        with tempfile.TemporaryDirectory() as td:
            store = ArcadeStore(Path(td) / "arcade.json")
            cfg = store.get_game("trivia-showdown")["live"]
            self.assertTrue(cfg["settings"]["allowModeSwitch"])
            self.assertTrue(cfg["settings"]["speedBonus"])
            self.assertFalse(cfg["settings"]["teamMode"])

            # 1. Default Solo Sprint: fast answer earns +2 base + 1 speed bonus = 3 pts
            room = create_room("SHOW", "host", game_config=cfg)
            p1 = add_or_reconnect_player(room, "p1", "Alice")
            p2 = add_or_reconnect_player(room, "p2", "Bob")
            room["settings"]["targetScore"] = 3
            start_round(room)
            correct = str(room["currentPrompt"]["answerIndex"])
            wrong = str((int(correct) + 1) % 4)
            submit_answer(room, "p1", correct)
            submit_answer(room, "p2", wrong)
            enter_reveal(room)
            finalize_round_scores(room)
            self.assertEqual(p1["score"], 3)
            self.assertTrue(p1["lastSpeedBonus"])
            self.assertEqual(room["phase"], Phases.FINISHED)
            self.assertEqual([w["id"] for w in room["winners"]], ["p1"])

            # 2. Switch to Team Blitz in Lobby with 2 rounds per team (2 teams = 4 total turns)
            room2 = create_room("BLTZ", "host", game_config=cfg)
            a = add_or_reconnect_player(room2, "p1", "Alice")
            b = add_or_reconnect_player(room2, "p2", "Bob")
            c = add_or_reconnect_player(room2, "p3", "Cara")
            d = add_or_reconnect_player(room2, "p4", "Dan")
            self.assertTrue(trivia_update_mode(room2, play_mode="team", team_count=2, rounds_per_team=2))
            self.assertTrue(room2["settings"]["teamMode"])
            self.assertTrue(room2["settings"]["lightningMode"])
            self.assertTrue(room2["settings"]["scribeMode"])
            self.assertFalse(room2["settings"]["speedBonus"])
            self.assertEqual(room2["settings"]["roundsPerTeam"], 2)
            self.assertEqual(room2["settings"]["timerSeconds"], 30)
            # Both teams have players and exactly one scribe each
            red = [p for p in room2["players"] if p["team"] == "red"]
            blue = [p for p in room2["players"] if p["team"] == "blue"]
            self.assertEqual(len(red), 2)
            self.assertEqual(len(blue), 2)
            red_scribe = next(p for p in red if p["teamRole"] == "scribe")
            blue_scribe = next(p for p in blue if p["teamRole"] == "scribe")

            # Turn 1 (Red): 2 right (+4)
            start_round(room2)
            self.assertEqual(room2["activeTurnTeam"], "red")
            submit_answer(room2, red_scribe["id"], str(room2["currentPrompt"]["answerIndex"]))
            submit_answer(room2, red_scribe["id"], str(room2["currentPrompt"]["answerIndex"]))
            enter_reveal(room2)
            self.assertEqual(room2["phase"], Phases.SCORED)

            # Turn 2 (Blue): 3 right (+6)
            start_round(room2)
            self.assertEqual(room2["activeTurnTeam"], "blue")
            for _ in range(3):
                submit_answer(room2, blue_scribe["id"], str(room2["currentPrompt"]["answerIndex"]))
            enter_reveal(room2)
            self.assertEqual(room2["phase"], Phases.SCORED)

            # Turn 3 (Red): 1 right (+2 -> total 6)
            start_round(room2)
            self.assertEqual(room2["activeTurnTeam"], "red")
            submit_answer(room2, red_scribe["id"], str(room2["currentPrompt"]["answerIndex"]))
            enter_reveal(room2)
            self.assertEqual(room2["phase"], Phases.SCORED)

            # Turn 4 (Blue): 2 right (+4 -> total 10) -> finishes after equal 2 turns/team!
            start_round(room2)
            self.assertEqual(room2["activeTurnTeam"], "blue")
            submit_answer(room2, blue_scribe["id"], str(room2["currentPrompt"]["answerIndex"]))
            submit_answer(room2, blue_scribe["id"], str(room2["currentPrompt"]["answerIndex"]))
            enter_reveal(room2)
            self.assertEqual(room2["phase"], Phases.FINISHED)
            self.assertEqual(room2["winningTeams"], ["blue"])
            self.assertEqual({w["id"] for w in room2["winners"]}, {p["id"] for p in blue})
            self.assertEqual(room2["winners"][0]["score"], 10)

            # Switching back to Solo Sprint clears teams cleanly
            room3 = create_room("SOLO", "host", game_config=cfg)
            add_or_reconnect_player(room3, "p1", "Alice")
            trivia_update_mode(room3, play_mode="team", rounds_per_team=5)
            self.assertEqual(room3["settings"]["roundsPerTeam"], 5)
            trivia_update_mode(room3, play_mode="solo")
            self.assertFalse(room3["settings"]["teamMode"])
            self.assertFalse(room3["settings"]["lightningMode"])
            self.assertTrue(room3["settings"]["speedBonus"])
            self.assertEqual(room3["players"][0]["team"], "")


if __name__ == "__main__":
    unittest.main()
