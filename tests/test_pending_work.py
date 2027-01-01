"""The page of pending work, reviews before the full check, jobs that come back and old claims. GitHub is a fake."""

import re
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from scripts import pending_work, release_pipeline as pipeline, release_support as support
from server import claims
from server.github_feedback import GitHubFeedbackService
from tests.test_release_teams import REPO, REPO_DIR, SHA_A, SHA_B, FakeServices, FakeServicesCase, make_issue, make_pr

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=timezone.utc)
PAGE = 50
BOT = "github-actions[bot]"
MAINTAINER = "agent-m"


class FakeGitHub(FakeServices):
    """Adds comments with authors and times, and files."""

    def __init__(self):
        super().__init__()
        self.login, self.now, self.files = MAINTAINER, NOW, {}

    def gh_api(self, path, method="GET", payload=None):
        clean = path.replace(f"repos/{REPO}/", "").partition("?")[0]
        if clean.endswith("/events"):
            return []
        if match := re.fullmatch(r"pulls/(\d+)/files", clean):
            return [{"filename": f} for f in self.files.get(int(match.group(1)), ["public/app.js"])]
        if re.fullmatch(r"commits/[0-9a-f]{40}", clean):
            return {"commit": {"committer": {"date": NOW.isoformat()}}}
        if path == "user":
            return {"login": self.login}
        if path == f"repos/{REPO}":
            return {"permissions": {"push": self.login in (MAINTAINER, BOT)}}
        if clean.startswith("actions/"):
            return {"workflow_runs": []}
        if clean == "issues" and method == "POST":
            self.issues[PAGE] = make_issue(PAGE, *payload["labels"], body=payload["body"], user={"login": self.login})
            return self.issues[PAGE]
        if clean == "issues" and "labels=pending-work" in path:
            return [i for i in self.issues.values() if any(l["name"] == "pending-work" for l in i["labels"])]
        answer = super().gh_api(path, method, payload)
        if clean.endswith("/comments") and method == "POST":
            # GitHub calls the workflow's account a contributor, although it may write.
            association = {MAINTAINER: "COLLABORATOR", BOT: "CONTRIBUTOR"}.get(self.login, "NONE")
            answer.update(user={"login": self.login}, created_at=self.now.isoformat(), author_association=association)
        return answer


class PendingCase(FakeServicesCase):
    def setUp(self):
        super().setUp()
        self.svc = FakeGitHub()
        for target, name, value in ((support, "gh_api", self.svc.gh_api), (pending_work, "_now", lambda: self.svc.now)):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_as(self, login, *argv):
        self.svc.login = login
        code, out = self.cli(*argv, team=login)
        return code, out

    def review(self, login, result="ok", commit=SHA_A):
        return self.run_as(login, "record-review", "--pr", "9", "--commit", commit, "--result", result,
                           "--body", "Played a round with three players")

    def plan(self):
        return [(p["number"], p["action"]) for p in pending_work.plan_checks(REPO)]

    def later(self, **delta):
        self.svc.now += timedelta(**delta)

    def page(self):
        self.assertEqual(self.run_as(BOT, "update-pending")[0], 0)
        return self.svc.issues[PAGE]["body"]

    def section(self, title):
        return self.page().split(f"## {title}")[1].split("\n## ")[0]


class TestFullCheckStartsAtOnce(PendingCase):
    def test_a_ready_pr_is_checked_without_waiting_for_reviews(self):
        self.svc.issues = {1: make_issue(1, "P1", "claimed:dev-a")}
        self.svc.prs = {9: make_pr(9, body="Fixes #1", author="dev-a", association="NONE")}
        self.assertEqual(self.plan(), [(9, "check")])
        self.review("dev-b", "findings")
        self.assertEqual(self.plan(), [(9, "check")])


