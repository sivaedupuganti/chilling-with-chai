#!/usr/bin/env python3
"""Release Pipeline Orchestrator for Chilling with Chai.

Supports the full end-to-end release lifecycle:
  1. plan-fixes         List prioritized open GitHub issues ready for parallel fixing
  2. prepare-worktrees  Create isolated git worktrees (fix/issue-<N>) from origin/main
  3. cleanup-worktrees  Remove temporary parallel fixer worktrees
  4. stage              Combine healthy open PRs -> Staging deploy -> all-games multiplayer validation
  5. validate           Run multiplayer gameplay validation (staging/prod/local/in-process) & upload receipt
  6. diagnose           Attribute failed gameplay checks to suspect PRs by changed-file overlap
  7. reject             Surgically reject ONLY culprit PR(s) (tag/comment/re-queue) while keeping good PRs clean
  8. promote            Gate on Staging validation -> merge approved PRs -> Green gameplay validation -> Prod cutover

Zero third-party Python dependencies (standard library + git/gh/gcloud CLIs).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_REPO = os.environ.get("GITHUB_REPO", "sivaedupuganti/chilling-with-chai")
DEFAULT_PROJECT = "great-minds-party-8472"
STAGING_URL = "https://great-minds-staging-4tmq3f3fcq-uc.a.run.app"
PRODUCTION_URL = "https://chillinwithchai.fun"
STAGING_BUCKET = "gs://great-minds-party-8472-staging-data"
PROD_BUCKET = "gs://great-minds-party-8472-data"
WORKTREES_DIR = REPO_ROOT / ".worktrees"

EXCLUDED_STAGE_LABELS = {"release-rejected", "do-not-stage"}
NEEDS_HUMAN_LABEL = "needs-human"
MAX_AUTO_REWORK_ATTEMPTS = 2
PRIORITY_ORDER = {"p0": 0, "urgent": 0, "p1": 1, "priority:high": 1, "prioritized": 2}

GAME_FILE_SIGNATURES: Dict[str, List[Tuple[str, int]]] = {
    "preflight": [
        ("server/app.py", 5),
        ("server/store.py", 5),
        ("server/security.py", 4),
        ("public/index.html", 4),
        ("public/app.js", 3),
        ("public/styles.css", 3),
        ("public/admin.js", 2),
        ("Dockerfile", 4),
    ],
    "postflight": [
        ("server/app.py", 5),
        ("server/room_persistence.py", 4),
        ("server/store.py", 3),
    ],
    "great-minds": [
        ("server/spell_fix.py", 6),
        ("server/prompts.py", 6),
        ("server/game_logic.py", 5),
        ("server/app.py", 3),
        ("public/app.js", 2),
    ],
    "starshot": [
        ("server/starshot_bank", 6),
        ("server/live_validator.py", 6),
        ("public/starshot.js", 5),
        ("server/game_logic.py", 4),
        ("server/app.py", 3),
    ],
    "melody-movie-maestro": [
        ("server/melody_bank.py", 6),
        ("public/audio.js", 4),
        ("server/game_logic.py", 4),
        ("server/app.py", 3),
    ],
    "trivia-showdown": [
        ("server/trivia_bank.py", 6),
        ("server/game_logic.py", 5),
        ("server/app.py", 3),
    ],
    "flag-quest": [
        ("server/flag_bank.py", 6),
        ("server/game_logic.py", 4),
        ("server/app.py", 3),
    ],
    "quick-bluff": [
        ("server/quick_bluff_bank.py", 6),
        ("server/game_logic.py", 5),
        ("server/store.py", 3),
        ("server/app.py", 3),
    ],
    "imposter-word": [
        ("server/imposter_bank.py", 6),
        ("server/game_logic.py", 5),
        ("server/app.py", 4),
        ("public/app.js", 3),
        ("public/styles.css", 2),
    ],
    "english-codenames": [
        ("server/english_words.py", 6),
        ("server/game_logic.py", 5),
        ("server/app.py", 3),
    ],
    "telugu-codenames": [
        ("server/telugu_words.py", 6),
        ("server/telugu_clues.py", 6),
        ("server/game_logic.py", 5),
        ("server/app.py", 3),
    ],
    "bubble-hop": [
        ("public/bubble-hop.js", 6),
        ("server/game_logic.py", 5),
        ("server/store.py", 3),
    ],
}


def _run(cmd: List[str], cwd: Optional[Path] = None, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    if not env.get("CLOUDSDK_PYTHON") and os.access("/opt/homebrew/bin/python3.13", os.X_OK):
        env["CLOUDSDK_PYTHON"] = "/opt/homebrew/bin/python3.13"
    return subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        env=env,
        check=check,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


def _gh_json(args: List[str], repo: str = DEFAULT_REPO) -> Any:
    res = _run(["gh", *args, "--repo", repo], capture=True)
    return json.loads(res.stdout or "null")


def _extract_linked_issue(branch: str, title: str, body: str) -> int:
    for pat, txt in (
        (r"(?:fixes|closes|resolves)\s+#(\d+)\b", body or ""),
        (r"issue[-_/]?(\d+)\b", branch or ""),
        (r"#(\d+)\b", title or ""),
    ):
        m = re.search(pat, str(txt), re.I)
        if m:
            val = int(m.group(1))
            if val > 0:
                return val
    return 0


def _parse_int_list(raw: str) -> List[int]:
    out = set()
    for part in str(raw or "").replace(" ", ",").split(","):
        clean = part.strip().lstrip("#")
        if clean.isdigit() and int(clean) > 0:
            out.add(int(clean))
    return sorted(out)


def select_issues_for_parallel_fix(
    open_issues: Sequence[Dict[str, Any]],
    open_prs: Sequence[Dict[str, Any]],
    max_parallel: int = 3,
    explicit_issues: Optional[Sequence[int]] = None,
) -> List[Dict[str, Any]]:
    in_flight_issues: Set[int] = set()
    for pr in open_prs:
        labels = {str(l.get("name") if isinstance(l, dict) else l).lower() for l in (pr.get("labels") or [])}
        if labels & EXCLUDED_STAGE_LABELS:
            continue
        linked = _extract_linked_issue(
            str(pr.get("headRefName") or pr.get("branch") or ""),
            str(pr.get("title") or ""),
            str(pr.get("body") or ""),
        )
        if linked > 0:
            in_flight_issues.add(linked)

    explicit_set = set(explicit_issues or [])
    candidates: List[Tuple[Tuple[int, int, int, int], Dict[str, Any]]] = []
    for issue in open_issues:
        num = int(issue.get("number") or 0)
        if num <= 0:
            continue
        if explicit_set and num not in explicit_set:
            continue
        if not explicit_set and num in in_flight_issues:
            continue
        labels = [str(l.get("name") if isinstance(l, dict) else l).strip() for l in (issue.get("labels") or []) if l]
        low_labels = {l.lower() for l in labels}
        if not explicit_set and NEEDS_HUMAN_LABEL in low_labels:
            continue
        prio_rank = min((PRIORITY_ORDER[l] for l in low_labels if l in PRIORITY_ORDER), default=99)
        needs_rework = "needs-rework" in low_labels
        if not explicit_set and prio_rank == 99 and not needs_rework:
            continue
        votes = 1
        m_v = re.search(r"<!--\s*chai-votes:\s*(\d+)\s*-->", str(issue.get("body") or ""), re.I)
        if m_v:
            votes = max(1, int(m_v.group(1)))
        priority_label = "P0" if prio_rank == 0 else ("P1" if prio_rank == 1 else ("prioritized" if prio_rank == 2 else ""))
        sort_key = (0 if needs_rework else 1, prio_rank, -votes, num)
        candidates.append(
            (
                sort_key,
                {
                    "number": num,
                    "title": str(issue.get("title") or "").strip(),
                    "labels": labels,
                    "priority": priority_label,
                    "needsRework": needs_rework,
                    "votes": votes,
                    "branch": f"fix/issue-{num}",
                    "url": str(issue.get("url") or issue.get("html_url") or ""),
                },
            )
        )

    candidates.sort(key=lambda pair: pair[0])
    limit = max(1, int(max_parallel)) if not explicit_set else len(candidates)
    return [item for _, item in candidates[:limit]]


def attribute_failures_to_prs(
    validation_report: Dict[str, Any],
    pr_details: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    failed_games = list(validation_report.get("failedGames") or [])
    failed_checks = [c for c in (validation_report.get("checks") or []) if not c.get("passed")]
    failed_areas: Set[str] = set(failed_games)
    for chk in failed_checks:
        if chk.get("game"):
            failed_areas.add(str(chk["game"]))

    ranked: List[Dict[str, Any]] = []
    for pr in pr_details:
        pr_num = int(pr.get("number") or 0)
        if pr_num <= 0:
            continue
        raw_files = pr.get("files") or []
        files = [
            str(f.get("path") if isinstance(f, dict) else f).strip()
            for f in raw_files
            if (f.get("path") if isinstance(f, dict) else f)
        ]
        score = 0
        matched_reasons: List[str] = []
        matched_files: Set[str] = set()
        for area in sorted(failed_areas):
            sigs = GAME_FILE_SIGNATURES.get(area, [])
            for fpath in files:
                for prefix, weight in sigs:
                    if fpath == prefix or fpath.startswith(prefix):
                        score += weight
                        matched_files.add(fpath)
                        reason = f"{fpath} -> {area}"
                        if reason not in matched_reasons:
                            matched_reasons.append(reason)
                        break
        confidence = "high" if score >= 6 else ("medium" if score >= 3 else ("low" if score > 0 else "none"))
        ranked.append(
            {
                "number": pr_num,
                "title": str(pr.get("title") or f"PR #{pr_num}"),
                "branch": str(pr.get("headRefName") or pr.get("branch") or ""),
                "author": str((pr.get("author") or {}).get("login") if isinstance(pr.get("author"), dict) else (pr.get("author") or "")),
                "score": score,
                "confidence": confidence,
                "matchedFiles": sorted(matched_files),
                "reasons": matched_reasons,
                "allFiles": files,
            }
        )

    ranked.sort(key=lambda r: (-r["score"], r["number"]))
    suspects = [r["number"] for r in ranked if r["score"] >= 3]
    innocent = [r["number"] for r in ranked if r["number"] not in set(suspects)]
    return {
        "failedAreas": sorted(failed_areas),
        "failedChecksCount": len(failed_checks),
        "rankedPrs": ranked,
        "suspectPrNumbers": suspects,
        "likelyUnaffectedPrNumbers": innocent,
    }


def compute_staging_sync_state(
    stageable_pr_nums: Sequence[int],
    staged_pr_nums: Sequence[int],
    gameplay_validation: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Determine whether Staging needs a rebuild to include new PRs or roll back rejected/closed PRs."""
    stageable_set = {int(n) for n in stageable_pr_nums if int(n) > 0}
    staged_set = {int(n) for n in staged_pr_nums if int(n) > 0}
    missing_from_staging = sorted(stageable_set - staged_set)
    removed_from_staging = sorted(staged_set - stageable_set)
    gp = gameplay_validation if isinstance(gameplay_validation, dict) else {}
    validation_ok = gp.get("status") == "validated" and bool(gp.get("ok")) and not bool(gp.get("stale"))
    needs_sync = bool(missing_from_staging or removed_from_staging or (stageable_set and not validation_ok))
    return {
        "needsSync": needs_sync,
        "missingFromStaging": missing_from_staging,
        "removedFromStaging": removed_from_staging,
        "validationOk": validation_ok,
    }


