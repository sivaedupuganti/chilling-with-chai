"""The register of agents, their run history, and how PR checks are shared between teams. GitHub is an in-memory fake."""

import json
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from scripts import agent_teams, release_pipeline as pipeline, release_support as support
from server.github_feedback import GitHubFeedbackService
from tests.test_release_teams import REPO, REPO_DIR, SHA_A, SHA_B, FakeServices, FakeServicesCase, make_issue, make_pr

NOW = datetime(2027, 1, 5, 12, 0, tzinfo=timezone.utc)
STATUS = 50
REAL_LOAD_TEAMS = agent_teams.load_teams


def team(name, login, checks=False, merges=False, agent="check"):
    return {"name": name, "contact": login, "logins": [login], "checks_prs": checks, "merges": merges, "agents": [
        {"id": agent, "role": "goal-validator", "does": "Checks PRs", "runs": "Every hour", "max_gap_hours": 3},
    ]}


TEAMS = {"masala": team("Team Masala", "agent-m", True, True), "dev-a": team("Dev A's agents", "dev-a", True), "ginger": team("Team Ginger", "siva")}


class FakeGitHub(FakeServices):
    """Adds comments with authors, label events and files."""

    def __init__(self):
        super().__init__()
        self.login, self.now, self.events, self.files, self.may_label = "agent-m", NOW, {}, {}, True

    def gh_api(self, path, method="GET", payload=None):
        clean = path.replace(f"repos/{REPO}/", "").partition("?")[0]
        if clean == "user":
            return {"login": self.login}
        if match := re.fullmatch(r"issues/(\d+)/events", clean):
            return self.events.get(int(match.group(1)), [])
        if match := re.fullmatch(r"pulls/(\d+)/files", clean):
            return [{"filename": f} for f in self.files.get(int(match.group(1)), ["public/app.js"])]
        if re.fullmatch(r"commits/[0-9a-f]{40}", clean):
            return {"commit": {"committer": {"date": "2027-01-01T00:00:00Z"}}}
        if clean == "issues" and method == "POST":
            self.issues[STATUS] = make_issue(STATUS, *payload["labels"], body=payload["body"])
            return self.issues[STATUS]
        if clean == "issues" and "labels=agent-status" in path:
            return [i for i in self.issues.values() if any(l["name"] == "agent-status" for l in i["labels"])]
        if (match := re.fullmatch(r"issues/comments/(\d+)", clean)) and method == "PATCH":
            next(c for items in self.comments.values() for c in items if c["id"] == int(match.group(1))).update(payload)
            return {}
        if match := re.fullmatch(r"issues/(\d+)/labels", clean):
            if not self.may_label:
                raise support.GitHubError("Must have write access", 403)
            for name in payload["labels"]:
                self.events.setdefault(int(match.group(1)), []).append(
                    {"event": "labeled", "label": {"name": name}, "created_at": self.now.isoformat()})
        answer = super().gh_api(path, method, payload)
        if clean.endswith("/comments") and method == "POST":
            answer.update(user={"login": self.login}, created_at=self.now.isoformat())
        return answer


class AgentTeamsCase(FakeServicesCase):
    def setUp(self):
        super().setUp()
        self.svc = FakeGitHub()
        for target, name, value in (
            (support, "gh_api", self.svc.gh_api), (agent_teams, "load_teams", lambda: TEAMS), (agent_teams, "_now", lambda: self.svc.now),
        ):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.svc.issues = {STATUS: make_issue(STATUS, "agent-status"), 1: make_issue(1, "claimed:masala"), 2: make_issue(2, "claimed:ginger")}

    def run_as(self, login, team_id, *argv):
        self.svc.login = login
        return self.cli(*argv, team=team_id)

    def report(self, login="dev-a", team_id="dev-a", result="ok", note="Checked PR 9"):
        return self.run_as(login, team_id, "report-run", "--agent", "check", "--result", result, "--note", note)

    def sync(self):
        code, out = self.run_as("github-actions[bot]", "", "sync-agents")
        self.assertEqual(code, 0, out)
        return self.svc.issues[STATUS]["body"]

    def record(self, login, team_id, result="pass", number=9, commit=SHA_A):
        return self.run_as(login, team_id, "record-check", "--pr", str(number), "--commit", commit, "--result", result,
                           "--body", "Played a round with three players")

    def plan(self, team_id):
        code, out = self.cli("plan-checks", "--json", team=team_id)
        self.assertEqual(code, 0, out)
        return [(p["number"], p["action"]) for p in json.loads(out)["prs"]]


