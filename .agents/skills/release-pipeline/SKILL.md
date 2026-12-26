---
name: release-pipeline
description: >-
  Run parallel issue fixers, deploy combined PRs to Staging, validate multiplayer
  gameplay across all 8 Chilling with Chai games, surgically reject culprit PRs
  without blocking healthy PRs, and promote validated releases to Production.
  Use whenever the user asks to fix multiple issues in parallel, validate all games
  on Staging or Production, reject a Staging release/PR selectively, or promote a
  validated Staging build to Production.
---

# Chilling with Chai — Release Pipeline & All-Games Multiplayer Validation

Full specification: [`docs/RELEASE_PROCESS.md`](../../../docs/RELEASE_PROCESS.md).

## 1. Validate All Games (Multiplayer HTTP + Live SSE)
```bash
python3 scripts/release_pipeline.py validate --target staging --upload-receipt
python3 scripts/validate_gameplay.py --base-url https://chillinwithchai.fun
python3 scripts/validate_gameplay.py --local
python3 scripts/validate_gameplay.py --in-process
```

## 2. Run Multi-Agent Parallel Fix & Staging QA Workflow
Invoke `run_workflow` with `ScriptPath: "/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/workflows/fix_and_stage_workflow.py"` and `Args: {"max_parallel": 3, "deploy_staging": true, "auto_reject_suspects": true}` (or CLI `plan-fixes` / `prepare-worktrees`). Only selects from owner-prioritized issues (`P0`/`P1`/`prioritized`/`needs-rework`).

## 3. Combine PRs & Validate on Staging
```bash
python3 scripts/release_pipeline.py stage
```

## 4. Surgical Rejection (Tag & Notify ONLY Culprit PRs)
```bash
python3 scripts/release_pipeline.py diagnose --report /tmp/cwc-staging-val.json
python3 scripts/release_pipeline.py reject --prs 12,14 --reason "..." --report /tmp/cwc-staging-val.json --redeploy-staging
```

## 5. Promote Owner-Approved PRs to Production
Invoke `run_workflow` with `ScriptPath: "/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/workflows/promote_prod_workflow.py"` or run:
```bash
python3 scripts/release_pipeline.py promote --wait
```
