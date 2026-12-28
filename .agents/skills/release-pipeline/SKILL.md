---
name: release-pipeline
description: >-
  How changes to Chilling with Chai reach Staging and Production, and the commands for claims and
  PRs. Use when picking up issues, opening, checking or merging PRs, when Staging or a release
  fails, or when somebody asks to publish or go back to an older version.
---

# Releases

The rules are in [`docs/RELEASE_PROCESS.md`](../../../docs/RELEASE_PROCESS.md). Set `CWC_TEAM`, or pass `--team` before the command.

- **Pick up work:** `python3 scripts/release_pipeline.py plan-fixes`, then `claim --issues N`. Entries with a PR number need a fix pushed to that PR.
- **Open a PR:** `python3 scripts/release_pipeline.py open-pr --head fix/issue-N --title "..." --body-file pr.md`
- **Check a PR of another team:** `plan-checks`, then `.agents/agents/goal-validator.md`
- **Report a run:** `python3 scripts/release_pipeline.py report-run --agent <id> --result ok|idle|problem --note "..."`
- **Staging and Production deploy by themselves.** There is no command for it. Read the **Deploy Staging** and **Publish** runs under Actions.
- **Staging fails:** find the PR that caused it among the merges since the last good run, then fix or revert it. If a game fails without a cause in the code, re-run the workflow once and file an issue for the flaky check.
- **Only Admin approves a release.** If you are asked to publish, send Admin the link to the waiting Publish run.
