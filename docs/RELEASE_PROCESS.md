# Chilling with Chai — Release Process & Multiplayer Validation Gate

This document defines the end-to-end release lifecycle for **Chilling with Chai**: running multiple issue fixers in parallel, combining their PRs on isolated Staging, running the mandatory all-games multiplayer gameplay validation gate, surgically rejecting only faulty PRs when needed, and promoting verified changes to Production with zero downtime.

---

## Architecture Overview

```mermaid
flowchart LR
    Triage["1. Triage Issues<br/>/admin#releases<br/>(P0 / P1 / prioritized / needs-rework)"]
    Fix["2. Parallel Issue Fixers<br/>Isolated worktrees / branch clones<br/>fix/issue-N -> PR #A, #B, #C"]
    Stage["3. Combined Staging Deploy<br/>deploy_staging.sh --all-open-prs<br/>Excludes release-rejected PRs"]
    Val["4. All-Games Multiplayer Gate<br/>scripts/validate_gameplay.py<br/>All 8 games + live SSE + privacy"]
    Decision{"All 8 games<br/>PASS & Admin<br/>Approves?"}
    Reject["5a. Surgical Release Rejection<br/>Tag & notify ONLY culprit PR(s)<br/>Re-queue ONLY their issues<br/>Good PRs stay untouched"]
    Redeploy["Rebuild Staging<br/>with remaining healthy PRs"]
    Prod["5b. Blue/Green Prod Rollout<br/>Merge approved PRs -> main<br/>Stage Green -> Validate Green<br/>100% cutover (2s Blue rollback)"]

    Triage --> Fix --> Stage --> Val --> Decision
    Decision -- "No (Fail / Rework)" --> Reject --> Redeploy --> Val
    Decision -- "Yes (Validated)" --> Prod
```

---

## Stage 1 — Triage & Prioritization

1. Players submit bugs or ideas via **Help Me Improve** (creates/upvotes GitHub Issues).
2. The owner reviews open issues in **Production Release Manager (`/admin#releases`)** and assigns a priority label (`P0`, `P1`, or `prioritized`). Previously rejected PRs automatically re-queue their linked issue with `needs-rework` + `prioritized` at the top of the queue.

---

## Stage 2 — Parallel Issue Fixers

### Autonomous Parallel Agents (Antigravity `run_workflow`)
Run [`scripts/parallel_issue_fixer_workflow.py`](../scripts/parallel_issue_fixer_workflow.py) with `run_workflow`:
- Selects up to `max_parallel` prioritized open issues without an active PR (`scripts/release_pipeline.py plan-fixes`).
- Fans out in parallel (`parallel(...)`), giving each fixer agent an isolated `workspace="branch"` clone created cleanly from `origin/main`.
- Each fixer implements on `fix/issue-<N>`, runs unit tests + `scripts/validate_gameplay.py --in-process`, pushes its branch, and opens an independent PR (`Fixes #<N>`).

### CLI Worktrees
```bash
python3 scripts/release_pipeline.py plan-fixes --max-parallel 3
python3 scripts/release_pipeline.py prepare-worktrees --max-parallel 3
python3 scripts/release_pipeline.py cleanup-worktrees
```

---

## Stage 3 — Combined Staging Deploy

```bash
python3 scripts/release_pipeline.py stage
# Or directly:
./scripts/deploy_staging.sh --all-open-prs
./scripts/deploy_staging.sh --prs 11,12,13
```

- Automatically excludes PRs labeled `release-rejected` or `do-not-stage`.
- Skips any PR with a merge conflict without blocking healthy PRs.
- Runs unit tests on the combined tree before deploying to `great-minds-staging`.

---

## Stage 4 — Mandatory All-Games Multiplayer Gameplay Validation Gate

Every Staging deploy (and every Production Green build before cutover) runs **[`scripts/validate_gameplay.py`](../scripts/validate_gameplay.py)** across all 8 published games (`great-minds`, `starshot`, `melody-movie-maestro`, `trivia-showdown` Solo Sprint + Team Blitz, `flag-quest`, `quick-bluff`, `english-codenames`, `telugu-codenames`, plus `bubble-hop` whenever published) over real HTTP + concurrent SSE streams, then uploads `staging_validation.json` to Staging's GCS bucket so `/admin#releases` shows a live status badge.

