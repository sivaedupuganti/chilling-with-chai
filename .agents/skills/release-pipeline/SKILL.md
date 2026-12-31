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
- **Review somebody's PR:** `.agents/agents/second-reviewer.md`
- **Check and merge (teams with write access):** `plan-checks`, then `.agents/agents/goal-validator.md`
- **Staging takes one locked release at a time,** cut at the end of each release, or when nothing waits for Admin and 3 PRs change the app, or one has waited 4 hours. Production takes it after Admin approves. Read the **Deploy Staging** and **Publish** runs under Actions. Only Admin asks for an **Update release**.
- **Staging fails:** find the PR that caused it among the merges since the last good run, then fix or revert it. The workflow tries a failed version once more by itself. If a game failed without a cause in the code, file an issue for the flaky check.
- **Only Admin approves a release.** If you are asked to publish, send Admin the link to the waiting Publish run.
