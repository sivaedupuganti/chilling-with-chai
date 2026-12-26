"""Antigravity parallel issue-fixer, Staging validator & self-healing workflow.

Run via `run_workflow(ScriptPath="/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/parallel_issue_fixer_workflow.py", Args={...})`.

Optional Args:
  max_parallel (int, default 3):        Maximum number of issues to fix simultaneously
  issues (str, default ""):             Optional comma-separated issue numbers (else auto-picks P0/P1/prioritized/needs-rework)
  deploy_staging (bool, True):          Combine all open healthy PRs onto Staging and run all-games multiplayer validation
  auto_reject_suspects (bool, True):    If Staging gameplay validation fails with clear culprit PR(s), surgically reject ONLY
                                        those culprit PR(s) and rebuild/re-validate Staging with the healthy remaining PRs
  repo (str):                           GitHub repo slug (default: sivaedupuganti/chilling-with-chai)
"""

import json
import subprocess

max_parallel = int(args.get("max_parallel", 3) or 3)
explicit_issues = str(args.get("issues", "") or "").strip()
deploy_staging = bool(args.get("deploy_staging", True))
auto_reject_suspects = bool(args.get("auto_reject_suspects", True))
repo = str(args.get("repo", "sivaedupuganti/chilling-with-chai") or "sivaedupuganti/chilling-with-chai")

phase("1. Discover Prioritized Issues")
plan_cmd = [
    "python3",
    "scripts/release_pipeline.py",
    "--repo",
    repo,
    "plan-fixes",
    "--max-parallel",
    str(max_parallel),
    "--json",
]
if explicit_issues:
    plan_cmd.extend(["--issues", explicit_issues])

plan_out = subprocess.check_output(plan_cmd, text=True)
plan = json.loads(plan_out or "{}")
issues = plan.get("issues") or []
log(f"Selected {len(issues)} issue(s) for parallel fixing: {[i['number'] for i in issues]}")

if not issues:
    print(json.dumps({"status": "idle", "message": "No prioritized open issues waiting to be fixed.", "openedPrs": []}, indent=2))
