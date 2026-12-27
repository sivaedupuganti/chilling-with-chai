import copy
import json
import tempfile
import unittest
from pathlib import Path

from server import app as app_mod
from server import store as store_mod
from server.game_logic import (
    Phases,
    build_room_deck,
    create_room,
    draw_next_prompt,
    serialize_room_for_client,
    set_theme_pack,
    switch_room_game,
)
from server.quick_bluff_bank import QUICK_BLUFF_PACKS, QUICK_BLUFF_PROMPTS
from server.security import check_kids_friendly
from server.theme_packs import GREAT_MINDS_PACKS, TRIVIA_BANK_PACK_IDS, TRIVIA_PACKS
from server.trivia_bank import TRIVIA_QUESTIONS

GAMES = {g["id"]: g["live"] for g in store_mod._default_games()}
ALL_PACKS = (GREAT_MINDS_PACKS, QUICK_BLUFF_PACKS, TRIVIA_PACKS)


def _room(game_id):
    return create_room("PACK", "host", game_config=copy.deepcopy(GAMES[game_id]))


def _pack_card_ids(game_id, pack):
    bank = {"great-minds": GREAT_MINDS_PACKS, "quick-bluff": QUICK_BLUFF_PACKS, "trivia-showdown": TRIVIA_PACKS}[game_id]
    ids = {card["id"] for card in bank[pack]}
    return ids | TRIVIA_BANK_PACK_IDS.get(pack, set()) if game_id == "trivia-showdown" else ids


