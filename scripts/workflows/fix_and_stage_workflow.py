"""Multi-agent Antigravity workflow: Triage -> Parallel Fix & Peer Review -> Staging QA -> Self-Heal.

Run via `run_workflow(ScriptPath="/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/workflows/fix_and_stage_workflow.py", Args={...})`.

Manual Steps Respected:
  - Manual Step 1 (Issue Prioritization): Owner selects issues in /admin#releases (P0/P1/prioritized).
    `issue-triager` ONLY chooses up to `max_parallel` (default 3) amongst those owner-prioritized issues.
  - Manual Step 2 (Staging Validation & Per-PR Sign-Off): Owner playtests Staging and per-PR clicks
    Mark Publish or Reject in /admin#releases. This workflow never merges into main or touches Production.

Optional Args:
  max_parallel (int, default 3):       Max owner-prioritized issues to fix concurrently
  issues (str, default ""):            Optional explicit comma-separated issue numbers
  deploy_staging (bool, True):         Deploy combined healthy PRs to Staging & run Gate 2 (8 games)
  auto_reject_suspects (bool, True):   Invoke failure-triager on Gate 2 failure to roll back ONLY culprit PR(s)
  repo (str):                          GitHub repo slug (default: sivaedupuganti/chilling-with-chai)
"""

import json
import subprocess
from pathlib import Path

max_parallel = int(args.get("max_parallel", 3) or 3)
explicit_issues = str(args.get("issues", "") or "").strip()
deploy_staging = bool(args.get("deploy_staging", True))
auto_reject_suspects = bool(args.get("auto_reject_suspects", True))
repo = str(args.get("repo", "sivaedupuganti/chilling-with-chai") or "sivaedupuganti/chilling-with-chai")
report_path = "/tmp/cwc-workflow-staging-validation.json"


def load_agent_persona(name: str) -> str:
    """Load specialist agent instructions from .agents/agents/<name>.md (strip YAML frontmatter)."""
    p = Path(".agents/agents") / f"{name}.md"
    text = p.read_text(encoding="utf-8")
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


phase("0. Check Queue & Staging Sync Status")
status_out = subprocess.check_output(
    ["python3", "scripts/release_pipeline.py", "--repo", repo, "status", "--max-parallel", "10", "--json"],
    text=True,
)
status = json.loads(status_out or "{}")
candidate_issues = status.get("readyIssues") or []
if explicit_issues:
    wanted = {int(x.strip().lstrip("#")) for x in explicit_issues.replace(" ", ",").split(",") if x.strip().lstrip("#").isdigit()}
    plan_out = subprocess.check_output(
        ["python3", "scripts/release_pipeline.py", "--repo", repo, "plan-fixes", "--issues", explicit_issues, "--json"],
        text=True,
    )
    candidate_issues = (json.loads(plan_out or "{}").get("issues") or [])
    candidate_issues = [i for i in candidate_issues if int(i["number"]) in wanted]

staging_needs_sync = bool(status.get("stagingNeedsSync"))
removed_from_staging = status.get("removedFromStaging") or []
log(
    f"Prioritized candidates={len(candidate_issues)} {[i['number'] for i in candidate_issues]}, "
    f"stagingNeedsSync={staging_needs_sync}, removedFromStaging={removed_from_staging}"
)

if not candidate_issues and not staging_needs_sync:
    print(
        json.dumps(
            {
                "status": "idle",
                "message": "No owner-prioritized issues waiting and Staging is already synced & validated.",
                "openedPrs": [],
            },
            indent=2,
        )
    )
