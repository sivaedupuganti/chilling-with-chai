import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import app, store
from server.game_logic import Phases, create_room
from server.imposter_bank import get_words_for_pack
from server.room_persistence import RoomSnapshotStore


class TestBuiltinBanks(unittest.TestCase):
    def test_new_rooms_draw_from_the_current_banks_after_loading_an_old_store(self):
        defaults = {game["id"]: game for game in store._default_games() if game["published"]}
        for change in ("added", "replaced", "removed"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "arcade.json"
                saved = store.ArcadeStore(path).data
                for game in saved["games"]:
                    if game["id"] not in defaults:
                        continue
                    game.update(plays=123, version=7, featured=False)
                    for version, seconds in (("live", 61), ("draft", 62)):
                        cfg = game[version]
                        cfg["settings"]["timerSeconds"] = seconds
                        if game["id"] == "great-minds":
                            cfg.update(title="Great Minds", tagline="Saved tagline")
                        elif game["id"] not in store.CODE_RUSH_TITLES:
                            cfg["tagline"] = "Saved tagline"
                        for bank in cfg["content"].values():
                            if change == "added":
                                bank.pop(0)
                            elif change == "replaced":
                                # Keep the ID and length while changing the card itself.
                                field = next(key for key in ("text", "en", "word") if key in bank[0])
                                bank[0][field] = "OLD CARD"
                            else:
                                bank.append(copy.deepcopy(bank[0]))
                    game["history"] = [{"version": 6, "config": copy.deepcopy(game["live"])}]
                path.write_text(json.dumps(saved), encoding="utf-8")

                updated = store.ArcadeStore(path)
                persisted = {g["id"]: g for g in json.loads(path.read_text(encoding="utf-8"))["games"]}
                snapshots = RoomSnapshotStore(Path(tmp) / "rooms")
                with patch.multiple(app, store=updated, room_snapshots=snapshots, rooms={}, subscribers={}):
                    for game_id, default in defaults.items():
                        with self.subTest(game=game_id):
                            old = next(g for g in saved["games"] if g["id"] == game_id)
                            actual = updated.get_game(game_id)
                            expected = copy.deepcopy(old)
                            for version in ("live", "draft"):
                                expected[version]["content"] = default[version]["content"]
                            if game_id == "great-minds":
                                for cfg in (expected["live"], expected["draft"], expected["history"][0]["config"]):
                                    cfg.update(title=store.SAME_ANSWER_TITLE, tagline=store.SAME_ANSWER_TAGLINE)
                            self.assertEqual(actual, expected)
                            self.assertEqual(persisted[game_id], expected)

                            status, created = app.handle_action({
                                "type": "create_room", "gameId": game_id, "clientId": "host", "testRoom": True,
                            })
                            self.assertEqual(status, 200)
                            room = app.rooms[created["code"]]
                            self.assertEqual(room["gameConfig"], expected["live"])
                            self.assertEqual(room["settings"]["timerSeconds"], 61)
                            if game_id == "imposter-word":
                                for player in ("one", "two", "three"):
                                    app.handle_action({
                                        "type": "join_room", "code": room["code"], "clientId": player, "name": player,
                                    })
                                with patch("server.game_logic.random.choice", side_effect=lambda entries: entries[0]):
                                    status, _ = app.handle_action({
                                        "type": "start_game", "code": room["code"], "clientId": "host",
                                    })
                                self.assertEqual(status, 200)
                                self.assertEqual(room["imposter"]["secretWord"], get_words_for_pack("mix")[0]["word"])
                            else:
                                current = create_room("BANK", "host", default["live"])
                                self.assertCountEqual(room["deck"], current["deck"])
                            for client_id in [p["id"] for p in room["players"]] + ["host"]:
                                app.handle_action({"type": "leave_room", "code": room["code"], "clientId": client_id})
                with patch.object(store.ArcadeStore, "_save_locked") as save:
                    store.ArcadeStore(path)
                    save.assert_not_called()

    def test_active_room_keeps_its_prompt_and_progress_during_the_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arcade.json"
            snapshots = RoomSnapshotStore(Path(tmp) / "rooms")
            old_catalog = store._default_games()
            old_game = next(game for game in old_catalog if game["id"] == "great-minds")
            old_prompt = {"id": "p-1", "blank": "after", "word": "OLD PRETZEL", "text": "OLD PRETZEL ____"}
            old_game["live"]["content"]["prompts"] = [old_prompt]
            with patch.object(store, "_default_games", return_value=old_catalog):
                blue = store.ArcadeStore(path)

            with patch.multiple(app, store=blue, room_snapshots=snapshots, rooms={}, subscribers={}):
                status, created = app.handle_action({
                    "type": "create_room", "gameId": "great-minds", "clientId": "host", "testRoom": True,
                })
                self.assertEqual(status, 200)
                code = created["code"]
                for player in ("one", "two"):
                    app.handle_action({"type": "join_room", "code": code, "clientId": player, "name": player})
                status, _ = app.handle_action({"type": "start_game", "code": code, "clientId": "host"})
                self.assertEqual(status, 200)
                status, _ = app.handle_action({
                    "type": "submit_answer", "code": code, "clientId": "one", "answer": "Chocolate",
                })
                self.assertEqual(status, 200)
                active = app.rooms[code]
                active["players"][0]["score"] = 9
                self.assertEqual(active["currentPrompt"], old_prompt)
                self.assertTrue(snapshots.save_room(active))

            green = store.ArcadeStore(path)
            self.assertNotIn(old_prompt, green.get_game("great-minds")["live"]["content"]["prompts"])
            with patch.multiple(app, store=green, room_snapshots=snapshots, rooms={}, subscribers={}):
                status, _ = app.handle_action({
                    "type": "submit_answer", "code": code, "clientId": "two", "answer": "Chocolate",
                })
                self.assertEqual(status, 200)
                active = app.rooms[code]
                self.assertEqual(active["currentPrompt"], old_prompt)
                self.assertEqual(active["phase"], Phases.REVEAL)
                self.assertEqual(active["players"][0]["score"], 9)
                self.assertEqual(set(active["groups"][0]["playerIds"]), {"one", "two"})

    def test_legacy_shooting_stars_branding_update_keeps_saved_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "arcade.json"
            saved = store.ArcadeStore(path).data
            game = next(g for g in saved["games"] if g["id"] == "starshot")
            for version in ("live", "draft"):
                cfg = game[version]
                cfg.update(slug="starshot", title="Starshot", icon="🚀", tagline="Saved tagline")
                cfg["settings"]["liveValidation"] = False
            path.write_text(json.dumps(saved), encoding="utf-8")

            updated = store.ArcadeStore(path).get_game("starshot")
            for version in ("live", "draft"):
                self.assertEqual(updated[version]["slug"], "shooting-stars")
                self.assertEqual(updated[version]["title"], "Shooting Stars")
                self.assertEqual(updated[version]["icon"], "🌠")
                self.assertEqual(updated[version]["tagline"], "Saved tagline")
                self.assertFalse(updated[version]["settings"]["liveValidation"])


if __name__ == "__main__":
    unittest.main()
