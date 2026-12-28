#!/usr/bin/env python3
"""Issue claims and PRs for the teams of Chilling with Chai.

  plan-fixes / claim / release-claim / pause / resume   Pick and hold issues
  prepare-worktrees / cleanup-worktrees                 Isolated checkouts for claimed issues
  open-issue, open-pr                                   Open an issue, or a PR for issues this team claimed
  record-review, answer-review                          Review somebody's PR, or answer a review of yours
  job-done                                              Say that a job that is due has been done
  plan-checks, record-check                             The full check that decides about a merge
  update-pending, start-checks                          For the Pending work workflow

Releasing needs no command: see docs/RELEASE_PROCESS.md. Joining with your own agent: docs/JOIN_WITH_AGENTS.md.
Set CWC_TEAM to your GitHub login, or pass --team before the command.
Pick a team name to show as well: set CWC_TEAM_NAME or pass --team-name.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import pending_work  # noqa: E402
from scripts import release_support as support  # noqa: E402
from scripts.release_support import PipelineError  # noqa: E402
from server.claims import (  # noqa: E402
    MAX_CLAIMS_PER_ACCOUNT,
    declared_issue_numbers,
    issue_claim,
    label_names,
    linked_issue_numbers,
    pr_claim_problems,
    team_name,
)

DEFAULT_REPO = os.environ.get("GITHUB_REPO", "sivaedupuganti/chilling-with-chai")
WORKTREES_DIR = REPO_ROOT / ".worktrees"

NEEDS_HUMAN_LABEL = "needs-human"
REWORK_LABEL = "needs-rework"  # on an issue or a PR: its team has to fix something
CONTRIBUTOR_LABELS = {"help wanted", "good first issue"}
CLAIM_ANSWER_TRIES, CLAIM_ANSWER_SECONDS = 12, 10  # claim.yml usually answers within a minute
PRIORITY_ORDER = {"p0": 0, "urgent": 0, "p1": 1, "priority:high": 1, "prioritized": 2}


def _run(cmd, **kwargs):
    return support.run(cmd, **kwargs)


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
    team: str = "",
    broken_prs: Sequence[int] = (),
    maintainer: bool = True,
) -> List[Dict[str, Any]]:
    """Issues this team may work on: its own unfinished claims first, then unclaimed priorities.

    `broken_prs` are open PRs that cannot be merged until their owner fixes them. Their issues
    come back to that owner with `fixPr` set.
    """
    in_flight: Set[int] = set()
    to_fix: Dict[int, Dict[str, Any]] = {}
    for pr in open_prs:
        linked = linked_issue_numbers(
            str(pr.get("headRefName") or pr.get("branch") or ""),
            str(pr.get("title") or ""),
            str(pr.get("body") or ""),
        )
        if pr.get("number") in broken_prs:
            to_fix.update({n: pr for n in linked[:1]})  # one entry per PR, however many issues it has
        in_flight.update(linked)

    explicit_set = set(explicit_issues or [])
    candidates: List[Tuple[Tuple[int, int, int, int, int], Dict[str, Any]]] = []
    for issue in open_issues:
        num = int(issue.get("number") or 0)
        if num <= 0 or (explicit_set and num not in explicit_set):
            continue
        labels = label_names(issue.get("labels"))
        low_labels = {l.lower() for l in labels}
        claim = issue_claim(labels, issue.get("assignees") or [])
        mine = bool(team) and claim["owner"] == team and not claim["conflict"]
        if claim["owner"] and not mine:
            continue  # someone else holds it, even when asked for by number
        prio_rank = min((PRIORITY_ORDER[l] for l in low_labels if l in PRIORITY_ORDER), default=99)
        fix_pr = to_fix.get(num) if mine else None
        needs_rework = bool(fix_pr) or REWORK_LABEL in low_labels
        if not explicit_set:
            if (num in in_flight and not fix_pr) or NEEDS_HUMAN_LABEL in low_labels:
                continue
            if not mine and ((low_labels & CONTRIBUTOR_LABELS and maintainer) or (prio_rank == 99 and not needs_rework)):
                continue
        votes = 1
        m_v = re.search(r"<!--\s*chai-votes:\s*(\d+)\s*-->", str(issue.get("body") or ""), re.I)
        if m_v:
            votes = max(1, int(m_v.group(1)))
        candidates.append(
            (
                (0 if mine else 1, 0 if needs_rework else 1, prio_rank, -votes, num),
                {
                    "number": num,
                    "title": str(issue.get("title") or "").strip(),
                    "labels": labels,
                    "priority": {0: "P0", 1: "P1", 2: "prioritized"}.get(prio_rank, ""),
                    "needsRework": needs_rework,
                    "claimedByUs": mine,
                    "paused": claim["paused"],
                    "votes": votes,
                    "branch": fix_pr["headRefName"] if fix_pr else f"fix/issue-{num}",
                    "fixPr": fix_pr["number"] if fix_pr else 0,
                    "url": str(issue.get("html_url") or issue.get("url") or ""),
                },
            )
        )

    candidates.sort(key=lambda pair: pair[0])
    limit = max(1, int(max_parallel)) if not explicit_set else len(candidates)
    return [item for _, item in candidates[:limit]]


def _owner(args: argparse.Namespace) -> str:
    return str(getattr(args, "team", "") or "").strip().lower().lstrip("@")


def _team_name(args: argparse.Namespace) -> str:
    """The team name that was picked, as it is shown."""
    raw = str(getattr(args, "team_name", "") or "").strip()
    if not raw:
        return ""
    name = team_name(raw)
    if not name:
        raise PipelineError("A team name is up to 30 letters, digits, spaces or hyphens")
    return name


def _need_owner(args: argparse.Namespace) -> str:
    owner = _owner(args)
    if not owner:
        raise PipelineError("Say who you are: set CWC_TEAM to your GitHub login, or pass --team before the command")
    return owner


def _broken_prs(repo: str, prs: Sequence[Dict[str, Any]]) -> List[int]:
    """Open PRs that failed their tests, conflict with main, or were sent back by the agent who checked them."""
    support.find_failed_tests(repo, prs)
    return sorted(
        p["number"] for p in prs
        if p.get("testsFailed")
        or REWORK_LABEL in {n.lower() for n in label_names(p["labels"])}
        or (support.gh_api(f"repos/{repo}/pulls/{p['number']}") or {}).get("mergeable_state") == "dirty"
    )


def _plan(args: argparse.Namespace) -> List[Dict[str, Any]]:
    issues = support.list_open_issues(args.repo)
    prs = support.list_open_prs(args.repo)
    explicit = _parse_int_list(args.issues) if args.issues else None
    if args.issues and not explicit:
        raise PipelineError(f"No issue numbers found in --issues {args.issues!r}")
    return select_issues_for_parallel_fix(
        issues, prs, max_parallel=args.max_parallel, explicit_issues=explicit, team=_owner(args),
        broken_prs=_broken_prs(args.repo, prs),
        maintainer=not _owner(args) or support.can_write(args.repo),  # "help wanted" is left for outside help
    )


def cmd_plan_fixes(args: argparse.Namespace) -> int:
    selected = _plan(args)
    if args.json:
        print(json.dumps({"issues": selected, "count": len(selected)}, indent=2))
        return 0
    if not selected:
        print("No issues are ready for this team.")
        return 0
    print(f"{len(selected)} issue(s) ready:")
    for item in selected:
        flags = [f for f, on in (("ours", item["claimedByUs"]), ("paused", item["paused"]), ("needs-rework", item["needsRework"])) if on]
        if item["fixPr"]:
            flags.append(f"push a fix to PR #{item['fixPr']}")
        if item["priority"]:
            flags.append(item["priority"])
        print(f"  #{item['number']:<4} [{', '.join(flags)}] {item['title']}")
    return 0


def _each_issue(args: argparse.Namespace, action) -> int:
    numbers = _parse_int_list(args.issues)
    if not numbers:
        raise PipelineError("Pass at least one issue number with --issues")
    failed = 0
    for num in numbers:
        ok, message = action(num)
        print(f"{'✅' if ok else '❌'} {message}")
        failed += not ok
    return 1 if failed else 0


def _ask_for_claim(repo: str, number: int, login: str, name: str = "") -> Tuple[bool, str]:
    """Claim as a contributor, who may not set labels: comment `/claim`, and wait for claim.yml to answer."""
    theirs = support.other_team(repo, number, login, name)
    if theirs:
        return False, f"Issue #{number} is held by {theirs}."
    support.add_comment(repo, number, f"/claim {name}".strip())
    for _ in range(CLAIM_ANSWER_TRIES):
        time.sleep(CLAIM_ANSWER_SECONDS)
        issue = support.gh_api(f"repos/{repo}/issues/{number}")
        holder = issue_claim(issue.get("labels"), issue.get("assignees") or [])
        if holder["owner"] == login:
            theirs = support.other_team(repo, number, login, name)
            if theirs:
                return False, f"Issue #{number} is held by {theirs}."
            return True, f"Claimed issue #{number}."
        if holder["owner"]:
            return False, f"Issue #{number} is held by {holder['label']}."
    return False, f"No answer yet. Start only once issue #{number} has the tag claimed:{login}. Its comments say if the claim was refused"


def cmd_claim(args: argparse.Namespace) -> int:
    owner, name = _need_owner(args), _team_name(args)
    direct = not args.as_person and support.can_write(args.repo)
    if not args.as_person:
        login = support.signed_in_login()
        if owner != login:
            raise PipelineError(f"CWC_TEAM is your GitHub login, @{login}. Put your team name in CWC_TEAM_NAME")
        if not direct:
            return _each_issue(args, lambda n: _ask_for_claim(args.repo, n, owner, name))
    def claim(n: int) -> Tuple[bool, str]:
        refusal = _over_limit(args, owner, name, n) if args.max_open else ""
        if refusal:
            return False, refusal
        return support.claim_issue(
            args.repo, n, owner, args.branch or (f"fix/issue-{n}" if direct else ""), args.files, name
        )

    return _each_issue(args, claim)


def _over_limit(args: argparse.Namespace, owner: str, name: str, number: int) -> str:
    """Why this contributor may not take one more issue. Empty when they may."""
    account = [
        i["number"] for i in support.list_open_issues(args.repo)
        if issue_claim(i.get("labels"), i.get("assignees") or [])["owner"] == owner
    ]
    held = [n for n in account if not support.other_team(args.repo, n, owner, name)]
    if number in account:
        return ""  # claim_issue says whose it is
    if len(account) >= MAX_CLAIMS_PER_ACCOUNT:
        return f"The account @{owner} already holds {len(account)} open issues, the most for one account. Finish or release one first"
    if len(held) >= args.max_open:
        return f"You already hold {len(held)} open issues ({', '.join(f'#{n}' for n in held)}). Finish or release one first"
    return ""


def cmd_release_claim(args: argparse.Namespace) -> int:
    owner = "" if args.as_admin else _need_owner(args)
    return _each_issue(args, lambda n: support.release_claim(args.repo, n, owner, args.as_admin, args.reason))


def cmd_pause(args: argparse.Namespace) -> int:
    owner = _need_owner(args)
    return _each_issue(args, lambda n: support.set_paused(args.repo, n, owner, args.command == "pause"))


def cmd_prepare_worktrees(args: argparse.Namespace) -> int:
    owner = _need_owner(args)
    selected = _plan(args)
    if not selected:
        print("No issues are ready for this team.")
        return 0
    _run(["git", "fetch", "origin", "--quiet"])
    WORKTREES_DIR.mkdir(parents=True, exist_ok=True)
    prepared: List[Dict[str, Any]] = []
    for item in selected:
        num = item["number"]
        wt_path = WORKTREES_DIR / f"issue-{num}"
        if wt_path.exists():
            # It may hold unfinished work from before a pause, so never replace it.
            print(f"ℹ️  Keeping existing worktree {wt_path}", file=sys.stderr)
            prepared.append({"number": num, "branch": item["branch"], "worktree": str(wt_path), "title": item["title"]})
            continue
        ok, message = support.claim_issue(args.repo, num, owner, item["branch"])
        print(message, file=sys.stderr)
        if not ok:
            continue
        branch = item["branch"]
        remote_ref = f"origin/{branch}"
        remote_exists = _run(["git", "rev-parse", "--verify", "--quiet", remote_ref], check=False, capture=True).returncode == 0
        if remote_exists and item["needsRework"] and not item["fixPr"]:
            branch, remote_exists = f"{branch}-r{int(time.time())}", False
        elif remote_exists and not item["claimedByUs"]:
            branch, remote_exists = f"{branch}-{owner}", False
        # Our own pushed work continues where it stopped; everything else starts from main.
        _run(["git", "worktree", "add", "-B", branch, str(wt_path), remote_ref if remote_exists else "origin/main"], capture=True)

        issue = support.gh_api(f"repos/{args.repo}/issues/{num}")
        comments = [
            f"### Comment by @{(c.get('user') or {}).get('login', '')} ({c.get('created_at', '')})\n\n{c.get('body', '')}\n"
            for c in support.list_comments(args.repo, num)
        ]
        (wt_path / ".issue_brief.md").write_text(
            f"# Issue #{num}: {issue.get('title')}\n\n"
            f"- **URL:** {issue.get('html_url')}\n- **Branch:** `{branch}`\n"
            f"- **Priority:** {item['priority'] or 'standard'}{' (rework requested)' if item['needsRework'] else ''}\n\n"
            f"## Description\n\n{issue.get('body') or '_No body._'}\n"
            + ("\n## Comments\n\n" + "\n---\n".join(comments) if comments else ""),
            encoding="utf-8",
        )
        prepared.append({"number": num, "branch": branch, "worktree": str(wt_path), "title": item["title"]})

    if args.json:
        print(json.dumps({"worktrees": prepared}, indent=2))
    else:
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Issue claims and PRs for the teams of Chilling with Chai.")
    parser.add_argument("--repo", default=DEFAULT_REPO, help=f"GitHub repo (default: {DEFAULT_REPO})")
    parser.add_argument("--team", default=os.environ.get("CWC_TEAM", ""), help="your GitHub login (default: $CWC_TEAM)")
    parser.add_argument("--team-name", default=os.environ.get("CWC_TEAM_NAME", ""), help="the team name to show (default: $CWC_TEAM_NAME)")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, func, text in (
        ("plan-fixes", cmd_plan_fixes, "List issues this team may work on"),
        ("prepare-worktrees", cmd_prepare_worktrees, "Claim issues and create a worktree for each"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--max-parallel", type=int, default=3)
        p.add_argument("--issues", default="", help="Only these issue numbers (comma-separated)")
        p.add_argument("--json", action="store_true")
        p.set_defaults(func=func)

    p_clean = sub.add_parser("cleanup-worktrees", help="Remove .worktrees/issue-* directories")
    p_clean.set_defaults(func=cmd_cleanup_worktrees)

    p_claim = sub.add_parser("claim", help="Claim issues for this team")
    p_claim.add_argument("--issues", required=True)
    p_claim.add_argument("--branch", default="", help="Branch the work happens on (default: fix/issue-N)")
    p_claim.add_argument("--files", default="", help="Files you expect to change")
    p_claim.add_argument("--as-person", action="store_true", help="Claim for that account, as claim.yml does for a /claim comment")
    p_claim.add_argument("--max-open", type=int, default=0, help="Refuse when this many open issues are already held")
    p_claim.set_defaults(func=cmd_claim)

    p_rel = sub.add_parser("release-claim", help="Give up a claim when the work is dropped")
    p_rel.add_argument("--issues", required=True)
    p_rel.add_argument("--reason", default="")
    p_rel.add_argument("--as-admin", action="store_true", help="Release someone else's claim because Admin asked")
    p_rel.set_defaults(func=cmd_release_claim)

    for name, text in (("pause", "Keep the claim and come back later"), ("resume", "Continue a paused claim")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--issues", required=True)
        p.set_defaults(func=cmd_pause)

    p_issue = sub.add_parser("open-issue", help="Open an issue")
    p_issue.add_argument("--labels", default="")
    p_issue.set_defaults(func=cmd_open_issue)
    p_pr = sub.add_parser("open-pr", help="Open a PR to main for issues this team claimed")
    p_pr.add_argument("--head", required=True, help="The pushed branch")
    p_pr.add_argument("--draft", action="store_true")
    p_pr.set_defaults(func=cmd_open_pr)
    for p in (p_issue, p_pr):
        p.add_argument("--title", required=True)
        p.add_argument("--body", default="")
        p.add_argument("--body-file", default="")

    for name, func, text, results in (
        ("record-review", cmd_record_review, "Comment your review of somebody else's PR", ("ok", "findings")),
        ("record-check", cmd_record_check, "Record the full check (needs write access)", ("pass", "rework")),
        ("answer-review", cmd_answer_review, "Answer the findings of a review of your PR", ()),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--pr", type=int, required=True)
        if results:
            p.add_argument("--commit", required=True, help="The full id of the commit you tried")
            p.add_argument("--result", choices=results, required=True)
        p.add_argument("--body", default="", help="What you tried, saw and did not test")
        p.add_argument("--body-file", default="")
        p.set_defaults(func=func)
    p_job = sub.add_parser("job-done", help="Say that a job that is due has been done. The note is public")
    p_job.add_argument("--job", required=True)
    p_job.add_argument("--commit", required=True, help="The full id of the commit on main that you reviewed")
    p_job.add_argument("--note", default="")
    p_job.set_defaults(func=cmd_job_done)
    for name, func, text in (
        ("plan-checks", cmd_plan_checks, "List the PRs to check or merge now"),
        ("update-pending", cmd_update_pending, "Free stale claims and rewrite the page of pending work (pending.yml)"),
        ("start-checks", cmd_start_checks, "Say which PRs' checks start now (pending.yml)"),
    ):
        sub.add_parser(name, help=text).set_defaults(func=func)

    p_credits = sub.add_parser("remove-credits", help="Remove tool credits from the post in a GitHub event (credits.yml)")
    p_credits.add_argument("--event-file", required=True)
    p_credits.set_defaults(func=cmd_remove_credits)

    return parser


# Credits that tools add on their own: "Generated with [Tool](link)", co-author and session lines, links to a session.
_TOOLS = r"(?:claude|anthropic|antigravity|gemini|copilot|codex|chatgpt|openai|cursor|windsurf|devin|aider)"
_CREDIT_LINE_RE = re.compile(
    r"(?:<\w+>|[\W_])*"
    r"(?:co-authored-by:.*"
    rf"|{_TOOLS}[\w-]*-session:.*"
    r"|(?:generated|created|made|written|built|opened|validated)\s+(?:by|with|using|in)\s+"
    rf"(?:\[[^\]]*\]\(https?://[^)]*\)|(?:the\s+)?{_TOOLS}\b(?:\s+\w+)?)"
    rf"|https?://(?:[\w-]+\.)*{_TOOLS}\.\w+\S*)"
    r"(?:</\w+>|[\W_])*",
    re.I,
)
_CREDIT_INLINE_RE = re.compile(r"<!--\s*claude-projects-attribution.*?-->|https?://claude\.ai/\S*?session_\w+", re.I | re.S)


def _without_credits(text: str) -> str:
    lines = _CREDIT_INLINE_RE.sub("", text).split("\n")
    kept = [line for line in lines if not _CREDIT_LINE_RE.fullmatch(line)]
    if len(kept) == len(lines) and "\n".join(lines) == text:
        return text
    return re.sub(r"\n---\s*\Z", "", "\n".join(kept).rstrip()).rstrip()


def _public_text(args: argparse.Namespace) -> str:
    text = _without_credits(args.body).strip()
    if not args.title.strip() or len(text) < 20:
        raise PipelineError("Give a --title and a --body or --body-file that explains it")
    return text + "\n"


def cmd_open_issue(args: argparse.Namespace) -> int:
    labels = [x.strip() for x in args.labels.split(",") if x.strip()]
    if any(x.lower() in PRIORITY_ORDER or x.lower().startswith("claimed:") for x in labels):
        raise PipelineError("Admin prioritizes issues, and `claim` adds the claim. Leave those labels out")
    issue = support.gh_api(
        f"repos/{args.repo}/issues", "POST",
        {"title": args.title.strip(), "body": _public_text(args), "labels": labels},
    )
    print(f"Opened issue #{issue['number']}: {issue.get('html_url')}")
    return 0


def cmd_open_pr(args: argparse.Namespace) -> int:
    owner, body = _need_owner(args), _public_text(args)
    issues = {int(i["number"]): i for i in support.list_open_issues(args.repo)}
    claims = {n: issue_claim(i.get("labels"), i.get("assignees") or []) for n, i in issues.items()}
    holder, problems = pr_claim_problems(declared_issue_numbers(args.title, body), claims, owner, "MEMBER")
    if problems or holder != owner:
        raise PipelineError("; ".join(problems) or f"its issues are claimed by {holder}, not by {owner}")
    name = _team_name(args)
    for number in declared_issue_numbers(args.title, body):
        theirs = support.other_team(args.repo, number, owner, name)
        if theirs:
            raise PipelineError(f"issue #{number} is held by {theirs}")
    if name:
        body = f"From {name} (@{owner}).\n\n{body}"
    pr = support.gh_api(
        f"repos/{args.repo}/pulls", "POST",
        {"title": args.title.strip(), "body": body, "head": args.head, "base": "main", "draft": args.draft},
    )
    print(f"Opened PR #{pr['number']}: {pr.get('html_url')}")
    return 0


def _said(args: argparse.Namespace) -> str:
    if len(args.body.strip()) < 20:
        raise PipelineError("Say in --body or --body-file what you tried and what you saw")
    name = _team_name(args)
    return f"From {name}.\n\n{args.body}" if name else args.body


def cmd_record_review(args: argparse.Namespace) -> int:
    print(pending_work.record_review(args.repo, args.pr, args.commit, args.result, _said(args)))
    return 0


def cmd_record_check(args: argparse.Namespace) -> int:
    print(pending_work.record_check(args.repo, args.pr, args.commit, args.result, _said(args)))
    return 0


def cmd_answer_review(args: argparse.Namespace) -> int:
    print(pending_work.answer_review(args.repo, args.pr, _said(args)))
    return 0


def cmd_job_done(args: argparse.Namespace) -> int:
    print(pending_work.job_done(args.repo, args.job, args.commit, args.note))
    return 0


def cmd_plan_checks(args: argparse.Namespace) -> int:
    plan = pending_work.plan_checks(args.repo)
    if not plan:
        print("No PRs are ready for the full check.")
    for item in plan:
        fork = ", from outside: read it, never run it" if item["fromFork"] else ""
        print(f"  #{item['number']:<4} [{item['action']}] {item['title']} (by {item['author']}, {item['commit']}{fork})")
    return 0


def cmd_update_pending(args: argparse.Namespace) -> int:
    print("\n".join(pending_work.update_page(args.repo)))
    return 0


def cmd_start_checks(args: argparse.Namespace) -> int:
    print("prs=" + " ".join(str(n) for n in pending_work.start_checks(args.repo)))  # pending.yml reads this line
    return 0


def cmd_remove_credits(args: argparse.Namespace) -> int:
    event = json.loads(Path(args.event_file).read_text(encoding="utf-8"))
    post = event.get("comment") or event.get("pull_request") or event.get("issue")
    if post:
        path = post["url"].split("api.github.com/", 1)[-1]
    else:  # started by hand for an older issue or PR
        path = f"repos/{args.repo}/issues/{int(event['inputs']['number'])}"
    body = (support.gh_api(path) or {}).get("body") or ""
    cleaned = _without_credits(body)
    if cleaned and cleaned != body:
        support.gh_api(path, "PATCH", {"body": cleaned})
        print(f"Removed a tool credit from {path}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "body_file", ""):
            args.body = Path(args.body_file).read_text(encoding="utf-8")
        for name in ("title", "body", "reason", "files", "note"):
            if isinstance(getattr(args, name, None), str):
                setattr(args, name, _without_credits(getattr(args, name)))
        return int(args.func(args))
    except PipelineError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
