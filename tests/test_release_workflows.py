import re
import unittest
from pathlib import Path

from scripts.agent_teams import BACKUP_TEAM

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def read(name):
    return (WORKFLOWS / name).read_text(encoding="utf-8")


class TestReleaseWorkflows(unittest.TestCase):
    def test_every_pr_is_tested_without_write_access(self):
        text = read("tests.yml")
        self.assertIn("\non:\n  pull_request:\n    branches: [main]\n\n", text)
        self.assertIn("\njobs:\n  tests:", text)  # the rule that protects main requires this name
        self.assertNotIn(": write", text)
        self.assertNotIn("${{ secrets", text)

    def test_a_ready_pr_goes_to_a_team_and_starts_its_check(self):
        text = read("check.yml")
        self.assertIn("types: [opened, reopened, ready_for_review, unlabeled]\n", text)
        self.assertIn("\npermissions: {}\n", text)
        self.assertIn("!github.event.pull_request.draft &&", text)
        self.assertIn("head.repo.full_name == github.repository &&", text)
        choose, start = text.split("\n  start:\n")
        # Our code from main runs without the secrets, and the job with the secrets runs no code of the repository.
        self.assertIn("          ref: main\n", choose)
        self.assertNotIn("${{ secrets", choose)
        self.assertNotIn("actions/checkout", start)
        self.assertNotIn(": write", start)
        self.assertIn(f"needs.choose.outputs.team == '{BACKUP_TEAM}' || needs.choose.result == 'failure'", start)

    def test_comments_start_only_our_own_code_from_main(self):
        text = read("agents.yml")
        self.assertIn("startsWith(github.event.comment.body, '<!-- check:')", text)
        self.assertNotIn("ref:", text)  # GitHub uses the default branch for these events
        self.assertNotIn("${{ secrets", text)

    def test_every_change_to_main_goes_to_staging_and_then_asks_for_approval(self):
        text = read("stage.yml")
        self.assertIn("\non:\n  push:\n    branches: [main]\n", text)
        login_job, ask_job = text.split("  ask-for-approval:")
        self.assertIn("    needs: stage\n", ask_job)
        self.assertIn("publish.yml/dispatches", ask_job)
        self.assertIn("inputs[version]=$GITHUB_SHA", ask_job)
        self.assertNotIn("actions: write", login_job)
        self.assertNotIn("id-token", ask_job)

    def test_only_the_job_that_waits_for_the_owner_can_sign_in_to_production(self):
        text = read("publish.yml")
        self.assertIn("\non:\n  workflow_dispatch:\n", text)
        request_job, publish_job = text.split("\n  publish:\n")
        self.assertIn("    needs: request\n", publish_job)
        self.assertIn("    environment:\n      name: production\n", publish_job)
        self.assertIn("ref: ${{ inputs.version }}", publish_job)
        self.assertNotIn("id-token: write", request_job)
        self.assertIn("run: ./scripts/request_approval.sh", request_job)

    def test_inputs_never_reach_a_shell_directly(self):
        for path in WORKFLOWS.glob("*.yml"):
            for script in re.findall(r"run: (?:\|\n((?: {10}.*\n|\n)+)|(.*))", path.read_text(encoding="utf-8")):
                self.assertNotIn("${{", "".join(script), path.name)

    def test_no_workflow_uses_the_trigger_github_blocks(self):
        for path in WORKFLOWS.glob("*.yml"):
            self.assertIsNone(re.search(r"^\s*pull_request_target:", path.read_text(encoding="utf-8"), re.M), path.name)


if __name__ == "__main__":
    unittest.main()
