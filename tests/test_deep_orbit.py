"""Unit tests for Deep Orbit (multiplayer Krillion-style space launch niche trivia)."""

import tempfile
import unittest
from unittest import mock
from pathlib import Path

from server.app import handle_action, rooms
from server.builder import verify_game_end_to_end
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    all_active_players_locked,
    apply_deep_dive_live_verdict,
    create_room,
    deep_dive_needs_live_validation,
    deep_dive_override_tier,
    enter_reveal,
    finalize_round_scores,
    serialize_room_for_client,
    start_round,
    submit_answer,
)
from server.krillion_bank import (
    DEEP_DIVE_QUESTIONS,
    DEEP_DIVE_TIERS,
    TIER_ORDER,
    match_deep_dive_answer,
)
from server.live_validator import VerifiedAnswerCache, validate_new_answer_realtime
from server.store import ArcadeStore


class TestDeepOrbit(unittest.TestCase):
    def setUp(self):
        self.qmap = {q["id"]: q for q in DEEP_DIVE_QUESTIONS}

    def test_bank_integrity_and_no_cross_tier_duplicates(self):
        self.assertGreaterEqual(len(DEEP_DIVE_QUESTIONS), 75)
        total_answers = 0
        for q in DEEP_DIVE_QUESTIONS:
            self.assertTrue(q["text"])
            seen = {}
            for tier_id in TIER_ORDER:
                entries = q["tiers"][tier_id]
                self.assertGreater(len(entries), 0, f"{q['id']} missing answers in {tier_id}")
                total_answers += len(entries)
                for item in entries:
                    key = item["name"].strip().lower()
                    self.assertNotIn(key, seen, f"Duplicate {item['name']!r} in {q['id']} ({seen.get(key)} & {tier_id})")
                    seen[key] = tier_id
        self.assertGreaterEqual(total_answers, 10000)

    def test_spelling_correction_to_most_relevant_answer(self):
        cases = [
            ("dd-1", "flamengo", "Flamingo", "plankton", True),
            ("dd-1", "shoebil", "Shoebill", "krillion", True),
            ("dd-2", "kumkwat", "Kumquat", "too_clever", True),
            ("dd-2", "pomegrante", "Pomegranate", "too_clever", True),
            ("dd-8", "mozarela", "Mozzarella", "plankton", True),
            ("dd-14", "spagetti", "Spaghetti", "plankton", True),
            ("dd-18", "saffran", "Saffron", "too_clever", True),
            ("dd-21", "krysanthemum", "Chrysanthemum", "too_clever", True),
            ("dd-24", "tyranasorus rex", "Tyrannosaurus Rex", "plankton", True),
            ("dd-24", "ankylosorus", "Ankylosaurus", "too_clever", True),
        ]
        for qid, typo, expected_name, expected_tier, expected_corr in cases:
            res = match_deep_dive_answer(self.qmap[qid], typo)
            self.assertTrue(res["matched"], f"Expected {typo!r} to match {expected_name!r}")
            self.assertEqual(res["canonical"], expected_name)
            self.assertEqual(res["tier"], expected_tier)
            self.assertEqual(res["spellCorrected"], expected_corr)

        # Singular/plural matches cleanly without flagging as misspelling
        plural_res = match_deep_dive_answer(self.qmap["dd-2"], "apples")
        self.assertTrue(plural_res["matched"])
        self.assertEqual(plural_res["canonical"], "Apple")
        self.assertFalse(plural_res["spellCorrected"])

        # Unrelated or ultra-short bogus answers are rejected cleanly
        for qid, bogus in [("dd-1", "chair"), ("dd-2", "hammer"), ("dd-24", "banana"), ("dd-26", "cat")]:
            res = match_deep_dive_answer(self.qmap[qid], bogus)
            self.assertFalse(res["matched"], f"Did not expect {bogus!r} to match in {qid}")
            self.assertEqual(res["points"], 0)
            self.assertEqual(res["depth"], 0)

    def test_multiplayer_round_rarity_ordering_privacy_and_override(self):
        cfg = {
            "id": "deep-dive",
            "title": "Deep Orbit",
            "icon": "🚀",
            "tagline": "Fly farthest from Earth!",
            "template": "deep-dive",
            "theme": "midnight",
            "settings": {"targetScore": 150, "timerSeconds": 30, "liveValidation": False},
            "content": {"questions": [self.qmap["dd-1"], self.qmap["dd-2"]]},
        }
        room = create_room("ORBT", "host-1", game_config=cfg)
        room["deck"] = [self.qmap["dd-1"], self.qmap["dd-2"]]
        room["deckIndex"] = 0

        add_or_reconnect_player(room, "p1", "Alice")
        add_or_reconnect_player(room, "p2", "Bob")
        add_or_reconnect_player(room, "p3", "Cara")
        add_or_reconnect_player(room, "p4", "Dan")
        start_round(room)
        self.assertEqual(room["phase"], Phases.WRITING)

        # Anti-spoiler privacy: tiers must not leak during writing, nor other players' answers
        submit_answer(room, "p1", "duck")        # Plankton: 10 pts / 100 km
        submit_answer(room, "p2", "shoebil")     # Typo -> Shoebill (One in a Galaxy!: 100 pts / 1000 km)
        p1_view = serialize_room_for_client(room, "p1")
        self.assertNotIn("tiers", p1_view["currentPrompt"])
        p2_in_p1_view = next(p for p in p1_view["players"] if p["id"] == "p2")
        self.assertEqual(p2_in_p1_view["answer"], "")
        self.assertFalse(all_active_players_locked(room))

        submit_answer(room, "p3", "spoonbill")   # Lunar Orbit (rare): 60 pts / 600 km
        submit_answer(room, "p4", "totallyfake") # Launch Scrubbed: 0 pts / 0 km
        self.assertTrue(all_active_players_locked(room))

        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.REVEAL)
        results = room["deepDiveResults"]
        # Ordered farthest-from-Earth (highest points) first!
        self.assertEqual([r["playerId"] for r in results], ["p2", "p3", "p1", "p4"])
        self.assertEqual(results[0]["canonical"], "Shoebill")
        self.assertTrue(results[0]["spellCorrected"])
        self.assertEqual(results[0]["points"], 100)
        self.assertEqual(results[0]["depth"], 1000)
        self.assertEqual(results[1]["points"], 60)
        self.assertEqual(results[2]["points"], 10)
        self.assertEqual(results[3]["points"], 0)
        self.assertGreater(len(room["deepDiveCatch"]), 0)

        # Host judge override: accept p4's answer as Interplanetary (85 pts / 850 km)
        self.assertTrue(deep_dive_override_tier(room, "p4", "deep_cut"))
        self.assertEqual([r["playerId"] for r in room["deepDiveResults"]], ["p2", "p4", "p3", "p1"])
        p4_res = next(r for r in room["deepDiveResults"] if r["playerId"] == "p4")
        self.assertEqual(p4_res["points"], 85)
        self.assertEqual(p4_res["depth"], 850)
        self.assertTrue(p4_res["overridden"])

        # Finalize scores
        self.assertTrue(finalize_round_scores(room))
        self.assertEqual(room["phase"], Phases.SCORED)
        scores = {p["id"]: p["score"] for p in room["players"]}
        self.assertEqual(scores, {"p1": 10, "p2": 100, "p3": 60, "p4": 85})

    def test_store_catalog_api_override_and_e2e_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = ArcadeStore(Path(tmp) / "arcade.json")
            public_ids = [g["id"] for g in st.list_public_games()]
            self.assertIn("deep-dive", public_ids)
            dd = st.get_game("deep-dive")
            self.assertEqual(dd["live"]["title"], "Deep Orbit")
            self.assertEqual(dd["live"]["template"], "deep-dive")

            # Verify through Creator Studio end-to-end verifier
            verif = verify_game_end_to_end(dd["live"])
            self.assertTrue(verif["ok"], f"Verification failed: {verif}")

            # Verify HTTP action handler enforces host-only override and targetScore up to 1000
            status, created = handle_action({"type": "create_room", "clientId": "host-dd", "gameId": "deep-dive"})
            self.assertEqual(status, 200)
            code = created["code"]
            try:
                status, _ = handle_action({"type": "update_settings", "clientId": "host-dd", "code": code, "targetScore": 500})
                self.assertEqual(status, 200)
                self.assertEqual(rooms[code]["settings"]["targetScore"], 500)

                handle_action({"type": "join_room", "clientId": "u1", "code": code, "name": "Astronaut 1"})
                handle_action({"type": "join_room", "clientId": "u2", "code": code, "name": "Astronaut 2"})
                handle_action({"type": "start_game", "clientId": "host-dd", "code": code})
                handle_action({"type": "submit_answer", "clientId": "u1", "code": code, "answer": "mystery"})
                handle_action({"type": "submit_answer", "clientId": "u2", "code": code, "answer": "unknown"})
                self.assertEqual(rooms[code]["phase"], Phases.REVEAL)

                # Non-host override blocked
                st_forbid, _ = handle_action({"type": "dd_override_tier", "clientId": "u1", "code": code, "playerId": "u1", "tier": "krillion"})
                self.assertEqual(st_forbid, 403)

                # Host override succeeds
                st_ok, _ = handle_action({"type": "dd_override_tier", "clientId": "host-dd", "code": code, "playerId": "u1", "tier": "krillion"})
                self.assertEqual(st_ok, 200)
                u1_res = next(r for r in rooms[code]["deepDiveResults"] if r["playerId"] == "u1")
                self.assertEqual(u1_res["points"], DEEP_DIVE_TIERS["krillion"]["points"])
            finally:
                rooms.pop(code, None)

    def test_optional_realtime_live_validation_and_caching(self):
        prompt = self.qmap["dd-1"]  # Bird that lives in or by water
        with tempfile.TemporaryDirectory() as tmp:
            cache = VerifiedAnswerCache(Path(tmp) / "verified.json")

            # 1. Mock Gemini returning a verified niche bird with spell correction
            fake_gemini = {
                "valid": True,
                "canonical": "Tropicbird",
                "spellCorrected": True,
                "tier": "krillion",
                "reason": "Tropicbirds are pelagic seabirds found across tropical oceans.",
                "source": "ai",
            }
            with mock.patch("server.live_validator._validate_via_gemini", return_value=fake_gemini) as m_gem:
                v1 = validate_new_answer_realtime(prompt, "tropikbird", cache=cache)
                self.assertEqual(v1["status"], "verified")
                self.assertTrue(v1["valid"])
                self.assertEqual(v1["canonical"], "Tropicbird")
                self.assertTrue(v1["spellCorrected"])
                self.assertEqual(v1["points"], 100)
                self.assertEqual(v1["depth"], 1000)
                self.assertEqual(m_gem.call_count, 1)

                # Second lookup hits persistent cache with zero API calls!
                v2 = validate_new_answer_realtime(prompt, "tropikbird", cache=cache)
                self.assertEqual(v2["source"], "cache")
                self.assertEqual(v2["points"], 100)
                self.assertEqual(m_gem.call_count, 1)

            # 2. Offline fallback never crashes
            with mock.patch("server.live_validator._validate_via_gemini", return_value=None), mock.patch(
                "server.live_validator._validate_via_wikipedia", return_value=None
            ):
                off = validate_new_answer_realtime(prompt, "unlistedbirdxyz", cache=cache)
                self.assertEqual(off["status"], "offline")
                self.assertFalse(off["valid"])
                self.assertEqual(off["points"], 0)

        # 3. Optional toggle: liveValidation=False skips async validation; liveValidation=True queues and applies verdict!
        cfg = {
            "id": "deep-dive",
            "title": "Deep Orbit",
            "icon": "🚀",
            "tagline": "Fly farthest from Earth!",
            "template": "deep-dive",
            "theme": "midnight",
            "settings": {"targetScore": 350, "timerSeconds": 30, "liveValidation": False},
            "content": {"questions": [prompt]},
        }
        room_off = create_room("OFF1", "host-1", game_config=cfg)
        add_or_reconnect_player(room_off, "p1", "Alice")
        add_or_reconnect_player(room_off, "p2", "Bob")
        start_round(room_off)
        submit_answer(room_off, "p1", "rareunlistedbird")
        submit_answer(room_off, "p2", "duck")
        self.assertIsNone(deep_dive_needs_live_validation(room_off, "p1"))
        enter_reveal(room_off)
        p1_off = next(r for r in room_off["deepDiveResults"] if r["playerId"] == "p1")
        self.assertFalse(p1_off["validating"])
        self.assertEqual(p1_off["points"], 0)

        # Now with liveValidation=True
        cfg_on = {**cfg, "settings": {"targetScore": 350, "timerSeconds": 30, "liveValidation": True}}
        room_on = create_room("ON01", "host-1", game_config=cfg_on)
        add_or_reconnect_player(room_on, "p1", "Alice")
        add_or_reconnect_player(room_on, "p2", "Bob")
        start_round(room_on)
        submit_answer(room_on, "p1", "rareunlistedbird")
        submit_answer(room_on, "p2", "duck")
        job = deep_dive_needs_live_validation(room_on, "p1")
        self.assertIsNotNone(job)
        enter_reveal(room_on)
        p1_pending = next(r for r in room_on["deepDiveResults"] if r["playerId"] == "p1")
        self.assertTrue(p1_pending["validating"])

        # Async verdict arrives during Reveal -> promotes p1 to Interplanetary (+85 pts / 850 km) above duck!
        verdict = {
            "status": "verified",
            "valid": True,
            "canonical": "Storm Petrel",
            "rawAnswer": "rareunlistedbird",
            "spellCorrected": False,
            "tier": "deep_cut",
            "tierLabel": "Interplanetary",
            "points": 85,
            "depth": 850,
            "zone": "Outer Planets",
            "reason": "Storm petrels are tiny pelagic seabirds.",
            "source": "ai",
        }
        updated = apply_deep_dive_live_verdict(room_on, room_on["round"], prompt["id"], "p1", "rareunlistedbird", verdict)
        self.assertTrue(updated)
        self.assertEqual(room_on["deepDiveResults"][0]["playerId"], "p1")
        self.assertFalse(room_on["deepDiveResults"][0]["validating"])
        self.assertTrue(room_on["deepDiveResults"][0]["liveVerified"])
        self.assertEqual(room_on["deepDiveResults"][0]["points"], 85)
        self.assertEqual(room_on["deepDiveResults"][0]["depth"], 850)

        # Verify update_settings toggles liveValidation via API
        st, created = handle_action({"type": "create_room", "clientId": "h-toggle", "gameId": "deep-dive"})
        self.assertEqual(st, 200)
        code = created["code"]
        try:
            self.assertTrue(rooms[code]["settings"]["liveValidation"])
            st2, _ = handle_action({"type": "update_settings", "clientId": "h-toggle", "code": code, "liveValidation": False})
            self.assertEqual(st2, 200)
            self.assertFalse(rooms[code]["settings"]["liveValidation"])
        finally:
            rooms.pop(code, None)


if __name__ == "__main__":
    unittest.main()
