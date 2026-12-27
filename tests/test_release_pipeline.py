"""Unit tests for the multiplayer gameplay validator and issue selection.
"""

import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.release_pipeline import select_issues_for_parallel_fix
from scripts.validate_gameplay import (
    GAME_VALIDATORS,
    InProcessArcadeClient,
    PUBLISHED_EXPECTED_GAMES,
    run_validation_suite,
)
from server.store import _default_games


class TestReleasePipelineAndGameplayValidation(unittest.TestCase):
    def test_in_process_all_games_multiplayer_validation(self):
        """All published games pass full multiplayer HTTP+SSE validation in-process."""
        with InProcessArcadeClient(timeout=8.0) as client:
            report = run_validation_suite(
                client.base_url,
                timeout=8.0,
                verbose=False,
                client_override=client,
            )
            payload = report.to_dict()
            self.assertTrue(
                report.ok,
                f"Validation failed: {[c for c in payload['checks'] if not c['passed']]}",
            )
            self.assertEqual(payload["totalGames"], len(PUBLISHED_EXPECTED_GAMES))
            self.assertEqual(set(payload["passedGames"]), set(PUBLISHED_EXPECTED_GAMES))
            self.assertEqual(payload["failedGames"], [])
            self.assertEqual(payload["healthAfter"]["activePlayers"], 0)
            self.assertEqual(payload["healthAfter"]["activeSse"], 0)

    def test_select_issues_for_parallel_fix_priority_and_inflight_exclusion(self):
        open_issues = [
            {"number": 1, "title": "Unprioritized", "labels": [{"name": "bug"}], "body": ""},
            {"number": 2, "title": "Prioritized high votes", "labels": [{"name": "prioritized"}], "body": "<!-- chai-votes: 8 -->"},
            {"number": 3, "title": "P0 critical", "labels": [{"name": "P0"}], "body": ""},
            {"number": 4, "title": "Already has open PR", "labels": [{"name": "P0"}], "body": ""},
            {"number": 5, "title": "Rejected rework issue", "labels": [{"name": "P1"}, {"name": "needs-rework"}], "body": ""},
            {"number": 6, "title": "Prioritized P1", "labels": [{"name": "P1"}], "body": ""},
            {"number": 7, "title": "Escalated after 2 failures", "labels": [{"name": "P0"}, {"name": "needs-rework"}, {"name": "needs-human"}], "body": ""},
        ]
        open_prs = [
            {"number": 20, "headRefName": "fix/issue-4", "title": "Fix #4", "body": "Fixes #4", "labels": []},
        ]
        selected = select_issues_for_parallel_fix(open_issues, open_prs, max_parallel=3)
        self.assertEqual([i["number"] for i in selected], [5, 3, 6])

    def test_checked_in_agentic_workflow_assets_are_complete(self):
        repo = Path(__file__).resolve().parent.parent
        self.assertTrue((repo / "AGENTS.md").is_file())
        for skill in ("arcade-game-architecture", "multiplayer-qa", "release-pipeline", "github-pr-hygiene",
                      "product-vision", "simple-design", "question-banks"):
            p = repo / ".agents" / "skills" / skill / "SKILL.md"
            self.assertTrue(p.is_file(), f"Missing skill: {p}")
            text = p.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---"), f"Skill missing frontmatter: {p}")
            self.assertIn(f"name: {skill}", text)
        for agent_name in (
            "issue-triager",
            "issue-fixer",
            "pr-reviewer",
            "goal-validator",
            "product-manager",
            "product-designer",
            "content-curator",
        ):
            p = repo / ".agents" / "agents" / f"{agent_name}.md"
            self.assertTrue(p.is_file(), f"Missing agent: {p}")
            text = p.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---"), f"Agent missing frontmatter: {p}")
            self.assertIn(f"name: {agent_name}", text)
            skills = text.split("---", 2)[1].split("skills:")[1].split()
            for skill in (s for s in skills if s != "-"):
                self.assertTrue((repo / ".agents" / "skills" / skill / "SKILL.md").is_file(), f"{agent_name} needs {skill}")
        self.assertTrue((repo / "scripts" / "workflows" / "fix_and_stage_workflow.py").is_file())

    def test_all_builtin_games_have_a_multiplayer_validator(self):
        """Every built-in game (published or unpublished) must follow standard catalog patterns
        and register a multiplayer validator (GAME_VALIDATORS).
        """
        for game in _default_games():
            gid = str(game["id"])
            cfg = game.get("live") or game.get("draft") or {}
            self.assertGreaterEqual(
                int(cfg.get("maxPlayers") or 0),
                40,
                f"Built-in game '{gid}' must support at least 40 players/room",
            )
            self.assertIn(
                gid,
                GAME_VALIDATORS,
                f"Built-in game '{gid}' is missing a multiplayer validator in scripts/validate_gameplay.py (GAME_VALIDATORS)",
            )
            if game.get("published"):
                self.assertIn(
                    gid,
                    PUBLISHED_EXPECTED_GAMES,
                    f"Published game '{gid}' must be added to PUBLISHED_EXPECTED_GAMES in scripts/validate_gameplay.py",
                )

    def test_unregistered_published_game_fails_validation_suite(self):
        """If a new game is published to /api/arcade/games without a validator in GAME_VALIDATORS,
        validate_gameplay.py must fail loudly instead of silently skipping it.
        """
        with InProcessArcadeClient(timeout=8.0) as client:
            orig_get_json = client.get_json

            def fake_get_json(path, retries=2):
                st, data = orig_get_json(path, retries=retries)
                if path == "/api/arcade/games" and isinstance(data, dict):
                    games = list(data.get("games") or [])
                    games.append({"id": "untested-new-game", "template": "custom", "maxPlayers": 40})
                    return st, {**data, "games": games}
                if path == "/api/arcade/game?id=untested-new-game":
                    return 200, {"game": {"id": "untested-new-game", "template": "custom", "maxPlayers": 40}}
                return st, data

            with patch.object(client, "get_json", side_effect=fake_get_json):
                report = run_validation_suite(
                    client.base_url,
                    skip_games=set(PUBLISHED_EXPECTED_GAMES),
                    timeout=8.0,
                    verbose=False,
                    client_override=client,
                )
            payload = report.to_dict()
            self.assertFalse(report.ok)
            self.assertIn("untested-new-game", payload["failedGames"])
            self.assertTrue(
                any(c["game"] == "untested-new-game" and not c["passed"] for c in payload["checks"])
            )


if __name__ == "__main__":
    unittest.main()