def filter_stageable_prs(open_prs: Sequence[Dict[str, Any]], wanted_prs: Optional[Sequence[int]] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    wanted_set = set(wanted_prs or [])
    stageable: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []
    for pr in sorted(open_prs, key=lambda p: int(p.get("number") or 0)):
        num = int(pr.get("number") or 0)
        if num <= 0:
            continue
        if wanted_set and num not in wanted_set:
            continue
        labels = {str(l.get("name") if isinstance(l, dict) else l).strip().lower() for l in (pr.get("labels") or []) if l}
        if not wanted_set and (labels & EXCLUDED_STAGE_LABELS):
            excluded.append(dict(pr))
            continue
        stageable.append(dict(pr))
    return stageable, excluded


def cmd_plan_fixes(args: argparse.Namespace) -> int:
    issues = _gh_json(
        ["issue", "list", "--state", "open", "--limit", "50", "--json", "number,title,body,labels,url"],
        repo=args.repo,
    ) or []
    prs = _gh_json(
        ["pr", "list", "--state", "open", "--limit", "50", "--json", "number,title,body,headRefName,labels,url"],
        repo=args.repo,
    ) or []
    explicit = _parse_int_list(args.issues) if args.issues else None
    selected = select_issues_for_parallel_fix(issues, prs, max_parallel=args.max_parallel, explicit_issues=explicit)

    if args.json:
        print(json.dumps({"issues": selected, "count": len(selected)}, indent=2))
        return 0

    if not selected:
        print("No prioritized open issues without an active PR are waiting to be fixed.")
        return 0

    print(f"Found {len(selected)} issue(s) ready for parallel fixing:")
    for item in selected:
        flags = []
        if item["needsRework"]:
            flags.append("needs-rework")
        if item["priority"]:
            flags.append(item["priority"])
        tag_str = f"[{', '.join(flags)}]" if flags else ""
        print(f"  #{item['number']:<4} {tag_str:<22} {item['title']}  (branch: {item['branch']})")
    return 0


def cmd_prepare_worktrees(args: argparse.Namespace) -> int:
    _run(["git", "fetch", "origin", "--prune", "--quiet"])
    issues_raw = _gh_json(
        ["issue", "list", "--state", "open", "--limit", "50", "--json", "number,title,body,labels,url"],
        repo=args.repo,
    ) or []
    prs_raw = _gh_json(
        ["pr", "list", "--state", "open", "--limit", "50", "--json", "number,title,body,headRefName,labels,url"],
        repo=args.repo,
    ) or []
    explicit = _parse_int_list(args.issues) if args.issues else None
    selected = select_issues_for_parallel_fix(issues_raw, prs_raw, max_parallel=args.max_parallel, explicit_issues=explicit)
    if not selected:
        print("No issues selected for worktree creation.")
        return 0

    WORKTREES_DIR.mkdir(parents=True, exist_ok=True)
    prepared: List[Dict[str, Any]] = []
    for item in selected:
        num = item["number"]
        branch = item["branch"]
        wt_path = WORKTREES_DIR / f"issue-{num}"
        if wt_path.exists():
            _run(["git", "worktree", "remove", "--force", str(wt_path)], check=False)
        _run(["git", "worktree", "add", "-B", branch, str(wt_path), "origin/main"])

        full_issue = _gh_json(
            ["issue", "view", str(num), "--json", "number,title,body,labels,comments,url"],
            repo=args.repo,
        ) or {}
        comments_md = []
        for c in full_issue.get("comments") or []:
            author = (c.get("author") or {}).get("login") or "reviewer"
            comments_md.append(f"### Comment by @{author} ({c.get('createdAt', '')})\n\n{c.get('body', '')}\n")
        brief = (
            f"# Issue #{num}: {full_issue.get('title') or item['title']}\n\n"
            f"- **URL:** {full_issue.get('url') or item['url']}\n"
            f"- **Branch:** `{branch}`\n"
            f"- **Priority:** {item['priority'] or 'standard'}"
            + (" (🔁 REWORK REQUESTED)" if item["needsRework"] else "")
            + "\n\n## Description\n\n"
            + str(full_issue.get("body") or "_No body._")
            + ("\n\n## Comments & Rework Feedback\n\n" + "\n---\n".join(comments_md) if comments_md else "")
            + "\n"
        )
        (wt_path / ".issue_brief.md").write_text(brief, encoding="utf-8")
        prepared.append({"number": num, "branch": branch, "worktree": str(wt_path), "title": item["title"]})

    if args.json:
        print(json.dumps({"worktrees": prepared}, indent=2))
    else:
        print(f"Prepared {len(prepared)} isolated worktree(s) from origin/main:")
        for p in prepared:
            print(f"  #{p['number']} -> {p['worktree']}  (branch: {p['branch']})")
    return 0


def cmd_cleanup_worktrees(_args: argparse.Namespace) -> int:
    if not WORKTREES_DIR.exists():
        print("No .worktrees directory to clean up.")
        return 0
    removed = 0
    for child in sorted(WORKTREES_DIR.iterdir()):
        if child.is_dir():
            _run(["git", "worktree", "remove", "--force", str(child)], check=False)
            removed += 1
    _run(["git", "worktree", "prune"], check=False)
    print(f"Cleaned up {removed} worktree(s).")
    return 0


def _upload_validation_receipt(report_path: Path, bucket: str = STAGING_BUCKET, project: str = DEFAULT_PROJECT) -> bool:
    res = _run(
        [
            "gcloud",
            "storage",
            "cp",
            str(report_path),
            f"{bucket}/staging_validation.json",
            "--project",
            project,
            "--content-type",
            "application/json",
            "--quiet",
        ],
        check=False,
    )
    return res.returncode == 0


def cmd_validate(args: argparse.Namespace) -> int:
    report_path = Path(args.report) if args.report else Path(tempfile.gettempdir()) / f"cwc-val-{int(time.time())}.json"
    cmd = [sys.executable, str(REPO_ROOT / "scripts" / "validate_gameplay.py"), "--report", str(report_path)]
    if args.target == "in-process":
        cmd.append("--in-process")
    elif args.target == "local":
        cmd.append("--local")
    else:
        url = args.base_url or (PRODUCTION_URL if args.target == "prod" else STAGING_URL)
        cmd.extend(["--base-url", url])
    if args.games:
        cmd.extend(["--games", args.games])
    if args.json:
        cmd.append("--json")

    res = _run(cmd, check=False)
    if args.upload_receipt and report_path.exists():
        ok = _upload_validation_receipt(report_path)
        if not args.json:
            print(f"{'✅' if ok else '⚠️'} Uploaded staging_validation.json receipt to {STAGING_BUCKET}")
    return res.returncode


def cmd_stage(args: argparse.Namespace) -> int:
    report_path = Path(args.report) if args.report else Path(tempfile.gettempdir()) / f"cwc-staging-val-{int(time.time())}.json"
    deploy_cmd = [str(REPO_ROOT / "scripts" / "deploy_staging.sh")]
    if args.prs:
        deploy_cmd.extend(["--prs", args.prs])
    else:
        deploy_cmd.append("--all-open-prs")
    if args.skip_unit_tests:
        deploy_cmd.append("--skip-tests")
    if args.skip_gameplay_tests:
        deploy_cmd.append("--skip-gameplay-tests")
    deploy_cmd.extend(["--validation-report", str(report_path)])

    res = _run(deploy_cmd, check=False)
    if res.returncode == 0:
        return 0

    if report_path.exists():
        try:
            rep = json.loads(report_path.read_text(encoding="utf-8"))
            if not rep.get("ok"):
                print("\n🔎 Running automated PR blame attribution on failed Staging checks...")
                diag_ns = argparse.Namespace(report=str(report_path), prs=args.prs or "", repo=args.repo, json=False)
                cmd_diagnose(diag_ns)
        except Exception:
            pass
    return res.returncode


def cmd_diagnose(args: argparse.Namespace) -> int:
    rep_path = Path(args.report)
    if not rep_path.exists():
        print(f"Report file not found: {rep_path}", file=sys.stderr)
        return 2
    report = json.loads(rep_path.read_text(encoding="utf-8"))
    pr_nums = _parse_int_list(args.prs) if args.prs else [int(n) for n in (report.get("stagedPrNumbers") or []) if int(n) > 0]
    if not pr_nums:
        print("No staged PR numbers found in report or --prs.")
        return 0

    pr_details = []
    for num in pr_nums:
        try:
            info = _gh_json(["pr", "view", str(num), "--json", "number,title,headRefName,author,files"], repo=args.repo)
            if isinstance(info, dict):
                pr_details.append(info)
        except Exception as exc:
            print(f"⚠️  Could not inspect PR #{num}: {exc}", file=sys.stderr)

    diag = attribute_failures_to_prs(report, pr_details)
    if args.json:
        print(json.dumps(diag, indent=2))
        return 0

    print(f"Failed areas: {', '.join(diag['failedAreas']) or 'none'}")
    for pr in diag["rankedPrs"]:
        matched = ", ".join(pr["reasons"][:4]) or "no direct file overlap"
        print(f"  PR #{pr['number']:<4} [{pr['confidence'].upper():<6} score={pr['score']:<2}] {pr['title']} — {matched}")
    if diag["suspectPrNumbers"]:
        s_str = ",".join(str(n) for n in diag["suspectPrNumbers"])
        kept_str = ", ".join(f"#{n}" for n in diag["likelyUnaffectedPrNumbers"]) or "none"
        print("")
        print(f"Suggested surgical rejection (keeps {kept_str} untouched for next release):")
        print(
            f"  python3 scripts/release_pipeline.py reject --prs {s_str} "
            f"--report {rep_path} --reason \"Staging multiplayer gameplay validation failed\" --redeploy-staging"
        )
    return 0


def _ensure_gh_label(repo: str, name: str, color: str, desc: str) -> None:
    _run(["gh", "label", "create", name, "--repo", repo, "--color", color, "--description", desc, "--force"], check=False, capture=True)


def cmd_reject(args: argparse.Namespace) -> int:
    reject_nums = _parse_int_list(args.prs)
    if not reject_nums:
        print("❌ Specify at least one PR number with --prs (e.g. --prs 12,14).", file=sys.stderr)
        return 2
    reason = str(args.reason or "").strip()
    if len(reason) < 3:
        print("❌ Provide a clear --reason explaining what failed or needs rework.", file=sys.stderr)
        return 2

    val_summary = ""
    if args.report and Path(args.report).exists():
        rep = json.loads(Path(args.report).read_text(encoding="utf-8"))
        failed_games = rep.get("failedGames") or []
        failed_checks = [c for c in (rep.get("checks") or []) if not c.get("passed")]
        lines = []
        if failed_games:
            lines.append(f"- **Failed games:** {', '.join(failed_games)}")
        for chk in failed_checks[:6]:
            lines.append(f"- `[{chk.get('game')}] {chk.get('name')}`: {chk.get('detail')}")
        val_summary = "\n".join(lines)

    open_prs = _gh_json(
        ["pr", "list", "--state", "open", "--limit", "50", "--json", "number,title,body,headRefName,author,labels,url"],
        repo=args.repo,
    ) or []
    open_by_num = {int(p["number"]): p for p in open_prs}
    reject_set = set(reject_nums)
    kept_prs = sorted(n for n in open_by_num.keys() if n not in reject_set)

    _ensure_gh_label(args.repo, "release-rejected", "b60205", "Excluded from Staging/Prod release — targeted PR rework required")
    _ensure_gh_label(args.repo, "needs-rework", "d93f0b", "PR rejected on Staging — rework requested with admin feedback")
    _ensure_gh_label(args.repo, "prioritized", "0e8a16", "Confirmed by owner for automated fixing")
    _ensure_gh_label(args.repo, NEEDS_HUMAN_LABEL, "5319e7", "Escalated after repeated automated Staging rejections — requires owner review")

    val_block = f"\n\n**Staging Gameplay Validation Failures:**\n{val_summary}" if val_summary else ""
    kept_note = (
        f"\n**Other PRs unaffected (continuing to next release):** {', '.join(f'#{n}' for n in kept_prs)}"
        if kept_prs
        else ""
    )

    for num in reject_nums:
        pr = open_by_num.get(num)
        if not pr:
            pr = _gh_json(["pr", "view", str(num), "--json", "number,title,body,headRefName,author,labels,url,state"], repo=args.repo)
        branch = str(pr.get("headRefName") or "")
        title = str(pr.get("title") or f"PR #{num}")
        body = str(pr.get("body") or "")
        author = str((pr.get("author") or {}).get("login") or "")
        linked_issue = _extract_linked_issue(branch, title, body)

        _run(["gh", "pr", "edit", str(num), "--repo", args.repo, "--add-label", "release-rejected,needs-rework"], check=False)

        if linked_issue > 0:
            _run(["gh", "issue", "reopen", str(linked_issue), "--repo", args.repo], check=False, capture=True)
            prior_rejections = 0
            try:
                issue_view = _gh_json(["issue", "view", str(linked_issue), "--json", "comments"], repo=args.repo) or {}
                prior_rejections = sum(
                    1
                    for c in (issue_view.get("comments") or [])
                    if "Rejected on Staging" in str(c.get("body") or "")
                )
            except Exception:
                prior_rejections = 0
            escalated = (prior_rejections + 1) >= MAX_AUTO_REWORK_ATTEMPTS
            add_lbls = f"prioritized,needs-rework,{NEEDS_HUMAN_LABEL}" if escalated else "prioritized,needs-rework"
            _run(["gh", "issue", "edit", str(linked_issue), "--repo", args.repo, "--add-label", add_lbls], check=False)
            esc_note = (
                f"\n\n⚠️ **Circuit Breaker Tripped (`{NEEDS_HUMAN_LABEL}`):** This issue has been rejected on Staging "
                f"{prior_rejections + 1} times. Automated fixers will pause on this issue until the owner reviews and removes `{NEEDS_HUMAN_LABEL}`."
                if escalated
                else ""
            )
            issue_comment = (
                f"### 🔁 Rejected on Staging — Rework Requested (PR #{num})\n\n"
                f"**Reason / Required Fix:**\n{reason}{val_block}{esc_note}\n\n"
                f"---\n*PR #{num} (`{branch}`) was tagged `release-rejected`"
                + (" and closed" if not args.keep_open else "")
                + ". Please fix on a fresh branch from `main` and open a new PR for Staging validation.*"
            )
            _run(["gh", "issue", "comment", str(linked_issue), "--repo", args.repo, "--body", issue_comment], check=False)
        else:
            rework_body = (
                f"### 🔁 Rework Requested for Rejected PR #{num}\n\n"
                f"- **Original PR:** #{num}\n- **Branch:** `{branch}`\n\n"
                f"### Required Fix\n{reason}{val_block}"
            )
            created = _run(
                [
                    "gh", "issue", "create", "--repo", args.repo,
                    "--title", f"Rework PR #{num}: {title}"[:180],
                    "--body", rework_body,
                    "--label", "prioritized,needs-rework",
                ],
                check=False,
                capture=True,
            )
            m_url = re.search(r"/issues/(\d+)", created.stdout or "")
            if m_url:
                linked_issue = int(m_url.group(1))

        mention = f"**Author:** @{author}\n" if author else ""
        pr_comment = (
            f"### ❌ Excluded from Staging Release (`release-rejected`)\n\n"
            f"{mention}"
            f"**Re-queued on Issue:** #{linked_issue}{kept_note}\n\n"
            f"**Reason / Required Fix:**\n{reason}{val_block}\n\n"
            f"---\n*Only the targeted culprit PR(s) were tagged and notified; other healthy PRs proceed cleanly to the next release.*"
        )
        _run(["gh", "pr", "comment", str(num), "--repo", args.repo, "--body", pr_comment], check=False)

        if not args.keep_open:
            _run(["gh", "pr", "close", str(num), "--repo", args.repo, "--delete-branch"], check=False)

        print(f"  ❌ Rejected PR #{num} (tagged release-rejected + needs-rework, re-queued issue #{linked_issue})")

    clear_csv = ",".join(str(n) for n in reject_nums)
    _clear_specific_prs_from_bucket(PROD_BUCKET, clear_csv)
    _clear_specific_prs_from_bucket(STAGING_BUCKET, clear_csv)

    print("")
    print(f"✅ Surgical rejection complete. Untouched healthy PRs for next release: {', '.join(f'#{n}' for n in kept_prs) or 'none'}")

    if args.redeploy_staging:
        print("\n🔄 Redeploying Staging with only the remaining healthy PRs...")
        stage_ns = argparse.Namespace(
            prs=",".join(str(n) for n in kept_prs) if kept_prs else "",
            skip_unit_tests=False,
            skip_gameplay_tests=False,
            report="",
            repo=args.repo,
        )
        return cmd_stage(stage_ns)
    return 0


def _clear_specific_prs_from_bucket(bucket: str, clear_csv: str, project: str = DEFAULT_PROJECT) -> None:
    res = _run(["gcloud", "storage", "cat", f"{bucket}/promotion_approval.json", "--project", project], check=False, capture=True)
    if res.returncode != 0 or not (res.stdout or "").strip():
        return
    try:
        data = json.loads(res.stdout)
    except Exception:
        return
    to_remove = set(_parse_int_list(clear_csv))
    remaining = [p for p in (data.get("approvedPrs") or []) if isinstance(p, dict) and int(p.get("number") or 0) not in to_remove]
    if not remaining:
        out = {"status": "idle", "revision": "", "gitRef": "", "gitSha": "", "prNumber": "", "approvedPrs": [], "approvedAt": 0, "approvedBy": "", "notes": ""}
    else:
        data["status"] = "approved"
        data["approvedPrs"] = remaining
        data["prNumber"] = str(remaining[0]["number"])
        out = data
    subprocess.run(
        ["gcloud", "storage", "cp", "-", f"{bucket}/promotion_approval.json", "--project", project, "--content-type", "application/json", "--quiet"],
        input=json.dumps(out),
        text=True,
        check=False,
    )


def _fetch_json(url: str, timeout: float = 10.0) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "ChillingWithChai-ReleasePipeline/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def cmd_promote(args: argparse.Namespace) -> int:
    approved_prs = _parse_int_list(args.prs) if args.prs else []
    if not approved_prs:
        res = _run(["gcloud", "storage", "cat", f"{PROD_BUCKET}/promotion_approval.json", "--project", DEFAULT_PROJECT], check=False, capture=True)
        if res.returncode == 0 and (res.stdout or "").strip():
            promo = json.loads(res.stdout)
            if promo.get("status") == "approved":
                approved_prs = sorted({int(p["number"]) for p in (promo.get("approvedPrs") or []) if str(p.get("number") or "").isdigit()})
    if not approved_prs:
        print("❌ No approved PRs queued for Production promotion. Pass --prs <nums> or approve PRs in /admin#releases.", file=sys.stderr)
        return 1

    if not args.skip_staging_check:
        print(f"🔍 Checking Staging multiplayer gameplay validation gate at {STAGING_URL}/api/health...")
        sh = _fetch_json(f"{STAGING_URL}/api/health")
        gp = sh.get("gameplayValidation") or {}
        if gp.get("status") != "validated" or not gp.get("ok") or gp.get("stale"):
            print(
                f"❌ Staging multiplayer gameplay validation gate NOT passed! "
                f"(status={gp.get('status')}, ok={gp.get('ok')}, stale={gp.get('stale')}, failedGames={gp.get('failedGames')})",
                file=sys.stderr,
            )
            print("   Run: python3 scripts/release_pipeline.py validate --target staging --upload-receipt", file=sys.stderr)
            return 1
        print(f"   ✅ Staging verified: {len(gp.get('passedGames') or [])}/{gp.get('totalGames')} games passed on rev {sh.get('revision')}")

    open_to_merge: List[int] = []
    for num in approved_prs:
        pr = _gh_json(["pr", "view", str(num), "--json", "number,state,isDraft,labels,title"], repo=args.repo)
        state = str(pr.get("state") or "").upper()
        if state == "MERGED":
            print(f"   ℹ️  PR #{num} is already MERGED; skipping merge step.")
            continue
        if state != "OPEN":
            print(f"❌ PR #{num} is not OPEN (state={state}). Aborting promotion.", file=sys.stderr)
            return 1
        labels = {str(l.get("name") or "").lower() for l in (pr.get("labels") or [])}
        if labels & EXCLUDED_STAGE_LABELS:
            print(f"❌ PR #{num} has blocking label {sorted(labels & EXCLUDED_STAGE_LABELS)}. Aborting promotion.", file=sys.stderr)
            return 1
        open_to_merge.append(num)

    if args.dry_run:
        print(
            f"[DRY RUN] Would merge PRs {open_to_merge} into main, build/test in isolated temp worktree, "
            f"validate all 8 games on Green, and promote to Prod."
        )
        return 0

    for num in open_to_merge:
        pr_info = _gh_json(["pr", "view", str(num), "--json", "isDraft"], repo=args.repo) or {}
        if pr_info.get("isDraft"):
            print(f"📝 Marking draft PR #{num} ready for review...")
            _run(["gh", "pr", "ready", str(num), "--repo", args.repo])
        print(f"🔀 Merging approved PR #{num} into main...")
        _run(["gh", "pr", "merge", str(num), "--repo", args.repo, "--merge", "--delete-branch"])

    # Build & deploy from an isolated temp worktree off origin/main (never touches user's local checkout!)
    bg_cmd = [str(REPO_ROOT / "scripts" / "deploy_blue_green.sh"), "--from-origin-main"]
    if args.wait:
        bg_cmd.append("--wait")
    _run(bg_cmd)

    clear_csv = ",".join(str(n) for n in approved_prs)
    _clear_specific_prs_from_bucket(PROD_BUCKET, clear_csv)
    _clear_specific_prs_from_bucket(STAGING_BUCKET, clear_csv)

    for num in approved_prs:
        _run(
            [
                "gh", "pr", "comment", str(num), "--repo", args.repo,
                "--body", f"🚀 **Shipped to Production** ({PRODUCTION_URL}) after passing all-games multiplayer validation on Staging & Green!",
            ],
            check=False,
        )

    # Refresh Staging if other unapproved healthy open PRs remain
    rem_prs = _gh_json(["pr", "list", "--state", "open", "--limit", "30", "--json", "number,labels"], repo=args.repo) or []
    rem_stageable, _ = filter_stageable_prs(rem_prs)
    if rem_stageable:
        print(f"\n🔄 Refreshing Staging with remaining open PR(s): {[p['number'] for p in rem_stageable]}...")
        _run([str(REPO_ROOT / "scripts" / "deploy_staging.sh"), "--all-open-prs", "--skip-tests"], check=False)

    print(f"\n🎉 Production promotion complete for PR(s): {', '.join(f'#{n}' for n in approved_prs)}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    issues = _gh_json(
        ["issue", "list", "--state", "open", "--limit", "50", "--json", "number,title,body,labels,url"],
        repo=args.repo,
    ) or []
    prs = _gh_json(
        ["pr", "list", "--state", "open", "--limit", "50", "--json", "number,title,body,headRefName,labels,url"],
        repo=args.repo,
    ) or []
    ready_issues = select_issues_for_parallel_fix(issues, prs, max_parallel=args.max_parallel)
    stageable_prs, excluded_prs = filter_stageable_prs(prs)
    prod_health = {}
    staging_health = {}
    try:
        prod_health = _fetch_json(f"{PRODUCTION_URL}/api/health", timeout=8.0)
    except Exception:
        pass
    try:
        staging_health = _fetch_json(f"{STAGING_URL}/api/health", timeout=8.0)
    except Exception:
        pass

    stageable_nums = [int(p["number"]) for p in stageable_prs]
    staged_nums = [int(n) for n in (staging_health.get("stagedPrNumbers") or []) if str(n).isdigit()]
    sync_state = compute_staging_sync_state(stageable_nums, staged_nums, staging_health.get("gameplayValidation"))

    out = {
        "readyIssues": ready_issues,
        "readyIssueCount": len(ready_issues),
        "stageablePrNumbers": stageable_nums,
        "excludedPrNumbers": [int(p["number"]) for p in excluded_prs],
        "stagingNeedsSync": sync_state["needsSync"],
        "missingFromStaging": sync_state["missingFromStaging"],
        "removedFromStaging": sync_state["removedFromStaging"],
        "staging": {
            "revision": staging_health.get("revision", ""),
            "stagedPrNumbers": staged_nums,
            "gameplayValidation": staging_health.get("gameplayValidation"),
        },
        "production": {
            "revision": prod_health.get("revision", ""),
            "promotionPending": bool(prod_health.get("promotionPending")),
            "promotionPrNumbers": prod_health.get("promotionPrNumbers") or [],
            "activeRooms": int(prod_health.get("activeRooms") or 0),
        },
    }
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        gp = out["staging"]["gameplayValidation"] or {}
        print(f"Ready prioritized issues: {out['readyIssueCount']} ({[i['number'] for i in ready_issues]})")
        print(f"Stageable open PRs:       {out['stageablePrNumbers']} (excluded: {out['excludedPrNumbers']})")
        print(
            f"Staging:                  rev={out['staging']['revision']} staged={out['staging']['stagedPrNumbers']} "
            f"needsSync={out['stagingNeedsSync']} val_ok={gp.get('ok')} stale={gp.get('stale')}"
        )
        if out["removedFromStaging"]:
            print(f"  Rolling back from Staging on next sync: {out['removedFromStaging']}")
        print(f"Production:               rev={out['production']['revision']} promotionPending={out['production']['promotionPending']} approvedPrs={out['production']['promotionPrNumbers']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Chilling with Chai Release Pipeline CLI.")
    parser.add_argument("--repo", default=DEFAULT_REPO, help=f"GitHub repo (default: {DEFAULT_REPO})")
    sub = parser.add_subparsers(dest="command", required=True)

    p_plan = sub.add_parser("plan-fixes", help="List prioritized open issues ready for parallel fixing")
    p_plan.add_argument("--max-parallel", type=int, default=3)
    p_plan.add_argument("--issues", default="", help="Optional explicit comma-separated issue numbers")
    p_plan.add_argument("--json", action="store_true")
    p_plan.set_defaults(func=cmd_plan_fixes)

    p_wt = sub.add_parser("prepare-worktrees", help="Create isolated git worktrees for parallel issue fixers")
    p_wt.add_argument("--max-parallel", type=int, default=3)
    p_wt.add_argument("--issues", default="", help="Optional explicit comma-separated issue numbers")
    p_wt.add_argument("--json", action="store_true")
    p_wt.set_defaults(func=cmd_prepare_worktrees)

    p_clean = sub.add_parser("cleanup-worktrees", help="Clean up temporary .worktrees/issue-* directories")
    p_clean.set_defaults(func=cmd_cleanup_worktrees)

    p_val = sub.add_parser("validate", help="Run all-games multiplayer gameplay validation")
    p_val.add_argument("--target", choices=("staging", "prod", "local", "in-process"), default="staging")
    p_val.add_argument("--base-url", default="")
    p_val.add_argument("--games", default="")
    p_val.add_argument("--report", default="")
    p_val.add_argument("--upload-receipt", action="store_true", help="Upload staging_validation.json receipt to Staging GCS bucket")
    p_val.add_argument("--json", action="store_true")
    p_val.set_defaults(func=cmd_validate)

    p_stage = sub.add_parser("stage", help="Combine healthy open PRs, deploy Staging, and run multiplayer gameplay validation")
    p_stage.add_argument("--prs", default="", help="Optional comma-separated PR numbers (default: all open non-rejected PRs)")
    p_stage.add_argument("--skip-unit-tests", action="store_true")
    p_stage.add_argument("--skip-gameplay-tests", action="store_true")
    p_stage.add_argument("--report", default="")
    p_stage.set_defaults(func=cmd_stage)

    p_diag = sub.add_parser("diagnose", help="Attribute failed validation checks to suspect staged PRs")
    p_diag.add_argument("--report", required=True, help="Path to validate_gameplay.py JSON report")
    p_diag.add_argument("--prs", default="", help="Optional comma-separated staged PR numbers")
    p_diag.add_argument("--json", action="store_true")
    p_diag.set_defaults(func=cmd_diagnose)

    p_rej = sub.add_parser("reject", help="Surgically reject ONLY culprit PR(s) while keeping healthy PRs clean")
    p_rej.add_argument("--prs", required=True, help="Comma-separated culprit PR numbers to reject & notify")
    p_rej.add_argument("--reason", required=True, help="Clear explanation of failure / required rework")
    p_rej.add_argument("--report", default="", help="Optional path to failed validate_gameplay.py JSON report")
    p_rej.add_argument("--keep-open", action="store_true", help="Tag and notify PR(s) without closing them")
    p_rej.add_argument("--redeploy-staging", action="store_true", help="Immediately redeploy & re-validate Staging with remaining healthy PRs")
    p_rej.set_defaults(func=cmd_reject)

    p_prom = sub.add_parser("promote", help="Validate Staging gate, merge approved PRs, validate Green, and promote to Prod")
    p_prom.add_argument("--prs", default="", help="Optional comma-separated PR numbers (defaults to Production approval queue)")
    p_prom.add_argument("--wait", action="store_true", help="Wait for 0 active rooms before Blue/Green cutover")
    p_prom.add_argument("--skip-staging-check", action="store_true")
    p_prom.add_argument("--dry-run", action="store_true")
    p_prom.set_defaults(func=cmd_promote)

    p_stat = sub.add_parser("status", help="Quick snapshot of ready issues, open PRs, Staging validation, and Prod queue")
    p_stat.add_argument("--max-parallel", type=int, default=3)
    p_stat.add_argument("--json", action="store_true")
    p_stat.set_defaults(func=cmd_status)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