```bash
python3 scripts/release_pipeline.py validate --target staging --upload-receipt
python3 scripts/validate_gameplay.py --local
python3 scripts/validate_gameplay.py --in-process
```

---

## Stage 5a — Per-PR Rejection & Rollback (Other PRs Continue into Next Staging Rollout)

Approval and rejection are **per-PR**, never all-or-nothing. When specific PR(s) fail validation or owner review, **ONLY those selected PR(s)** are tagged, notified, closed, and rolled back from Staging. All other healthy PRs stay untouched and are automatically included in the next Staging rollout:

```bash
# Attribute failed checks to suspect PRs by changed-file overlap
python3 scripts/release_pipeline.py diagnose --report /tmp/cwc-staging-val.json

# Reject & roll back ONLY selected PR(s) and rebuild/re-validate Staging with remaining healthy PRs
python3 scripts/release_pipeline.py reject \
  --prs 12,14 \
  --reason "Staging multiplayer validation failed on Codenames" \
  --report /tmp/cwc-staging-val.json \
  --redeploy-staging
```

Also available directly in Production `/admin#releases` per PR row (**Mark Publish** / **Hold** / **Reject**) or in batch via **Reject PRs…**. Whenever selected PR(s) are rejected in `/admin#releases`, `scripts/release_pipeline.py status` sets `stagingNeedsSync: true` (`removedFromStaging: [...]`) so the next hourly `:00` cycle automatically rolls them back out of Staging and re-validates only the remaining healthy PRs.

---

## Stage 5b — Validated Production Rollout (Zero-Downtime Blue/Green)

```bash
python3 scripts/release_pipeline.py promote
python3 scripts/release_pipeline.py promote --wait
```

Verifies Staging's `gameplayValidation` passed (not stale), merges only approved non-rejected PRs to `main`, builds & tests in an isolated temp worktree off `origin/main` (`deploy_blue_green.sh --from-origin-main`), stages Production **Green** at 0% traffic, runs `scripts/validate_gameplay.py` against Green (Gate 3), flips 100% traffic to Green (keeping Blue tagged at 0% for ~2s rollback), runs post-cutover health + catalog verification with automatic rollback to Blue on failure (Gate 4), clears promoted PRs from `promotion_approval.json`, and refreshes Staging if remaining unapproved open PRs exist.

---

## Scheduled Antigravity Automations (Hourly Staggered Cadence)

Two staggered hourly automations run the pipeline continuously without ever touching your local checkout:

1. **`Hourly Parallel Issue Fixer & Staging Validator` (`hourly-parallel-issue-fixer`)** — top of every hour (`CRON_TZ=America/Los_Angeles 0 * * * *`):
   - Runs a fast 1-second check (`scripts/release_pipeline.py status --json`). If 0 prioritized issues are waiting and Staging is already validated/in-sync, exits immediately.
   - Otherwise runs [parallel_issue_fixer_workflow.py](../scripts/parallel_issue_fixer_workflow.py) (`max_parallel=3`, isolated `workspace="branch"` clones), deploys combined healthy PRs to Staging, runs Gate 2 (`validate_gameplay.py` across all 8 games), and self-heals on failure by surgically rejecting ONLY culprit PR(s) (with a 2-attempt `needs-human` circuit breaker) while re-validating healthy PRs.
2. **`Hourly Validated Blue/Green Prod Promoter` (`hourly-prod-blue-green-promoter`)** — half past every hour (`CRON_TZ=America/Los_Angeles 30 * * * *`):
   - Checks `https://chillinwithchai.fun/api/health`. If `promotionPending` is `false` (no owner-approved PRs in `/admin#releases`), exits immediately.
   - Otherwise runs `python3 scripts/release_pipeline.py promote --wait` enforcing Gate 2 (Staging receipt), Gate 3 (isolated Green 8-game validation), and Gate 4 (post-cutover auto-rollback watchdog).