class TestRegister(AgentTeamsCase):
    def test_the_register_in_this_repository_is_valid(self):
        teams = REAL_LOAD_TEAMS()
        self.assertEqual(agent_teams.register_problems(teams), [])
        self.assertLessEqual({"masala", "ginger", "cardamom"}, set(teams))
        self.assertTrue(teams[agent_teams.BACKUP_TEAM]["checks_prs"] and teams[agent_teams.BACKUP_TEAM]["merges"])

    def test_mistakes_are_named(self):
        def problems(name="dev-a", **changes):
            return " ".join(agent_teams.register_problems({name: {**team("Dev", "dev-a", True), **changes}}))

        self.assertEqual(problems(), "")
        self.assertIn("lower case", problems("Dev-A"))
        self.assertIn("not a GitHub login", problems(logins=["not a login"]))
        self.assertIn("checks_prs", problems(checks_prs="yes"))
        self.assertIn("goal-validator", problems(agents=[]))
        agent = TEAMS["dev-a"]["agents"][0]
        self.assertIn("no .agents/agents/security.md", problems(agents=[agent, {**agent, "id": "sec", "role": "security"}]))
        self.assertIn("unique", problems(agents=[agent, agent]))
        self.assertIn("max_gap_hours", problems(agents=[{**agent, "max_gap_hours": 0}]))

    def test_the_guide_has_a_valid_example(self):
        text = (REPO_DIR / "docs" / "AGENT_TEAMS.md").read_text(encoding="utf-8")
        example = json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))
        self.assertEqual(agent_teams.register_problems({"your-login": example}), [])
        for role in (REPO_DIR / ".agents" / "agents").glob("*.md"):
            self.assertIn(f"`{role.stem}`", text)


class TestRuns(AgentTeamsCase):
    def test_runs_are_kept_in_one_comment_and_idle_ones_are_joined(self):
        for result, note in (("ok", "Checked PR 9"), ("idle", ""), ("idle", ""), ("idle", ""), ("problem", "a | b <b> @siva")):
            self.assertEqual(self.report(result=result, note=note)[0], 0)
        self.assertEqual(len(self.svc.comments[STATUS]), 1)
        runs = agent_teams.read_runs(self.svc.comments[STATUS], TEAMS)["dev-a/check"]
        self.assertEqual([r[2] for r in runs], ["a b b siva", "Nothing to do (3 runs in a row)", "Checked PR 9"])

    def test_only_registered_logins_and_agents_count(self):
        self.assertEqual(self.report(login="stranger")[0], 1)
        self.assertEqual(self.report(team_id="stranger", login="stranger")[0], 1)
        self.assertEqual(self.report(note="")[0], 1)
        self.assertEqual(self.report()[0], 0)
        self.svc.comments[STATUS][0]["user"] = {"login": "stranger"}
        self.assertEqual(agent_teams.read_runs(self.svc.comments[STATUS], TEAMS), {})

    def test_the_overview_names_late_agents_and_tells_their_contact_once(self):
        self.report()
        self.assertRegex(self.sync(), r"Dev A's agents \| check .* OK \|")
        self.assertIn("No report yet", self.svc.issues[STATUS]["body"])
        self.svc.now = NOW + timedelta(hours=4)
        self.assertIn("**Late** Dev A's agents", self.sync())
        self.sync()
        told = [c["body"] for c in self.svc.comments[STATUS] if c["body"].startswith("@dev-a")]
        self.assertEqual(len(told), 1)
        self.report()
        self.assertIn("Nothing right now.", self.sync())

    def test_the_first_sync_creates_the_overview(self):
        del self.svc.issues[STATUS]
        self.assertIn("Team Ginger", self.sync())

    def test_the_admin_view_does_not_list_the_overview_as_a_request(self):
        raw = [{**make_issue(n, *labels), "html_url": ""} for n, labels in ((1, ["bug"]), (STATUS, ["agent-status"]))]
        service = GitHubFeedbackService()
        with patch.object(service, "_github_request", return_value=(200, raw)):
            self.assertEqual([i["number"] for i in service._fetch_open_github_issues(force_refresh=True)[0]], [1])


