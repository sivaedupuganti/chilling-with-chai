"""The work that waits for somebody: what is open, which agent does it, and when our own check may start.

GitHub holds everything. Nobody registers, and no run is recorded: the page of pending work is built from
issues, PRs and a few hidden marks in comments. Guide: docs/JOIN_WITH_AGENTS.md. Commands: release_pipeline.py.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from scripts import release_notices
from scripts import release_support as support
from scripts.release_support import PipelineError
from server.claims import (PENDING_LABEL, WORKFLOW_LOGIN, WRITE_ASSOCIATIONS, issue_claim, label_names,
                           linked_issue_numbers)

ROLES_DIR = support.REPO_ROOT / ".agents" / "agents"
REWORK_LABEL = "needs-rework"
NEEDS_HUMAN_LABEL = "needs-human"
NEEDS_ADMIN_LABEL = "needs-admin"  # changes the rules that agents follow
PRIORITY_LABELS = ("p0", "urgent", "p1", "priority:high", "prioritized")
URGENT_LABELS = {"p0", "urgent"}
REVIEW_WAIT = timedelta(0)  # how long our check leaves a ready PR to contributors' reviews and answers
CLAIM_EXPIRES = timedelta(hours=6)  # a claim without a PR after this long is freed
# What agents are told and what limits them. A PR that changes any of it is blocked until Admin merges it.
# .github/CODEOWNERS lists the same paths.
RULE_PATHS = (".github/", ".agents/", ".claude/", ".gemini/", ".cursor", "AGENTS.md", "CLAUDE.md", "GEMINI.md",
              "CONTRIBUTING.md", "SECURITY.md", "docs/JOIN_WITH_AGENTS.md", "docs/RELEASE_PROCESS.md",
              "scripts/pending_work.py", "scripts/release_", "server/claims.py")
# Admin merges changes to these too, so that agents cannot loosen their own limits.
ADMIN_PATHS = (*RULE_PATHS, "Dockerfile", "scripts/deploy_", "scripts/request_approval.sh",
               "scripts/stage_evidence.mjs", "scripts/live_check/")

_REVIEW_RE = re.compile(r"\A<!-- review:(ok|findings):([0-9a-f]{40}) -->")
_ANSWER_RE = re.compile(r"\A<!-- review-answered:([0-9a-f]{40}) -->")
_CHECK_RE = re.compile(r"\A<!-- check:(pass|rework):([0-9a-f]{40}) -->")
_STARTED_RE = re.compile(r"\A<!-- check-started:([0-9a-f]{40}) -->")
_JOB_RE = re.compile(r"\A<!-- job-done:([\w-]+):([0-9a-f]{40}) -->")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _time(text: Any) -> datetime:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def _login(item: Dict[str, Any]) -> str:
    return str((item.get("user") or {}).get("login") or "").lower()


def _can_write(comment: Dict[str, Any]) -> bool:
    return str(comment.get("author_association") or "").upper() in WRITE_ASSOCIATIONS


def _labels(item: Dict[str, Any]) -> set:
    return {n.lower() for n in label_names(item.get("labels"))}


def _clean(text: str) -> str:
    """One plain line: no table breaks, HTML, or mentions that would notify somebody."""
    return " ".join(re.sub(r"[|<>`@]", " ", str(text)).split())[:160]


# ---------------------------------------------------------------------------
# Jobs that come back: a role file with `every_days`
# ---------------------------------------------------------------------------


def periodic_jobs(folder: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Role name -> how often it is due, and whether only Admin's agents run it.

    Adding a role file with `every_days` adds the job to the page.
    """
    jobs: Dict[str, Dict[str, Any]] = {}
    for path in sorted((folder or ROLES_DIR).glob("*.md")):
        front = path.read_text(encoding="utf-8").split("---", 2)
        found = re.search(r"^every_days:\s*(\d+(?:\.\d+)?)\s*$", front[1] if len(front) == 3 else "", re.M)
        if found:
            admin = bool(re.search(r"^run_by:\s*admin\s*$", front[1], re.M))
            jobs[path.stem] = {"days": float(found.group(1)), "admin": admin}
    return jobs