else:
    selected_issues = []
    fix_results = []
    opened_prs = []
    any_frontend_changed = False

    if candidate_issues:
        phase("1. Conflict-Aware Triage (issue-triager)")
        triage_schema = {
            "type": "object",
            "properties": {
                "selected": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "number": {"type": "integer"},
                            "title": {"type": "string"},
                            "branch": {"type": "string"},
                            "needsRework": {"type": "boolean"},
                            "predictedFiles": {"type": "array", "items": {"type": "string"}},
                            "risk": {"type": "string", "enum": ["low", "medium", "high"]},
                            "conflictAvoidanceNote": {"type": "string"},
                        },
                        "required": ["number", "title", "branch", "predictedFiles", "risk"],
                    },
                },
                "deferred": {"type": "array", "items": {"type": "integer"}},
                "rationale": {"type": "string"},
            },
            "required": ["selected", "rationale"],
        }

        triager_prompt = (
            f"{load_agent_persona('issue-triager')}\n\n"
            f"Owner-prioritized candidate issues (strictly choose ONLY from this list, up to {max_parallel}):\n"
            f"{json.dumps(candidate_issues, indent=2)}\n\n"
            f"Currently open healthy PRs on Staging: {status.get('stageablePrNumbers') or []}.\n"
            f"Inspect each candidate's full description/comments via `gh issue view`, predict touched files, "
            f"select up to {max_parallel} highest-priority conflict-free issues, and return the selection via `finish`."
        )
        triage_res = await agent(
            prompt=triager_prompt,
            schema=triage_schema,
            role="Issue Triager",
            model="flash",
        )
        # Safety clamp: strictly intersect with owner-prioritized candidates and cap at max_parallel
        allowed_by_num = {int(c["number"]): c for c in candidate_issues}
        for item in triage_res.get("selected") or []:
            num = int(item.get("number") or 0)
            if num in allowed_by_num and len(selected_issues) < max_parallel:
                merged_item = {**allowed_by_num[num], **item}
                selected_issues.append(merged_item)
        log(f"Triager selected {[i['number'] for i in selected_issues]}: {triage_res.get('rationale', '')}")

    if selected_issues:
        phase("2. Parallel Issue Fix + Peer Review (issue-fixer <-> pr-reviewer)")

        turn1_schema = {
            "type": "object",
            "properties": {
                "issueNumber": {"type": "integer"},
                "status": {"type": "string", "enum": ["ready_for_review", "blocked", "skipped"]},
                "branch": {"type": "string"},
                "filesChanged": {"type": "array", "items": {"type": "string"}},
                "gate1Passed": {"type": "boolean"},
                "diffSummary": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["issueNumber", "status", "gate1Passed", "summary"],
        }

        review_schema = {
            "type": "object",
            "properties": {
                "approved": {"type": "boolean"},
                "mustFix": {"type": "array", "items": {"type": "string"}},
                "notes": {"type": "string"},
            },
            "required": ["approved", "mustFix", "notes"],
        }

        turn2_schema = {
            "type": "object",
            "properties": {
                "issueNumber": {"type": "integer"},
                "status": {"type": "string", "enum": ["pr_opened", "blocked", "skipped"]},
                "prNumber": {"type": "integer"},
                "prUrl": {"type": "string"},
                "branch": {"type": "string"},
                "filesChanged": {"type": "array", "items": {"type": "string"}},
                "testsPassed": {"type": "boolean"},
                "summary": {"type": "string"},
            },
            "required": ["issueNumber", "status", "testsPassed", "summary"],
        }

        fixer_persona = load_agent_persona("issue-fixer")
        reviewer_persona = load_agent_persona("pr-reviewer")

        async def fix_and_review_one(item):
            num = int(item["number"])
            branch = item.get("branch") or f"fix/issue-{num}"
            conflict_note = item.get("conflictAvoidanceNote") or ""
            rework_note = (
                "IMPORTANT: This issue has `needs-rework` from a prior Staging rejection. "
                "Address EVERY comment from the owner.\n"
                if item.get("needsRework")
                else ""
            )

            fixer = agent(
                prompt=fixer_persona,
                role=f"Fixer #{num}",
                workspace="branch",
            )
            try:
                t1_prompt = (
                    f"Turn 1 — Implement & Verify Locally (DO NOT open the PR yet; stop after committing cleanly locally).\n\n"
                    f"Issue #{num}: {item['title']}\n"
                    f"Repository: {repo}\n"
                    f"Target branch: `{branch}`\n"
                    f"Predicted files: {item.get('predictedFiles') or []}\n"
                    + (f"Conflict avoidance guidance: {conflict_note}\n" if conflict_note else "")
                    + rework_note
                    + "\nSteps:\n"
                    + f"1. Read full issue & comments (`gh issue view {num} --repo {repo} --comments`).\n"
                    + f"2. `git fetch origin main` and create `{branch}` cleanly off `origin/main` (use `{branch}-r2` if remote branch exists from a rejected PR).\n"
                    + "3. Implement minimal clean fix + unit tests.\n"
                    + "4. Pass Gate 1: `STAGING_URL=\"\" python3 -m unittest discover -s tests -q`, `python3 scripts/validate_gameplay.py --in-process`, and `git merge-tree --write-tree origin/<other-open-fix-branch> HEAD`.\n"
                    + f"5. Commit locally (`Fixes #{num}`) and return `filesChanged` + concise `diffSummary` (including `git diff --stat origin/main...HEAD` and key logic changes) via `finish`."
                )
                t1 = await fixer(t1_prompt, turn1_schema)
                if t1.get("status") != "ready_for_review" or not t1.get("gate1Passed"):
                    return {
                        "issueNumber": num,
                        "status": t1.get("status", "blocked"),
                        "prNumber": 0,
                        "prUrl": "",
                        "branch": t1.get("branch", branch),
                        "filesChanged": t1.get("filesChanged") or [],
                        "testsPassed": False,
                        "summary": t1.get("summary", "Blocked in Turn 1"),
                    }

                review_prompt = (
                    f"{reviewer_persona}\n\n"
                    f"Audit Turn 1 fix for Issue #{num}: {item['title']}\n"
                    f"Branch: {t1.get('branch', branch)}\n"
                    f"Files changed: {t1.get('filesChanged') or []}\n"
                    f"Fixer summary: {t1.get('summary', '')}\n"
                    f"Diff summary:\n{t1.get('diffSummary', '')}\n\n"
                    f"Check `gh issue view {num} --repo {repo} --comments` against the diff summary for completeness, "
                    f"SSE privacy invariants, zero dependencies, dark/light CSS safety, and test coverage. Return verdict via `finish`."
                )
                review = await agent(
                    prompt=review_prompt,
                    schema=review_schema,
                    role=f"Reviewer #{num}",
                    model="flash",
                )

                if review.get("approved"):
                    t2_prompt = (
                        f"Turn 2 — Peer review APPROVED ({review.get('notes', 'ok')}).\n"
                        f"Push branch `{t1.get('branch', branch)}` to `origin` and open a draft PR via "
                        f"`gh pr create --draft --repo {repo} --base main --head {t1.get('branch', branch)}` "
                        f"with `Fixes #{num}` in the body. Return PR number, URL, and summary via `finish`."
                    )
                else:
                    must_fix_lines = "\n".join(f"- {m}" for m in (review.get("mustFix") or []))
                    t2_prompt = (
                        f"Turn 2 — Peer review requested fixes before opening the PR:\n{must_fix_lines}\n"
                        f"Notes: {review.get('notes', '')}\n\n"
                        f"Apply every requested fix, re-run Gate 1 (`unittest` + `validate_gameplay.py --in-process` + `git merge-tree`), "
                        f"commit, push `{t1.get('branch', branch)}` to `origin`, and open the draft PR (`Fixes #{num}`). "
                        f"Return PR number, URL, and summary via `finish`."
                    )
                return await fixer(t2_prompt, turn2_schema)
            finally:
                del fixer

        fix_results = await with_budget(
            lambda: parallel(selected_issues, fix_and_review_one),
            max_agents=max(len(selected_issues) * 2 + 2, 4),
            max_seconds=2400,
        )
        for res in fix_results:
            log(f"Issue #{res['issueNumber']}: {res['status']} (PR #{res.get('prNumber', 0)}) — {res['summary']}")
            if res.get("status") == "pr_opened" and res.get("prNumber"):
                opened_prs.append(int(res["prNumber"]))
            for fpath in res.get("filesChanged") or []:
                if str(fpath).startswith("public/"):
                    any_frontend_changed = True

    qa_res = None
    triage_fail_res = None
    should_stage = deploy_staging and (bool(opened_prs) or staging_needs_sync)

    if should_stage:
        phase("3. Combined Staging Deploy & Gate 2 Validation (staging-qa-validator)")
        qa_schema = {
            "type": "object",
            "properties": {
                "deployed": {"type": "boolean"},
                "gameplayOk": {"type": "boolean"},
                "browserOk": {"type": "boolean"},
                "stagedPrNumbers": {"type": "array", "items": {"type": "integer"}},
                "failedGames": {"type": "array", "items": {"type": "string"}},
                "reportPath": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["deployed", "gameplayOk", "summary"],
        }
        qa_prompt = (
            f"{load_agent_persona('staging-qa-validator')}\n\n"
            f"Repository: {repo}\n"
            f"Newly opened PRs this run: {opened_prs}\n"
            f"Rejected PRs being rolled back from Staging: {removed_from_staging}\n"
            f"Frontend files changed: {any_frontend_changed}\n"
            f"Validation report output path: `{report_path}`\n\n"
            f"Run `python3 scripts/release_pipeline.py --repo {repo} stage --report {report_path}` "
            f"(using `BypassSandbox: true`). "
            + (
                "Because frontend files changed, if Gate 2 passes, also run a quick Staging visual/console smoke check via the `browser` subagent. "
                if any_frontend_changed
                else "No frontend files changed; browser visual check can be skipped (`browserOk: true`). "
            )
            + "Return the structured JSON result via `finish`."
        )
        qa_res = await agent(
            prompt=qa_prompt,
            schema=qa_schema,
            role="Staging QA Validator",
            model="flash",
        )
        log(f"Staging QA: gameplayOk={qa_res.get('gameplayOk')}, failedGames={qa_res.get('failedGames') or []} — {qa_res.get('summary')}")

        if auto_reject_suspects and qa_res.get("deployed") and not qa_res.get("gameplayOk"):
            phase("4. Self-Healing Failure Triage & Per-PR Rollback (failure-triager)")
            ft_schema = {
                "type": "object",
                "properties": {
                    "culpritPrs": {"type": "array", "items": {"type": "integer"}},
                    "healthyPrs": {"type": "array", "items": {"type": "integer"}},
                    "revalidated": {"type": "boolean"},
                    "summary": {"type": "string"},
                },
                "required": ["culpritPrs", "healthyPrs", "revalidated", "summary"],
            }
            ft_prompt = (
                f"{load_agent_persona('failure-triager')}\n\n"
                f"Repository: {repo}\n"
                f"Failed Gate 2 report path: `{qa_res.get('reportPath') or report_path}`\n"
                f"Failed games: {qa_res.get('failedGames') or []}\n"
                f"Staged PRs: {qa_res.get('stagedPrNumbers') or []}\n\n"
                f"Diagnose & bisect if needed, surgically reject & roll back ONLY the proven culprit PR(s) "
                f"via `python3 scripts/release_pipeline.py --repo {repo} reject --prs <culprits> --report {report_path} --reason \"...\" --redeploy-staging`, "
                f"leaving healthy PRs untouched in the rebuilt Staging rollout. Return structured JSON via `finish`."
            )
            triage_fail_res = await agent(
                prompt=ft_prompt,
                schema=ft_schema,
                role="Failure Triager",
            )
            log(f"Failure Triager: culprits={triage_fail_res.get('culpritPrs')}, revalidated={triage_fail_res.get('revalidated')}")

    final_validated = bool(
        (qa_res and qa_res.get("gameplayOk"))
        or (triage_fail_res and triage_fail_res.get("revalidated"))
    )
    print(
        json.dumps(
            {
                "status": "validated_awaiting_owner_staging_review"
                if final_validated
                else ("staging_failed_needs_review" if should_stage else "prs_opened"),
                "selectedIssues": [i["number"] for i in selected_issues],
                "fixResults": fix_results,
                "openedPrs": opened_prs,
                "stagingQa": qa_res,
                "failureTriage": triage_fail_res,
            },
            indent=2,
        )
    )
