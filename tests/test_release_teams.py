"""Rules for several teams: issue claims, PRs, and the deploy scripts.

GitHub is an in-memory fake, and the deploy scripts run with stand-ins for gcloud, docker and curl.
Nothing here can reach a real service.
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server.app as app_mod
from scripts import release_pipeline as pipeline
from scripts import release_changes
from scripts import release_support as support
from scripts import validate_gameplay
from server.claims import declared_issue_numbers, issue_claim, linked_issue_numbers, pr_association, pr_claim_problems
from server.github_feedback import GitHubFeedbackService
from server.store import ArcadeStore

REPO = "org/repo"
REPO_DIR = Path(__file__).resolve().parent.parent
SHA_A, SHA_B, SHA_C = "a" * 40, "b" * 40, "c" * 40


def make_pr(number, sha=SHA_A, body="Fixes #1", association="OWNER", author="siva", **extra):
    return {
        "number": number, "title": f"PR {number}", "body": body, "headRefName": f"fix/issue-{number}",
        "headSha": sha, "sameRepo": True, "baseRefName": "main", "author": {"login": author},
        "authorAssociation": association, "isDraft": False, "state": "open", "merged": False, "labels": [], "url": "",
        **extra,
    }


def make_issue(number, *labels, **extra):
    return {"number": number, "title": f"Issue {number}", "state": "open", "labels": [{"name": n} for n in labels],
            "assignees": [], "body": "", **extra}


class FakeServices:
    """In-memory GitHub REST API."""

    def __init__(self):
        self.issues, self.prs, self.comments, self.refs = {}, {}, {}, {"heads/main": SHA_C}
        self.before_label = None
        self.check_runs = {}
        self.next_id = 100
        self.account, self.push = "masala", True  # who `gh` is signed in as, and whether it may push

    def gh_api(self, path, method="GET", payload=None):
        if path == "user":
            return {"login": self.account}
        if path == f"repos/{REPO}":
            return {"permissions": {"push": self.push}}
        path, _, _query = path.replace(f"repos/{REPO}/", "").partition("?")
        if path == "labels":
            return {}
        if path == "git/ref/heads/main":
            return {"object": {"sha": self.refs["heads/main"]}}
        if path.startswith("commits/") and path.endswith("/check-runs"):
            return {"check_runs": self.check_runs.get(path.split("/")[1], [])}
        if path.startswith("git/refs/") and method == "DELETE":
            raise support.GitHubError("Reference does not exist", 422)
        if path.startswith("issues/comments/") and method == "DELETE":
            gone = int(path.rpartition("/")[2])
            self.comments = {n: [c for c in items if c["id"] != gone] for n, items in self.comments.items()}
            return None
        if path == "pulls":
            return [self.raw_pr(p) for p in self.prs.values() if p["state"] == "open"]
        if path == "issues":
            return [i for i in self.issues.values() if i["state"] == "open"]
        match = re.match(r"(issues|pulls)/(\d+)(?:/(\w+))?(?:/(.+))?$", path)
        kind, number, sub, rest = match.group(1), int(match.group(2)), match.group(3), match.group(4)
        if sub == "comments":
            if method == "POST":
                self.next_id += 1
                comment = {"id": self.next_id, "body": payload["body"], "author_association": "OWNER"}
                self.comments.setdefault(number, []).append(comment)
                return comment
            return self.comments.get(number, [])
        target = self.prs.get(number) if kind == "pulls" or number in self.prs else self.issues[number]
        if sub == "labels":
            if method == "DELETE":
                target["labels"] = [l for l in target["labels"] if l["name"] != rest.replace("%3A", ":")]
                return None
            target["labels"] += [{"name": n} for n in payload["labels"]]
            if self.before_label:
                self.before_label()
            return {}
        if method == "PATCH":
            target.update(payload)
        return self.raw_pr(target) if kind == "pulls" else target

    @staticmethod
    def raw_pr(p):
        return {
            "number": p["number"], "title": p["title"], "body": p["body"], "state": p["state"], "merged": p["merged"],
            "draft": p["isDraft"], "labels": p["labels"], "user": p["author"], "author_association": p["authorAssociation"],
            "head": {"ref": p["headRefName"], "sha": p["headSha"], "repo": {"full_name": REPO}}, "base": {"ref": p["baseRefName"]},
            "mergeable_state": p.get("mergeable", "clean"),
        }


class FakeServicesCase(unittest.TestCase):
    def setUp(self):
        self.svc = FakeServices()
        for target, value in (("gh_api", self.svc.gh_api), ("CLAIM_SETTLE_SECONDS", 0)):
            p = patch.object(support, target, value)
            p.start()
            self.addCleanup(p.stop)

    def cli(self, *argv, team="masala"):
        self.svc.account = team.lower()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pipeline.main(["--repo", REPO, "--team", team, *argv])
        return code, out.getvalue() + err.getvalue()

    def labels(self, number):
        source = self.svc.prs if number in self.svc.prs else self.svc.issues
        return [l["name"] for l in source[number]["labels"]]


class TestClaimRules(unittest.TestCase):
    def test_reads_every_linked_issue(self):
        self.assertEqual(declared_issue_numbers("", "Fixes #16\nCloses #17, #18 and #19"), [16, 17, 18, 19])
        self.assertEqual(declared_issue_numbers("Tidy up (Fixes #4)", "<!-- Fixes #99 -->\nSee #5"), [4])
        self.assertEqual(linked_issue_numbers("fix/issue-7", "Tidy up", ""), [7])
        self.assertEqual(declared_issue_numbers("Tidy up", ""), [])

    def test_claims_are_held_by_accounts_and_show_the_team(self):
        self.assertEqual(issue_claim(["claimed:dev-a", "team:Clove"])["label"], "Team Clove (@dev-a)")
        self.assertEqual(issue_claim(["claimed:dev-a"])["label"], "@dev-a")
        self.assertEqual(issue_claim([], [{"login": "Dev-A"}])["owner"], "dev-a")
        self.assertEqual(issue_claim(["claimed:ginger", "paused"], [{"login": "x"}])["owner"], "ginger")
        self.assertTrue(issue_claim(["claimed:ginger", "paused"])["paused"])
        self.assertTrue(issue_claim(["claimed:ginger", "claimed:masala"])["conflict"])

    def test_pr_must_be_for_issues_its_opener_claimed(self):
        claims = {1: issue_claim(["claimed:masala"]), 2: issue_claim([]), 3: issue_claim(["claimed:dev-a"]),
                  4: issue_claim(["claimed:ginger"])}

        def ok(declared, author="siva", association="OWNER"):
            return pr_claim_problems(declared, claims, author, association)[1] == []

        self.assertTrue(ok([1], author="masala"))
        self.assertTrue(ok([1], author="github-actions[bot]", association="MEMBER"))  # opened by our workflow
        self.assertFalse(ok([1]))  # write access is not enough: the claim is that account's
        self.assertTrue(ok([3], author="Dev-A", association="NONE"))
        self.assertFalse(ok([]))
        self.assertFalse(ok([2]))
        self.assertFalse(ok([1, 2]))
        self.assertFalse(ok([1, 4]))
        self.assertFalse(ok([99]))
        self.assertFalse(ok([1], author="stranger", association="CONTRIBUTOR"))
        self.assertFalse(ok([3]))


class TestClaiming(FakeServicesCase):
    def test_claim_is_exclusive(self):
        self.svc.issues[1] = make_issue(1)
        self.assertEqual(self.cli("claim", "--issues", "1", "--files", "server/app.py")[0], 0)
        self.assertEqual(self.labels(1), ["claimed:masala"])
        self.assertIn("server/app.py", self.svc.comments[1][0]["body"])
        code, out = self.cli("claim", "--issues", "1", team="ginger")
        self.assertEqual(code, 1)
        self.assertIn("@masala", out)
        self.assertEqual(self.labels(1), ["claimed:masala"])

    def test_team_name_is_tagged_and_the_login_must_be_your_own(self):
        self.svc.issues = {1: make_issue(1)}
        self.assertEqual(self.cli("--team-name", "Masala", "claim", "--issues", "1", team="dev-m")[0], 0)
        self.assertEqual(self.labels(1), ["claimed:dev-m", "team:Masala"])
        self.svc.issues = {2: make_issue(2)}
        self.svc.gh_api, real = (lambda path, *a: {"login": "someone"} if path == "user" else real(path, *a)), self.svc.gh_api
        with patch.object(support, "gh_api", self.svc.gh_api):
            code, out = self.cli("claim", "--issues", "2", team="ginger")
        self.assertEqual(code, 1)
        self.assertIn("CWC_TEAM is your GitHub login", out)

    def test_contributor_claims_are_limited(self):
        self.svc.issues = {n: make_issue(n) for n in (1, 2, 3)}
        flags = ("claim", "--as-person", "--max-open", "2", "--issues")
        self.assertEqual([self.cli(*flags, n, team="Dev-A")[0] for n in "123"], [0, 0, 1])
        self.assertEqual(self.labels(1), ["claimed:dev-a"])
        self.assertEqual(self.labels(3), [])

    def test_team_backs_off_when_a_person_claims_at_the_same_moment(self):
        self.svc.issues[1] = make_issue(1)
        self.svc.before_label = lambda: self.svc.issues[1]["labels"].append({"name": "claimed:dev-a"})
        self.assertEqual(self.cli("claim", "--issues", "1")[0], 1)
        self.assertEqual(self.labels(1), ["claimed:dev-a"])
        self.assertEqual(self.svc.comments[1], [])

    def test_earliest_claim_wins_a_race_and_release_clears_it(self):
        self.svc.issues[1] = make_issue(1)
        rival = {"id": 5, "body": "<!-- claim:ginger -->\nClaimed by Team Ginger.", "author_association": "OWNER"}
        self.svc.comments[1] = [{**rival, "id": 4, "author_association": "NONE"}, rival]  # the first is a forgery
        code, out = self.cli("claim", "--issues", "1")
        self.assertEqual(code, 1)
        self.assertIn("@ginger", out)
        self.assertEqual((self.labels(1), len(self.svc.comments[1])), ([], 2))
        self.assertEqual(self.cli("release-claim", "--issues", "1", team="ginger")[0], 0)
        self.assertEqual(self.cli("claim", "--issues", "1")[0], 0)

    def test_only_the_owner_pauses_or_releases(self):
        self.svc.issues[1] = make_issue(1, "claimed:masala")
        self.assertEqual(self.cli("release-claim", "--issues", "1", team="ginger")[0], 1)
        self.assertEqual(self.cli("pause", "--issues", "1", team="ginger")[0], 1)
        self.assertEqual(self.cli("pause", "--issues", "1")[0], 0)
        self.assertIn("paused", self.labels(1))
        self.assertEqual(self.cli("release-claim", "--issues", "1")[0], 0)
        self.assertEqual(self.labels(1), [])

    def test_plan_skips_what_others_hold_and_puts_own_paused_work_first(self):
        issues = [
            make_issue(1, "P0", "claimed:ginger"), make_issue(2, "P0", assignees=[{"login": "dev-a"}]),
            make_issue(3, "P0", "help wanted"), make_issue(4, "P1"), make_issue(5, "claimed:masala", "paused"),
            make_issue(6, "P0"), make_issue(7, "P0"),
        ]
        prs = [make_pr(20, body="Fixes #6\nFixes #7")]
        chosen = pipeline.select_issues_for_parallel_fix(issues, prs, max_parallel=5, team="masala")
        self.assertEqual([i["number"] for i in chosen], [5, 4])
        self.assertEqual(pipeline.select_issues_for_parallel_fix(issues, prs, explicit_issues=[1], team="masala"), [])


class TestPrs(FakeServicesCase):

    def test_a_pr_that_cannot_be_merged_comes_back_to_its_team_only(self):
        self.svc.issues = {1: make_issue(1, "P0", "claimed:masala")}

        def plan(team="masala", **pr):
            self.svc.prs = {9: make_pr(9, **pr)}
            return [(i["number"], i["fixPr"]) for i in json.loads(self.cli("plan-fixes", "--json", team=team)[1])["issues"]]

        self.assertEqual(plan(), [])
        self.assertEqual(plan(labels=[{"name": "needs-rework"}]), [(1, 9)])
        self.assertEqual(plan(team="ginger", labels=[{"name": "needs-rework"}]), [])
        self.assertEqual(plan(mergeable="dirty"), [(1, 9)])
        self.assertEqual(plan(mergeable="behind"), [])
        self.svc.check_runs[SHA_A] = [{"conclusion": "failure", "completed_at": "1", "app": {"slug": "github-actions"}}]
        self.assertEqual(plan(), [(1, 9)])

    def test_open_pr_needs_the_claim_and_drops_tool_credits(self):
        self.svc.issues = {1: make_issue(1, "claimed:masala"), 2: make_issue(2, "claimed:ginger")}
        body = "Makes the score readable.\n\nFixes #{}\n\n---\n_Generated by [Tool](https://tool.test)_\n"
        self.assertEqual(self.cli("open-pr", "--head", "fix/issue-2", "--title", "Score", "--body", body.format(2))[0], 1)
        sent = []

        def api(path, method="GET", payload=None):
            if method == "POST" and path.endswith("/pulls"):
                sent.append(payload)
                return {"number": 9, "html_url": "url"}
            return self.svc.gh_api(path, method, payload)

        with patch.object(support, "gh_api", api):
            self.assertEqual(self.cli("open-pr", "--head", "fix/issue-1", "--title", "Score", "--body", body.format(1))[0], 0)
        self.assertEqual(sent[0]["body"], "Makes the score readable.\n\nFixes #1\n")

    def test_tool_credits_are_dropped_and_other_text_stays(self):
        for credit in (
            "Co-Authored-By: Claude Opus <noreply@anthropic.com>",
            "Claude-Session: https://claude.ai/code/session_01Ab",
            "https://claude.ai/code/session_01Ab",
            "Generated with Claude Code",
            "\U0001f916 Generated with [Claude Code](https://claude.com/claude-code)",
            "<sub>Generated by [Tool](https://tool.test)</sub>",
            "_Created with [Tool](https://tool.test)_",
            "Made with Cursor",
            '<!-- claude-projects-attribution: {"github_login":"x"} -->',
        ):
            self.assertEqual(pipeline._without_credits(f"Checked the lobby.\n\n---\n{credit}\n"), "Checked the lobby.", credit)
        for text in (
            "Generated by [server/app.py](server/app.py): the list of rooms",
            "- Generated with [seed 4] the board repeats",
            "Written by hand with care\n\n---\n",
            "Move the cursor: made with cursor keys in mind",
            "Created by the room host",
        ):
            self.assertEqual(pipeline._without_credits(text), text)

    def test_no_command_posts_tool_credits(self):
        self.svc.issues = {1: make_issue(1, "claimed:masala")}
        credit = "\n\nGenerated with Claude Code\nhttps://claude.ai/code/session_01Ab"
        self.cli("release-claim", "--issues", "1", "--reason", "Dropped for now" + credit)
        posted = str(self.svc.comments)
        self.assertIn("Dropped for now", posted)
        self.assertNotIn("Claude", posted)

    def test_credits_added_on_the_way_to_github_are_removed(self):
        api = "https://api.github.com/"
        for event, path in (
            ({"issue": {"url": api + "repos/o/r/issues/1"}, "comment": {"url": api + "repos/o/r/issues/comments/5"}}, "repos/o/r/issues/comments/5"),
            ({"pull_request": {"url": api + "repos/o/r/pulls/2"}}, "repos/o/r/pulls/2"),
            ({"issue": {"url": api + "repos/o/r/issues/1"}}, "repos/o/r/issues/1"),
            ({"inputs": {"number": "7"}}, f"repos/{REPO}/issues/7"),
        ):
            for body, expected in (
                ("It works.\n\n\n---\n_Generated by [Tool](https://tool.test)_", [(path, {"body": "It works."})]),
                ("Generated by the room host", []),
                ("_Generated by [Tool](https://tool.test)_", []),  # GitHub refuses an empty comment
            ):
                sent = []

                def fake_api(path, method="GET", payload=None):
                    if method == "PATCH":
                        sent.append((path, payload))
                    return {"body": body}

                with tempfile.NamedTemporaryFile("w", suffix=".json") as f, patch.object(support, "gh_api", fake_api):
                    json.dump(event, f)
                    f.flush()
                    self.assertEqual(self.cli("remove-credits", "--event-file", f.name)[0], 0)
                self.assertEqual(sent, expected)

    def test_open_issue_leaves_priorities_and_claims_to_others(self):
        for label in ("P0", "Prioritized", "claimed:masala"):
            self.assertEqual(self.cli("open-issue", "--title", "x", "--body", "Long enough to explain it", "--labels", label)[0], 1)

    def test_prs_from_our_workflow_count_as_ours_only_from_this_repository(self):
        def association(head, login="github-actions[bot]"):
            return pr_association({
                "user": {"login": login}, "author_association": "NONE",
                "head": {"repo": {"full_name": head}}, "base": {"repo": {"full_name": REPO}},
            })

        self.assertEqual(association(REPO), "MEMBER")
        self.assertEqual(association("someone/repo"), "NONE")
        self.assertEqual(association(REPO, login="someone"), "NONE")

def git(cwd, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", *identity, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class TestValidationRetries(unittest.TestCase):
    def run_flaky(self, failures):
        calls = []

        def validator(_client, report, _timeout, _verbose):
            calls.append(1)
            report.add("flag-quest", "round", len(calls) > failures, "boom" if len(calls) <= failures else "ok")

        with patch.dict(validate_gameplay.GAME_VALIDATORS, {"flag-quest": ("trivia", validator)}), patch.object(
            validate_gameplay, "verify_preflight", lambda *_: {}
        ), patch.object(validate_gameplay, "verify_postflight", lambda *_: None):
            report = validate_gameplay.run_validation_suite("http://test", ["flag-quest"], verbose=False)
        return report.to_dict()

    def test_flaky_game_passes_and_is_reported(self):
        payload = self.run_flaky(2)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["flakyGames"], ["flag-quest"])
        self.assertIn("boom", payload["games"][0]["firstError"])

    def test_broken_game_still_fails(self):
        payload = self.run_flaky(3)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["failedGames"], ["flag-quest"])


class TestDeployScripts(unittest.TestCase):
    """Run the real shell scripts with stand-ins for gcloud, docker, curl and the gameplay checks."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bin, self.source, self.log = self.tmp / "bin", self.tmp / "source", self.tmp / "log"
        self.bin.mkdir()
        (self.source / "scripts").mkdir(parents=True)
        # Fails for any base URL containing FAIL_ON.
        (self.source / "scripts" / "validate_gameplay.py").write_text(
            "import os, sys\nurl = sys.argv[sys.argv.index('--base-url') + 1]\n"
            "open(os.environ['LOG'], 'a').write('validate ' + url + '\\n')\n"
            "sys.exit(1 if os.environ.get('FAIL_ON') and os.environ['FAIL_ON'] in url else 0)\n"
        )
        for args in (["init", "-q"], ["add", "."], ["-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "-m", "x"]):
            subprocess.run(["git", *args], cwd=self.source, check=True)
        self.sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.source, capture_output=True, text=True).stdout.strip()
        self.stub("gcloud", 'echo "gcloud $*" >> "$LOG"\n'
                  'case "$*" in\n'
                  '  *"--format=json"*) echo \'{"spec":{"template":{"spec":{"containers":[{"env":[{"name":"\'"${ADMIN_SETTING:-ADMIN_EMAIL}"\'","value":"owner@example.com"}]}]}}},'
                  '"status":{"traffic":[{"revisionName":"\'"${LIVE-rev-1}"\'","percent":100},{"revisionName":"\'"${BLUE-rev-0}"\'","tag":"blue"},'
                  '{"revisionName":"rev-2","tag":"green","url":"https://green.test"}]}}\' ;;\n'
                  '  *"rev-2=100"*) exit "${SWITCH_CODE:-0}" ;;\n'
                  '  *"rev-1=100"*) exit "${ROLLBACK_CODE:-0}" ;;\n'
                  '  *"--update-tags"*) exit "${MARK_CODE:-0}" ;;\n'
                  'esac\n')
        self.stub("docker", 'echo "docker $*" >> "$LOG"\n')
        # The live site serves BEFORE until players are moved. A move is seen by --to-revisions, not
        # by "=100": the log also holds the commit id, which may start with 100.
        self.stub("curl", f'sha="${{SERVED:-{self.sha}}}"\n'
                  '[[ "$*" == *chillinwithchai.fun* ]] && ! grep -q -- "--to-revisions" "$LOG" && sha="${BEFORE:-older}"\n'
                  'echo \'{"status": "ok", "gitSha": "\'"$sha"\'"}\'\n')
        self.stub("sleep", "exit 0\n")
        (self.bin / "python3").symlink_to(sys.executable)

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/bash\n" + body)
        path.chmod(0o755)

    def script(self, name, *args, **env):
        # A closed PATH: only the stand-ins and the system's basic tools are reachable.
        self.log.write_text("")
        res = subprocess.run(
            ["/bin/bash", str(REPO_DIR / "scripts" / name), *args], cwd=self.source, capture_output=True, text=True,
            env={"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.tmp), "LOG": str(self.log), **env},
        )
        return res.returncode, self.log.read_text(), res.stdout + res.stderr

    def assert_order(self, log, *steps):
        places = [log.index(step) for step in steps]
        self.assertEqual(places, sorted(places))

    def test_only_a_version_that_passes_on_staging_can_be_released(self):
        code, log, out = self.script("deploy_staging.sh")
        self.assertEqual(code, 0, out)
        self.assert_order(log, f":{self.sha} .", "gcloud run deploy", "validate https://great-minds-staging", f"docker push --quiet us-central1-docker.pkg.dev/great-minds-party-8472/staging/chilling-with-chai:passed-{self.sha}")
        for env in ({"FAIL_ON": "staging"}, {"SERVED": "another"}):
            code, log, _ = self.script("deploy_staging.sh", **env)
            self.assertNotEqual(code, 0)
            self.assertNotIn("passed-", log)

    def test_a_waiting_version_goes_back_on_staging_without_a_new_build(self):
        old = "b" * 40
        code, log, out = self.script("deploy_staging.sh", "--put-back", old, SERVED=old)
        self.assertEqual(code, 0, out)
        self.assertIn(f"chilling-with-chai:passed-{old} ", log)
        self.assertIn(f"STAGING_GIT_SHA={old},", log)
        self.assertNotIn("docker", log.replace("docker.pkg.dev", ""))
        self.assertNotIn("validate", log)
        self.assertNotEqual(self.script("deploy_staging.sh", "--put-back", old)[0], 0)  # Staging serves another one
        for wrong in ([old[:7]], []):
            code, log, _ = self.script("deploy_staging.sh", "--put-back", *wrong)
            self.assertEqual((code, log), (2, ""))

    def test_release_uses_the_staging_build_and_checks_before_and_after_the_switch(self):
        code, log, out = self.script("deploy_blue_green.sh")
        self.assertEqual(code, 0, out)
        self.assertNotIn("docker ", log)
        self.assert_order(
            log, f"staging/chilling-with-chai:passed-{self.sha}", "validate https://green.test", "rev-2=100",
            "validate https://chillinwithchai.fun", "--update-tags blue=rev-1",
        )
        self.assertIn("--no-traffic", log)
        self.assertNotIn("rev-1=100", log)

    def test_the_version_to_go_back_to_only_changes_after_a_release_that_worked(self):
        for env in ({"FAIL_ON": "green.test"}, {"FAIL_ON": "chillinwithchai"}, {"SWITCH_CODE": "1"}, {"SERVED": "another"}):
            with self.subTest(env=env):
                code, log, _ = self.script("deploy_blue_green.sh", **env)
                self.assertNotEqual(code, 0)
                self.assertNotIn("-tags", log)

    def test_releasing_the_live_version_again_keeps_the_one_to_go_back_to(self):
        code, log, out = self.script("deploy_blue_green.sh", BEFORE=self.sha)
        self.assertEqual(code, 0, out)
        self.assertIn("rev-2=100", log)
        self.assertNotIn("-tags", log)

    def test_a_release_that_works_stays_when_the_older_version_cannot_be_marked(self):
        code, log, out = self.script("deploy_blue_green.sh", MARK_CODE="1")
        self.assertEqual(code, 0, out)
        self.assertIn("::warning::", out)
        self.assertNotIn("rev-1=100", log)

    def test_no_release_without_the_admin_setting(self):
        code, log, out = self.script("deploy_blue_green.sh", ADMIN_SETTING="SOMETHING_ELSE")
        self.assertEqual(code, 1, out)
        self.assertIn("ADMIN_EMAIL is not set", out)
        self.assertNotIn("run deploy", log)
        self.assertNotIn("--to-revisions", log)

    def test_a_failure_before_the_switch_never_moves_players(self):
        for env in ({"FAIL_ON": "green.test"}, {"SERVED": "another"}):
            code, log, _ = self.script("deploy_blue_green.sh", **env)
            self.assertNotIn(code, (0, 20, 21))
            self.assertNotIn("--to-revisions", log)

    def test_any_failure_after_the_switch_goes_back(self):
        for env, expected in (
            ({"FAIL_ON": "chillinwithchai"}, 20), ({"SWITCH_CODE": "1"}, 20),
            ({"FAIL_ON": "chillinwithchai", "ROLLBACK_CODE": "1"}, 21),
        ):
            with self.subTest(env=env):
                code, log, out = self.script("deploy_blue_green.sh", **env)
                self.assertEqual(code, expected)
                self.assert_order(log, "rev-2=100", "rev-1=100")
                self.assertEqual("--to-revisions rev-1=100" in out, expected == 21)  # what to run by hand

    def test_rollback_only_moves_players(self):
        code, log, _ = self.script("deploy_blue_green.sh", "--rollback")
        self.assertEqual(code, 0)
        changes = [line for line in log.splitlines() if " describe " not in line]
        self.assertEqual(len(changes), 1)
        self.assertIn("--to-revisions rev-0=100", changes[0])

    def test_rollback_fails_when_there_is_nothing_to_go_back_to(self):
        for env, reason in (({"BLUE": "rev-1"}, "already live"), ({"BLUE": ""}, "Could not find"), ({"LIVE": ""}, "Could not find")):
            with self.subTest(env=env):
                code, log, out = self.script("deploy_blue_green.sh", "--rollback", **env)
                self.assertEqual(code, 1)
                self.assertIn(reason, out)
                self.assertNotIn("--to-revisions", log)


class TestRequestApproval(unittest.TestCase):
    """The step before the owner's approval, with stand-ins for gh and curl."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.versions = []
        for n in range(4):
            self.git("-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "--allow-empty", "-m", f"Change {n}")
            self.versions.append(self.git("rev-parse", "HEAD"))
        for name, body in (
            ("gh", 'case "$*" in *environments/production*) printf "$REVIEWERS" ;; *status=waiting*) printf "$WAITING" ;; *) echo "$*" >> "$LOG" ;; esac\n'),
            ("curl", '[[ -n "$LIVE" ]] || exit 22\nprintf \'{"gitSha": "%s"}\' "$LIVE"\n'),
        ):
            (self.tmp / name).write_text("#!/bin/bash\n" + body)
            (self.tmp / name).chmod(0o755)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True, text=True).stdout.strip()

    def ask(self, version, live, reviewers="7", waiting=()):
        log, summary = self.tmp / "log", self.tmp / "summary"
        log.write_text("")
        summary.write_text("")
        env = {
            "PATH": f"{self.tmp}:{os.environ['PATH']}", "HOME": str(self.tmp), "LOG": str(log), "GITHUB_STEP_SUMMARY": str(summary),
            "VERSION": version, "LIVE": live, "REVIEWERS": reviewers, "GITHUB_REPOSITORY": REPO, "GITHUB_REPOSITORY_OWNER_ID": "7",
            "GITHUB_RUN_ID": "50", "WAITING": "".join(f"{run} Publish {sha}\\n" for run, sha in waiting),
        }
        code = subprocess.run(["/bin/bash", str(REPO_DIR / "scripts" / "request_approval.sh")], cwd=self.repo, env=env, capture_output=True).returncode
        return code, summary.read_text(), re.findall(r"runs/(\d+)/cancel", log.read_text())

    def test_approvers_the_owner_added_are_accepted(self):
        for reviewers in ("7,8", "8,7"):
            self.assertEqual(self.ask(self.versions[1], self.versions[0], reviewers)[0], 0, reviewers)

    def test_nothing_is_offered_unless_the_owner_can_approve(self):
        for reviewers in ("", "8", "77,8"):
            code, summary, _ = self.ask(self.versions[1], self.versions[0], reviewers)
            self.assertNotEqual(code, 0, reviewers)
            self.assertEqual(summary, "")

    def test_only_a_version_of_main_is_offered(self):
        for version in ("", "main", self.versions[1][:7], SHA_A):
            self.assertNotEqual(self.ask(version, self.versions[0])[0], 0)

    def test_the_owner_sees_what_changes(self):
        old, live, new, newest = self.versions
        code, summary, _ = self.ask(newest, live)
        self.assertEqual(code, 0)
        self.assertIn("New since the live version:\n- Change 3\n- Change 2\n", summary)
        self.assertIn("goes back to an older version", self.ask(old, live)[1])
        self.assertIn("already live", self.ask(live, live)[1])
        code, summary, _ = self.ask(new, "")
        self.assertEqual(code, 0)
        self.assertIn("did not say which version", summary)

    def test_the_owner_sees_the_issues(self):
        answers = {
            "pulls/7": {"title": "Fix sound", "body": "Fixes #5\nFixes #6"},
            "pulls/8": {"title": "Tidy up", "body": ""},
            "issues/5": {"title": "No sound [x](http://bad.test) <img src=y> on TV"},
            "issues/6": {"title": "A very long title that says far more than anybody wants to read in a list"},
        }

        def api(path, method="GET", payload=None):
            name = path.split(f"{REPO}/", 1)[1]
            if name not in answers:
                raise support.GitHubError("not found", 404)
            return answers[name]

        for subject in ("Fix sound (#7)", "Merge pull request #8 from x/y", "Lost (#9)"):
            self.git("-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "--allow-empty", "-m", subject)
        real_run = subprocess.run
        with patch.object(support, "gh_api", api), patch.object(
            release_changes.subprocess, "run", lambda cmd, **kw: real_run(cmd, cwd=self.repo, **kw)
        ):
            items = release_changes.changes(REPO, self.versions[-1], "HEAD")
        self.assertEqual([(i["issue"], i["pr"]) for i in items], [(0, 0), (0, 8), (5, 7), (6, 7)])
        page = release_changes.as_markdown(REPO, items)
        self.assertIn("- Tidy up ([PR #8](https://github.com/org/repo/pull/8))", page)
        self.assertIn("- [#5](https://github.com/org/repo/issues/5) No sound &#91;x&#93;&#40;http://bad.test&#41; &#60;img", page)
        title = release_changes.as_title(items[1:])
        self.assertEqual(
            title,
            "Publish #8 Tidy up; #5 No sound [x](http://bad.test) <img src=y> on TV; "
            "#6 A very long title that says far more than anybody…",
        )
        self.assertIn("; 1 more", release_changes.as_title(items))

    def test_only_issues_that_change_the_app_are_waited_for(self):
        answers = {f"pulls/{n}": {"title": f"PR {n}", "body": f"Fixes #{issue}"} for n, issue in ((11, 1), (12, 2), (13, 3), (14, 3), (15, 4))}

        def api(path, method="GET", payload=None):
            return answers.get(path.split(f"{REPO}/", 1)[1], {})

        def commit(number, *files):
            for name in files:
                path = Path(self.repo) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(str(number), encoding="utf-8")
            self.git("add", "-A")
            self.git("-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "-m", f"PR {number} (#{number})")

        commit(11, "docs/server/guide.md", "scripts/x.py")
        commit(12, "public/new.js")
        commit(13, "server/new.py")
        commit(14, "docs/more.md")  # the newest PR of #3 does not change the app, but an older one does
        self.git("mv", "public/new.js", "docs/old.js")
        commit(15)
        real_run = subprocess.run
        with patch.object(support, "gh_api", api), patch.object(
            release_changes.subprocess, "run", lambda cmd, **kw: real_run(cmd, cwd=self.repo, **kw)
        ):
            items = release_changes.changes(REPO, self.versions[-1], "HEAD")
        self.assertEqual({i["issue"]: i["app"] for i in items}, {1: False, 2: True, 3: True, 4: True})

        passed = {"body": f"**Staging check** of version {SHA_A[:7]}: pass", "author_association": "OWNER", "html_url": "http://x"}
        with patch.object(support, "list_comments", lambda repo, number: [] if number == 1 else [passed]):
            self.assertEqual(release_changes.wait_for_checks(REPO, items, SHA_A, lambda: 0.0, self.fail), [])
        self.assertEqual(
            release_changes.checks_summary(items),
            "Every issue that changes the app passed its test on Staging.\n\nNot tested, because the app does not change: #1.",
        )
        self.assertIn("pull/11)): not tested", release_changes.as_markdown(REPO, items))
        only_process = [i for i in items if i["issue"] == 1]
        self.assertEqual(release_changes.checks_summary(only_process), "Not tested, because the app does not change: #1.")

    def test_the_request_shows_what_the_staging_tester_found(self):
        def said(result, version=SHA_A[:7], who="COLLABORATOR"):
            return {"body": f"**Staging check** of version {version}: {result}", "author_association": who, "html_url": f"http://x/{result}"}

        comments = {
            5: [said("pass"), said("**fail**. No sound.")],  # tested again: the newest counts
            6: [said("pass"), said("fail", who="NONE"), said("fail", version="9999999")],
            7: [said("not tested")],
            8: [],
        }

        def items():
            return [{"issue": n, "pr": n + 10, "title": f"Issue {n}"} for n in (5, 6, 7, 8)] + [{"issue": 0, "pr": 0, "title": "x"}]

        now, slept = [0.0], []

        def sleep(seconds):
            now[0] += seconds
            slept.append(seconds)

        def wait(found):
            with patch("builtins.print"):
                return release_changes.wait_for_checks(REPO, found, SHA_A, lambda: now[0], sleep)

        with patch.object(support, "list_comments", lambda repo, number: comments[number]):
            found = items()
            self.assertEqual(wait(found), [8])
            self.assertEqual(now[0], 2 * 60 * 60)
            self.assertEqual([(i.get("check") or {}).get("result") for i in found], ["fail", "pass", "not tested", None, None])
            self.assertEqual(
                release_changes.checks_summary(found), "**Failed on Staging: #5.**\n\n**Not tested on Staging: #7, #8.**"
            )
            page = release_changes.as_markdown(REPO, found)
            self.assertIn("pull/15)): [**fail**](http://x/", page)
            self.assertIn("pull/18)): not tested", page)
            self.assertTrue(release_changes.as_title(found).startswith("Publish (1 failed) #5 Issue 5; "))

            comments.update({5: [said("pass")], 7: [said("pass")], 8: [said("pass")]})
            slept.clear()
            found = items()
            self.assertEqual((wait(found), slept), ([], []))
            self.assertEqual(release_changes.checks_summary(found), "Every issue passed its test on Staging.")
            self.assertTrue(release_changes.as_title(found).startswith("Publish #5 Issue 5; "))

        def no_answer(repo, number):
            raise support.GitHubError("busy", 502)

        with patch.object(support, "list_comments", no_answer), patch("sys.stderr"):
            self.assertEqual(wait(items()), [5, 6, 7, 8])

    def test_github_actions_bot_staging_check_is_trusted_and_can_be_superseded(self):
        from server.claims import WORKFLOW_LOGIN, is_trusted_staging_checker

        bot_pass = {
            "body": f"**Staging check** of version {SHA_A[:7]}: pass\n\n- **pass**: Automated DOM + 40p checks",
            "author_association": "NONE",
            "user": {"login": WORKFLOW_LOGIN},
            "html_url": "http://x/bot-pass",
            "issue_url": "https://api.github.com/repos/o/r/issues/55",
        }
        stranger_fail = {
            "body": f"**Staging check** of version {SHA_A[:7]}: fail",
            "author_association": "NONE",
            "user": {"login": "random-outsider"},
            "html_url": "http://x/stranger",
            "issue_url": "https://api.github.com/repos/o/r/issues/55",
        }
        agent_fail = {
            "body": f"**Staging check** of version {SHA_A[:7]}: fail\n\n- **fail**: Manual check found overlap",
            "author_association": "COLLABORATOR",
            "user": {"login": "agent-account"},
            "html_url": "http://x/agent-fail",
            "issue_url": "https://api.github.com/repos/o/r/issues/55",
        }

        self.assertTrue(is_trusted_staging_checker(bot_pass))
        self.assertTrue(is_trusted_staging_checker(agent_fail))
        self.assertFalse(is_trusted_staging_checker(stranger_fail))

        # Bot comment alone is trusted; stranger comment is ignored
        with patch.object(support, "list_comments", lambda repo, num: [bot_pass, stranger_fail]):
            self.assertEqual(release_changes.staging_check(REPO, 55, SHA_A)["result"], "pass")

        # Newer agent comment supersedes earlier bot comment
        with patch.object(support, "list_comments", lambda repo, num: [bot_pass, agent_fail]):
            self.assertEqual(release_changes.staging_check(REPO, 55, SHA_A)["result"], "fail")

        # Same trust & supersede rules in GitHubFeedbackService._parse_staging_check
        parsed_bot = GitHubFeedbackService._parse_staging_check(bot_pass, SHA_A)
        self.assertIsNotNone(parsed_bot)
        self.assertEqual(parsed_bot[0], "55")
        self.assertEqual(parsed_bot[1]["result"], "pass")
        self.assertIsNone(GitHubFeedbackService._parse_staging_check(stranger_fail, SHA_A))

    def test_non_app_staging_check_reports_no_app_changes(self):
        from server.claims import WORKFLOW_LOGIN

        direct = {
            "body": f"**Staging check** of version {SHA_A[:7]}: no app changes\n\n- **no app changes**: Only workflow files changed.",
            "author_association": "NONE",
            "user": {"login": WORKFLOW_LOGIN},
            "html_url": "http://x/no-app",
            "issue_url": "https://api.github.com/repos/o/r/issues/422",
        }
        legacy = {
            "body": f"**Staging check** of version {SHA_A[:7]}: not tested\n\n- **not tested**: No app files (server/, public/, Dockerfile) were changed.",
            "author_association": "NONE",
            "user": {"login": WORKFLOW_LOGIN},
            "html_url": "http://x/legacy",
            "issue_url": "https://api.github.com/repos/o/r/issues/422",
        }
        self.assertEqual(GitHubFeedbackService._parse_staging_check(direct, SHA_A)[1]["result"], "no app changes")
        self.assertEqual(GitHubFeedbackService._parse_staging_check(legacy, SHA_A)[1]["result"], "no app changes")

        items = [
            {"issue": 422, "pr": 421, "title": "Workflow update", "app": False, "check": {"result": "no app changes", "url": "http://x/no-app"}},
        ]
        self.assertEqual(
            release_changes.checks_summary(items),
            "Not tested, because the app does not change: #422.",
        )
        self.assertIn("[no app changes](http://x/no-app)", release_changes.as_markdown(REPO, items))

    def test_a_newer_version_replaces_older_requests_but_not_one_to_go_back(self):
        old, live, new, newest = self.versions
        waiting = ((10, new), (11, old), (60, newest))
        self.assertEqual(self.ask(newest, live, waiting=waiting)[2], ["10"])
        self.assertEqual(self.ask(old, live, waiting=waiting)[2], ["10"])
        named = ((12, f"#5 No sound; #6 Too loud · {new[:7]}"),)
        self.assertEqual(self.ask(newest, live, waiting=named)[2], ["12"])
        self.assertEqual(self.ask(newest, "", waiting=waiting)[::2], (0, []))


class TestAssetVersions(unittest.TestCase):
    def test_asset_versions_follow_file_content(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app_mod, "PUBLIC_DIR", Path(tmp)):
            asset, page = Path(tmp) / "app.js", '<script src="/app.js?v=27"></script><script src="/gone.js?v=1"></script>'
            asset.write_text("one")
            first = app_mod.stamp_asset_versions(page)
            self.assertEqual(first, app_mod.stamp_asset_versions(page))
            asset.write_text("longer")
            self.assertNotEqual(first, app_mod.stamp_asset_versions(page))
            self.assertNotIn("v=27", first)
            self.assertIn("/gone.js?v=1", first)


class TestAdminView(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ArcadeStore(Path(tmp.name) / "arcade.json")

    def test_payload_shows_claims_and_which_issues_a_pr_fixes(self):
        def http(_method, url, headers=None, payload=None, timeout=6.0):
            if "/pulls?state=open" in url:
                def raw(num, sha, body):
                    return {"number": num, "title": f"PR {num}", "body": body, "user": {"login": "siva"},
                            "author_association": "OWNER", "head": {"ref": f"b{num}", "sha": sha}, "labels": []}
                return 200, [raw(3, SHA_B, "Fixes #1\nFixes #2"), raw(4, SHA_A, "No issue"), raw(5, SHA_C, "Fixes #1")]
            if "/issues?state=open" in url:
                return 200, [make_issue(1, "claimed:dev-m", "team:Masala"), make_issue(2, "claimed:dev-m", "paused")]
            return 200, []

        svc = GitHubFeedbackService(store_ref=self.store, http_fn=http)
        with patch.object(app_mod, "store", self.store), patch.object(app_mod, "feedback_service", svc):
            data = app_mod.build_admin_analytics_payload(force_refresh=True)
        prs = {p["number"]: p for p in data["deployment"]["openPrs"]}
        self.assertEqual(prs[3]["linkedIssueNumbers"], [1, 2])
        self.assertEqual(prs[4]["linkedIssueNumbers"], [])
        claims = {i["number"]: i["claim"] for i in data["feedback"]["issues"]}
        self.assertEqual(claims[1]["label"], "Team Masala (@dev-m)")
        self.assertTrue(claims[2]["paused"])


if __name__ == "__main__":
    unittest.main()
