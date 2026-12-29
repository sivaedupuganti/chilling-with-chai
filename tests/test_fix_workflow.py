"""Unit tests for token-quota optimizations and safety gates in scripts/workflows/fix_and_stage_workflow.py."""

import ast
import asyncio
import contextlib
import inspect
import io
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = REPO_ROOT / "scripts" / "workflows" / "fix_and_stage_workflow.py"


def _load_workflow_helpers():
    """Compile and execute only the pure imports, constants, and function defs in the workflow."""
    source = WORKFLOW_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(WORKFLOW_PATH))
    helper_nodes = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef)):
            helper_nodes.append(node)
        elif isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if targets and all(name.isupper() for name in targets):
                helper_nodes.append(node)
    mod = ast.Module(body=helper_nodes, type_ignores=[])
    ns = {}
    exec(compile(mod, str(WORKFLOW_PATH), "exec"), ns)
    return ns


class TestFixAndStageWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = WORKFLOW_PATH.read_text(encoding="utf-8")
        cls.ns = _load_workflow_helpers()

    def test_workflow_compiles_with_top_level_await_and_no_local_imports(self):
        compile(self.source, str(WORKFLOW_PATH), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)
        tree = ast.parse(self.source)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module or "", ("scripts", "server"))
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertFalse(alias.name.startswith(("scripts", "server")))

    def test_workflow_enforces_budgets_and_tracks_tokens(self):
        self.assertIn("with_budget(", self.source)
        self.assertIn("except BudgetExceeded", self.source)
        self.assertIn("tokens_used(", self.source)
        self.assertIn("open_pr_via_pipeline(", self.source)
        self.assertIn("validate_review_verdict(", self.source)

    def test_infer_risk_conservative_and_catches_security_or_p0(self):
        infer_risk = self.ns["infer_risk"]
        # Reviewer's exact false-low counterexamples MUST NOT be classified low:
        self.assertEqual(infer_risk({"title": "Player card shows other players' answers"}), "high")
        self.assertEqual(infer_risk({"title": "Kick player button lets guests remove host"}), "high")
        self.assertEqual(infer_risk({"title": "XSS in player name label"}), "high")
        self.assertEqual(
            infer_risk({"title": "Browsers stuck after background tab", "labels": ["P0"]}),
            "high",
        )
        self.assertEqual(infer_risk({"title": "Add a new scoring mode for Team Blitz"}), "medium")

        # Generic UI words ("button", "card", "text", "label") alone must default conservatively to medium:
        self.assertEqual(infer_risk({"title": "Change button text"}), "medium")
        self.assertEqual(infer_risk({"title": "Update player card label"}), "medium")
        self.assertEqual(infer_risk({"title": "Adjust card text"}), "medium")

        # Genuine CSS/theme/typo/bank titles route to low:
        self.assertEqual(infer_risk({"title": "Fix dark mode button color"}), "low")
        self.assertEqual(infer_risk({"title": "Replace dull melody bank cards"}), "low")
        self.assertEqual(infer_risk({"title": "Add 10 questions to trivia bank"}), "low")
        self.assertEqual(infer_risk({"title": "Fix typo in README"}), "low")

        # Security/auth/privacy/P0 labels elevate to high even if CSS or triager low is present:
        self.assertEqual(infer_risk({"title": "Fix OAuth admin session cookie"}), "high")
        self.assertEqual(infer_risk({"title": "Prevent SSE privacy leak in room"}), "high")
        self.assertEqual(infer_risk({"title": "Randomize turn order", "labels": ["security"]}), "high")
        self.assertEqual(infer_risk({"title": "Fix CSS color", "labels": ["P0"], "risk": "low"}), "high")
        self.assertEqual(infer_risk({"title": "Fix scoring tiebreaker in round 2"}), "medium")
        self.assertEqual(infer_risk({"title": "Fix CSS color", "risk": "high"}), "high")

    def test_select_fixer_model(self):
        select_model = self.ns["select_fixer_model"]
        self.assertEqual(select_model({"risk": "low"}), "flash")
        self.assertEqual(select_model({"risk": "medium"}), "flash")
        self.assertEqual(select_model({"risk": "high"}), "inherit")
        self.assertEqual(select_model({"risk": "low", "needsRework": True}), "inherit")
        self.assertEqual(select_model({"risk": "low", "fixPr": 42}), "inherit")
        self.assertEqual(select_model({"risk": "high"}, "flash"), "flash")
        self.assertEqual(select_model({"risk": "low"}, "pro"), "pro")

    def test_is_review_skippable_path(self):
        skippable = self.ns["is_review_skippable_path"]
        # Strictly safe: small CSS, non-CODEOWNERS docs, pure data banks, bank/style tests
        for safe_path in (
            "public/styles.css",
            "public/codenames.css",
            "README.md",
            "docs/DESIGN.md",
            "docs/specs/some-spec.md",
            "server/melody_bank.py",
            "server/prompts.py",
            "server/english_words.py",
            "server/telugu_words.py",
            "server/telugu_clues.py",
            "server/trivia_bank.py",
            "server/starshot_bank_core.py",
            "server/starshot_bank_pack2.py",
            "tests/test_builtin_banks.py",
            "tests/test_dark_mode_colors.py",
        ):
            self.assertTrue(skippable(safe_path), f"Expected safe: {safe_path}")

        # Unsafe: server logic, player JS, index.html, scripts, workflows, CODEOWNERS/rule docs, traversal
        for unsafe_path in (
            "server/game_logic.py",
            "server/app.py",
            "server/auth.py",
            "server/security.py",
            "server/store.py",
            "server/starshot_bank.py",
            "server/theme_packs.py",
            "server/mind_dial.py",
            "public/room.js",
            "public/app.js",
            "public/admin.js",
            "public/index.html",
            "scripts/release_pipeline.py",
            "scripts/workflows/fix_and_stage_workflow.py",
            ".agents/agents/issue-fixer.md",
            ".github/workflows/tests.yml",
            ".github/CODEOWNERS",
            "AGENTS.md",
            "CLAUDE.md",
            "SECURITY.md",
            "docs/RELEASE_PROCESS.md",
            "docs/JOIN_WITH_AGENTS.md",
            "Dockerfile",
            "public/../server/app.py",
            "",
        ):
            self.assertFalse(skippable(unsafe_path), f"Expected unsafe: {unsafe_path}")

    def test_should_run_peer_review_decides_from_real_diff(self):
        should_review = self.ns["should_run_peer_review"]
        safe_css_diff = {"ok": True, "files": ["public/styles.css"], "linesChanged": 14, "binaryFiles": [], "bankHasLogic": False}
        safe_bank_diff = {
            "ok": True,
            "files": ["server/melody_bank.py", "tests/test_builtin_banks.py"],
            "linesChanged": 40,
            "binaryFiles": [],
            "bankHasLogic": False,
        }

        # Safe small diffs may skip when skip_review_low_risk=True
        self.assertFalse(should_review({"risk": "medium"}, diff_info=safe_css_diff, skip_review_low_risk=True))
        self.assertFalse(should_review({"risk": "low"}, diff_info=safe_bank_diff, skip_review_low_risk=True))

        # Flag disabled -> always review
        self.assertTrue(should_review({"risk": "low"}, diff_info=safe_css_diff, skip_review_low_risk=False))

        # Triager "low" is OVERRIDDEN when real diff touches JS, server logic, HTML, scripts, or CODEOWNERS
        for bad_files in (
            ["public/room.js"],
            ["public/styles.css", "public/room.js"],
            ["public/index.html"],
            ["server/game_logic.py"],
            ["server/starshot_bank.py"],
            ["scripts/workflows/fix_and_stage_workflow.py"],
            [".agents/agents/issue-fixer.md"],
            ["docs/RELEASE_PROCESS.md"],
        ):
            bad_diff = {"ok": True, "files": bad_files, "linesChanged": 8, "binaryFiles": [], "bankHasLogic": False}
            self.assertTrue(
                should_review({"risk": "low"}, diff_info=bad_diff, skip_review_low_risk=True),
                f"Must review when diff touches {bad_files}",
            )

        # Oversized diff, bank logic edit, binary diff, or missing/empty diff -> MUST review
        big_css = {**safe_css_diff, "linesChanged": 200}
        self.assertTrue(should_review({"risk": "low"}, diff_info=big_css, skip_review_low_risk=True))
        bank_logic = {**safe_bank_diff, "bankHasLogic": True}
        self.assertTrue(should_review({"risk": "low"}, diff_info=bank_logic, skip_review_low_risk=True))
        binary_diff = {**safe_css_diff, "binaryFiles": ["public/og-card.png"]}
        self.assertTrue(should_review({"risk": "low"}, diff_info=binary_diff, skip_review_low_risk=True))
        self.assertTrue(should_review({"risk": "low"}, diff_info=None, skip_review_low_risk=True))
        self.assertTrue(should_review({"risk": "low"}, diff_info={"ok": False, "files": ["public/styles.css"], "linesChanged": 5}, skip_review_low_risk=True))
        self.assertTrue(should_review({"risk": "low"}, diff_info={"ok": True, "files": [], "linesChanged": 0}, skip_review_low_risk=True))

        # Rework, existing PR, high risk, or P0/priority:high labels -> MUST review even on tiny CSS diff
        self.assertTrue(should_review({"risk": "low", "needsRework": True}, diff_info=safe_css_diff, skip_review_low_risk=True))
        self.assertTrue(should_review({"risk": "low", "fixPr": 99}, diff_info=safe_css_diff, skip_review_low_risk=True))
        self.assertTrue(should_review({"risk": "high"}, diff_info=safe_css_diff, skip_review_low_risk=True))
        self.assertTrue(should_review({"risk": "low", "labels": ["P0"]}, diff_info=safe_css_diff, skip_review_low_risk=True))
        self.assertTrue(should_review({"risk": "low", "labels": ["priority:high"]}, diff_info=safe_css_diff, skip_review_low_risk=True))

    def test_parse_numstat_handles_renames_and_binaries(self):
        parse_numstat = self.ns["parse_numstat"]
        parsed = parse_numstat(
            "10\t4\tpublic/styles.css\n"
            "-\t-\tpublic/og-card.png\n"
            "3\t1\tdocs/{old.md => DESIGN.md}\n"
        )
        self.assertEqual(parsed["linesChanged"], 18)
        self.assertIn("public/styles.css", parsed["files"])
        self.assertIn("docs/old.md", parsed["files"])
        self.assertIn("docs/DESIGN.md", parsed["files"])
        self.assertEqual(parsed["binaryFiles"], ["public/og-card.png"])

    def test_fork_owner_detection_and_open_pr_head_qualification(self):
        parse_owner = self.ns["parse_github_owner"]
        format_head = self.ns["format_pr_head"]
        git_branch = self.ns["git_branch_name"]
        open_pr = self.ns["open_pr_via_pipeline"]

        self.assertEqual(parse_owner("https://github.com/dobbybud/chilling-with-chai.git"), "dobbybud")
        self.assertEqual(parse_owner("https://github.com/dobbybud/chilling-with-chai"), "dobbybud")
        self.assertEqual(parse_owner("https://x-access-token:abc@github.com/dobbybud/chilling-with-chai.git"), "dobbybud")
        self.assertEqual(parse_owner("git@github.com:dobbybud/chilling-with-chai.git"), "dobbybud")
        self.assertEqual(parse_owner("ssh://git@github.com/sivaedupuganti/chilling-with-chai.git"), "sivaedupuganti")
        self.assertEqual(parse_owner("https://example.com/foo/bar.git"), "")

        # Fork remote prefixes <owner>:<branch>, same-repo stays plain, already-qualified is untouched
        self.assertEqual(
            format_head("fix/issue-222", repo="sivaedupuganti/chilling-with-chai", origin_owner="dobbybud"),
            "dobbybud:fix/issue-222",
        )
        self.assertEqual(
            format_head("fix/issue-222", repo="sivaedupuganti/chilling-with-chai", origin_owner="sivaedupuganti"),
            "fix/issue-222",
        )
        self.assertEqual(
            format_head("fix/issue-222", repo="sivaedupuganti/chilling-with-chai", fork_owner="dobbybud"),
            "dobbybud:fix/issue-222",
        )
        self.assertEqual(
            format_head("dobbybud:fix/issue-222", repo="sivaedupuganti/chilling-with-chai", origin_owner="dobbybud"),
            "dobbybud:fix/issue-222",
        )
        self.assertEqual(git_branch("dobbybud:fix/issue-222"), "fix/issue-222")
        self.assertEqual(git_branch("fix/issue-222"), "fix/issue-222")

        # Verify open_pr_via_pipeline passes fork-qualified --head to release_pipeline.py
        pipeline_cmd = [
            "python3",
            "scripts/release_pipeline.py",
            "--repo",
            "sivaedupuganti/chilling-with-chai",
            "--team",
            "dobbybud",
            "--team-name",
            "Ginger",
        ]
        fake_res = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="Opened PR #223: https://github.com/sivaedupuganti/chilling-with-chai/pull/223\n",
            stderr="",
        )
        with mock.patch.object(self.ns["subprocess"], "run", return_value=fake_res) as m_run:
            ok, pr_num, pr_url, _ = open_pr(
                pipeline_cmd,
                "fix/issue-222",
                "Optimize workflow",
                "Fixes #222\n",
                origin_owner="dobbybud",
            )
            self.assertTrue(ok)
            self.assertEqual(pr_num, 223)
            self.assertTrue(pr_url.endswith("/pull/223"))
            called_cmd = m_run.call_args[0][0]
            head_idx = called_cmd.index("--head")
            self.assertEqual(called_cmd[head_idx + 1], "dobbybud:fix/issue-222")

        # Verify same-repo origin does NOT prefix --head
        with mock.patch.object(self.ns["subprocess"], "run", return_value=fake_res) as m_run:
            open_pr(
                pipeline_cmd,
                "fix/issue-222",
                "Optimize workflow",
                "Fixes #222\n",
                origin_owner="sivaedupuganti",
            )
            called_cmd = m_run.call_args[0][0]
            head_idx = called_cmd.index("--head")
            self.assertEqual(called_cmd[head_idx + 1], "fix/issue-222")

    def test_ensure_pr_body(self):
        ensure_pr_body = self.ns["ensure_pr_body"]
        body = ensure_pr_body(123, "Keep room header readable in light theme.", "")
        self.assertIn("Fixes #123", body)
        self.assertIn("Keep room header readable", body)

        already = ensure_pr_body(123, "Updated room header light theme colors. Fixes #123", "")
        self.assertEqual(already.count("#123"), 1)

        short = ensure_pr_body(45, "short", "Fix duplicate clue validation on reset.")
        self.assertIn("Fix duplicate clue validation", short)
        self.assertIn("Fixes #45", short)

    def test_parse_opened_pr(self):
        parse_pr = self.ns["parse_opened_pr"]
        self.assertEqual(
            parse_pr("Opened PR #221: https://github.com/sivaedupuganti/chilling-with-chai/pull/221\n"),
            (221, "https://github.com/sivaedupuganti/chilling-with-chai/pull/221"),
        )
        self.assertEqual(parse_pr("something else"), (0, ""))

    def test_format_issue_brief_preserves_newest_comments_on_truncation(self):
        fmt = self.ns["format_issue_brief"]
        is_trunc = self.ns["brief_is_truncated"]

        # Untruncated brief includes everything verbatim
        brief = fmt(
            {"number": 7, "title": "Fix header", "body": "Header turns dark in light mode."},
            [{"user": {"login": "alice"}, "body": "Also check mobile width."}],
            pr={"number": 88, "title": "Fix #7", "body": "Fixes #7"},
            pr_comments=[{"user": {"login": "bob"}, "body": "Please add a unit test."}],
        )
        self.assertIn("### Issue #7: Fix header", brief)
        self.assertIn("@alice: Also check mobile width.", brief)
        self.assertIn("#### Existing PR #88: Fix #7", brief)
        self.assertIn("@bob: Please add a unit test.", brief)
        self.assertFalse(is_trunc(brief))

        # Long issue thread: oldest comments are dropped FIRST; newest rework comment MUST survive
        old_comments = [
            {"user": {"login": f"user{i}"}, "body": f"Older discussion note #{i}: " + ("context " * 30)}
            for i in range(1, 25)
        ]
        latest_issue_comment = {
            "user": {"login": "sivaedupuganti"},
            "body": "LATEST REWORK REQUIREMENT: Keep header contrast above 4.5:1 in dark mode.",
        }
        shortened = fmt(
            {"number": 42, "title": "Header contrast", "body": "Background details: " + ("desc " * 200)},
            old_comments + [latest_issue_comment],
            max_chars=1500,
        )
        self.assertLessEqual(len(shortened), 1500)
        self.assertIn("### Issue #42: Header contrast", shortened)
        self.assertIn("LATEST REWORK REQUIREMENT: Keep header contrast above 4.5:1 in dark mode.", shortened)
        self.assertIn("older issue comment(s) omitted", shortened)
        self.assertNotIn("Older discussion note #1:", shortened)
        self.assertTrue(is_trunc(shortened))

        # Long issue + long PR review thread: latest PR rework comment MUST survive
        old_pr_comments = [
            {"user": {"login": "bot"}, "body": f"Old PR check #{i}: " + ("log " * 40)}
            for i in range(1, 15)
        ]
        latest_pr_review = {
            "user": {"login": "sivakrishna99"},
            "body": "MUST FIX BEFORE MERGE: Pass fork owner with branch name and keep newest comments.",
        }
        pr_shortened = fmt(
            {"number": 222, "title": "Reduce token quota", "body": "Long spec " * 200},
            old_comments[:10],
            pr={"number": 223, "title": "Optimize workflow", "body": "Fixes #222\n" + ("details " * 100)},
            pr_comments=old_pr_comments + [latest_pr_review],
            max_chars=2000,
        )
        self.assertLessEqual(len(pr_shortened), 2000)
        self.assertIn("### Issue #222: Reduce token quota", pr_shortened)
        self.assertIn("MUST FIX BEFORE MERGE: Pass fork owner with branch name and keep newest comments.", pr_shortened)
        self.assertIn("older PR comment(s) omitted", pr_shortened)
        self.assertTrue(is_trunc(pr_shortened))

        # Small max_chars with body-only truncation stays within budget
        truncated = fmt({"number": 7, "title": "Long", "body": "x" * 500}, [], max_chars=120)
        self.assertLessEqual(len(truncated), 120)
        self.assertIn("truncated", truncated)
        self.assertTrue(is_trunc(truncated))

        # Incomplete marker MUST survive even when format_issue_brief also truncates long content
        fetch_failed = self.ns["brief_fetch_failed"]
        truncated_incomplete = fmt(
            {"number": 222, "title": "Reduce token quota", "body": "Long spec " * 200},
            old_comments + [latest_issue_comment],
            pr={"number": 223, "title": "Optimize workflow", "body": "Fixes #222"},
            pr_comments=old_pr_comments + [latest_pr_review],
            max_chars=1500,
            failed_fetches=["PR #223 reviews"],
        )
        self.assertLessEqual(len(truncated_incomplete), 1500)
        self.assertIn(self.ns["INCOMPLETE_BRIEF_MARKER"], truncated_incomplete)
        self.assertIn("PR #223 reviews", truncated_incomplete)
        self.assertIn("MUST FIX BEFORE MERGE:", truncated_incomplete)
        self.assertTrue(fetch_failed(truncated_incomplete))
        self.assertTrue(is_trunc(truncated_incomplete))

        # Extreme tight max_chars still preserves incomplete marker
        tiny_incomplete = fmt(
            {"number": 222, "title": "Very long issue title for compact fallback", "body": "x" * 500},
            [],
            max_chars=120,
            failed_fetches=["issue #222 comments"],
        )
        self.assertLessEqual(len(tiny_incomplete), 120)
        self.assertIn(self.ns["INCOMPLETE_BRIEF_MARKER"], tiny_incomplete)
        self.assertIn("issue #222 comments", tiny_incomplete)
        self.assertTrue(fetch_failed(tiny_incomplete))
        self.assertTrue(is_trunc(tiny_incomplete))

    def test_gh_api_json_retries_transient_failures_and_validates_types(self):
        gh_api_json = self.ns["_gh_api_json"]

        # Transient failure (returncode 1 -> invalid JSON -> success) retries and succeeds
        responses = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="502 Bad Gateway"),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="not-json", stderr=""),
            subprocess.CompletedProcess(args=[], returncode=0, stdout='{"number": 222, "title": "OK"}', stderr=""),
        ]
        with mock.patch.object(self.ns["subprocess"], "run", side_effect=responses) as m_run, mock.patch.object(
            self.ns["time"], "sleep"
        ) as m_sleep:
            data = gh_api_json("repos/o/r/issues/222", max_attempts=3, retry_delay=0.25, expected_type=dict)
            self.assertEqual(data, {"number": 222, "title": "OK"})
            self.assertEqual(m_run.call_count, 3)
            self.assertEqual([c.args[0] for c in m_sleep.call_args_list], [0.25, 0.5])

        # Persistent failure exhausts retries and returns None
        fail_res = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="rate limited")
        with mock.patch.object(self.ns["subprocess"], "run", return_value=fail_res) as m_run, mock.patch.object(
            self.ns["time"], "sleep"
        ) as m_sleep:
            data = gh_api_json("repos/o/r/issues/222", max_attempts=3, retry_delay=0.1, expected_type=dict)
            self.assertIsNone(data)
            self.assertEqual(m_run.call_count, 3)
            self.assertEqual(m_sleep.call_count, 2)

        # Wrong JSON type (dict when list expected) is retried and rejected as None
        wrong_type = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"message": "error"}', stderr="")
        with mock.patch.object(self.ns["subprocess"], "run", return_value=wrong_type) as m_run:
            data = gh_api_json("repos/o/r/issues/222/comments", max_attempts=2, retry_delay=0, expected_type=list)
            self.assertIsNone(data)
            self.assertEqual(m_run.call_count, 2)

        # Valid empty list [] succeeds immediately without retrying
        empty_list = subprocess.CompletedProcess(args=[], returncode=0, stdout="[]", stderr="")
        with mock.patch.object(self.ns["subprocess"], "run", return_value=empty_list) as m_run:
            data = gh_api_json("repos/o/r/issues/222/comments", max_attempts=3, retry_delay=0, expected_type=list)
            self.assertEqual(data, [])
            self.assertEqual(m_run.call_count, 1)

    def test_fetch_issue_brief_marks_incomplete_on_any_failed_endpoint_and_preserves_empty_lists(self):
        fetch_brief = self.ns["fetch_issue_brief"]
        is_trunc = self.ns["brief_is_truncated"]
        fetch_failed = self.ns["brief_fetch_failed"]
        prompt_note = self.ns["build_brief_prompt_note"]

        repo = "sivaedupuganti/chilling-with-chai"
        base_payloads = {
            f"repos/{repo}/issues/222": {"number": 222, "title": "Reduce quota", "body": "Keep tokens low."},
            f"repos/{repo}/issues/222/comments?per_page=100": [
                {"user": {"login": "sivaedupuganti"}, "body": "Issue comment text.", "created_at": "2026-01-01T00:00:00Z"}
            ],
            f"repos/{repo}/pulls/223": {"number": 223, "title": "Optimize workflow", "body": "Fixes #222"},
            f"repos/{repo}/issues/223/comments?per_page=100": [
                {"user": {"login": "alice"}, "body": "PR thread comment.", "created_at": "2026-01-02T00:00:00Z"}
            ],
            f"repos/{repo}/pulls/223/comments?per_page=100": [
                {"user": {"login": "bob"}, "body": "Inline review comment.", "created_at": "2026-01-03T00:00:00Z"}
            ],
            f"repos/{repo}/pulls/223/reviews?per_page=100": [
                {"user": {"login": "sivakrishna99"}, "body": "Must fix failed fetches.", "submitted_at": "2026-01-04T00:00:00Z"}
            ],
        }

        def _make_runner(overrides):
            def _run(cmd, **kwargs):
                path = cmd[2]
                val = overrides.get(path, base_payloads[path])
                if callable(val):
                    return val()
                if val is None:
                    return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="HTTP 500")
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=json.dumps(val), stderr="")

            return _run

        # 1. All endpoints succeed with empty comments/reviews ([]) -> complete, NOT truncated/incomplete
        empty_overrides = {
            f"repos/{repo}/issues/222/comments?per_page=100": [],
            f"repos/{repo}/issues/223/comments?per_page=100": [],
            f"repos/{repo}/pulls/223/comments?per_page=100": [],
            f"repos/{repo}/pulls/223/reviews?per_page=100": [],
        }
        with mock.patch.object(self.ns["subprocess"], "run", side_effect=_make_runner(empty_overrides)):
            complete_brief = fetch_brief(repo, 222, fix_pr=223, max_attempts=2, retry_delay=0)
        self.assertFalse(fetch_failed(complete_brief))
        self.assertFalse(is_trunc(complete_brief))
        self.assertIn("### Issue #222: Reduce quota", complete_brief)
        for role in ("fixer", "reviewer", "triager"):
            note = prompt_note(complete_brief, role=role)
            self.assertIn("complete — DO NOT call", note)

        # 2. Transient failure on PR reviews succeeds on retry -> complete brief includes review feedback
        review_calls = {"count": 0}

        def _flaky_reviews():
            review_calls["count"] += 1
            if review_calls["count"] == 1:
                return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="temporary timeout")
            return subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps(base_payloads[f"repos/{repo}/pulls/223/reviews?per_page=100"]),
                stderr="",
            )

        with mock.patch.object(
            self.ns["subprocess"],
            "run",
            side_effect=_make_runner({f"repos/{repo}/pulls/223/reviews?per_page=100": _flaky_reviews}),
        ):
            retried_brief = fetch_brief(repo, 222, fix_pr=223, max_attempts=3, retry_delay=0)
        self.assertEqual(review_calls["count"], 2)
        self.assertFalse(fetch_failed(retried_brief))
        self.assertFalse(is_trunc(retried_brief))
        self.assertIn("Must fix failed fetches.", retried_brief)

        # 3. Persistent failure on EACH endpoint marks brief incomplete and forbids "complete — DO NOT call"
        endpoint_cases = [
            (f"repos/{repo}/issues/222", "issue #222", "gh issue view"),
            (f"repos/{repo}/issues/222/comments?per_page=100", "issue #222 comments", "gh issue view"),
            (f"repos/{repo}/pulls/223", "PR #223", "gh pr view"),
            (f"repos/{repo}/issues/223/comments?per_page=100", "PR #223 comments", "gh pr view"),
            (f"repos/{repo}/pulls/223/comments?per_page=100", "PR #223 review comments", "gh pr view"),
            (f"repos/{repo}/pulls/223/reviews?per_page=100", "PR #223 reviews", "gh pr view"),
        ]
        for failing_path, expected_label, expected_cmd in endpoint_cases:
            with self.subTest(failing_path=failing_path):
                with mock.patch.object(
                    self.ns["subprocess"], "run", side_effect=_make_runner({failing_path: None})
                ):
                    incomplete_brief = fetch_brief(repo, 222, fix_pr=223, max_attempts=2, retry_delay=0)
                self.assertTrue(fetch_failed(incomplete_brief), f"Expected fetch_failed for {failing_path}")
                self.assertTrue(is_trunc(incomplete_brief), f"Expected brief_is_truncated for {failing_path}")
                self.assertIn(self.ns["INCOMPLETE_BRIEF_MARKER"], incomplete_brief)
                self.assertIn(expected_label, incomplete_brief)
                self.assertIn(expected_cmd, incomplete_brief)
                # Even if PR metadata fetch failed, PR review comments that succeeded must still be kept
                if failing_path == f"repos/{repo}/pulls/223":
                    self.assertIn("Must fix failed fetches.", incomplete_brief)
                for role in ("fixer", "reviewer", "triager"):
                    note = prompt_note(incomplete_brief, role=role)
                    self.assertNotIn("DO NOT call", note)
                    self.assertNotIn("complete —", note)
                    self.assertIn("INCOMPLETE", note)
                    self.assertIn("gh issue view", note)
                    self.assertIn("gh pr view", note)
                # Triager with a mix of complete + incomplete briefs must still flag INCOMPLETE
                mixed_note = prompt_note([complete_brief, incomplete_brief], role="triager")
                self.assertIn("INCOMPLETE", mixed_note)
                self.assertNotIn("DO NOT call", mixed_note)

    def test_format_bounded_diff_and_validate_review_verdict(self):
        bound_diff = self.ns["format_bounded_diff"]
        validate_verdict = self.ns["validate_review_verdict"]

        file_a = "diff --git a/public/styles.css b/public/styles.css\n--- a/public/styles.css\n+++ b/public/styles.css\n@@ -1 +1 @@\n-color: #111;\n+color: #222;\n"
        file_b = "diff --git a/server/game_logic.py b/server/game_logic.py\n--- a/server/game_logic.py\n+++ b/server/game_logic.py\n@@ -1 +1 @@\n" + ("+x = 1  # payload\n" * 60)
        file_c = "diff --git a/public/room.js b/public/room.js\n--- a/public/room.js\n+++ b/public/room.js\n@@ -1 +1 @@\n" + ("+const y = 2;\n" * 40)

        # Untruncated small diff
        small = bound_diff(" public/styles.css | 2 +-\n", file_a, max_chars=4000, base_ref="upstream/main", branch="fix/issue-9")
        self.assertFalse(small["truncated"])
        self.assertEqual(small["includedFiles"], ["public/styles.css"])
        self.assertEqual(small["omittedFiles"], [])
        self.assertFalse(small["bankHasLogic"])

        # Bank file adding Python def/import is flagged as bankHasLogic=True
        bank_logic_diff = (
            "diff --git a/server/melody_bank.py b/server/melody_bank.py\n"
            "--- a/server/melody_bank.py\n+++ b/server/melody_bank.py\n"
            "@@ -1 +1,2 @@\n+import os\n+def sneaky(): pass\n"
        )
        bank_res = bound_diff(" server/melody_bank.py | 2 ++\n", bank_logic_diff, max_chars=4000)
        self.assertTrue(bank_res["bankHasLogic"])

        # Deleted logic line inside a bank file is flagged as bankHasLogic=True
        bank_deleted_logic = (
            "diff --git a/server/prompts.py b/server/prompts.py\n"
            "--- a/server/prompts.py\n+++ b/server/prompts.py\n"
            "@@ -292,3 +292,2 @@\n-    return deck\n+    pass\n"
        )
        self.assertTrue(bound_diff("", bank_deleted_logic, max_chars=4000)["bankHasLogic"])

        # Modifying a plain assignment/expression inside an existing def hunk is flagged as bankHasLogic=True
        bank_inside_def_hunk = (
            "diff --git a/server/prompts.py b/server/prompts.py\n"
            "--- a/server/prompts.py\n+++ b/server/prompts.py\n"
            "@@ -289,5 +289,5 @@ def create_shuffled_deck(custom_prompts=None):\n"
            "     seed = custom_prompts\n"
            "-    deck = list(PROMPTS)\n"
            "+    deck = []\n"
        )
        self.assertTrue(bound_diff("", bank_inside_def_hunk, max_chars=4000)["bankHasLogic"])

        # Pure data card edit outside any def/class (even with string starting with "If...") stays bankHasLogic=False
        bank_pure_data = (
            "diff --git a/server/prompts.py b/server/prompts.py\n"
            "--- a/server/prompts.py\n+++ b/server/prompts.py\n"
            "@@ -40,4 +40,5 @@ RAW_PROMPTS = [\n"
            '     ("after", "COFFEE"),\n'
            '+    ("after", "If you could fly"),\n'
        )
        self.assertFalse(bound_diff("", bank_pure_data, max_chars=4000)["bankHasLogic"])

        # Truncated multi-file diff flags omitted files and builds follow-up chunks
        big = bound_diff(
            " 3 files changed, 102 insertions(+), 1 deletion(-)\n",
            file_a + "\n" + file_b + "\n" + file_c,
            max_chars=900,
            base_ref="upstream/main",
            branch="fix/issue-9",
        )
        self.assertTrue(big["truncated"])
        self.assertEqual(big["includedFiles"], ["public/styles.css"])
        self.assertEqual(big["omittedFiles"], ["server/game_logic.py", "public/room.js"])
        self.assertIn("DIFF TRUNCATED", big["text"])
        self.assertIn("server/game_logic.py", big["text"])
        self.assertIn("public/room.js", big["text"])
        self.assertTrue(len(big["remainingChunks"]) >= 1)
        chunk_text = "\n".join(c["text"] for c in big["remainingChunks"])
        self.assertIn("server/game_logic.py", chunk_text)
        self.assertIn("public/room.js", chunk_text)

        # validate_review_verdict MUST REJECT approving a truncated diff when omitted files were not read
        diff_info = {"ok": True, **big}
        blind_approval = validate_verdict(
            {"approved": True, "reviewedAllFiles": False, "inspectedOmittedFiles": [], "mustFix": [], "notes": "LGTM"},
            diff_info,
        )
        self.assertFalse(blind_approval["approved"])
        self.assertTrue(blind_approval["incompleteReview"])
        self.assertEqual(blind_approval["missingFiles"], ["server/game_logic.py", "public/room.js"])

        # Partial inspection (only 1 of 2 omitted files) is ALSO rejected
        partial_approval = validate_verdict(
            {
                "approved": True,
                "reviewedAllFiles": True,
                "inspectedOmittedFiles": ["server/game_logic.py"],
                "mustFix": [],
                "notes": "Read game_logic",
            },
            diff_info,
        )
        self.assertFalse(partial_approval["approved"])
        self.assertTrue(partial_approval["incompleteReview"])
        self.assertEqual(partial_approval["missingFiles"], ["public/room.js"])

        # Full inspection of every omitted file allows approval
        complete_approval = validate_verdict(
            {
                "approved": True,
                "reviewedAllFiles": True,
                "inspectedOmittedFiles": ["server/game_logic.py", "public/room.js"],
                "mustFix": [],
                "notes": "Inspected all files",
            },
            diff_info,
        )
        self.assertTrue(complete_approval["approved"])
        self.assertFalse(complete_approval["incompleteReview"])

        # Unavailable diff (ok=False) cannot be approved blindly either
        unavail = validate_verdict(
            {"approved": True, "reviewedAllFiles": False, "mustFix": [], "notes": "LGTM"},
            {"ok": False, "truncated": True, "files": ["server/app.py"], "omittedFiles": ["<full diff unavailable>"]},
        )
        self.assertFalse(unavail["approved"])
        self.assertTrue(unavail["incompleteReview"])

        # Refusal with approved=False, reviewedAllFiles=False, mustFix=[] MUST still set incompleteReview=True
        refused_trunc = validate_verdict(
            {"approved": False, "reviewedAllFiles": False, "inspectedOmittedFiles": [], "mustFix": [], "notes": "Cannot read omitted files"},
            diff_info,
        )
        self.assertFalse(refused_trunc["approved"])
        self.assertTrue(refused_trunc["incompleteReview"])
        self.assertEqual(refused_trunc["missingFiles"], ["server/game_logic.py", "public/room.js"])

        refused_unavail = validate_verdict(
            {"approved": False, "reviewedAllFiles": False, "mustFix": [], "notes": "Diff missing"},
            {"ok": False, "truncated": True, "files": ["server/app.py"], "omittedFiles": ["<full diff unavailable>"]},
        )
        self.assertFalse(refused_unavail["approved"])
        self.assertTrue(refused_unavail["incompleteReview"])
        self.assertEqual(refused_unavail["missingFiles"], ["server/app.py"])

        # Follow-up chunk merge preserves chunk-0 findings and blocks if any chunk was unread
        merge_chunks = self.ns["merge_followup_chunk_reviews"]
        # Refused chunk 0 with no bugs + all chunks reviewed & approved -> approved
        merged_ok = merge_chunks(
            refused_trunc,
            [{"approved": True, "reviewedAllFiles": True, "mustFix": [], "notes": "Chunk 1 OK"}],
        )
        self.assertTrue(merged_ok["approved"])
        self.assertFalse(merged_ok["incompleteReview"])

        # Chunk 0 had a mustFix + chunk 1 approved -> chunk 0 mustFix is preserved for Turn 2
        chunk0_with_bug = validate_verdict(
            {"approved": False, "reviewedAllFiles": False, "inspectedOmittedFiles": [], "mustFix": ["Fix contrast in styles.css"], "notes": "CSS bug"},
            diff_info,
        )
        self.assertTrue(chunk0_with_bug["incompleteReview"])
        merged_bug = merge_chunks(
            chunk0_with_bug,
            [{"approved": True, "reviewedAllFiles": True, "mustFix": [], "notes": "Chunk 1 OK"}],
        )
        self.assertFalse(merged_bug["approved"])
        self.assertFalse(merged_bug["incompleteReview"])
        self.assertEqual(merged_bug["mustFix"], ["Fix contrast in styles.css"])

        # Chunk returned reviewedAllFiles=False -> stays incompleteReview=True so workflow blocks
        merged_unread = merge_chunks(
            refused_trunc,
            [{"approved": False, "reviewedAllFiles": False, "mustFix": [], "notes": "Could not inspect chunk 1"}],
        )
        self.assertFalse(merged_unread["approved"])
        self.assertTrue(merged_unread["incompleteReview"])

        # Single huge file truncated mid-file is tracked in partialFiles and cannot be approved unread
        single_huge = bound_diff(
            " server/game_logic.py | 60 ++++\n",
            file_b,
            max_chars=500,
            base_ref="upstream/main",
            branch="fix/issue-9",
        )
        self.assertTrue(single_huge["truncated"])
        self.assertEqual(single_huge["includedFiles"], [])
        self.assertEqual(single_huge["partialFiles"], ["server/game_logic.py"])
        self.assertTrue(len(single_huge["remainingChunks"]) >= 1)
        huge_blind = validate_verdict(
            {"approved": True, "reviewedAllFiles": True, "inspectedOmittedFiles": [], "mustFix": [], "notes": "OK"},
            {"ok": True, **single_huge},
        )
        self.assertFalse(huge_blind["approved"])
        self.assertEqual(huge_blind["missingFiles"], ["server/game_logic.py"])

    def test_agent_docs_enforce_visual_check_and_truncation_rules(self):
        fixer_doc = (REPO_ROOT / ".agents" / "agents" / "issue-fixer.md").read_text(encoding="utf-8")
        designer_doc = (REPO_ROOT / ".agents" / "agents" / "product-designer.md").read_text(encoding="utf-8")
        reviewer_doc = (REPO_ROOT / ".agents" / "agents" / "pr-reviewer.md").read_text(encoding="utf-8")

        # Must require light and dark visual check and must NOT claim goal-validator runs visual checks on forks
        self.assertIn("both light mode and dark mode", fixer_doc)
        self.assertNotIn("the full visual check runs in `goal-validator`", fixer_doc)
        self.assertIn("both light mode and dark mode", designer_doc)
        self.assertNotIn("live browser checks still run in `goal-validator`", designer_doc)
        self.assertIn("truncated", fixer_doc.lower())
        self.assertIn("incomplete", fixer_doc.lower())
        self.assertIn("truncated", reviewer_doc.lower())
        self.assertIn("incomplete", reviewer_doc.lower())


