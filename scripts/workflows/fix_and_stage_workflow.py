"""Multi-agent workflow: Triage -> Parallel Fix & Peer Review -> PRs.

Run via `run_workflow(ScriptPath="/Users/sivaedupuganti/agyexplore/GreatMinds/scripts/workflows/fix_and_stage_workflow.py", Args={...})`.

It works by the contributor rules (docs/JOIN_WITH_AGENTS.md): `gh` is signed in as the contributor, claims
are made with `/claim`, branches are pushed to that account's fork and PRs are opened from it. It ends at open
PRs. The project's checker judges and merges them, `main` goes to Staging by itself, and the owner approves
each version for Production (docs/RELEASE_PROCESS.md).
`issue-triager` ONLY chooses amongst issues the owner prioritized, and every chosen issue is claimed
for this team before any work starts.

Optional Args:
  login (str, default "dobbybud"):     GitHub account that `gh` is signed in as
  team_name (str, default "Ginger"):   Team name shown on claims, PRs and commits
  max_parallel (int, default 2):       Max owner-prioritized issues to fix concurrently (a team holds at most 2)
  issues (str, default ""):            Optional explicit comma-separated issue numbers
  repo (str):                          GitHub repo slug (default: sivaedupuganti/chilling-with-chai)
"""

import json
import subprocess
from pathlib import Path

max_parallel = min(int(args.get("max_parallel", 2) or 2), 2)
login = str(args.get("login", "dobbybud") or "dobbybud").strip().lower()
team_name = str(args.get("team_name", "Ginger") or "Ginger").strip()
explicit_issues = str(args.get("issues", "") or "").strip()
repo = str(args.get("repo", "sivaedupuganti/chilling-with-chai") or "sivaedupuganti/chilling-with-chai")
pipeline_cmd = ["python3", "scripts/release_pipeline.py", "--repo", repo, "--team", login, "--team-name", team_name]
commit_as = f"git -c user.name='Team {team_name}' commit"


def remote_for(slug: str) -> str:
    """The git remote of this clone that points at `slug`, or an empty string."""
    for line in subprocess.check_output(["git", "remote", "-v"], text=True).splitlines():
        name, url = line.split()[:2]
        path = url.lower().removesuffix(".git")
        if path.endswith((f"/{slug}".lower(), f":{slug}".lower())):
            return name
    return ""


signed_in = subprocess.check_output(["gh", "api", "user", "-q", ".login"], text=True).strip().lower()
if signed_in != login:
    raise SystemExit(f"gh is signed in as {signed_in}, not {login}. Sign in as {login} and run again.")
base = remote_for(repo)
fork = remote_for(f"{login}/{repo.split('/')[-1]}")
if not base or not fork:
    raise SystemExit(f"This clone needs remotes for {repo} and for your fork. Run: gh repo fork {repo} --remote")


def load_agent_persona(name: str) -> str:
    """Load specialist agent instructions from .agents/agents/<name>.md (strip YAML frontmatter)."""
    p = Path(".agents/agents") / f"{name}.md"
    text = p.read_text(encoding="utf-8")
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return text.strip()


phase("0. Check Queue")
# plan-fixes skips issues other people hold.
plan_args = ["--issues", explicit_issues] if explicit_issues else ["--max-parallel", "10"]
plan_out = subprocess.check_output(pipeline_cmd + ["plan-fixes", *plan_args, "--json"], text=True)
candidate_issues = json.loads(plan_out or "{}").get("issues") or []

log(f"Prioritized candidates={len(candidate_issues)} {[i['number'] for i in candidate_issues]}")

if not candidate_issues:
    print(
        json.dumps(
            {
                "status": "idle",
                "message": "No issues are ready for this team.",
                "openedPrs": [],
            },
            indent=2,
        )
    )