class TestFullCheckTiming(PendingCase):
    """The wait is zero today. These keep it working for when it is set again."""

    def setUp(self):
        super().setUp()
        wait = patch.object(pending_work, "REVIEW_WAIT", timedelta(hours=2))
        wait.start()
        self.addCleanup(wait.stop)
        self.svc.issues = {1: make_issue(1, "P1", "claimed:dev-a")}
        self.svc.prs = {9: make_pr(9, body="Fixes #1", author="dev-a", association="NONE")}

    def test_contributors_get_two_hours_and_p0_skips_them(self):
        self.later(hours=1)
        self.assertEqual(self.plan(), [])
        self.svc.issues[1]["labels"].append({"name": "P0"})
        self.assertEqual(self.plan(), [(9, "check")])
        self.svc.issues[1]["labels"].pop()
        self.later(hours=1)
        self.assertEqual(self.plan(), [(9, "check")])

    def test_a_clean_review_starts_it_and_findings_wait_for_the_answer(self):
        self.review("dev-b", "findings")
        self.later(hours=1)
        self.assertEqual(self.plan(), [])
        self.run_as("dev-b", "answer-review", "--pr", "9", "--body", "Only the author may answer this one")
        self.assertEqual(self.plan(), [])
        self.run_as("dev-a", "answer-review", "--pr", "9", "--body", "That is how the game is meant to work")
        self.assertEqual(self.plan(), [(9, "check")])
        self.svc.comments[9] = []
        self.review("dev-b")
        self.assertEqual(self.plan(), [(9, "check")])

    def test_more_reviews_cannot_hold_a_pr_back(self):
        for _ in range(3):
            self.review("dev-b", "findings")
            self.later(minutes=50)
        self.assertEqual(self.plan(), [(9, "check")])

    def test_p0_does_not_wait_for_an_answer(self):
        self.svc.issues[1]["labels"].append({"name": "P0"})
        self.review("dev-b", "findings")
        self.assertEqual(self.plan(), [(9, "check")])

    def test_a_clean_review_does_not_answer_findings_and_a_fix_commit_does(self):
        self.review("dev-b", "findings")
        self.review("dev-c")
        self.assertEqual(self.plan(), [])
        self.svc.prs[9]["headSha"] = SHA_B
        self.assertEqual(self.plan(), [(9, "check")])

    def test_your_own_review_does_not_count(self):
        self.review("dev-a")
        self.later(hours=1)
        self.assertEqual(self.plan(), [])
        self.assertEqual(self.review("dev-b", commit=SHA_B)[0], 1)

    def test_only_write_access_passes_a_pr(self):
        check = ("record-check", "--pr", "9", "--commit", SHA_A, "--result", "pass", "--body", "Tried every point of the issue")
        self.run_as("dev-b", *check)
        self.later(hours=2)
        self.assertEqual(self.plan(), [(9, "check")])
        self.run_as(MAINTAINER, *check)
        self.assertEqual(self.plan(), [(9, "merge")])
        self.svc.files[9] = [".github/workflows/tests.yml"]
        self.assertEqual(self.plan(), [(9, "admin-merges")])

    def test_a_fork_is_started_only_for_an_issue_its_author_holds(self):
        self.later(hours=2)
        self.svc.login = BOT
        fork = patch.object(support, "normalize_pr", lambda raw, repo: {**real(raw, repo), "sameRepo": False})
        fork.start()
        self.addCleanup(fork.stop)
        author = self.svc.prs[9]["author"]["login"].lower()
        self.svc.issues = {1: make_issue(1, "P1")}
        self.assertEqual(pending_work.start_checks(REPO), [])
        self.svc.issues = {1: make_issue(1, "P1", "claimed:somebody-else")}
        self.assertEqual(pending_work.start_checks(REPO), [])
        self.svc.issues = {1: make_issue(1, "P1", f"claimed:{author}")}
        self.svc.files[9] = ["AGENTS.md"]
        self.assertEqual(pending_work.start_checks(REPO), [])
        self.svc.files[9] = ["server/app.py"]
        self.assertEqual(pending_work.start_checks(REPO), [9])
        self.assertEqual(pending_work.start_checks(REPO), [])

    def test_each_commit_of_our_own_pr_is_started_once(self):
        self.later(hours=2)
        self.svc.login = BOT
        self.assertEqual(pending_work.start_checks(REPO), [9])
        self.later(minutes=30)
        self.assertEqual(pending_work.start_checks(REPO), [])
        self.assertEqual(len(self.svc.comments[9]), 1)