class TestSharedChecks(AgentTeamsCase):
    def test_teams_take_turns_but_never_check_their_own_pr(self):
        runs = {"dev-a/check": [(NOW, "ok", "")]}

        def choose(number, *wrote, runs=runs):
            return agent_teams.choose_checker(TEAMS, runs, set(wrote), number, NOW)

        self.assertEqual({choose(n, "ginger") for n in (8, 9)}, {"dev-a", "masala"})
        self.assertEqual({choose(n, "masala") for n in (8, 9)}, {"dev-a"})
        self.assertEqual({choose(n, "dev-a") for n in (8, 9)}, {"masala"})
        self.assertEqual({choose(n, "masala", runs={}) for n in (8, 9)}, {"masala"})  # nobody else is running

    def test_a_ready_pr_goes_to_one_team_until_it_does_not_answer(self):
        self.report()
        self.svc.prs = {9: make_pr(9, body="Fixes #1", author="agent-m")}
        self.assertIn("team=dev-a", self.cli("assign-check", "--pr", "9", team="")[1])
        self.assertEqual((self.plan("dev-a"), self.plan("masala")), ([(9, "check")], []))
        self.svc.now = NOW + timedelta(hours=1)
        self.sync()
        self.assertEqual(self.labels(9), ["check:dev-a"])
        self.svc.now = NOW + timedelta(hours=2, minutes=5)
        self.assertIn("#9: Team Masala", self.sync())
        self.assertEqual((self.plan("dev-a"), self.plan("masala")), ([], [(9, "check")]))

    def test_a_pr_from_outside_gets_a_checker_and_drafts_do_not(self):
        self.svc.prs = {8: make_pr(8, isDraft=True), 9: make_pr(9, author="dev-b")}
        self.sync()
        self.assertEqual((self.labels(8), self.labels(9)), ([], ["check:masala"]))

    def test_a_pass_from_a_team_without_write_access_is_merged_by_the_backup_team(self):
        self.svc.prs = {9: make_pr(9, body="Fixes #2", labels=[{"name": "check:dev-a"}])}
        self.assertEqual(self.record("dev-a", "dev-a")[0], 0)
        self.assertEqual((self.plan("dev-a"), self.plan("masala")), ([], [(9, "merge")]))
        self.svc.files[9] = [".agents/teams/dev-a.json"]
        self.assertEqual(self.plan("masala"), [(9, "admin-merges")])
        self.svc.prs[9]["headSha"] = SHA_B  # a new commit needs a new check
        self.assertEqual((self.plan("dev-a"), self.plan("masala")), ([(9, "check")], []))

    def test_results_that_do_not_count(self):
        self.svc.prs = {9: make_pr(9, body="Fixes #1", author="dev-a")}  # claims to be for another team's issue
        self.assertEqual(self.record("dev-a", "dev-a")[0], 1)
        self.svc.prs[9]["author"] = {"login": "agent-m"}
        self.assertEqual(self.record("dev-a", "dev-a", commit=SHA_B)[0], 1)
        self.assertEqual(self.record("stranger", "dev-a")[0], 1)
        self.assertEqual(self.record("siva", "ginger")[0], 1)
        self.svc.comments[9] = [{"id": 1, "user": {"login": "stranger"}, "body": f"<!-- check:dev-a:pass:{SHA_A} -->\nFine"}]
        self.assertEqual(self.plan("masala"), [(9, "check")])

    def test_sent_back_gets_its_label_even_from_a_team_that_may_not_set_it(self):
        self.svc.prs = {9: make_pr(9, body="Fixes #1", author="agent-m", labels=[{"name": "check:dev-a"}])}
        self.svc.may_label = False
        self.assertEqual(self.record("dev-a", "dev-a", "rework")[0], 0)
        self.assertNotIn("needs-rework", self.labels(9))
        self.svc.may_label, self.svc.now = True, NOW + timedelta(minutes=1)
        self.sync()
        self.assertIn("needs-rework", self.labels(9))
        support.remove_label(REPO, 9, "needs-rework")  # its team answered without a new commit
        self.sync()
        self.assertNotIn("needs-rework", self.labels(9))


    def test_a_fix_from_a_fork_goes_back_to_the_same_checker(self):
        self.svc.prs = {9: make_pr(9, author="dev-b", labels=[{"name": "check:masala"}])}
        self.record("agent-m", "masala", "rework")
        fork = {"sameRepo": False}
        real = support.list_open_prs
        with patch.object(support, "list_open_prs", lambda repo: [{**p, **fork} for p in real(repo)]):
            self.sync()
            self.assertIn("needs-rework", self.labels(9))
            self.svc.prs[9]["headSha"] = SHA_B
            self.sync()
        self.assertEqual((self.labels(9), self.plan("masala")), (["check:masala"], [(9, "check")]))


class TestContributorClaims(AgentTeamsCase):
    def test_a_contributor_claims_with_a_comment_and_waits_for_the_answer(self):
        self.svc.issues[3] = make_issue(3, "P1", "help wanted")
        listed = json.loads(self.cli("plan-fixes", "--json", team="dev-a")[1])["issues"]
        self.assertEqual([i["number"] for i in listed], [3])

        def answer(_seconds):
            self.svc.issues[3]["labels"].append({"name": "claimed:dev-a"})

        with patch.object(pipeline.time, "sleep", answer):
            self.assertEqual(self.run_as("dev-a", "dev-a", "claim", "--issues", "3")[0], 0)
        self.assertEqual([c["body"] for c in self.svc.comments[3]], ["/claim"])
        with patch.object(pipeline.time, "sleep", lambda _s: None):
            self.assertEqual(self.run_as("dev-b", "dev-b", "claim", "--issues", "3")[0], 1)