else:
    selected_issues = []
    fix_results = []
    opened_prs = []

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
            f"You work for Team {team_name}. Candidate issues (your own claims and unclaimed owner-prioritized issues; strictly choose ONLY from this list, up to {max_parallel}):\n"
            f"{json.dumps(candidate_issues, indent=2)}\n\n"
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

        # Claim before any work starts. Whoever loses a race for an issue simply leaves it.
        claimed_issues = []
        for item in selected_issues:
            num = str(item["number"])
            claim_cmd = ["claim", "--issues", num, "--branch", item.get("branch") or f"fix/issue-{num}"]
            if item.get("predictedFiles"):
                claim_cmd += ["--files", ", ".join(item["predictedFiles"])]
            claim = subprocess.run(pipeline_cmd + claim_cmd, text=True, capture_output=True)
            log(f"Claim #{num}: {(claim.stdout + claim.stderr).strip()}")
            if claim.returncode != 0:
                continue
            claimed_issues.append(item)
        selected_issues = claimed_issues

    if selected_issues:
        phase("2. Parallel Issue Fix + Peer Review (issue-fixer <-> pr-reviewer)")

        turn1_schema = {
            "type": "object",
            "properties": {
                "issueNumber": {"type": "integer"},
                "status": {"type": "string", "enum": ["ready_for_review", "blocked", "skipped"]},
                "branch": {"type": "string"},
                "filesChanged": {"type": "array", "items": {"type": "string"}},
                "checksPassed": {"type": "boolean"},
                "diffSummary": {"type": "string"},
                "summary": {"type": "string"},
            },
            "required": ["issueNumber", "status", "checksPassed", "summary"],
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
                "IMPORTANT: This issue has `needs-rework` because a prior attempt was sent back. "
                "Address EVERY comment.\n"
                if item.get("needsRework")
                else ""
            )
            if item.get("fixPr"):
                rework_note = (
                    f"IMPORTANT: PR #{item['fixPr']} for this issue is already open but cannot be merged yet. Read its "
                    f"comments (`gh pr view {item['fixPr']} --repo {repo} --comments`), check out its branch `{branch}`, merge "
                    f"`{base}/main` if it conflicts, and fix the cause. In Turn 2 push to that same branch on `{fork}`, answer on the PR, and return PR "
                    f"#{item['fixPr']}. Do NOT open a new PR.\n"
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
                    + f"2. `git fetch {base} main` and create `{branch}` cleanly off `{base}/main` (use `{branch}-r2` if `{fork}` has that branch from a rejected PR; if it holds your team's own unfinished work without a PR, continue on it).\n"
                    + "3. Implement minimal clean fix + unit tests.\n"
                    + "4. Pass the local checks: `STAGING_URL=\"\" python3 -m unittest discover -s tests -q`, `python3 scripts/validate_gameplay.py --in-process`.\n"
                    + f"5. Commit locally with `{commit_as}` (`Fixes #{num}`) and return `filesChanged` + concise `diffSummary` (including `git diff --stat {base}/main...HEAD` and key logic changes) via `finish`."
                )
                t1 = await fixer(t1_prompt, turn1_schema)
                if t1.get("status") != "ready_for_review" or not t1.get("checksPassed"):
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
                        f"Push branch `{t1.get('branch', branch)}` to `{fork}` and open a PR that is ready for review (not a draft) via "
                        f"`python3 scripts/release_pipeline.py --team {login} --team-name '{team_name}' open-pr --head {login}:{t1.get('branch', branch)} --title '...' --body-file <file>` "
                        f"with `Fixes #{num}` in the body. Return PR number, URL, and summary via `finish`."
                    )
                else:
                    must_fix_lines = "\n".join(f"- {m}" for m in (review.get("mustFix") or []))
                    t2_prompt = (
                        f"Turn 2 — Peer review requested fixes before opening the PR:\n{must_fix_lines}\n"
                        f"Notes: {review.get('notes', '')}\n\n"
                        f"Apply every requested fix, re-run the local checks (`unittest` + `validate_gameplay.py --in-process`), "
                        f"commit with `{commit_as}`, push `{t1.get('branch', branch)}` to `{fork}`, and open the PR ready for review, not as a draft (`Fixes #{num}`), "
                        f"with `python3 scripts/release_pipeline.py --team {login} --team-name '{team_name}' open-pr --head {login}:{t1.get('branch', branch)}`. "
                        f"Return PR number, URL, and summary via `finish`."
                    )
                return await fixer(rework_note + t2_prompt, turn2_schema)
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

    print(
        json.dumps(
            {
                "status": "prs_opened" if opened_prs else "no_prs_opened",
                "selectedIssues": [i["number"] for i in selected_issues],
                "fixResults": fix_results,
                "openedPrs": opened_prs,
            },
            indent=2,
        )
    )