real = support.normalize_pr


class TestAnsweredRework(PendingCase):
    def setUp(self):
        super().setUp()
        self.svc.issues = {1: make_issue(1, "P1", "claimed:dev-a")}
        self.svc.prs = {9: make_pr(9, body="Fixes #1", author="dev-a", association="NONE")}
        fork = patch.object(support, "normalize_pr", lambda raw, repo: {**real(raw, repo), "sameRepo": False})
        fork.start()
        self.addCleanup(fork.stop)
        self.run_as(MAINTAINER, "record-check", "--pr", "9", "--commit", SHA_A, "--result", "rework",
                    "--body", "The second point of the issue is missing")

    def sent_back(self):
        self.page()
        return pending_work.REWORK_LABEL in pending_work._labels(pending_work._pr(REPO, 9))

    def answer(self, login):
        self.run_as(login, "answer-review", "--pr", "9", "--body", "Added the second point")

    def test_it_takes_both_a_new_commit_and_the_authors_answer(self):
        self.answer("dev-a")
        self.assertTrue(self.sent_back())  # no new commit
        self.svc.comments[9].pop()
        self.svc.prs[9]["headSha"] = SHA_B
        self.assertTrue(self.sent_back())  # no answer
        self.answer("dev-b")
        self.assertTrue(self.sent_back())  # not the author
        self.answer("dev-a")
        self.assertFalse(self.sent_back())
        self.assertEqual(self.plan(), [(9, "read-only")])

    def test_an_answer_from_before_the_latest_check_does_not_count(self):
        self.svc.prs[9]["headSha"] = SHA_B
        self.answer("dev-a")
        self.run_as(MAINTAINER, "record-check", "--pr", "9", "--commit", SHA_B, "--result", "rework",
                    "--body", "The second point is still missing")
        self.svc.prs[9]["headSha"] = "c" * 40
        self.assertTrue(self.sent_back())