class _BudgetExceeded(Exception):
    pass


class _FakeRun:
    """Runs the whole workflow for one issue with scripted agents and a scripted remote branch."""

    REPO = "sivaedupuganti/chilling-with-chai"

    def __init__(self, turns, reviews, commits, diff_file="server/game_logic.py", fix_pr=0):
        self.turns, self.reviews, self.commits = list(turns), list(reviews), list(commits)
        self.diff_file, self.fix_pr = diff_file, fix_pr
        self.head = ""
        self.events = []  # in order: "turn", "review:<commit>", "open-pr", "clear-rework"
        self.review_prompts = []
        self.agents = 0

    def _subprocess_run(self, cmd, **_kwargs):
        def done(out="", code=0):
            return subprocess.CompletedProcess(args=cmd, returncode=code, stdout=out, stderr="")

        if cmd[:2] == ["git", "fetch"] and cmd[2] == "origin" and cmd[-1] != "main":
            self.head = self.commits.pop(0)
            return done(code=0 if self.head else 1)
        if cmd[:2] == ["git", "rev-parse"]:
            return done(f"{self.head or 'stale'}\n")
        if cmd[:3] == ["git", "diff", "--numstat"]:
            return done(f"1\t0\t{self.diff_file}\n")
        if cmd[:3] == ["git", "diff", "--stat"]:
            return done(f" {self.diff_file} | 1 +\n")
        if cmd[:2] == ["git", "diff"]:
            f = self.diff_file
            return done(f"diff --git a/{f} b/{f}\n--- a/{f}\n+++ b/{f}\n@@ -1 +1,2 @@\n+commit {self.head}\n")
        if cmd[:3] == ["git", "remote", "get-url"]:
            return done(f"https://github.com/{self.REPO}.git\n") if cmd[3] == "origin" else done(code=1)
        if cmd[:2] == ["gh", "api"]:
            if "DELETE" in cmd:
                self.events.append("clear-rework")
                return done()
            path = cmd[2]
            is_list = "/comments" in path or "/reviews" in path
            return done("[]" if is_list else json.dumps({"number": 7, "title": "Fix it", "body": "Please."}))
        if "open-pr" in cmd:
            self.events.append("open-pr")
            return done(f"Opened PR #900: https://github.com/{self.REPO}/pull/900\n")
        return done()

    def _check_output(self, cmd, **_kwargs):
        issue = {"number": 7, "title": "Fix it", "labels": ["prioritized"], "fixPr": self.fix_pr}
        return json.dumps({"issues": [issue]}) if "plan-fixes" in cmd else "sivakrishna99\n"

    def _agent(self, prompt, schema=None, role="", **_kwargs):
        self.agents += 1
        if role.startswith("Reviewer"):

            async def review():
                self.review_prompts.append(prompt)
                self.events.append(f"review:{self.head}")
                return {"approved": True, "reviewedAllFiles": True, "mustFix": [], "notes": "", **self.reviews.pop(0)}

            return review()

        async def fixer(_prompt, _schema):
            self.events.append("turn")
            base = {"issueNumber": 7, "branch": "fix/issue-7", "pushed": True, "summary": "Fixed it."}
            return {**base, "prTitle": "Fix it", "prBody": "Fixes #7", **self.turns.pop(0)}

        return fixer

    def run(self):
        async def with_budget(fn, max_agents, **_kwargs):
            result = await fn("scope")
            if self.agents > max_agents:
                raise _BudgetExceeded("agents")
            return result

        async def parallel(items, fn):
            return [await fn(item) for item in items]

        ns = {
            "args": {"team": "sivakrishna99"},
            "agent": self._agent,
            "with_budget": with_budget,
            "parallel": parallel,
            "phase": lambda *_: None,
            "log": lambda *_: None,
            "tokens_used": lambda *_: {},
            "BudgetExceeded": _BudgetExceeded,
        }
        code = compile(
            WORKFLOW_PATH.read_text(encoding="utf-8"), str(WORKFLOW_PATH), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
        )
        out = io.StringIO()
        with mock.patch.object(subprocess, "run", self._subprocess_run), mock.patch.object(
            subprocess, "check_output", self._check_output
        ), contextlib.chdir(REPO_ROOT), contextlib.redirect_stdout(out):
            result = eval(code, ns)
            if inspect.isawaitable(result):

                async def finish():
                    await result

                asyncio.run(finish())
        return json.loads(out.getvalue())["fixResults"][0]


