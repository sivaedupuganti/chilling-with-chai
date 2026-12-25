"""Unit tests for Arcade store, invites, builder, and multi-template games."""

import tempfile
import unittest
from pathlib import Path

from server.auth import claim_invite_with_code, verify_session_token
from server.builder import apply_editor_instruction, generate_new_game_from_instruction, studio_converse_new_game
from server.game_logic import (
    Phases,
    add_or_reconnect_player,
    bubble_burst,
    bubble_pop,
    create_room,
    enter_reveal,
    finalize_round_scores,
    start_round,
    submit_answer,
    submit_vote,
)
from server.store import ArcadeStore


class TestArcadePlatform(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ArcadeStore(Path(self.tmp.name) / "arcade.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_default_games_loaded(self):
        games = self.store.list_public_games()
        ids = {g["id"] for g in games}
        self.assertTrue({"flag-quest", "bubble-hop", "great-minds", "quick-bluff", "trivia-pulse"}.issubset(ids))
        self.assertNotIn("word-blitz", ids)
        bh = next(g for g in games if g["id"] == "bubble-hop")
        self.assertEqual(bh["template"], "bubble-pop")
        self.assertGreater(bh["itemCount"], 20)
        fq = next(g for g in games if g["id"] == "flag-quest")
        self.assertEqual(fq["settings"]["pointsCorrect"], 3)
        self.assertGreater(fq["itemCount"], 30)

    def test_invite_flow_and_session(self):
        inv = self.store.create_invite("maya@example.com", "admin@example.com", "editor")
        status, resp = claim_invite_with_code(self.store, inv["code"], "Maya", "maya@example.com")
        self.assertEqual(status, 200)
        self.assertEqual(resp["user"]["role"], "editor")

        user = verify_session_token(resp["token"], self.store)
        self.assertIsNotNone(user)
        self.assertEqual(user["email"], "maya@example.com")

        # Single-use: claiming again fails
        status2, _ = claim_invite_with_code(self.store, inv["code"], "Maya", "maya@example.com")
        self.assertEqual(status2, 404)

    def test_voice_text_builder_create_edit_publish_rollback(self):
        cfg, summary = generate_new_game_from_instruction("Create a trivia game called Movie Quiz with 20 second timer")
        self.assertEqual(cfg["template"], "trivia")
        self.assertEqual(cfg["settings"]["timerSeconds"], 20)
        self.assertIn("trivia", summary.lower())

        created = self.store.create_game("editor@example.com", cfg, publish_now=True)
        updated, _ = apply_editor_instruction(created["draft"], "rename to Cinema Night and make theme coral and first to 15")
        self.assertEqual(updated["title"], "Cinema Night")
        self.assertEqual(updated["theme"], "coral")
        self.assertEqual(updated["settings"]["targetScore"], 15)

        saved = self.store.update_game_draft(created["id"], updated, "editor@example.com", "Updated")
        self.assertTrue(saved["hasUnpublishedChanges"])

        pub = self.store.publish_game(created["id"], "editor@example.com")
        self.assertEqual(pub["draft"]["title"], "Cinema Night")
        self.assertEqual(pub["historyCount"], 1)

        rolled = self.store.rollback_game(created["id"], "editor@example.com")
        self.assertEqual(rolled["draft"]["title"], created["draft"]["title"])

    def test_trivia_and_prompt_vote_templates(self):
        # Trivia
        trivia_cfg = self.store.get_game("trivia-pulse")["live"]
        t_room = create_room("TRIV", "h1", game_config=trivia_cfg)
        add_or_reconnect_player(t_room, "p1", "A")
        add_or_reconnect_player(t_room, "p2", "B")
        start_round(t_room)
        correct = str(t_room["currentPrompt"]["answerIndex"])
        wrong = str((int(correct) + 1) % 4)
        submit_answer(t_room, "p1", correct)
        submit_answer(t_room, "p2", wrong)
        enter_reveal(t_room)
        self.assertEqual(t_room["phase"], Phases.REVEAL)
        finalize_round_scores(t_room)
        scores = {p["id"]: p["score"] for p in t_room["players"]}
        self.assertEqual(scores["p1"], 2)
        self.assertEqual(scores["p2"], 0)

        # Prompt & Vote
        bluff_cfg = self.store.get_game("quick-bluff")["live"]
        b_room = create_room("BLUF", "h1", game_config=bluff_cfg)
        add_or_reconnect_player(b_room, "p1", "A")
        add_or_reconnect_player(b_room, "p2", "B")
        start_round(b_room)
        submit_answer(b_room, "p1", "Funny answer")
        submit_answer(b_room, "p2", "Even funnier")
        enter_reveal(b_room)
        self.assertEqual(b_room["phase"], Phases.VOTING)
        p1_entry = next(e for e in b_room["voteEntries"] if e["playerId"] == "p1")
        self.assertFalse(submit_vote(b_room, "p1", p1_entry["id"]))  # Can't vote for self
        self.assertTrue(submit_vote(b_room, "p2", p1_entry["id"]))
        finalize_round_scores(b_room)
        scores = {p["id"]: p["score"] for p in b_room["players"]}
        self.assertEqual(scores["p1"], 2)

    def test_bubble_hop_multiplayer(self):
        bh_cfg = self.store.get_game("bubble-hop")["live"]
        room = create_room("BUBB", "h1", game_config=bh_cfg)
        add_or_reconnect_player(room, "p1", "Maya")
        add_or_reconnect_player(room, "p2", "Leo")
        start_round(room)

        self.assertEqual(room["phase"], Phases.WRITING)
        # Both players pop & score
        self.assertTrue(bubble_pop(room, "p1", bonus=3))
        self.assertEqual(room["players"][0]["score"], 13)
        self.assertEqual(room["players"][0]["popped"], 1)

        # Leo misses 3 bubbles -> eliminated -> Maya is Last Stick Standing!
        bubble_burst(room, "p2")
        bubble_burst(room, "p2")
        self.assertEqual(room["phase"], Phases.WRITING)
        bubble_burst(room, "p2")
        self.assertEqual(room["phase"], Phases.FINISHED)
        self.assertEqual(len(room["winners"]), 1)
        self.assertEqual(room["winners"][0]["name"], "Maya")

    def test_bubble_hop_25_word_limit(self):
        bh_cfg = self.store.get_game("bubble-hop")["live"]
        room = create_room("B25W", "h1", game_config=bh_cfg)
        add_or_reconnect_player(room, "p1", "Maya")
        add_or_reconnect_player(room, "p2", "Leo")
        start_round(room)
        for _ in range(24):
            bubble_pop(room, "p1", bonus=1)
        self.assertEqual(room["phase"], Phases.WRITING)
        bubble_pop(room, "p1", bonus=1)
        self.assertEqual(room["phase"], Phases.FINISHED)
        self.assertEqual(room["winners"][0]["name"], "Maya")
        self.assertEqual(room["players"][0]["popped"], 25)

    def test_flag_quest_scoring_plus_3_or_0(self):
        fq_cfg = self.store.get_game("flag-quest")["live"]
        room = create_room("FLAG", "h1", game_config=fq_cfg)
        add_or_reconnect_player(room, "p1", "Maya")
        add_or_reconnect_player(room, "p2", "Leo")
        room["players"][1]["score"] = 3
        start_round(room)
        correct = str(room["currentPrompt"]["answerIndex"])
        wrong = str((int(correct) + 1) % 4)
        submit_answer(room, "p1", correct)
        submit_answer(room, "p2", wrong)
        enter_reveal(room)
        finalize_round_scores(room)
        scores = {p["id"]: p["score"] for p in room["players"]}
        self.assertEqual(scores["p1"], 3)
        self.assertEqual(scores["p2"], 3)  # Earned 0, lost nothing

    def test_trivia_pulse_large_non_repeating_bank(self):
        tp_cfg = self.store.get_game("trivia-pulse")["live"]
        questions = tp_cfg["content"]["questions"]
        self.assertGreaterEqual(len(questions), 100)
        texts = [q["text"] for q in questions]
        self.assertEqual(len(texts), len(set(texts)))

        from server.game_logic import reset_game
        room = create_room("TRV2", "h1", game_config=tp_cfg)
        add_or_reconnect_player(room, "p1", "Maya")
        seen = set()
        for _ in range(10):
            start_round(room)
            seen.add(room["currentPrompt"]["id"])
        reset_game(room)
        for _ in range(10):
            start_round(room)
            seen.add(room["currentPrompt"]["id"])
        # 20 questions across 2 consecutive games => all unique!
        self.assertEqual(len(seen), 20)

    def test_studio_converse_clarifies_and_routes_templates(self):
        # Vague idea asks a clarifying question instead of blindly creating a word game
        r1 = studio_converse_new_game([{"role": "user", "text": "make a fun game"}])
        self.assertEqual(r1["status"], "clarify")
        self.assertTrue(len(r1["suggestions"]) >= 3)

        # Bubble typing idea builds bubble-pop (not blank-slate)
        r2 = studio_converse_new_game(
            [{"role": "user", "text": "create a bubble typing game about space words with 15s timer"}]
        )
        self.assertEqual(r2["status"], "ready")
        self.assertEqual(r2["config"]["template"], "bubble-pop")

        # Prompt & vote idea builds prompt-vote
        r3 = studio_converse_new_game(
            [{"role": "user", "text": "make a funny prompt and vote game about road trips"}]
        )
        self.assertEqual(r3["status"], "ready")
        self.assertEqual(r3["config"]["template"], "prompt-vote")
        self.assertIn("description", r3)

        # Follow-up message refines the finalized description at the top
        r4 = studio_converse_new_game(
            [
                {"role": "user", "text": "make a funny prompt and vote game about road trips"},
                {"role": "user", "text": "rename to Highway Laughs and set timer to 20 seconds"},
            ],
            current_draft=r3["config"],
        )
        self.assertEqual(r4["status"], "draft_updated")
        self.assertEqual(r4["description"]["title"], "Highway Laughs")
        self.assertEqual(r4["description"]["timerText"], "20s per round")

    def test_simulated_bot_players_for_playtesting(self):
        from server.game_logic import add_bot_players, auto_play_bots_for_phase, all_active_players_locked

        gm_cfg = self.store.get_game("great-minds")["live"]
        room = create_room("BOTS", "creator-1", game_config=gm_cfg)
        add_or_reconnect_player(room, "creator-1", "Creator")
        add_bot_players(room, count=2)
        self.assertEqual(len(room["players"]), 3)

        start_round(room)
        auto_play_bots_for_phase(room)
        # Bots auto-locked their answers; creator finishes the round solo!
        self.assertFalse(all_active_players_locked(room))
        submit_answer(room, "creator-1", "Party")
        self.assertTrue(all_active_players_locked(room))

    def test_edit_understands_bubble_colors_and_freeform_requests(self):
        from server.builder import build_finalized_description

        bh = self.store.get_game("bubble-hop")["draft"]
        updated, summary = apply_editor_instruction(bh, "change bubble colors")
        self.assertEqual(updated["settings"]["bubbleColorMode"], "rainbow")
        self.assertIn("changing bubble colors", summary.lower())
        self.assertNotIn("try specific commands", summary.lower())
        desc = build_finalized_description(updated)
        self.assertTrue(any("change colors" in f.lower() for f in desc["customFeatures"]))

        # Freeform edit is also understood & added to description (never rejected)
        updated2, summary2 = apply_editor_instruction(updated, "add golden confetti burst on every win")
        self.assertIn("understood", summary2.lower())
        self.assertNotIn("try specific commands", summary2.lower())
        desc2 = build_finalized_description(updated2)
        self.assertTrue(any("golden confetti" in f.lower() for f in desc2["customFeatures"]))

    def test_creator_lifecycle_update_discard_unpublish_delete(self):
        from server.builder import build_finalized_description, normalize_game_config

        # Create trivia game via normalized config
        cfg = normalize_game_config({
            "title": "Space Quiz",
            "tagline": "Fun kid-friendly space trivia!",
            "icon": "🚀",
            "template": "trivia",
            "theme": "ocean",
            "minPlayers": 1,
            "maxPlayers": 10,
            "settings": {"targetScore": 12, "timerSeconds": 20, "pointsCorrect": 3},
            "content": {
                "questions": [
                    {
                        "text": "Which planet has big rings?",
                        "options": ["Mars", "Saturn", "Venus", "Earth"],
                        "answerIndex": 1,
                    }
                ]
            },
        })
        created = self.store.create_game("creator@example.com", cfg, publish_now=False)
        self.assertFalse(created["published"])
        self.assertEqual(created["draft"]["content"]["questions"][0]["answerIndex"], 1)

        # Deterministic add & remove on trivia
        added, _ = apply_editor_instruction(created["draft"], "add question: How many moons does Earth have?")
        self.assertEqual(len(added["content"]["questions"]), 2)
        removed, _ = apply_editor_instruction(added, "remove question: moons does Earth")
        self.assertEqual(len(removed["content"]["questions"]), 1)

        # Publish v2
        pub = self.store.publish_game(created["id"], "creator@example.com")
        self.assertTrue(pub["published"])
        self.assertFalse(pub["hasUnpublishedChanges"])

        # Edit draft, verify unpublished, then discard changes back to live
        edited_cfg = dict(pub["draft"])
        edited_cfg["title"] = "Temporary Title"
        edited = self.store.update_game_draft(created["id"], edited_cfg, "creator@example.com", "Temp edit")
        self.assertTrue(edited["hasUnpublishedChanges"])
        self.assertEqual(edited["draft"]["title"], "Temporary Title")

        discarded = self.store.discard_draft(created["id"], "creator@example.com")
        self.assertFalse(discarded["hasUnpublishedChanges"])
        self.assertEqual(discarded["draft"]["title"], "Space Quiz")

        # Unpublish removes from public arcade
        unpub = self.store.set_published(created["id"], False)
        self.assertFalse(unpub["published"])
        self.assertFalse(any(g["id"] == created["id"] for g in self.store.list_public_games()))

        # Delete removes from store completely
        self.assertTrue(self.store.delete_game(created["id"]))
        self.assertIsNone(self.store.get_game(created["id"]))

        # Bubble-pop word add/remove + per-bubble timer text
        bh = self.store.get_game("bubble-hop")["draft"]
        bh2, _ = apply_editor_instruction(bh, "add words: nebula, galaxy")
        self.assertIn("NEBULA", bh2["content"]["words"])
        self.assertIn("GALAXY", bh2["content"]["words"])
        bh3, _ = apply_editor_instruction(bh2, "remove word: nebula")
        self.assertNotIn("NEBULA", bh3["content"]["words"])
        self.assertIn("per bubble", build_finalized_description(bh3)["timerText"])

    def test_design_agent_spec_and_builder_e2e_verification(self):
        from server.builder import agent_build_and_verify_game, build_finalized_description, verify_game_end_to_end

        # 1. Design Agent produces full handoff spec for all built-in templates
        for gid in ("great-minds", "quick-bluff", "trivia-pulse", "bubble-hop"):
            draft = self.store.get_game(gid)["draft"]
            spec = build_finalized_description(draft)
            self.assertTrue(spec["readyForBuild"], gid)
            self.assertTrue(spec["controls"], gid)
            self.assertGreaterEqual(len(spec["coreLoop"]), 3, gid)
            self.assertGreaterEqual(len(spec["acceptanceCriteria"]), 3, gid)

            # 2. Builder Agent builds & verifies end-to-end
            report = agent_build_and_verify_game(draft, mode="auto")
            self.assertTrue(report["ok"], f"{gid}: {report}")
            self.assertEqual(report["verification"]["passed"], report["verification"]["total"])

        # 3. Incomplete design spec blocks Builder Agent cleanly
        empty_trivia = {
            "title": "Empty Quiz",
            "tagline": "No questions yet",
            "template": "trivia",
            "theme": "ocean",
            "content": {"questions": []},
        }
        blocked = agent_build_and_verify_game(empty_trivia, mode="auto")
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["mode"], "blocked")
        self.assertFalse(blocked["designSpec"]["readyForBuild"])

        # 4. custom-code spec & HTML verification contract checks
        good_html = (
            "<!DOCTYPE html><html><head><style>body{margin:0;}</style></head>"
            "<body><div>Score: 0</div><button>Play Again</button>"
            "<script>window.addEventListener('keydown', ()=>{});</script></body></html>"
        )
        custom_cfg = {
            "title": "Star Catcher",
            "tagline": "Catch glowing stars with arrow keys or tap!",
            "template": "custom-code",
            "theme": "midnight",
            "content": {"gameHtml": good_html},
        }
        custom_spec = build_finalized_description(custom_cfg)
        self.assertEqual(custom_spec["style"], "Custom Arcade Game")
        self.assertTrue(custom_spec["readyForBuild"])
        v_ok = verify_game_end_to_end(custom_cfg)
        self.assertTrue(v_ok["ok"], v_ok)

        bad_custom = dict(custom_cfg, content={"gameHtml": "<!DOCTYPE html><html><body>hi</body></html>"})
        v_bad = verify_game_end_to_end(bad_custom)
        self.assertFalse(v_bad["ok"])

    def test_reset_game_to_builtin(self):
        # Convert bubble-hop to a custom-code game, publish it, then reset back to built-in bubble-pop
        g = self.store.get_game("bubble-hop")
        self.assertIsNotNone(g)
        custom_cfg = dict(g["live"])
        custom_cfg["template"] = "custom-code"
        custom_cfg["title"] = "Custom Bubble Hop"
        custom_cfg["content"] = {"gameHtml": "<!DOCTYPE html><html><body><h1>Custom</h1></body></html>"}
        self.store.update_game_draft("bubble-hop", custom_cfg, "admin@example.com", "Convert to custom")
        self.store.publish_game("bubble-hop", "admin@example.com")
        before = self.store.get_game("bubble-hop")
        self.assertEqual(before["live"]["template"], "custom-code")

        restored = self.store.reset_game_to_builtin("bubble-hop", "admin@example.com")
        self.assertIsNotNone(restored)
        self.assertTrue(restored["isBuiltin"])
        self.assertEqual(restored["builtinTemplate"], "bubble-pop")
        self.assertEqual(restored["template"], "bubble-pop")
        self.assertGreaterEqual(restored["historyCount"], 1)

        after = self.store.get_game("bubble-hop")
        self.assertEqual(after["live"]["template"], "bubble-pop")
        self.assertEqual(after["draft"]["template"], "bubble-pop")
        self.assertTrue(after["published"])

        # Non-builtin games return None
        self.assertIsNone(self.store.reset_game_to_builtin("does-not-exist", "admin@example.com"))

    def test_trivia_team_speed_streak_and_build_mode(self):
        from server.builder import recommend_build_mode
        from server.game_logic import serialize_room_for_client

        # Build mode recommendation
        self.assertEqual(
            recommend_build_mode(
                {
                    "title": "Lightning Team Trivia",
                    "tagline": "Fast red vs blue trivia with streak bonuses",
                    "template": "trivia",
                    "settings": {"teamMode": True, "speedBonus": True, "streakBonus": True},
                }
            ),
            "template",
        )
        self.assertEqual(
            recommend_build_mode(
                {
                    "title": "Star Catcher",
                    "tagline": "Move your basket on a canvas to catch falling stars with arrow keys",
                    "template": "custom-code",
                }
            ),
            "custom-code",
        )

        # Native Trivia team + speed + streak bonuses
        cfg = {
            "id": "lightning-team-trivia",
            "title": "Lightning Team Trivia",
            "template": "trivia",
            "settings": {
                "timerSeconds": 20,
                "pointsCorrect": 2,
                "targetScore": 20,
                "teamMode": True,
                "speedBonus": True,
                "streakBonus": True,
            },
            "content": {
                "questions": [
                    {"text": "Q1?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                    {"text": "Q2?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                    {"text": "Q3?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                ]
            },
        }
        room = create_room("TEAM", "host", cfg)
        p1 = add_or_reconnect_player(room, "p1", "Alice")
        p2 = add_or_reconnect_player(room, "p2", "Bob")
        self.assertEqual({p1["team"], p2["team"]}, {"red", "blue"})

        # Switching teams and shuffling teams
        from server.game_logic import trivia_randomize_teams, trivia_set_team

        self.assertTrue(trivia_set_team(room, "p1", "blue"))
        self.assertEqual(p1["team"], "blue")
        self.assertFalse(trivia_set_team(room, "p1", "green"))
        self.assertTrue(trivia_randomize_teams(room))
        self.assertEqual({p1["team"], p2["team"]}, {"red", "blue"})

        # Round 1: p1 answers fast & correctly -> +2 base +1 speed = 3; p2 wrong -> 0
        start_round(room)
        submit_answer(room, "p1", "0")
        submit_answer(room, "p2", "1")
        enter_reveal(room)
        finalize_round_scores(room)
        self.assertEqual(p1["score"], 3)
        self.assertEqual(p1["streak"], 1)
        self.assertEqual(p2["score"], 0)
        self.assertEqual(p2["streak"], 0)

        # Round 2: streak persists across start_round -> +2 base +1 speed = 3 (total 6)
        start_round(room)
        self.assertEqual(p1["streak"], 1)
        submit_answer(room, "p1", "0")
        submit_answer(room, "p2", "1")
        enter_reveal(room)
        finalize_round_scores(room)
        self.assertEqual(p1["score"], 6)
        self.assertEqual(p1["streak"], 2)

        # Round 3: 3rd consecutive correct -> +2 base +1 speed +1 streak = 4 (total 10)
        start_round(room)
        submit_answer(room, "p1", "0")
        submit_answer(room, "p2", "1")
        enter_reveal(room)
        finalize_round_scores(room)
        self.assertEqual(p1["score"], 10)
        self.assertEqual(p1["streak"], 3)

        ser = serialize_room_for_client(room, "p1")
        self.assertIsNotNone(ser["teamScores"])
        self.assertEqual(ser["teamScores"][p1["team"]], 10)
        self.assertEqual(ser["teamScores"][p2["team"]], 0)
        p1_ser = next(p for p in ser["players"] if p["id"] == "p1")
        self.assertTrue(p1_ser["lastSpeedBonus"])
        self.assertTrue(p1_ser["lastStreakBonus"])

        # New-game creation from prompt auto-enables Trivia modifiers + picks buildMode
        created, _ = generate_new_game_from_instruction(
            "Lightning Team Trivia with two teams, speed bonus, and hot streak bonus"
        )
        self.assertEqual(created["template"], "trivia")
        self.assertEqual(created.get("buildMode"), "template")
        self.assertTrue(created["settings"].get("teamMode"))
        self.assertTrue(created["settings"].get("speedBonus"))
        self.assertTrue(created["settings"].get("streakBonus"))

    def test_trivia_scribe_alternating_turns_and_feature_requests(self):
        from server.builder import detect_unsupported_template_rules
        from server.game_logic import all_active_players_locked, trivia_set_scribe

        cfg = {
            "id": "scribe-trivia",
            "title": "Scribe Team Trivia",
            "template": "trivia",
            "settings": {
                "timerSeconds": 20,
                "pointsCorrect": 2,
                "targetScore": 20,
                "teamMode": True,
                "scribeMode": True,
                "alternatingTurns": True,
            },
            "content": {
                "questions": [
                    {"text": "Q1?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                    {"text": "Q2?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                ]
            },
        }
        room = create_room("SCRB", "host", cfg)
        p1 = add_or_reconnect_player(room, "p1", "Alice")  # red (scribe)
        p2 = add_or_reconnect_player(room, "p2", "Bob")    # blue (scribe)
        p3 = add_or_reconnect_player(room, "p3", "Cara")   # red (member)
        self.assertEqual(p1["teamRole"], "scribe")
        self.assertEqual(p2["teamRole"], "scribe")
        self.assertEqual(p3["teamRole"], "member")

        # Reassign red scribe to Cara
        self.assertTrue(trivia_set_scribe(room, "p3"))
        self.assertEqual(p3["teamRole"], "scribe")
        self.assertEqual(p1["teamRole"], "member")

        # Round 1: Red's turn — only Cara (red scribe) can answer
        start_round(room)
        self.assertEqual(room["activeTurnTeam"], "red")
        self.assertFalse(submit_answer(room, "p1", "0"))  # non-scribe blocked
        self.assertFalse(submit_answer(room, "p2", "0"))  # wrong team blocked
        self.assertTrue(submit_answer(room, "p3", "0"))   # active team scribe allowed
        self.assertTrue(all_active_players_locked(room))
        enter_reveal(room)
        finalize_round_scores(room)
        self.assertEqual(p3["score"], 2)
        self.assertEqual(p1["score"], 0)
        self.assertEqual(p2["score"], 0)

        # Round 2: Blue's turn — only Bob (blue scribe) can answer
        start_round(room)
        self.assertEqual(room["activeTurnTeam"], "blue")
        self.assertFalse(submit_answer(room, "p3", "0"))
        self.assertTrue(submit_answer(room, "p2", "0"))
        enter_reveal(room)
        finalize_round_scores(room)
        self.assertEqual(p2["score"], 2)
        self.assertEqual(p3["streak"], 1)  # waiting team keeps streak intact

        # Unsupported rules flagged on native template, ignored on custom-code
        flagged = detect_unsupported_template_rules(
            {"template": "trivia", "customFeatures": ["Add buzzer and steal round with 50/50 lifeline"]}
        )
        self.assertGreaterEqual(len(flagged), 3)
        self.assertEqual(
            detect_unsupported_template_rules(
                {"template": "custom-code", "customFeatures": ["Add buzzer and steal round"]}
            ),
            [],
        )

        # Auto-detect scribe + alternating turns from natural language
        created, _ = generate_new_game_from_instruction(
            "Team trivia with one scribe per team taking turns one after another"
        )
        self.assertTrue(created["settings"].get("scribeMode"))
        self.assertTrue(created["settings"].get("alternatingTurns"))
        self.assertTrue(created["settings"].get("teamMode"))

        # Feature request store lifecycle
        req = self.store.add_feature_request(
            email="author@example.com",
            title="Add buzzer mode",
            details="First player to tap buzzes in to answer.",
            category="game-logic",
            game_id="scribe-trivia",
            game_title="Scribe Team Trivia",
        )
        self.assertEqual(req["status"], "open")
        self.assertEqual(len(self.store.list_feature_requests("author@example.com")), 1)
        self.assertEqual(len(self.store.list_feature_requests("other@example.com")), 0)
        self.assertEqual(len(self.store.list_feature_requests("admin@example.com", include_all=True)), 1)
        updated = self.store.update_feature_request_status(req["id"], "planned", "admin@example.com")
        self.assertEqual(updated["status"], "planned")

    def test_trivia_multi_team_lightning_rounds(self):
        from server.game_logic import serialize_room_for_client

        cfg = {
            "id": "lightning-3-teams",
            "title": "3-Team Lightning Trivia",
            "template": "trivia",
            "settings": {
                "timerSeconds": 30,
                "pointsCorrect": 2,
                "targetScore": 30,
                "teamMode": True,
                "teamCount": 3,
                "lightningMode": True,
                "streakBonus": True,
            },
            "content": {
                "questions": [
                    {"text": "Q1?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                    {"text": "Q2?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                    {"text": "Q3?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                    {"text": "Q4?", "options": ["A", "B", "C", "D"], "answerIndex": 0},
                ]
            },
        }
        room = create_room("LTNG", "host", cfg)
        p1 = add_or_reconnect_player(room, "p1", "Alice")  # red
        p2 = add_or_reconnect_player(room, "p2", "Bob")    # blue
        p3 = add_or_reconnect_player(room, "p3", "Cara")   # green
        self.assertEqual({p1["team"], p2["team"], p3["team"]}, {"red", "blue", "green"})

        # Round 1: Red's lightning turn — answers 3 questions rapidly in one timed turn!
        start_round(room)
        self.assertEqual(room["activeTurnTeam"], "red")
        self.assertFalse(submit_answer(room, "p2", "0"))  # blue blocked
        self.assertTrue(submit_answer(room, "p1", "0"))   # +2 (streak 1)
        self.assertTrue(submit_answer(room, "p1", "0"))   # +2 (streak 2)
        self.assertTrue(submit_answer(room, "p1", "0"))   # +2 +1 streak = 3 (total 7)
        self.assertEqual(p1["score"], 7)
        self.assertEqual(room["lightningTurnStats"]["answered"], 3)
        self.assertEqual(room["lightningTurnStats"]["correct"], 3)
        enter_reveal(room)
        self.assertEqual(room["phase"], Phases.SCORED)

        # Round 2: Blue's turn, Round 3: Green's turn
        start_round(room)
        self.assertEqual(room["activeTurnTeam"], "blue")
        self.assertTrue(submit_answer(room, "p2", "1"))  # wrong -> 0
        self.assertTrue(submit_answer(room, "p2", "0"))  # right -> +2
        enter_reveal(room)
        self.assertEqual(p2["score"], 2)

        start_round(room)
        self.assertEqual(room["activeTurnTeam"], "green")
        ser = serialize_room_for_client(room, "p3")
        self.assertEqual(set(ser["teamScores"].keys()), {"red", "blue", "green"})
        self.assertEqual(ser["teamScores"]["red"], 7)
        self.assertEqual(ser["teamScores"]["blue"], 2)

        # Natural-language auto-detection
        created, _ = generate_new_game_from_instruction(
            "Lightning rounds trivia for 3 teams where each team answers as many questions as they can"
        )
        self.assertTrue(created["settings"].get("lightningMode"))
        self.assertEqual(created["settings"].get("teamCount"), 3)
        self.assertTrue(created["settings"].get("teamMode"))

    def test_melody_mayhem_host_only_audio_and_url_whitelist(self):
        from server.builder import normalize_game_config
        from server.game_logic import serialize_room_for_client

        valid_url = "https://audio-ssl.itunes.apple.com/itunes-assets/AudioPreview125/v4/demo.m4a"
        bad_url = "https://evil.example.com/track.mp3"
        norm = normalize_game_config(
            {
                "id": "melody-mayhem",
                "title": "Melody Mayhem",
                "template": "trivia",
                "settings": {"audioMode": True, "audioHostOnly": True, "timerSeconds": 25},
                "content": {
                    "questions": [
                        {
                            "text": "Which movie is this song from?",
                            "options": ["Frozen", "Moana", "Encanto", "Coco"],
                            "answerIndex": 0,
                            "audioUrl": valid_url,
                            "songTitle": "Let It Go",
                            "artistName": "Idina Menzel",
                            "clipSeconds": 15,
                        },
                        {
                            "text": "Untrusted audio should be stripped",
                            "options": ["A", "B", "C", "D"],
                            "answerIndex": 1,
                            "audioUrl": bad_url,
                        },
                    ]
                },
            }
        )
        qs = norm["content"]["questions"]
        self.assertEqual(qs[0].get("audioUrl"), valid_url)
        self.assertNotIn("audioUrl", qs[1])

        room = create_room("MELO", "host-1", norm)
        add_or_reconnect_player(room, "p1", "Alice")
        start_round(room)
        # Ensure we test with the audio question active
        room["currentPrompt"] = qs[0]

        host_view = serialize_room_for_client(room, "host-1")
        player_view = serialize_room_for_client(room, "p1")
        self.assertTrue(host_view["currentPrompt"]["hasAudio"])
        self.assertEqual(host_view["currentPrompt"]["audioUrl"], valid_url)
        self.assertNotIn("songTitle", host_view["currentPrompt"])

        self.assertTrue(player_view["currentPrompt"]["hasAudio"])
        self.assertEqual(player_view["currentPrompt"]["audioUrl"], "")
        self.assertNotIn("songTitle", player_view["currentPrompt"])

        # Reveal exposes songTitle to everyone, audioUrl only to host
        enter_reveal(room)
        host_rev = serialize_room_for_client(room, "host-1")
        player_rev = serialize_room_for_client(room, "p1")
        self.assertEqual(host_rev["currentPrompt"]["songTitle"], "Let It Go")
        self.assertEqual(host_rev["currentPrompt"]["audioUrl"], valid_url)
        self.assertEqual(player_rev["currentPrompt"]["songTitle"], "Let It Go")
        self.assertEqual(player_rev["currentPrompt"]["audioUrl"], "")

        # Auto-detection from prompt
        created, _ = generate_new_game_from_instruction(
            "Melody Mayhem trivia: play a song tune and let the team guess the movie"
        )
        self.assertTrue(created["settings"].get("audioMode"))
        self.assertTrue(created["settings"].get("audioHostOnly"))

    def test_room_preview_endpoint_for_join_links(self):
        import io
        import json

        from server import app as server_app

        def call_get(path):
            handler = server_app.GreatMindsHandler.__new__(server_app.GreatMindsHandler)
            handler.path = path
            handler.headers = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)", "Host": "127.0.0.1:8080"}
            handler.client_address = ("127.0.0.1", 12345)
            handler.wfile = io.BytesIO()
            captured = {"status": None, "body": None}

            def fake_send_json(status, obj):
                captured["status"] = status
                captured["body"] = obj

            handler._send_json = fake_send_json
            handler.do_GET()
            return captured["status"], captured["body"]

        room = create_room(
            "TEST",
            "host-preview-1",
            {
                "id": "preview-game",
                "title": "Preview Trivia",
                "icon": "🎯",
                "tagline": "Fast party trivia",
                "template": "trivia",
                "maxPlayers": 12,
                "content": {"questions": [{"text": "Secret Q?", "options": ["A", "B"], "answerIndex": 0}]},
            },
        )
        add_or_reconnect_player(room, "p-secret", "AliceSecret")

        with server_app.state_lock:
            server_app.rooms["TEST"] = room
        try:
            # Active room preview returns safe public metadata without leaking player names or questions
            status, data = call_get("/api/room/preview?code=test")
            self.assertEqual(status, 200)
            self.assertTrue(data["exists"])
            self.assertEqual(data["code"], "TEST")
            self.assertEqual(data["gameTitle"], "Preview Trivia")
            self.assertEqual(data["gameIcon"], "🎯")
            self.assertEqual(data["playerCount"], 1)
            self.assertEqual(data["maxPlayers"], 12)
            self.assertEqual(data["phase"], "lobby")
            self.assertNotIn("players", data)
            self.assertNotIn("deck", data)
            self.assertNotIn("AliceSecret", json.dumps(data))

            # Missing room returns exists=False
            status2, missing = call_get("/api/room/preview?code=ZZZZ")
            self.assertEqual(status2, 200)
            self.assertFalse(missing["exists"])
            self.assertEqual(missing["code"], "ZZZZ")

            # Empty code returns 400
            status3, bad = call_get("/api/room/preview?code=")
            self.assertEqual(status3, 400)
            self.assertFalse(bad["exists"])
        finally:
            with server_app.state_lock:
                server_app.rooms.pop("TEST", None)

    def test_daily_popularity_ranking_seed_and_rollover(self):
        from datetime import date, timedelta

        from server.store import ADMIN_EMAIL

        # Add the two creator games that exist in production (with non-matching slug for Lightning Trivia!)
        self.store.create_game(
            ADMIN_EMAIL,
            {
                "id": "melody-movie-maestro",
                "title": "Melody Movie Maestro",
                "tagline": "Guess the movie from a song clip",
                "template": "trivia",
                "content": {"questions": [{"text": "Q1?", "options": ["A", "B", "C", "D"], "answerIndex": 0}]},
            },
            publish_now=True,
        )
        # Simulate production id="cosmic-creature-quiz" with title="Lightning Trivia"
        lt_created = self.store.create_game(
            ADMIN_EMAIL,
            {
                "id": "cosmic-creature-quiz",
                "title": "Cosmic Creature Quiz",
                "tagline": "Team lightning trivia",
                "template": "trivia",
                "content": {"questions": [{"text": "Q1?", "options": ["A", "B", "C", "D"], "answerIndex": 0}]},
            },
            publish_now=True,
        )
        with self.store.lock:
            for g in self.store.data["games"]:
                if g["id"] == lt_created["id"]:
                    g["live"]["title"] = "Lightning Trivia"
                    g["draft"]["title"] = "Lightning Trivia"
                # Give Flag Quest higher historical plays to verify Day 0 still uses exact curated starting order
                if g["id"] == "flag-quest":
                    g["plays"] = 50
            # Reset dailyRanking to simulate first rollout onto existing production arcade.json
            self.store.data["dailyRanking"] = None

        # Reloading store migrates "Melody Movie Maestro" -> "Melody Maestro" while preserving ID & rank
        day0 = date(2026, 12, 24)
        self.store._save_locked()
        reloaded = ArcadeStore(path=self.store.path)
        self.store = reloaded
        games_day0 = self.store.list_public_games(today=day0)
        melody = next(g for g in games_day0 if g["id"] == "melody-movie-maestro")
        self.assertEqual(melody["title"], "Melody Maestro")
        self.assertEqual(melody["rank"], 5)
        ids_day0 = [g["id"] for g in games_day0]
        expected_day0 = [
            "english-codenames",
            "telugu-codenames",
            "great-minds",
            "starshot",
            "melody-movie-maestro",
            "flag-quest",
            "bubble-hop",
            "cosmic-creature-quiz",
            "trivia-pulse",
            "quick-bluff",
        ]
        self.assertEqual(ids_day0[:10], expected_day0)
        self.assertEqual([g["rank"] for g in games_day0[:10]], list(range(1, 11)))

        # Record heavy live activity on Quick Bluff during Day 0
        self.store.record_game_activity("quick-bluff", rooms=4, players=20, rounds=10, today=day0)

        # Same day: tile order stays frozen until the next daily update
        ids_same_day = [g["id"] for g in self.store.list_public_games(today=day0)]
        self.assertEqual(ids_same_day[:10], expected_day0)

        # Next day (Day 1): ranking automatically refreshes and Quick Bluff jumps to #1!
        day1 = day0 + timedelta(days=1)
        games_day1 = self.store.list_public_games(today=day1)
        self.assertEqual(games_day1[0]["id"], "quick-bluff")
        self.assertEqual(games_day1[0]["rank"], 1)
        self.assertEqual(games_day1[0]["rankUpdatedDate"], day1.isoformat())
        # Remaining unplayed games preserve the curated relative order
        remaining = [g["id"] for g in games_day1[1:10]]
        self.assertEqual(remaining, expected_day0[:-1])

        # Day 2: Starshot gets even bigger engagement on Day 1 -> overtakes Quick Bluff on Day 2
        self.store.record_game_activity("starshot", rooms=6, players=30, rounds=15, today=day1)
        day2 = day0 + timedelta(days=2)
        games_day2 = self.store.list_public_games(today=day2)
        self.assertEqual(games_day2[0]["id"], "starshot")
        self.assertEqual(games_day2[1]["id"], "quick-bluff")


if __name__ == "__main__":
    unittest.main()