class TestPage(PendingCase):
    def test_lists_only_what_waits(self):
        self.svc.issues = {
            1: make_issue(1, "P1"), 2: make_issue(2, "prioritized", "claimed:dev-a"), 3: make_issue(3, "bug"),
            4: make_issue(4, "needs-human"), 5: make_issue(5, "P0"), 6: make_issue(6, "P1", "claimed:dev-a"),
        }
        self.svc.prs = {9: make_pr(9, body="Fixes #6", author="dev-a")}
        pick = self.section("Issues to pick up")
        self.assertEqual(re.findall(r"- #(\d+)", pick), ["5", "1"])
        self.assertIn("#9 PR 9", self.section("PRs that need a review"))
        self.assertIn("#4", self.section("Waiting on Admin"))
        self.assertIn("1 issues have no priority yet: #3", self.section("Waiting on Admin"))
        self.review("dev-b", "findings")
        self.assertIn("Nothing right now", self.section("PRs that need a review"))
        self.assertIn("answer the review", self.section("PRs to fix, by their authors"))

    def test_a_job_is_due_until_somebody_does_it(self):
        self.assertIn("`ux-reviewer`, due every 3.5 days: never done", self.section("Jobs that are due"))
        self.assertEqual(self.run_as("dev-b", "job-done", "--job", "ux-reviewer", "--commit", SHA_A)[0], 0)
        self.assertNotIn("ux-reviewer", self.section("Jobs that are due"))
        self.later(days=4)
        self.assertIn("by dev-b", self.section("Jobs that are due"))
        self.assertEqual(self.run_as("dev-b", "job-done", "--job", "goal-validator", "--commit", SHA_A)[0], 1)

    def test_only_admins_agents_can_close_the_security_review(self):
        self.page()
        done = ("job-done", "--job", "security-reviewer", "--commit", SHA_A)
        self.assertEqual(self.run_as("dev-b", *done)[0], 1)
        self.svc.login = "dev-b"  # a mark written by hand does not count either
        support.add_comment(REPO, PAGE, f"<!-- job-done:security-reviewer:{SHA_A} -->")
        self.assertIn("security-reviewer", self.section("Waiting on Admin"))
        self.assertNotIn("security-reviewer", self.section("Jobs that are due"))
        self.assertEqual(self.run_as(MAINTAINER, *done)[0], 0)
        self.assertNotIn("security-reviewer", self.section("Waiting on Admin"))

    def test_rule_changes_are_blocked_and_outside_code_is_only_read(self):
        self.svc.issues = {1: make_issue(1, "P0", "claimed:dev-a")}
        self.svc.prs = {9: make_pr(9, body="Fixes #1", author="dev-a")}
        self.svc.files[9] = [".agents/agents/goal-validator.md"]
        self.page()
        self.assertIn("needs-admin", self.labels(9))
        outside = lambda raw, repo: {**real(raw, repo), "sameRepo": False}
        with patch.object(support, "normalize_pr", outside):
            self.assertEqual(self.plan(), [])
            self.assertIn("blocked", self.section("Waiting on Admin"))
            self.assertNotIn("#9 ", self.section("PRs that need a review"))
            self.svc.files[9] = ["public/app.js"]
            self.assertEqual(self.plan(), [(9, "read-only")])
        self.page()
        self.assertNotIn("needs-admin", self.labels(9))

    def test_codeowners_covers_every_blocked_path(self):
        owned = [line.split()[0].lstrip("/").rstrip("*") for line in
                 (REPO_DIR / ".github" / "CODEOWNERS").read_text(encoding="utf-8").splitlines() if line.startswith("/")]
        self.assertEqual(sorted(owned), sorted(pending_work.ADMIN_PATHS))

    def test_a_claim_without_a_pr_is_freed_after_six_hours(self):
        self.svc.issues = {1: make_issue(1, "P1"), 2: make_issue(2, "P1"), 3: make_issue(3, "P1", "claimed:dev-c")}
        for number, owner in ((1, "masala"), (2, "ginger")):
            self.svc.login = BOT  # claim.yml claims for them
            self.assertEqual(self.cli("claim", "--as-person", "--issues", str(number), team=owner)[0], 0)
        self.svc.prs = {9: make_pr(9, body="Fixes #2")}
        self.later(hours=5)
        self.page()
        self.assertEqual(self.labels(1), ["P1", "claimed:masala"])
        self.later(hours=2)
        self.page()
        self.assertEqual((self.labels(1), self.labels(2)), (["P1"], ["P1", "claimed:ginger"]))
        self.assertEqual(self.labels(3), ["P1", "claimed:dev-c"])  # set by hand, without a claim comment

    def test_only_the_workflows_page_counts_and_the_admin_view_hides_it(self):
        self.svc.issues = {PAGE: make_issue(PAGE, "pending-work", user={"login": "stranger"})}
        self.assertEqual(pending_work.find_page(REPO), 0)
        raw = [{**make_issue(n, *labels), "html_url": ""} for n, labels in ((1, ["bug"]), (PAGE, ["pending-work"]))]
        service = GitHubFeedbackService()
        with patch.object(service, "_github_request", return_value=(200, raw)):
            self.assertEqual([i["number"] for i in service._fetch_open_github_issues(force_refresh=True)[0]], [1])