def last_done(comments: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """The newest "done" mark of each job, from the comments under the page."""
    done: Dict[str, Dict[str, Any]] = {}
    jobs = periodic_jobs()
    for comment in sorted(comments, key=lambda c: int(c["id"])):
        mark = _JOB_RE.match(str(comment.get("body") or ""))
        if mark and (_can_write(comment) or not jobs.get(mark.group(1), {}).get("admin")):
            done[mark.group(1)] = {"commit": mark.group(2), "by": _login(comment), "at": _time(comment["created_at"])}
    return done


def find_page(repo: str) -> int:
    found = support.gh_list(f"repos/{repo}/issues?state=open&labels={PENDING_LABEL}")
    # Only the page that our workflow created counts: anybody can open an issue.
    return min((int(i["number"]) for i in found if "pull_request" not in i and _login(i) == "github-actions[bot]"), default=0)


def job_done(repo: str, job: str, commit: str, note: str) -> str:
    if job not in periodic_jobs():
        raise PipelineError(f"{job} is not a job. Jobs are the role files with `every_days`: {', '.join(periodic_jobs())}")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise PipelineError("Give the full id of the commit on main that you reviewed")
    if periodic_jobs()[job]["admin"]:
        with support.ignore_missing():
            permissions = (support.gh_api(f"repos/{repo}") or {}).get("permissions") or {}
            if not permissions.get("push"):
                raise PipelineError(f"Only Admin's agents run {job}")
    page = find_page(repo)
    if not page:
        raise PipelineError("There is no page of pending work yet. The Pending work workflow creates it")
    text = f"<!-- job-done:{job}:{commit} -->\n`{job}` done up to `{commit[:7]}`."
    support.add_comment(repo, page, text + (f" {_clean(note)}" if _clean(note) else ""))
    return f"Recorded {job} as done"


# ---------------------------------------------------------------------------
# PRs: reviews by contributors, then our full check
# ---------------------------------------------------------------------------


def _open_prs(repo: str) -> List[Dict[str, Any]]:
    raw = support.gh_list(f"repos/{repo}/pulls?state=open")
    return [{**support.normalize_pr(p, repo), "createdAt": p.get("created_at")} for p in raw]


def _pr(repo: str, number: int) -> Dict[str, Any]:
    pr = support.normalize_pr(support.gh_api(f"repos/{repo}/pulls/{number}"), repo)
    if pr["state"] != "open":
        raise PipelineError(f"PR #{number} is not open")
    return pr


def read_marks(pr: Dict[str, Any], comments: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """What the comments of a PR say about its newest commit.

    Anybody but the author may review. Only the author answers a review, and only somebody with write access
    records the full check.
    """
    head, author = pr["headSha"], pr["author"]["login"].lower()
    marks: Dict[str, Any] = {"reviewed": False, "review": "", "findings": False, "check": "", "started": False}
    for comment in sorted(comments, key=lambda c: int(c["id"])):
        body = str(comment.get("body") or "")
        if review := _REVIEW_RE.match(body):
            # Our agents can share one account, so a review from the author's login counts only as a note.
            if _login(comment) != author:
                marks["reviewed"] = True
                if review.group(2) == head:
                    marks["review"] = review.group(1)
                    marks["findings"] = marks["findings"] or review.group(1) == "findings"  # until the author answers
        elif (answer := _ANSWER_RE.match(body)) and _login(comment) == author and answer.group(1) == head:
            marks["findings"] = False
        elif (check := _CHECK_RE.match(body)) and _can_write(comment) and check.group(2) == head:
            marks["check"] = check.group(1)
        elif (started := _STARTED_RE.match(body)) and started.group(1) == head \
                and (_login(comment) == WORKFLOW_LOGIN or _can_write(comment)):  # GitHub gives the workflow no write role
            marks["started"] = True
    return marks


def is_urgent(repo: str, pr: Dict[str, Any]) -> bool:
    for number in linked_issue_numbers(pr["headRefName"], pr["title"], pr["body"]):
        with support.ignore_missing():
            if _labels(support.gh_api(f"repos/{repo}/issues/{number}") or {}) & URGENT_LABELS:
                return True
    return False


def ready_since(repo: str, pr: Dict[str, Any]) -> datetime:
    """When the PR last became reviewable: opened, left draft, sent back and fixed, or got a new commit."""
    events = support.gh_list(f"repos/{repo}/issues/{pr['number']}/events")
    times = [
        _time(e["created_at"]) for e in events
        if e.get("event") == "ready_for_review"
        or (e.get("event") == "unlabeled" and (e.get("label") or {}).get("name") == REWORK_LABEL)
    ]
    commit = support.gh_api(f"repos/{repo}/commits/{pr['headSha']}") or {}
    if commit.get("commit"):
        times.append(_time(commit["commit"]["committer"]["date"]))
    if pr.get("createdAt"):
        times.append(_time(pr["createdAt"]))
    return max((t for t in times if t <= _now()), default=_now())


def check_may_start(repo: str, pr: Dict[str, Any], marks: Dict[str, Any]) -> bool:
    """Contributors' reviews can't block. The check starts once a PR has been ready for REVIEW_WAIT.

    While there is a wait, a review that needs no answer, or was answered, ends it, and a P0 fix never waits.
    """
    if marks["check"]:
        return False
    if is_urgent(repo, pr) or _now() - ready_since(repo, pr) >= REVIEW_WAIT:
        return True
    return marks["reviewed"] and not marks["findings"]  # a review of an earlier commit: this one is the answer


def _is_ready(pr: Dict[str, Any]) -> bool:
    return not pr["isDraft"] and pr["baseRefName"] == "main" and REWORK_LABEL not in _labels(pr)


def _touches(repo: str, pr: Dict[str, Any], paths: Tuple[str, ...]) -> bool:
    files = support.gh_list(f"repos/{repo}/pulls/{pr['number']}/files")
    return any(str(f.get(key) or "").startswith(paths) for f in files for key in ("filename", "previous_filename"))


def needs_admin(repo: str, pr: Dict[str, Any]) -> bool:
    return _touches(repo, pr, ADMIN_PATHS if pr["sameRepo"] else (*ADMIN_PATHS, "scripts/"))


def blocked_for_rules(repo: str, pr: Dict[str, Any]) -> bool:
    """A PR from outside that changes what agents follow. No agent reviews, runs or merges it."""
    return not pr["sameRepo"] and _touches(repo, pr, RULE_PATHS)


def mark_rule_changes(repo: str, prs: Sequence[Dict[str, Any]]) -> List[str]:
    """Block each PR that changes agents' rules with a label, so that everybody sees it at once."""
    log = []
    for pr in prs:
        touches, marked = _touches(repo, pr, RULE_PATHS), NEEDS_ADMIN_LABEL in _labels(pr)
        if touches and not marked:
            support.add_labels(repo, pr["number"], [NEEDS_ADMIN_LABEL])
            support.add_comment(repo, pr["number"], "Blocked: this changes what agents are told or what limits them. Only Admin can merge it.")
            log.append(f"Blocked #{pr['number']}")
        elif marked and not touches:
            support.remove_label(repo, pr["number"], NEEDS_ADMIN_LABEL)
    return log


def fixed_and_answered(pr: Dict[str, Any], comments: Sequence[Dict[str, Any]]) -> bool:
    """The full check sent it back, there is a newer commit, and the author answered after that check."""
    author, sent_back, answered = pr["author"]["login"].lower(), "", False
    for comment in sorted(comments, key=lambda c: int(c["id"])):
        body = str(comment.get("body") or "")
        if (check := _CHECK_RE.match(body)) and _can_write(comment):
            sent_back, answered = check.group(2) if check.group(1) == "rework" else "", False
        elif _ANSWER_RE.match(body) and _login(comment) == author:
            answered = True
    return bool(sent_back) and answered and sent_back != pr["headSha"]


def clear_answered_rework(repo: str, prs: Sequence[Dict[str, Any]]) -> List[str]:
    """Authors from a fork can't remove the label, so it comes off here once they fixed their PR and answered."""
    log = []
    for pr in prs:
        if pr["sameRepo"] or REWORK_LABEL not in _labels(pr):
            continue
        if fixed_and_answered(pr, support.list_comments(repo, pr["number"])):
            support.remove_label(repo, pr["number"], REWORK_LABEL)
            log.append(f"Ready to check again: #{pr['number']}")
    return log


def plan_checks(repo: str) -> List[Dict[str, Any]]:
    """For our own checker: the PRs to check now, and the ones that passed and wait for a merge."""
    plan = []
    for pr in filter(_is_ready, _open_prs(repo)):
        if blocked_for_rules(repo, pr):
            continue
        marks = read_marks(pr, support.list_comments(repo, pr["number"]))
        if marks["check"] == "pass":
            action = "admin-merges" if needs_admin(repo, pr) else "merge"
        elif check_may_start(repo, pr, marks):
            action = "check" if pr["sameRepo"] else "read-only"
        else:
            continue
        plan.append({"number": pr["number"], "action": action, "commit": pr["headSha"], "title": pr["title"],
                     "author": pr["author"]["login"], "fromFork": not pr["sameRepo"]})
    return plan


def record_review(repo: str, number: int, commit: str, result: str, body: str) -> str:
    """A review by a contributor's agent. It is a comment and nothing more."""
    pr = _pr(repo, number)
    if commit != pr["headSha"]:
        raise PipelineError(f"PR #{number} is now at {pr['headSha']}. Review that commit, and give its full id")
    heading = "Review: nothing found" if result == "ok" else "Review: findings"
    support.add_comment(repo, number, f"<!-- review:{result}:{commit} -->\n**{heading}** for `{commit}`.\n\n{body.strip()}")
    return f"Recorded your review of PR #{number}"


def answer_review(repo: str, number: int, body: str) -> str:
    """The author's answer to the findings: what was fixed, and why the rest is left."""
    pr = _pr(repo, number)
    support.add_comment(repo, number, f"<!-- review-answered:{pr['headSha']} -->\n**Answer to the review.**\n\n{body.strip()}")
    return f"Answered the review of PR #{number}"


def record_check(repo: str, number: int, commit: str, result: str, body: str) -> str:
    """Our own full check, which decides about the merge. It counts only from an account with write access."""
    pr = _pr(repo, number)
    if commit != pr["headSha"]:
        raise PipelineError(f"PR #{number} is now at {pr['headSha']}. Check that commit, and give its full id")
    heading = "Check passed" if result == "pass" else "Needs rework"
    support.add_comment(repo, number, f"<!-- check:{result}:{commit} -->\n**{heading}** for `{commit}`.\n\n{body.strip()}")
    if result == "rework":
        support.add_labels(repo, number, [REWORK_LABEL])
    return f"Recorded: {heading.lower()} for PR #{number}"


def holds_its_issue(repo: str, pr: Dict[str, Any]) -> bool:
    """Whether the author holds the claim of an issue the PR fixes. Only Admin's priorities can be claimed."""
    author = pr["author"]["login"].lower()
    for number in linked_issue_numbers(pr["headRefName"], pr["title"], pr["body"]):
        with support.ignore_missing():
            issue = support.gh_api(f"repos/{repo}/issues/{number}") or {}
            if support.issue_claim(issue.get("labels"), issue.get("assignees") or [])["owner"] == author:
                return True
    return False


def start_checks(repo: str) -> List[int]:
    """PRs whose check can be started now, each commit once.

    A PR from a fork is only read, never run. It starts here when its author holds the issue, so that
    not just anybody can start an agent. Other forks are left to the hourly run.
    """
    numbers = []
    for pr in filter(_is_ready, _open_prs(repo)):
        if not pr["sameRepo"] and (blocked_for_rules(repo, pr) or not holds_its_issue(repo, pr)):
            continue
        marks = read_marks(pr, support.list_comments(repo, pr["number"]))
        if marks["started"] or not check_may_start(repo, pr, marks):
            continue
        support.add_comment(repo, pr["number"], f"<!-- check-started:{pr['headSha']} -->\nThe full check of this commit starts now.")
        numbers.append(pr["number"])
    return numbers


# ---------------------------------------------------------------------------
# Claims that nobody acts on
# ---------------------------------------------------------------------------


def free_stale_claims(repo: str, issues: Sequence[Dict[str, Any]], prs: Sequence[Dict[str, Any]]) -> List[str]:
    """Release each claim that is 6 hours old and has no open PR."""
    with_pr = {n for pr in prs for n in linked_issue_numbers(pr["headRefName"], pr["title"], pr["body"])}
    log = []
    for issue in issues:
        number = int(issue["number"])
        claim = issue_claim(issue.get("labels"), issue.get("assignees") or [])
        if number in with_pr or not claim["owner"] or NEEDS_HUMAN_LABEL in _labels(issue):
            continue
        claims = support._active_claim_comments(repo, number)
        if not claims or _now() - _time(claims[-1]["created_at"]) < CLAIM_EXPIRES:
            continue  # a tag or assignee set by hand has no claim comment, and stays
        ok, message = support.release_claim(repo, number, "", as_admin=True, reason="No PR after 6 hours, so it is free again.")
        if ok:
            issue["labels"] = [{"name": n} for n in label_names(issue.get("labels")) if not n.startswith("claimed:") and n != "paused"]
            issue["assignees"] = []
            log.append(message)
    return log


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------


def _waiting_releases(repo: str) -> List[Dict[str, Any]]:
    try:
        return (support.gh_api(f"repos/{repo}/actions/workflows/publish.yml/runs?status=waiting") or {}).get("workflow_runs") or []
    except PipelineError:
        return []


def _issue_line(issue: Dict[str, Any], extra: str = "") -> str:
    return f"- #{issue['number']} {_clean(issue.get('title'))}{extra}"


def _priority(issue: Dict[str, Any]) -> Tuple[int, int]:
    ranks = [PRIORITY_LABELS.index(n) for n in _labels(issue) if n in PRIORITY_LABELS]
    return (min(ranks, default=len(PRIORITY_LABELS)), int(issue["number"]))


def render_page(repo: str, issues: List[Dict[str, Any]], prs: List[Dict[str, Any]], done: Dict[str, Dict[str, Any]]) -> str:
    guide = f"https://github.com/{repo}/blob/main/docs/JOIN_WITH_AGENTS.md"
    issues = [i for i in issues if PENDING_LABEL not in _labels(i)]
    with_pr = {n for pr in prs for n in linked_issue_numbers(pr["headRefName"], pr["title"], pr["body"])}
    pick, review, fix, admin = [], [], [], []

    for issue in sorted(issues, key=_priority):
        names = _labels(issue)
        if NEEDS_HUMAN_LABEL in names:
            admin.append(_issue_line(issue, " (sent back twice)"))
        elif names & set(PRIORITY_LABELS) and issue["number"] not in with_pr and \
                not issue_claim(issue.get("labels"), issue.get("assignees") or [])["owner"]:
            pick.append(_issue_line(issue, f" ({next(n for n in PRIORITY_LABELS if n in names)})"))
    unsorted = [i for i in issues if not _labels(i) & {*PRIORITY_LABELS, NEEDS_HUMAN_LABEL}]
    if unsorted:
        admin.append(f"- {len(unsorted)} issues have no priority yet: " + ", ".join(f"#{i['number']}" for i in unsorted[:20]))

    for pr in prs:
        if pr["isDraft"] or pr["baseRefName"] != "main":
            continue
        if blocked_for_rules(repo, pr):
            admin.append(_issue_line(pr, ": blocked, it changes what agents follow"))
            continue
        marks = read_marks(pr, support.list_comments(repo, pr["number"]))
        line = _issue_line(pr, f", at `{pr['headSha'][:7]}`")
        if REWORK_LABEL in _labels(pr) or marks["check"] == "rework":
            fix.append(line + ": sent back by the full check")
        elif marks["check"] == "pass":
            if needs_admin(repo, pr):
                admin.append(line + ": passed, and only you merge it")
        elif not marks["review"]:
            review.append(line)
        elif marks["findings"]:
            fix.append(line + ": answer the review's findings")

    jobs = []
    for job, spec in periodic_jobs().items():
        last = done.get(job)
        if not last or _now() - last["at"] >= timedelta(days=spec["days"]):
            when = f"last done {last['at']:%b %d} by {last['by']}, up to `{last['commit'][:7]}`" if last else "never done"
            (admin if spec["admin"] else jobs).append(f"- `{job}`, due every {spec['days']:g} days: {when}")
    for run in _waiting_releases(repo):
        admin.append(f"- A version waits for your approval: [{_clean(run.get('display_title'))}]({run.get('html_url')})")

    def section(title: str, role: str, anchor: str, lines: List[str]) -> List[str]:
        head = f"## {title} ({len(lines)})"
        who = f"Agent: `{role}`. " if role else "Each line names its agent. "
        how = f"{who}[How to set it up]({guide}#{anchor})." if anchor else ""
        return [head, *([how, ""] if how else []), *(lines or ["Nothing right now."]), ""]

    return "\n".join([
        f"Work that waits for somebody. Pick any of it: [how to join with your own agent]({guide}).",
        "A workflow rewrites this page, so don't edit it.", "",
        *section("Issues to pick up", "issue-fixer", "fix-an-issue", pick),
        *section("PRs that need a review", "second-reviewer", "review-a-pr", review),
        *section("PRs to fix, by their authors", "issue-fixer", "fix-an-issue", fix),
        *section("Jobs that are due", "", "do-a-job-that-is-due", jobs),
        *section("Waiting on Admin", "", "", admin),
        f"_Updated {_now():%b %d, %H:%M} UTC_",
    ])


def update_page(repo: str) -> List[str]:
    """What the Pending work workflow does: free stale claims, then rewrite the page and tell Admin if releases stopped."""
    issues, prs = support.list_open_issues(repo), _open_prs(repo)
    log = [*mark_rule_changes(repo, prs), *clear_answered_rework(repo, prs), *free_stale_claims(repo, issues, prs)]
    prs = _open_prs(repo)
    page = find_page(repo)
    comments = support.list_comments(repo, page) if page else []
    done = last_done(comments)
    body = render_page(repo, issues, prs, done)
    if page:
        support.gh_api(f"repos/{repo}/issues/{page}", "PATCH", {"body": body})
        return [*log, f"Updated #{page}", *release_notices.tell_admin(repo, page, comments, _now())]
    support.ensure_label(repo, PENDING_LABEL)
    made = support.gh_api(f"repos/{repo}/issues", "POST", {"title": "Pending work", "body": body, "labels": [PENDING_LABEL]})
    return [*log, f"Created #{made['number']}"]
