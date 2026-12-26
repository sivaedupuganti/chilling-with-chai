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

## 2. Run Multiple Issue Fixers in Parallel
Invoke `run_workflow` with `ScriptPath: "/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/parallel_issue_fixer_workflow.py"` and `Args: {"max_parallel": 3, "deploy_staging": true}` (or CLI `plan-fixes` / `prepare-worktrees`).

## 3. Combine PRs & Validate on Staging
```bash
python3 scripts/release_pipeline.py stage
```

## 4. Surgical Rejection (Tag & Notify ONLY Culprit PRs)
```bash
python3 scripts/release_pipeline.py diagnose --report /tmp/cwc-staging-val.json
python3 scripts/release_pipeline.py reject --prs 12,14 --reason "..." --report /tmp/cwc-staging-val.json --redeploy-staging
```

## 5. Promote Validated Release to Production
```bash
python3 scripts/release_pipeline.py promote
```
