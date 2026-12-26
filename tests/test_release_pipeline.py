"""Unit tests for the multiplayer gameplay validator, Staging validation receipts,
selective release PR rejection, and release pipeline attribution/selection helpers.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from scripts.release_pipeline import (
    GAME_FILE_SIGNATURES,
    attribute_failures_to_prs,
    compute_staging_sync_state,
    filter_stageable_prs,
    select_issues_for_parallel_fix,
)
from scripts.validate_gameplay import (
    GAME_VALIDATORS,
    InProcessArcadeClient,
    PUBLISHED_EXPECTED_GAMES,
    run_validation_suite,
)
from server.github_feedback import GitHubFeedbackService, RELEASE_REJECTED_LABEL, REWORK_LABEL
from server.store import ArcadeStore, _default_games


class TestReleasePipelineAndGameplayValidation(unittest.TestCase):
    def test_in_process_all_games_multiplayer_validation(self):
        """All 8 published games pass full multiplayer HTTP+SSE validation in-process."""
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

    def test_staging_validation_receipt_and_stale_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = ArcadeStore(Path(tmp) / "arcade.json")
            empty = st.get_staging_validation()
            self.assertEqual(empty["status"], "unknown")
            self.assertFalse(empty["ok"])

            saved = st.save_staging_validation(
                {
                    "ok": True,
                    "revision": "great-minds-staging-00010",
                    "gitRef": "staging-preview",
                    "gitSha": "abc1234",
                    "stagedPrNumbers": [11, 12],
                    "passed": 21,
                    "failed": 0,
                    "totalGames": 8,
                    "passedGames": list(PUBLISHED_EXPECTED_GAMES),
                    "failedGames": [],
                    "games": [{"gameId": "great-minds", "template": "blank-slate", "passed": True, "checksPassed": 3, "checksFailed": 0}],
                }
            )
            self.assertEqual(saved["status"], "validated")
            self.assertTrue(saved["ok"])
            self.assertEqual(saved["stagedPrNumbers"], [11, 12])

            with patch.object(app_mod, "store", st):
                fresh = app_mod._build_staging_validation_snapshot("abc1234", "great-minds-staging-00010")
                self.assertFalse(fresh["stale"])
                self.assertTrue(fresh["ok"])

                stale = app_mod._build_staging_validation_snapshot("def5678", "great-minds-staging-00011")
                self.assertTrue(stale["stale"])

    def test_selective_release_rejection_tags_only_culprit_prs_and_keeps_healthy_prs_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = ArcadeStore(Path(tmp) / "arcade.json")
            calls = []

            def fake_http(method, url, headers=None, payload=None, timeout=6.0):
                calls.append((method, url, payload))
                if method == "GET" and url.endswith("/pulls/12"):
                    return 200, {
                        "number": 12,
                        "title": "Fix #102: Codenames hint bug",
                        "body": "Fixes #102",
                        "merged": False,
                        "labels": [],
                        "user": {"login": "dev-a"},
                        "head": {"ref": "fix/issue-102"},
                        "html_url": "https://github.com/org/repo/pull/12",
                    }
                if method == "GET" and url.endswith("/pulls/14"):
                    return 200, {
                        "number": 14,
                        "title": "Fix #104: Starshot tier bug",
                        "body": "Fixes #104",
                        "merged": False,
                        "labels": [],
                        "user": {"login": "dev-b"},
                        "head": {"ref": "fix/issue-104"},
                        "html_url": "https://github.com/org/repo/pull/14",
                    }
                if method == "GET" and (url.endswith("/issues/102") or url.endswith("/issues/104")):
                    num = int(url.rsplit("/", 1)[-1])
                    return 200, {
                        "number": num,
                        "title": f"Issue #{num}",
                        "labels": [{"name": "P1"}],
                        "html_url": f"https://github.com/org/repo/issues/{num}",
                    }
                if method == "DELETE":
                    return 204, {}
                return 200, {"ok": True}

            svc = GitHubFeedbackService(store_ref=st, http_fn=fake_http)
            with patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_testtoken123456", "GITHUB_REPO": "org/repo"}):
                status, res = svc.reject_release_prs(
                    [{"prNumber": 12}, {"prNumber": 14}],
                    admin_email="owner@example.com",
                    shared_feedback="Staging multiplayer validation failed on Codenames and Starshot.",
                    kept_prs=[11, 13],
                    validation_summary="Failed games: english-codenames, starshot",
                )

            self.assertEqual(status, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["rejectedPrNumbers"], [12, 14])
            self.assertEqual(res["keptForNextRelease"], [11, 13])

            all_urls = [u for _, u, _ in calls]
            for clean_pr in ("/11", "/13"):
                self.assertFalse(
                    any(u.endswith(clean_pr) or f"{clean_pr}/" in u for u in all_urls),
                    f"Healthy PR {clean_pr} should never be touched! Calls: {all_urls}",
                )

            for culprit in (12, 14):
                label_patches = [p for m, u, p in calls if m == "PATCH" and u.endswith(f"/issues/{culprit}")]
                self.assertTrue(label_patches, f"PR #{culprit} was not labeled")
                self.assertIn(RELEASE_REJECTED_LABEL, label_patches[0]["labels"])
                self.assertIn(REWORK_LABEL, label_patches[0]["labels"])
                close_patches = [p for m, u, p in calls if m == "PATCH" and u.endswith(f"/pulls/{culprit}")]
                self.assertTrue(close_patches and close_patches[0]["state"] == "closed")

            pr12_comments = [p["body"] for m, u, p in calls if m == "POST" and u.endswith("/issues/12/comments")]
            self.assertTrue(pr12_comments)
            self.assertIn("#11, #13", pr12_comments[0])
            self.assertIn("@dev-a", pr12_comments[0])

    def test_select_issues_for_parallel_fix_priority_and_inflight_exclusion(self):
        open_issues = [
            {"number": 1, "title": "Unprioritized", "labels": [{"name": "bug"}], "body": ""},
            {"number": 2, "title": "Prioritized high votes", "labels": [{"name": "prioritized"}], "body": "<!-- chai-votes: 8 -->"},
            {"number": 3, "title": "P0 critical", "labels": [{"name": "P0"}], "body": ""},
            {"number": 4, "title": "Already has open PR", "labels": [{"name": "P0"}], "body": ""},
            {"number": 5, "title": "Rejected rework issue", "labels": [{"name": "P1"}, {"name": "needs-rework"}], "body": ""},
            {"number": 6, "title": "Old PR rejected so eligible again", "labels": [{"name": "P1"}], "body": ""},
            {"number": 7, "title": "Escalated after 2 failures", "labels": [{"name": "P0"}, {"name": "needs-rework"}, {"name": "needs-human"}], "body": ""},
        ]
        open_prs = [
            {"number": 20, "headRefName": "fix/issue-4", "title": "Fix #4", "body": "Fixes #4", "labels": []},
            {"number": 21, "headRefName": "fix/issue-6", "title": "Fix #6", "body": "Fixes #6", "labels": [{"name": "release-rejected"}]},
        ]
        selected = select_issues_for_parallel_fix(open_issues, open_prs, max_parallel=3)
        self.assertEqual([i["number"] for i in selected], [5, 3, 6])

    def test_filter_stageable_prs_excludes_rejected_and_do_not_stage(self):
        prs = [
            {"number": 11, "labels": []},
            {"number": 12, "labels": [{"name": "release-rejected"}]},
            {"number": 13, "labels": [{"name": "enhancement"}]},
            {"number": 14, "labels": [{"name": "do-not-stage"}]},
        ]
        stageable, excluded = filter_stageable_prs(prs)
        self.assertEqual([p["number"] for p in stageable], [11, 13])
        self.assertEqual([p["number"] for p in excluded], [12, 14])

    def test_compute_staging_sync_state_detects_rejected_pr_needing_staging_rollback(self):
        # PR #42 was rejected by owner -> stageable is [41, 43], but Staging still has [41, 42, 43]
        state = compute_staging_sync_state(
            stageable_pr_nums=[41, 43],
            staged_pr_nums=[41, 42, 43],
            gameplay_validation={"status": "validated", "ok": True, "stale": False},
        )
        self.assertTrue(state["needsSync"])
        self.assertEqual(state["removedFromStaging"], [42])
        self.assertEqual(state["missingFromStaging"], [])

        # Once Staging rebuilds with [41, 43] and passes validation -> needsSync becomes False
        synced = compute_staging_sync_state(
            stageable_pr_nums=[41, 43],
            staged_pr_nums=[41, 43],
            gameplay_validation={"status": "validated", "ok": True, "stale": False},
        )
        self.assertFalse(synced["needsSync"])
        self.assertEqual(synced["removedFromStaging"], [])

    def test_checked_in_agentic_workflow_assets_are_complete(self):
        repo = Path(__file__).resolve().parent.parent
        self.assertTrue((repo / "AGENTS.md").is_file())
        for skill in ("arcade-game-architecture", "multiplayer-qa", "release-pipeline", "github-pr-hygiene"):
            p = repo / ".agents" / "skills" / skill / "SKILL.md"
            self.assertTrue(p.is_file(), f"Missing skill: {p}")
            text = p.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---"), f"Skill missing frontmatter: {p}")
            self.assertIn(f"name: {skill}", text)
        for agent_name in (
            "issue-triager",
            "issue-fixer",
            "pr-reviewer",
            "staging-qa-validator",
            "failure-triager",
            "prod-release-captain",
        ):
            p = repo / ".agents" / "agents" / f"{agent_name}.md"
            self.assertTrue(p.is_file(), f"Missing agent: {p}")
            text = p.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---"), f"Agent missing frontmatter: {p}")
            self.assertIn(f"name: {agent_name}", text)
        for wf in ("fix_and_stage_workflow.py", "promote_prod_workflow.py"):
            p = repo / "scripts" / "workflows" / wf
            self.assertTrue(p.is_file(), f"Missing workflow: {p}")

    def test_attribute_failures_to_prs_ranks_culprit_above_unrelated_prs(self):
        report = {
            "ok": False,
            "failedGames": ["english-codenames"],
            "checks": [
                {"game": "great-minds", "name": "round 1", "passed": True, "detail": "ok"},
                {"game": "english-codenames", "name": "hints", "passed": False, "detail": "Hint hit assassin"},
            ],
        }
        pr_details = [
            {"number": 11, "title": "Fix dark mode CSS", "headRefName": "fix/issue-1", "author": {"login": "a"}, "files": [{"path": "public/styles.css"}]},
            {"number": 12, "title": "Update English Codenames words", "headRefName": "fix/issue-2", "author": {"login": "b"}, "files": [{"path": "server/english_words.py"}, {"path": "server/game_logic.py"}]},
            {"number": 13, "title": "Add flag", "headRefName": "fix/issue-3", "author": {"login": "c"}, "files": [{"path": "server/flag_bank.py"}]},
        ]
        diag = attribute_failures_to_prs(report, pr_details)
        self.assertEqual(diag["suspectPrNumbers"], [12])
        self.assertEqual(diag["likelyUnaffectedPrNumbers"], [11, 13])
        self.assertEqual(diag["rankedPrs"][0]["number"], 12)
        self.assertEqual(diag["rankedPrs"][0]["confidence"], "high")

    def test_all_builtin_games_have_multiplayer_validator_and_blame_signatures(self):
        """Every built-in game (published or unpublished) must follow standard catalog patterns
        and register both a multiplayer validator (GAME_VALIDATORS) and blame mapping (GAME_FILE_SIGNATURES).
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
            self.assertIn(
                gid,
                GAME_FILE_SIGNATURES,
                f"Built-in game '{gid}' is missing blame file signatures in scripts/release_pipeline.py (GAME_FILE_SIGNATURES)",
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