class TestThemePacks(unittest.TestCase):
    def test_banks_are_big_enough_and_unique(self):
        self.assertGreaterEqual(len(QUICK_BLUFF_PROMPTS), 80)
        self.assertGreaterEqual(sum(len(bank["holiday"]) for bank in ALL_PACKS), 50)
        for bank in ALL_PACKS:
            self.assertGreaterEqual(len(bank["sankranti"]), 20)
        quick_bluff = QUICK_BLUFF_PROMPTS + [c for pack in QUICK_BLUFF_PACKS.values() for c in pack]
        trivia = TRIVIA_QUESTIONS + [c for pack in TRIVIA_PACKS.values() for c in pack]
        for cards in (quick_bluff, trivia):
            self.assertEqual(len({c["id"] for c in cards}), len(cards))
            self.assertEqual(len({c["text"].lower() for c in cards}), len(cards))

    def test_every_new_card_is_kid_safe(self):
        cards = QUICK_BLUFF_PROMPTS + [c for bank in ALL_PACKS for pack in bank.values() for c in pack]
        for card in cards:
            text = " ".join([card["text"], *card.get("options", [])])
            self.assertTrue(check_kids_friendly(text)[0], text)

    def test_trivia_pack_questions_are_well_formed(self):
        for question in (q for pack in TRIVIA_PACKS.values() for q in pack):
            self.assertEqual(len(set(question["options"])), 4, question)
            self.assertIn(question["answerIndex"], range(4))
        bank_ids = {q["id"] for q in TRIVIA_QUESTIONS}
        for ids in TRIVIA_BANK_PACK_IDS.values():
            self.assertLessEqual(ids, bank_ids)

    def test_default_theme_has_no_seasonal_cards(self):
        for game_id in ("great-minds", "quick-bluff", "trivia-showdown"):
            room = _room(game_id)
            self.assertEqual(room["settings"]["themePack"], "classic")
            self.assertFalse([c for c in room["deck"] if "holiday" in str(c.get("id"))])

    def test_picked_theme_comes_first_then_classics(self):
        for game_id in ("great-minds", "quick-bluff", "trivia-showdown"):
            for pack in ("holiday", "kids", "desi", "sankranti"):
                with self.subTest(game=game_id, pack=pack):
                    room = _room(game_id)
                    classics = len(room["deck"])
                    self.assertTrue(set_theme_pack(room, pack))
                    ids = _pack_card_ids(game_id, pack)
                    self.assertEqual({c["id"] for c in room["deck"][: len(ids)]}, ids)
                    self.assertGreaterEqual(len(room["deck"]), classics)

    def test_room_creation_applies_valid_theme_before_returning_lobby(self):
        for game_id, requested, expected in (
            ("great-minds", "sankranti", "sankranti"),
            ("quick-bluff", "sankranti", "sankranti"),
            ("trivia-showdown", "sankranti", "sankranti"),
            ("flag-quest", "sankranti", "classic"),
            ("great-minds", "unknown", "classic"),
            ("great-minds", {"id": "sankranti"}, "classic"),
        ):
            with self.subTest(game=game_id, requested=requested):
                status, created = app_mod.handle_action({
                    "type": "create_room", "clientId": "theme-host", "gameId": game_id,
                    "themePack": requested, "testRoom": True,
                })
                self.assertEqual(status, 200)
                code = created["code"]
                try:
                    self.assertEqual(created["room"]["settings"]["themePack"], expected)
                    if expected == "sankranti":
                        ids = _pack_card_ids(game_id, expected)
                        deck = app_mod.rooms[code]["deck"]
                        self.assertEqual({card["id"] for card in deck[:len(ids)]}, ids)
                finally:
                    app_mod.handle_action({"type": "leave_room", "clientId": "theme-host", "code": code})

    def test_theme_only_changes_in_the_lobby_of_a_game_that_has_themes(self):
        room = _room("quick-bluff")
        self.assertFalse(set_theme_pack(room, "nope"))
        room["phase"] = Phases.WRITING
        self.assertFalse(set_theme_pack(room, "holiday"))
        self.assertFalse(set_theme_pack(_room("flag-quest"), "holiday"))

    def test_only_the_host_gets_the_theme_list(self):
        room = _room("quick-bluff")
        packs = serialize_room_for_client(room, "host")["themePacks"]
        self.assertEqual({pack["id"] for pack in packs}, {"classic", "holiday", "kids", "desi", "sankranti"})
        self.assertEqual(serialize_room_for_client(room, "guest")["themePacks"], [])
        self.assertNotIn("seenCards", serialize_room_for_client(room, "host"))

    def test_no_repeats_in_a_session_across_themes_and_games(self):
        room = _room("quick-bluff")
        seen = []
        for pack in ("holiday", "classic", "holiday"):
            self.assertTrue(set_theme_pack(room, pack))
            seen += [draw_next_prompt(room)["id"] for _ in range(15)]
        switch_room_game(room, copy.deepcopy(GAMES["great-minds"]))
        draw_next_prompt(room)
        switch_room_game(room, copy.deepcopy(GAMES["quick-bluff"]))
        seen += [draw_next_prompt(room)["id"] for _ in range(40)]
        self.assertEqual(len(seen), len(set(seen)))

    def test_saved_quick_bluff_gets_the_bigger_bank(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "store.json"
            old = store_mod._default_games()
            for game in old:
                if game["id"] == "quick-bluff":
                    for branch in ("live", "draft"):
                        game[branch]["content"]["prompts"] = game[branch]["content"]["prompts"][:12]
            path.write_text(json.dumps({"games": old}), encoding="utf-8")
            game = store_mod.ArcadeStore(path).get_game("quick-bluff")
            self.assertEqual(len(game["live"]["content"]["prompts"]), len(QUICK_BLUFF_PROMPTS))

    def test_deck_starts_over_once_everything_was_played(self):
        room = _room("quick-bluff")
        for _ in range(len(QUICK_BLUFF_PROMPTS)):
            draw_next_prompt(room)
        self.assertEqual(len(build_room_deck(room)), len(QUICK_BLUFF_PROMPTS))
        self.assertIsNotNone(draw_next_prompt(room))

    def test_rooms_saved_before_themes_still_work(self):
        room = _room("quick-bluff")
        room["settings"].pop("themePack")
        room.pop("seenCards", None)
        room["deck"] = []
        self.assertTrue(draw_next_prompt(room)["text"])


if __name__ == "__main__":
    unittest.main()
