import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from server.builder import verify_game_end_to_end
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    apply_starshot_live_verdict,
    create_room,
    enter_reveal,
    finalize_round_scores,
    serialize_room_for_client,
    starshot_needs_live_validation,
    starshot_override_tier,
    start_round,
    submit_answer,
)
from server.live_validator import VerifiedAnswerCache, validate_new_answer_realtime
from server.security import check_kids_friendly
from server.starshot_bank import (
    STARSHOT_QUESTIONS,
    STARSHOT_TIERS,
    TIER_ORDER,
    match_starshot_answer,
)
from server.store import ArcadeStore


class StarshotGameTests(unittest.TestCase):
    def test_bank_has_200_plus_clean_kid_safe_prompts(self):
        self.assertGreaterEqual(len(STARSHOT_QUESTIONS), 225)
        ids = set()
        for q in STARSHOT_QUESTIONS:
            self.assertNotIn(q["id"], ids)
            ids.add(q["id"])
            seen = set()
            for tid in TIER_ORDER:
                entries = q["tiers"][tid]
                self.assertGreaterEqual(len(entries), 2, f"{q['id']} tier {tid} too small")
                for e in entries:
                    k = e["name"].strip().lower()
                    self.assertNotIn(k, seen, f"Duplicate {k} in {q['id']}")
                    seen.add(k)
        ok, reason = check_kids_friendly(json.dumps(STARSHOT_QUESTIONS))
        self.assertTrue(ok, f"Kids-safe check failed: {reason}")

    def test_misspellings_are_not_auto_corrected(self):
        water_birds = next(q for q in STARSHOT_QUESTIONS if q["id"] == "ss-1")
        fruits = next(q for q in STARSHOT_QUESTIONS if q["id"] == "ss-2")
        dinos = next(q for q in STARSHOT_QUESTIONS if q["id"] == "ss-24")

        r_exact = match_starshot_answer(water_birds, "Shoebill")
        self.assertTrue(r_exact["matched"])
        self.assertEqual(r_exact["tier"], "supernova")
        self.assertEqual(r_exact["points"], 100)
        self.assertEqual(r_exact["altitude"], 1000)

        for prompt, typo in ((water_birds, "flamengo"), (water_birds, "shobill"), (fruits, "pomgranate")):
            result = match_starshot_answer(prompt, typo)
            self.assertFalse(result["matched"], typo)
            self.assertFalse(result["spellCorrected"], typo)
            self.assertEqual(result["tier"], "scrubbed", typo)

        r_alias = match_starshot_answer(dinos, "t rex")
        self.assertTrue(r_alias["matched"])
        self.assertEqual(r_alias["canonical"], "Tyrannosaurus Rex")

        # Gibberish stays scrubbed (0 pts / 0 km)
        r_bad = match_starshot_answer(water_birds, "zzzzqqq")
        self.assertFalse(r_bad["matched"])
        self.assertEqual(r_bad["tier"], "scrubbed")
        self.assertEqual(r_bad["points"], 0)
        self.assertEqual(r_bad["altitude"], 0)

    def test_simultaneous_multiplayer_round_and_host_override(self):
        cfg = {
            "id": "starshot",
            "title": "Shooting Stars",
            "template": "starshot",
            "settings": {"targetScore": 350, "timerSeconds": 30, "liveValidation": True},
            "content": {"questions": [STARSHOT_QUESTIONS[0]]},
        }
        room = create_room("TEST", "p1", game_config=cfg)
        add_or_reconnect_player(room, "p1", "Alice")
        add_or_reconnect_player(room, "p2", "Bob")
        add_or_reconnect_player(room, "p3", "Cara")
        start_round(room)

        # Anti-spoiler: tiers must NOT leak while writing
        pub_writing = serialize_room_for_client(room, "p2")
        self.assertNotIn("tiers", pub_writing["currentPrompt"])

        submit_answer(room, "p1", "Duck")
        submit_answer(room, "p2", "Shoebill")
        submit_answer(room, "p3", "MyMadeUpBird")

        # Other players' answers stay hidden during writing
        pub_p1 = serialize_room_for_client(room, "p1")
        p2_view = next(p for p in pub_p1["players"] if p["id"] == "p2")
        self.assertEqual(p2_view["answer"], "")

        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.REVEAL)
        res_by_id = {r["playerId"]: r for r in room["starshotResults"]}
        self.assertEqual(res_by_id["p2"]["tier"], "supernova")
        self.assertEqual(res_by_id["p2"]["altitude"], 1000)
        self.assertEqual(res_by_id["p1"]["tier"], "liftoff")
        self.assertEqual(res_by_id["p1"]["altitude"], 100)
        self.assertTrue(res_by_id["p3"]["validating"])

        # Host judge override works cleanly
        self.assertTrue(starshot_override_tier(room, "p3", "lunar"))
        res_by_id = {r["playerId"]: r for r in room["starshotResults"]}
        self.assertEqual(res_by_id["p3"]["tier"], "lunar")
        self.assertEqual(res_by_id["p3"]["points"], 60)
        self.assertEqual(res_by_id["p3"]["altitude"], 600)
        self.assertFalse(res_by_id["p3"]["validating"])

        self.assertTrue(finalize_round_scores(room))
        scores = {p["id"]: p["score"] for p in room["players"]}
        self.assertEqual(scores["p2"], 100)
        self.assertEqual(scores["p3"], 60)
        self.assertEqual(scores["p1"], 10)

    def test_optional_live_validation_toggle_and_realtime_apply(self):
        cfg = {
            "id": "starshot",
            "title": "Shooting Stars",
            "template": "starshot",
            "settings": {"targetScore": 350, "timerSeconds": 30, "liveValidation": False},
            "content": {"questions": [STARSHOT_QUESTIONS[0]]},
        }
        room = create_room("OPT1", "p1", game_config=cfg)
        add_or_reconnect_player(room, "p1", "Alice")
        add_or_reconnect_player(room, "p2", "Bob")
        start_round(room)
        submit_answer(room, "p1", "Duck")
        submit_answer(room, "p2", "SmewlingUnlisted")

        # When liveValidation=False, automatic live check is skipped
        self.assertIsNone(starshot_needs_live_validation(room, "p2"))
        enter_reveal(room)
        p2_res = next(r for r in room["starshotResults"] if r["playerId"] == "p2")
        self.assertFalse(p2_res["validating"])
        self.assertEqual(p2_res["tier"], "scrubbed")

        # Host can still force on-demand verification and apply verdict!
        job = starshot_needs_live_validation(room, "p2", force=True)
        self.assertIsNotNone(job)
        mock_verdict = {
            "status": "verified",
            "valid": True,
            "canonical": "Great Crested Grebe",
            "spellCorrected": False,
            "tier": "interplanetary",
            "tierLabel": STARSHOT_TIERS["interplanetary"]["label"],
            "points": 85,
            "altitude": 850,
            "zone": STARSHOT_TIERS["interplanetary"]["zone"],
            "reason": "Waterbird verified in real time.",
            "source": "ai",
        }
        updated = apply_starshot_live_verdict(
            room, job["round"], job["prompt"]["id"], "p2", job["rawAnswer"], mock_verdict
        )
        self.assertTrue(updated)
        p2_after = next(r for r in room["starshotResults"] if r["playerId"] == "p2")
        self.assertEqual(p2_after["tier"], "interplanetary")
        self.assertEqual(p2_after["altitude"], 850)
        self.assertTrue(p2_after["liveVerified"])

    def test_live_validator_cache_and_offline_graceful_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            cache = VerifiedAnswerCache(Path(td) / "verified.json")
            prompt = STARSHOT_QUESTIONS[0]

            with mock.patch("server.live_validator._validate_via_gemini", return_value=None), mock.patch(
                "server.live_validator._validate_via_wikipedia", return_value=None
            ):
                offline = validate_new_answer_realtime(prompt, "BrandNewBird", cache=cache)
                self.assertEqual(offline["status"], "offline")
                self.assertEqual(offline["tier"], "scrubbed")

            fake_ai = {
                "valid": True,
                "canonical": "White-cheeked Pintail",
                "spellCorrected": False,
                "tier": "supernova",
                "reason": "A real dabbling duck found in wetlands.",
                "source": "ai",
            }
            with mock.patch("server.live_validator._validate_via_gemini", return_value=fake_ai):
                v1 = validate_new_answer_realtime(prompt, "White-cheeked Pintail", cache=cache)
                self.assertEqual(v1["status"], "verified")
                self.assertEqual(v1["tier"], "supernova")
                self.assertEqual(v1["altitude"], 1000)

            # Second lookup hits persistent cache without calling external APIs
            with mock.patch("server.live_validator._validate_via_gemini", side_effect=AssertionError("should use cache")):
                v2 = validate_new_answer_realtime(prompt, "white-cheeked pintail", cache=cache)
                self.assertEqual(v2["source"], "cache")
                self.assertEqual(v2["points"], 100)

    def test_live_check_does_not_pass_a_misspelled_answer(self):
        with tempfile.TemporaryDirectory() as td:
            cache = VerifiedAnswerCache(Path(td) / "verified.json")
            prompt = STARSHOT_QUESTIONS[0]
            fixed = {"valid": True, "canonical": "White-cheeked Pintail", "spellCorrected": True,
                     "tier": "supernova", "reason": "", "source": "ai"}
            with mock.patch("server.live_validator._validate_via_gemini", return_value=fixed):
                first = validate_new_answer_realtime(prompt, "White-cheked Pintale", cache=cache)
            self.assertFalse(first["valid"])
            self.assertEqual(first["tier"], "scrubbed")
            self.assertIn("host", first["reason"])
            # An older cache entry that passed after a fix no longer counts either.
            cache.put(prompt["id"], "Shobil", {**fixed, "canonical": "Shoebill"})
            self.assertFalse(cache.get(prompt["id"], "Shobil")["valid"])

    def test_store_migrates_legacy_deep_dive_to_starshot_without_duplicates(self):
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "arcade.json"
            legacy = {
                "version": 1,
                "users": [],
                "invites": [],
                "games": [
                    {
                        "id": "deep-dive",
                        "slug": "deep-dive",
                        "published": True,
                        "featured": True,
                        "live": {"id": "deep-dive", "title": "Deep Orbit", "template": "deep-dive", "content": {"questions": []}},
                        "draft": {"id": "deep-dive", "title": "Deep Orbit", "template": "deep-dive", "content": {"questions": []}},
                    }
                ],
            }
            store_path.write_text(json.dumps(legacy), encoding="utf-8")
            st = ArcadeStore(path=store_path)
            ids = [g["id"] for g in st.data["games"]]
            self.assertNotIn("deep-dive", ids)
            self.assertIn("starshot", ids)
            ss = st.get_game("starshot")
            self.assertEqual(ss["live"]["title"], "Shooting Stars")
            self.assertEqual(ss["live"]["icon"], "🌠")
            self.assertGreaterEqual(len(ss["live"]["content"]["questions"]), 225)
            ver = verify_game_end_to_end(ss["live"])
            self.assertTrue(ver["ok"], f"verify_game_end_to_end failed: {ver}")


if __name__ == "__main__":
    unittest.main()
