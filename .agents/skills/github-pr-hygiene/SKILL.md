---
name: github-pr-hygiene
description: >-
  GitHub issue filtering, claims, label contracts, conflict-free independent branching, and
  PR-to-PR merge-tree compatibility checks for Chilling with Chai. Use when triaging
  prioritized issues, creating independent fix PRs, or handling PRs that were sent back.
---

# GitHub Issue & PR Hygiene

Repository: `sivaedupuganti/chilling-with-chai`.

## Owner Priority & Lifecycle Labels

| Label | Meaning | Agent Action |
| :--- | :--- | :--- |
| `P0`, `urgent` | Critical owner-selected issue | Highest fix priority (after `needs-rework`) |
| `P1`, `priority:high` | High-priority owner-selected issue | Picked ahead of plain `prioritized` |
| `prioritized` | Confirmed by owner in `/admin#releases` | Eligible for automated fixing |
| `needs-rework` | Sent back (issue or PR) | Top priority — **read ALL comments** via `gh issue view --comments` before coding |
| `needs-human` | Sent back twice | **NEVER** auto-fix; skip until owner removes label |
| `claimed:<team or login>` | Someone holds this issue | Work on it only if it is your claim |
| `paused` | The holder will come back to it | Leave it alone unless it is your claim |

**Hard rule:** NEVER pick up an unlabeled or plain `bug`/`enhancement` issue. Only work on issues explicitly selected by the owner (`P0`, `P1`, `urgent`, `priority:high`, `prioritized`, or `needs-rework`).

## Claims
Teams: `masala`, `ginger`, `cardamom`, or a contributor's GitHub login, with a team name of their choice in `CWC_TEAM_NAME`. Claims without a PR expire after 6 hours. Set `CWC_TEAM` or pass `--team` before the command.

```bash
python3 scripts/release_pipeline.py --team <team> plan-fixes
python3 scripts/release_pipeline.py --team <team> claim --issues 12 --branch fix/issue-12 --files "public/codenames.js"
python3 scripts/release_pipeline.py --team <team> pause --issues 12          # keep it, come back later
python3 scripts/release_pipeline.py --team <team> resume --issues 12
python3 scripts/release_pipeline.py --team <team> release-claim --issues 12  # the work is dropped
```

- Claim before you start. A person's claim beats a team's. A claim without a PR expires after 6 hours.
- Every PR must link at least one issue, and its opener must hold the claim on every linked issue.
- A PR may fix up to 3 related issues, each with its own `Fixes #<N>`.
- Never use `--as-admin` on your own. It is only for something Admin asked for.

## Independent Branch & PR-to-PR Conflict Check
1. Always branch cleanly from `origin/main` (`fix/issue-<N>`, or `fix/issue-<N>-r2` if a prior rejected branch exists remotely — never stack PRs on each other and never force-push).
2. Before pushing, verify clean mergeability against every other open healthy `fix/issue-*` branch:
   ```bash
   git merge-tree --write-tree origin/<other-branch> HEAD
   ```
   If non-zero (e.g., two PRs appended helpers/CSS at the exact same EOF line), relocate your new helper/CSS near its own feature section while keeping your branch independent of `main`, re-run tests, and re-verify `git merge-tree` exits `0`.
3. Open a PR with `release_pipeline.py --team <team> open-pr` (never `gh pr create`), ready for review (drafts are not merged), with `Fixes #<N>` for each issue and a concise 1–2 sentence plain-English summary of the user-facing change (plus how any `needs-rework` feedback was addressed). Never merge your own PR.