else:
    phase("2. Run Parallel Issue Fixers (Isolated Branch Clones)")

    fixer_schema = {
        "type": "object",
        "properties": {
            "issueNumber": {"type": "integer"},
            "status": {"type": "string", "enum": ["pr_opened", "blocked", "skipped"]},
            "prNumber": {"type": "integer"},
            "prUrl": {"type": "string"},
            "branch": {"type": "string"},
            "summary": {"type": "string"},
            "testsPassed": {"type": "boolean"},
        },
        "required": ["issueNumber", "status", "summary", "testsPassed"],
    }

    def build_fixer_agent(item):
        num = item["number"]
        branch = item["branch"]
        rework_note = (
            "IMPORTANT: This issue has the `needs-rework` label from a previous Staging rejection. "
            "Read ALL comments via `gh issue view` carefully and address every single point of feedback.\n"
            if item.get("needsRework")
            else ""
        )
        prompt = (
            f"Fix GitHub Issue #{num}: {item['title']}\n\n"
            f"Repository: {repo}\n"
            f"Target branch: `{branch}` (create cleanly from `origin/main`; if `origin/{branch}` exists from a rejected PR, use `{branch}-r2`)\n"
            f"{rework_note}\n"
            f"Procedure (you are in an isolated clone; never touch main directly):\n"
            f"1. Fetch full issue details & comments: `gh issue view {num} --repo {repo} --comments`.\n"
            f"2. Run `git fetch origin main` and `git checkout -B {branch} origin/main`.\n"
            f"3. Implement the smallest, cleanest fix for Issue #{num}. Add or update unit tests in `tests/`. Never commit runtime files (`data/*.json`, `.env`).\n"
            f"4. Gate 1 — Verify ALL checks pass before pushing:\n"
            f"   - `STAGING_URL=\"\" python3 -m unittest discover -s tests -q`\n"
            f"   - `python3 scripts/validate_gameplay.py --in-process`\n"
            f"5. Commit cleanly referencing `Fixes #{num}`.\n"
            f"6. Check PR-to-PR merge cleanliness against open `fix/issue-*` branches using `git merge-tree --write-tree origin/<other> HEAD`; if an adjacent-line collision occurs, relocate your added helper/CSS near its feature section while staying independent of `main`.\n"
            f"7. Push `origin <branch>` and open a draft PR via `gh pr create --draft --repo {repo} --base main --head <branch>` with `Fixes #{num}` in the body.\n"
            f"8. Return PR number, URL, branch, and concise summary via `finish`."
        )
        return agent(
            prompt=prompt,
            schema=fixer_schema,
            role=f"Fix Issue #{num}",
            workspace="branch",
        )

    fix_results = await with_budget(
        lambda: parallel(issues, build_fixer_agent),
        max_agents=max(len(issues) + 1, 2),
        max_seconds=1800,
    )
    for res in fix_results:
        log(f"Issue #{res['issueNumber']}: {res['status']} (PR #{res.get('prNumber', 0)}) — {res['summary']}")

    opened_prs = [r["prNumber"] for r in fix_results if r.get("status") == "pr_opened" and r.get("prNumber")]

    stage_summary = {
        "deployed": False,
        "validated": False,
        "diagnosis": None,
        "autoRejectedPrs": [],
        "revalidatedAfterReject": False,
    }
    if deploy_staging and opened_prs:
        phase("3. Combined Staging Deploy & Live All-Games Multiplayer Validation (Gate 2)")
        report_path = "/tmp/cwc-workflow-staging-validation.json"
        stage_proc = subprocess.run(
            [
                "python3",
                "scripts/release_pipeline.py",
                "--repo",
                repo,
                "stage",
                "--report",
                report_path,
            ],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log(stage_proc.stdout[-3000:] if stage_proc.stdout else "")
        stage_summary["deployed"] = True
        stage_summary["validated"] = stage_proc.returncode == 0

        if stage_proc.returncode != 0:
            phase("4. Self-Healing Blame Diagnosis & Surgical PR Rejection")
            diag_proc = subprocess.run(
                [
                    "python3",
                    "scripts/release_pipeline.py",
                    "--repo",
                    repo,
                    "diagnose",
                    "--report",
                    report_path,
                    "--json",
                ],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if diag_proc.returncode == 0 and diag_proc.stdout.strip():
                diag = json.loads(diag_proc.stdout)
                stage_summary["diagnosis"] = diag
                suspects = diag.get("suspectPrNumbers") or []
                unaffected = diag.get("likelyUnaffectedPrNumbers") or []
                # Auto-reject ONLY when attribution isolates clear suspect PR(s) (either a strict subset or a single PR batch)
                can_auto_reject = auto_reject_suspects and bool(suspects) and (
                    len(unaffected) > 0 or len(suspects) == 1
                )
                if can_auto_reject:
                    suspect_csv = ",".join(str(n) for n in suspects)
                    failed_areas = ", ".join(diag.get("failedAreas") or ["multiplayer validation"])
                    reason = f"Automated Staging Gate 2 multiplayer validation failed on: {failed_areas}."
                    rej_cmd = [
                        "python3",
                        "scripts/release_pipeline.py",
                        "--repo",
                        repo,
                        "reject",
                        "--prs",
                        suspect_csv,
                        "--report",
                        report_path,
                        "--reason",
                        reason,
                    ]
                    if unaffected:
                        rej_cmd.append("--redeploy-staging")
                    rej_proc = subprocess.run(rej_cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                    log(rej_proc.stdout[-3000:] if rej_proc.stdout else "")
                    stage_summary["autoRejectedPrs"] = suspects
                    if unaffected and rej_proc.returncode == 0:
                        stage_summary["validated"] = True
                        stage_summary["revalidatedAfterReject"] = True

    print(
        json.dumps(
            {
                "status": "validated"
                if stage_summary["validated"]
                else ("staged_with_failures" if stage_summary["deployed"] else "prs_opened"),
                "fixResults": fix_results,
                "openedPrs": opened_prs,
                "staging": stage_summary,
            },
            indent=2,
        )
    )
