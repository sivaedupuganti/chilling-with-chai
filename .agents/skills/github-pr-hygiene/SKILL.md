---
name: github-pr-hygiene
description: >-
  GitHub issue filtering, label contracts, conflict-free independent branching, and
  PR-to-PR merge-tree compatibility checks for Chilling with Chai. Use when triaging
  prioritized issues, creating independent fix PRs, or handling Staging rejections.
---

# GitHub Issue & PR Hygiene

Repository: `sivaedupuganti/chilling-with-chai`.

## Owner Priority & Lifecycle Labels

| Label | Meaning | Agent Action |
| :--- | :--- | :--- |
| `P0`, `urgent` | Critical owner-selected issue | Highest fix priority (after `needs-rework`) |
| `P1`, `priority:high` | High-priority owner-selected issue | Picked ahead of plain `prioritized` |
| `prioritized` | Confirmed by owner in `/admin#releases` | Eligible for automated fixing |
| `needs-rework` | Previous PR rejected on Staging | Top priority — **read ALL comments** via `gh issue view --comments` before coding |
| `release-rejected` | Excluded from Staging & Prod | Automatically skipped by `deploy_staging.sh` and `promote` |
| `do-not-stage` | Held out of Staging previews | Automatically skipped by `deploy_staging.sh` |
| `needs-human` | Circuit breaker (2+ failed reworks) | **NEVER** auto-fix; skip until owner removes label |

**Hard rule:** NEVER pick up an unlabeled or plain `bug`/`enhancement` issue. Only work on issues explicitly selected by the owner (`P0`, `P1`, `urgent`, `priority:high`, `prioritized`, or `needs-rework`).

## Independent Branch & PR-to-PR Conflict Check
1. Always branch cleanly from `origin/main` (`fix/issue-<N>`, or `fix/issue-<N>-r2` if a prior rejected branch exists remotely — never stack PRs on each other and never force-push).
2. Before pushing, verify clean mergeability against every other open healthy `fix/issue-*` branch:
   ```bash
   git merge-tree --write-tree origin/<other-branch> HEAD
   ```
   If non-zero (e.g., two PRs appended helpers/CSS at the exact same EOF line), relocate your new helper/CSS near its own feature section while keeping your branch independent of `main`, re-run tests, and re-verify `git merge-tree` exits `0`.
3. Open a draft PR targeting `main` with `Fixes #<N>` in the body and a concise 1–2 sentence plain-English summary of the user-facing change (plus how any `needs-rework` feedback was addressed). Never merge directly into `main`.