class TestContributors(PendingCase):
    def test_a_contributor_claims_with_a_comment_and_waits_for_the_answer(self):
        self.svc.issues = {3: make_issue(3, "P1", "help wanted")}
        self.assertIn("#3", self.run_as("dev-a", "plan-fixes")[1])

        def answer(_seconds):
            self.svc.issues[3]["labels"].append({"name": "claimed:dev-a"})

        with patch.object(pipeline.time, "sleep", answer):
            self.assertEqual(self.run_as("dev-a", "claim", "--issues", "3")[0], 0)
        self.assertEqual([c["body"] for c in self.svc.comments[3]], ["/claim"])
        with patch.object(pipeline.time, "sleep", lambda _s: None):
            self.assertEqual(self.run_as("dev-b", "claim", "--issues", "3")[0], 1)

    def test_a_contributor_shows_their_own_team_name(self):
        self.svc.issues = {3: make_issue(3, "P1")}
        with patch.object(pipeline.support.time, "sleep", lambda _s: None):
            self.svc.login = BOT  # claim.yml claims for them
            code = self.cli("--team-name", "team clove", "claim", "--as-person", "--issues", "3", team="dev-a")[0]
        self.assertEqual(code, 0)
        self.assertIn("Claimed by Team Clove (@dev-a).", self.svc.comments[3][0]["body"])
        self.assertEqual(self.labels(3), ["P1", "claimed:dev-a", "team:Clove"])
        self.svc.login = "dev-a"
        self.assertEqual(self.run_as("dev-a", "release-claim", "--issues", "3")[0], 0)
        self.assertEqual(self.labels(3), ["P1"])

    def test_the_name_goes_with_the_claim_comment(self):
        self.svc.issues = {3: make_issue(3, "P1")}
        with patch.object(pipeline.time, "sleep", lambda _s: None):
            self.run_as("dev-a", "--team-name", "Clove", "claim", "--issues", "3")
        self.assertEqual([c["body"] for c in self.svc.comments[3]], ["/claim Team Clove"])

    def test_two_teams_on_one_account_keep_separate_claims(self):
        self.svc.issues = {n: make_issue(n, "P1") for n in (3, 4, 5)}

        def claim(name, number):
            self.svc.login = BOT  # claim.yml claims for them
            args = ("--team-name", name, "claim", "--as-person", "--max-open", "2", "--issues", str(number))
            with patch.object(pipeline.support.time, "sleep", lambda _s: None):
                return self.cli(*args, team="shared")[0]

        self.assertEqual(claim("Clove", 3), 0)
        self.assertEqual(claim("Clove", 3), 0)
        self.assertEqual(claim("Mint", 3), 1)
        self.assertEqual(claim("", 3), 1)
        self.assertEqual(claim("Clove", 4), 0)
        self.assertEqual(claim("Clove", 5), 1)  # Clove holds 2
        self.assertEqual(claim("Mint", 5), 0)
        self.svc.issues.update({n: make_issue(n, "P1") for n in (6, 7, 8, 9)})
        for name, number in (("Mint", 6), ("Plum", 7), ("Plum", 8)):
            self.assertEqual(claim(name, number), 0)
        self.assertEqual(claim("Fig", 9), 1)  # the account holds 6
        self.assertEqual(claim("Clove", 3), 0)  # what it already holds is still its own
        self.svc.login = "shared"
        with patch.object(pipeline.time, "sleep", lambda _s: None):
            code = self.cli("--team-name", "Mint", "claim", "--issues", "3", team="shared")[0]
        self.assertEqual(code, 1)
        self.assertNotIn("/claim Team Mint", [c["body"] for c in self.svc.comments[3]])

    def test_team_names_that_may_not_be_used(self):
        self.assertEqual(claims.team_name("  night   owls "), "Team Night owls")
        self.assertEqual(claims.team_name("ginger"), "Team Ginger")
        self.assertEqual(claims.team_name("Team Cardamom"), "Team Cardamom")
        for bad in ("", "@someone", "a`b", "x" * 31, "Team <b>"):
            self.assertEqual(claims.team_name(bad), "", bad)
        self.svc.issues = {3: make_issue(3, "P1")}
        self.assertEqual(self.run_as("dev-a", "--team-name", "a@b", "claim", "--issues", "3")[0], 1)
        self.assertFalse(self.svc.comments.get(3))

    def test_the_jobs_and_their_guide_agree(self):
        jobs = pending_work.periodic_jobs()
        self.assertEqual(jobs, {"security-reviewer": {"days": 3.5, "admin": True}, "ux-reviewer": {"days": 3.5, "admin": False}})
        guide = (REPO_DIR / "docs" / "JOIN_WITH_AGENTS.md").read_text(encoding="utf-8")
        for role in (REPO_DIR / ".agents" / "agents").glob("*.md"):
            self.assertIn(f"`{role.stem}`", guide)
            front = role.read_text(encoding="utf-8").split("---", 2)[1]
            for skill in re.findall(r"^  - ([\w-]+)$", front, re.M):
                self.assertTrue((REPO_DIR / ".agents" / "skills" / skill / "SKILL.md").is_file(), skill)