class TestFinalCommitIsReviewed(unittest.TestCase):
    """After Turn 2, only a commit that passed review may open a PR or clear `needs-rework`."""

    T1 = {"status": "ready_for_review", "checksPassed": True}
    T2 = {"status": "ready", "testsPassed": True}
    REJECT = {"approved": False, "mustFix": ["Hide the answer"]}

    def test_approved_first_turn_opens_the_pr_without_another_review(self):
        run = _FakeRun([self.T1], [{}], ["aaa"])
        self.assertEqual(run.run()["status"], "pr_opened")
        self.assertEqual(run.events, ["turn", "review:aaa", "open-pr"])

    def test_revised_commit_is_reviewed_before_the_pr_opens(self):
        run = _FakeRun([self.T1, self.T2], [self.REJECT, {}], ["aaa", "bbb"])
        self.assertEqual(run.run()["status"], "pr_opened")
        self.assertEqual(run.events, ["turn", "review:aaa", "turn", "review:bbb", "open-pr"])
        self.assertIn("Hide the answer", run.review_prompts[1])
        self.assertIn("+commit bbb", run.review_prompts[1])

    def test_rejected_final_commit_opens_no_pr(self):
        run = _FakeRun([self.T1, self.T2], [self.REJECT, {"approved": False, "mustFix": ["Still leaks"]}], ["aaa", "bbb"])
        result = run.run()
        self.assertEqual(result["status"], "blocked")
        self.assertIn("Still leaks", result["summary"])
        self.assertEqual(run.events, ["turn", "review:aaa", "turn", "review:bbb"])

    def test_existing_pr_keeps_needs_rework_until_the_final_commit_passes(self):
        rejected = _FakeRun([self.T1, self.T2], [self.REJECT, self.REJECT], ["aaa", "bbb"], fix_pr=8)
        result = rejected.run()
        self.assertEqual((result["status"], result["prNumber"]), ("blocked", 8))
        self.assertNotIn("clear-rework", rejected.events)

        passed = _FakeRun([self.T1, self.T2], [self.REJECT, {}], ["aaa", "bbb"], fix_pr=8)
        self.assertEqual(passed.run()["status"], "pr_opened")
        self.assertEqual(passed.events[-2:], ["review:bbb", "clear-rework"])

    def test_no_new_commit_or_failed_fetch_blocks_without_a_review(self):
        for second_commit, expected in (("aaa", "no new commit"), ("", "could not be fetched")):
            with self.subTest(second_commit=second_commit):
                run = _FakeRun([self.T1, self.T2], [self.REJECT], ["aaa", second_commit])
                result = run.run()
                self.assertEqual(result["status"], "blocked")
                self.assertIn(expected, result["summary"])
                self.assertEqual(run.events, ["turn", "review:aaa", "turn"])

    def test_branch_pushed_only_in_turn_2_is_reviewed_unless_it_may_skip(self):
        not_pushed = {**self.T1, "pushed": False}
        run = _FakeRun([not_pushed, self.T2], [{}], ["", "bbb"])
        self.assertEqual(run.run()["status"], "pr_opened")
        self.assertEqual(run.events, ["turn", "turn", "review:bbb", "open-pr"])

        style = _FakeRun([not_pushed, self.T2], [], ["", "bbb"], diff_file="public/styles.css")
        self.assertEqual(style.run()["status"], "pr_opened")
        self.assertEqual(style.events, ["turn", "turn", "open-pr"])


if __name__ == "__main__":
    unittest.main()
