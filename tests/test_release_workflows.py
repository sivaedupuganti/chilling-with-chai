import re
import unittest
from pathlib import Path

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
        self.assertIn("run: python3 scripts/check_saved_data.py\n", text)

    def test_a_ready_pr_only_starts_our_own_workflow_on_main(self):
        text = read("check.yml")
        self.assertIn("types: [opened, reopened, ready_for_review, unlabeled]\n", text)
        self.assertIn("\npermissions: {}\n", text)
        self.assertIn("!github.event.pull_request.draft &&", text)
        self.assertIn("head.repo.full_name == github.repository &&", text)
        self.assertIn('workflows/pending.yml/dispatches" -f ref=main', text)
        self.assertNotIn("actions/checkout", text)
        self.assertNotIn("${{ secrets", text)

    def test_the_check_secrets_are_only_used_with_code_from_main(self):
        text = read("pending.yml")
        self.assertNotIn("pull_request:", text)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertNotIn("ref: ${{", text)

    def test_a_release_that_failed_is_reported_at_once(self):
        for name in ("publish.yml", "stage.yml"):
            job = read(name).split("\n  tell-admin:\n")[1]
            self.assertIn("    if: ${{ failure() }}\n", job)
            self.assertIn('pending.yml/dispatches" -f ref=main -f "inputs[failed_run]=$GITHUB_RUN_ID"', job)
            self.assertNotIn("id-token", job)
        # A failed last job fails the whole run and pauses releases, so it is reported too.
        self.assertIn("    needs: [request, publish, cut-next]\n", read("publish.yml").split("\n  tell-admin:\n")[1])
        text = read("pending.yml")
        self.assertIn("          FAILED_RUN: ${{ inputs.failed_run }}\n", text)
        self.assertIn("fetch-depth: 0", text)  # without the history, going back is not noticed

    def test_a_failed_version_gets_one_more_try_and_then_makes_room_for_the_waiting_one(self):
        stage_job = read("stage.yml").split("\n  stage:\n")[1].split("\n  wait-for-results:\n")[0]
        self.assertEqual(stage_job.count("./scripts/deploy_staging.sh\n") + stage_job.count("./scripts/deploy_staging.sh ||"), 2)
        # In the same job, so that no newer version is put on Staging in between.
        self.assertLess(stage_job.index("id: deploy\n"), stage_job.index("release_train.py put-back"))
        self.assertIn("always() && (steps.deploy.outcome == 'failure' || steps.deploy.outcome == 'cancelled')", stage_job)

    def test_the_cut_only_starts_staging_and_itself(self):
        text = read("cut.yml")
        self.assertIn("\n  schedule:\n", text)
        self.assertIn("release_train.py cut", text)
        self.assertIn("workflows/stage.yml/dispatches", text)
        self.assertIn("workflows/cut.yml/dispatches", text)
        self.assertNotIn("publish.yml/dispatches", text)
        self.assertIn("\n      now:\n", text)  # still accepted from a Publish run that started earlier
        self.assertIn("\n  push:\n    branches: [main]\n", text)  # a merge goes to Staging straight away
        self.assertIn("  cancel-in-progress: true", text)
        next_job = read("publish.yml").split("\n  cut-next:\n")[1]
        self.assertIn("    needs: publish\n", next_job)
        self.assertIn("workflows/cut.yml/dispatches", next_job)  # the end of a release cuts what was merged
        self.assertIn("release_train.py cut\n", text)
        self.assertNotIn("id-token", next_job)
        self.assertNotIn("id-token", text)
        self.assertNotIn("${{ secrets", text)

    def test_staging_takes_a_version_only_when_started_and_then_asks_for_approval(self):
        text = read("stage.yml")
        self.assertIn("\non:\n  workflow_dispatch:\n", text)
        self.assertNotIn("\n  push:\n", text)
        self.assertIn("release_train.py update-check", text)
        login_job, ask_job = text.split("  ask-for-approval:\n")
        login_job, wait_job = login_job.split("  wait-for-results:\n")
        gate_job, login_job = login_job.split("\n  stage:\n")
        # A refused update is cancelled, so it never counts as a commit that failed on Staging.
        self.assertIn("/cancel", gate_job)
        self.assertNotIn("id-token", gate_job)
        self.assertIn("    needs: may-update\n", login_job)
        self.assertIn("    needs: stage\n", wait_job)
        self.assertLess(wait_job.index("Start the Staging tester"), wait_job.index('release_changes.py --wait "$GITHUB_SHA" ||'))
        self.assertIn("workflows/stage-evidence.yml/dispatches", wait_job)
        self.assertNotIn("STAGING_CHECK_URL", wait_job)
        self.assertNotIn("id-token", wait_job)
        self.assertNotIn("publish.yml", wait_job)
        # An update must not queue behind the wait of the version that it replaces.
        self.assertNotIn("\nconcurrency:", text)
        self.assertIn("      group: staging #", login_job)
        self.assertIn("      cancel-in-progress: true\n", wait_job)
        self.assertIn("    needs: [stage, wait-for-results]\n", ask_job)
        self.assertIn("needs.stage.result == 'success' && needs.wait-for-results.result != 'cancelled'", ask_job)
        self.assertIn("publish.yml/dispatches", ask_job)
        self.assertIn("inputs[version]=$GITHUB_SHA", ask_job)
        self.assertNotIn("actions: write", login_job)
        self.assertNotIn("id-token", ask_job)

    def test_stage_evidence_only_runs_from_main_without_cloud_auth(self):
        text = read("stage-evidence.yml")
        self.assertIn("\non:\n  workflow_dispatch:\n", text)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn("STAGING_EVIDENCE_KEY", text)
        self.assertIn("scripts/stage_evidence.mjs", text)
        self.assertIn("git merge-base --is-ancestor", text)
        self.assertIn("--no-app-only", text)
        self.assertIn("npm ci --ignore-scripts", text)
        self.assertNotIn("npm install", text)
        self.assertNotIn("id-token", text)
        self.assertNotIn("publish.yml", text)

    def test_live_check_runs_after_publish_nightly_and_by_hand_without_secrets(self):
        text = read("live-check.yml")
        self.assertIn("\n  workflow_run:\n    workflows: [Publish]\n    types: [completed]\n", text)
        self.assertIn("\n  schedule:\n", text)
        self.assertIn("\n  workflow_dispatch:\n", text)
        self.assertIn("type: choice", text)
        self.assertIn("npm ci --ignore-scripts", text)
        self.assertNotIn("npm install", text)
        self.assertIn('if [ "$EVENT_NAME" = "schedule" ] || [ "$CHECK_MEDIA" = "true" ]; then', text)
        self.assertIn("scripts/live_check/check.js", text)
        self.assertNotIn("id-token", text)
        self.assertNotIn(": write", text)
        self.assertNotIn("${{ secrets", text)
        next_job = read("publish.yml").split("\n  cut-next:\n")[1]
        self.assertIn("workflows/live-check.yml/dispatches", next_job)

    def test_checkout_never_persists_credentials_and_sensitive_scripts_are_codeowned(self):
        for path in WORKFLOWS.glob("*.yml"):
            text = path.read_text(encoding="utf-8")
            if "actions/checkout@" in text:
                self.assertIn("persist-credentials: false", text, path.name)
            if path.name != "tests.yml":
                self.assertIn("\npermissions: {}\n", text, path.name)
        self.assertIn("github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'", read("credits.yml"))
        codeowners = (WORKFLOWS.parent / "CODEOWNERS").read_text(encoding="utf-8")
        self.assertIn("/scripts/stage_evidence.mjs", codeowners)
        self.assertIn("/scripts/live_check/", codeowners)
        from scripts.pending_work import ADMIN_PATHS
        self.assertIn("scripts/stage_evidence.mjs", ADMIN_PATHS)
        self.assertIn("scripts/live_check/", ADMIN_PATHS)

    def test_only_the_job_that_waits_for_the_owner_can_sign_in_to_production(self):
        text = read("publish.yml")
        self.assertIn("\non:\n  workflow_dispatch:\n", text)
        # Without the version at the end of the title, going back would not pause the cut.
        self.assertIn("\nrun-name: ${{ format('{0} · {1}', inputs.title || 'Publish', inputs.version) }}\n", text)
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
