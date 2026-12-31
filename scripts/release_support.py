"""GitHub access and issue claims for release_pipeline.py.

GitHub calls use the REST API through `gh api`, so every team's sign-in works the same way.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.claims import (  # noqa: E402
    CLAIM_LABEL_PREFIX,
    PAUSED_LABEL,
    PENDING_LABEL,
    TEAM_LABEL_PREFIX,
    WRITE_ASSOCIATIONS,
    issue_claim,
    label_names,
    pr_association,
)


class PipelineError(RuntimeError):
    """A step could not be completed; the message is safe to show as is."""


class GitHubError(PipelineError):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def run(
    cmd: List[str],
    cwd: Optional[Path] = None,
    check: bool = True,
    capture: bool = False,
    stdin: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
) -> subprocess.CompletedProcess:
    full_env = {**os.environ, **(env or {})}
    if not full_env.get("CLOUDSDK_PYTHON") and os.access("/opt/homebrew/bin/python3.13", os.X_OK):
        full_env["CLOUDSDK_PYTHON"] = "/opt/homebrew/bin/python3.13"
    return subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        env=full_env,
        check=check,
        text=True,
        input=stdin,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )


# ---------------------------------------------------------------------------
# GitHub (REST only)
# ---------------------------------------------------------------------------


def gh_api(path: str, method: str = "GET", payload: Optional[Dict[str, Any]] = None) -> Any:
    cmd = ["gh", "api", "-X", method, path]
    if payload is not None:
        cmd += ["--input", "-"]
    res = run(cmd, check=False, capture=True, stdin=json.dumps(payload) if payload is not None else None)
    if res.returncode != 0:
        err = (res.stderr or "").strip()
        match = re.search(r"HTTP (\d{3})", err)
        raise GitHubError(f"GitHub {method} {path} failed: {err[:300]}", int(match.group(1)) if match else 0)
    out = (res.stdout or "").strip()
    return json.loads(out) if out else None


def gh_list(path: str) -> List[Dict[str, Any]]:
    """Read every page of a list endpoint."""
    sep = "&" if "?" in path else "?"
    items: List[Dict[str, Any]] = []
    page = 1
    while True:
        batch = gh_api(f"{path}{sep}per_page=100&page={page}") or []
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1


def normalize_pr(raw: Dict[str, Any], repo: str) -> Dict[str, Any]:
    head = raw.get("head") or {}
    return {
        "number": int(raw.get("number") or 0),
        "title": str(raw.get("title") or ""),
        "body": str(raw.get("body") or ""),
        "headRefName": str(head.get("ref") or ""),
        "headSha": str(head.get("sha") or ""),
        "sameRepo": str((head.get("repo") or {}).get("full_name") or "").lower() == repo.lower(),
        "baseRefName": str((raw.get("base") or {}).get("ref") or ""),
        "author": {"login": str((raw.get("user") or {}).get("login") or "")},
        "authorAssociation": pr_association(raw),
        "isDraft": bool(raw.get("draft")),
        "state": str(raw.get("state") or ""),
        "merged": bool(raw.get("merged") or raw.get("merged_at")),
        "labels": raw.get("labels") or [],
        "url": str(raw.get("html_url") or ""),
    }


def list_open_prs(repo: str) -> List[Dict[str, Any]]:
    return [normalize_pr(p, repo) for p in gh_list(f"repos/{repo}/pulls?state=open")]


def list_open_issues(repo: str) -> List[Dict[str, Any]]:
    return [i for i in gh_list(f"repos/{repo}/issues?state=open") if "pull_request" not in i]


def list_comments(repo: str, number: int) -> List[Dict[str, Any]]:
    return gh_list(f"repos/{repo}/issues/{number}/comments")


def add_comment(repo: str, number: int, body: str) -> None:
    gh_api(f"repos/{repo}/issues/{number}/comments", "POST", {"body": body})


CLAIM_RELEASED_MARK = "<!-- claim-released -->"
CLAIM_SETTLE_SECONDS = 2.0
_CLAIM_MARK_RE = re.compile(r"<!-- claim:([\w-]+) -->")

LABEL_META: Dict[str, Tuple[str, str]] = {
    "needs-rework": ("d93f0b", "Sent back: its team has to fix something"),
    "prioritized": ("0e8a16", "Confirmed by Admin for fixing"),
    "needs-human": ("5319e7", "Rejected more than once, needs Admin review"),
    PAUSED_LABEL: ("c5def5", "Claimed, and the owner will come back to it"),
    PENDING_LABEL: ("bfd4f2", "The list of work that waits for somebody"),
    "needs-admin": ("b60205", "Changes what agents follow: blocked until Admin merges it"),
}


def ensure_label(repo: str, name: str) -> None:
    color, description = LABEL_META.get(name, ("1d76db", ""))
    if name.startswith(CLAIM_LABEL_PREFIX):
        owner = name[len(CLAIM_LABEL_PREFIX):]
        description = f"Claimed by @{owner}"
    elif name.startswith(TEAM_LABEL_PREFIX):
        description = f"Claimed by Team {name[len(TEAM_LABEL_PREFIX):]}"
    try:
        gh_api(f"repos/{repo}/labels", "POST", {"name": name, "color": color, "description": description})
    except GitHubError as exc:
        if exc.status != 422:  # 422 = the label already exists
            raise


def add_labels(repo: str, number: int, names: Sequence[str]) -> None:
    for name in names:
        ensure_label(repo, name)
    gh_api(f"repos/{repo}/issues/{number}/labels", "POST", {"labels": list(names)})


def remove_label(repo: str, number: int, name: str) -> None:
    with ignore_missing():
        gh_api(f"repos/{repo}/issues/{number}/labels/{urllib.parse.quote(name, safe='')}", "DELETE")


@contextlib.contextmanager
def ignore_missing() -> Iterator[None]:
    """Deleting something that is already gone is a success."""
    try:
        yield
    except GitHubError as exc:
        if exc.status not in (404, 422):
            raise


# ---------------------------------------------------------------------------
# Issue claims
# ---------------------------------------------------------------------------


def _active_claim_comments(repo: str, number: int) -> List[Dict[str, Any]]:
    """Claim comments since the last release, oldest first. Only builders and our own automation count."""
    active: List[Dict[str, Any]] = []
    for comment in sorted(list_comments(repo, number), key=lambda c: int(c["id"])):
        trusted = str(comment.get("author_association") or "").upper() in WRITE_ASSOCIATIONS
        if not trusted and (comment.get("user") or {}).get("login") != "github-actions[bot]":
            continue
        body = str(comment.get("body") or "")
        if body.startswith(CLAIM_RELEASED_MARK):
            active = []
        elif _CLAIM_MARK_RE.match(body):
            active.append(comment)
    return active


_CLAIM_TEAM_RE = re.compile(r"Claimed by (Team [A-Za-z0-9 -]+?) \(@")


def signed_in_login() -> str:
    """The GitHub account that `gh` is signed in as, in lower case."""
    return str((gh_api("user") or {}).get("login") or "").lower()


def can_write(repo: str) -> bool:
    """Whether the signed-in account may push to the repository, and so set tags itself."""
    return bool(((gh_api(f"repos/{repo}") or {}).get("permissions") or {}).get("push"))


def other_team(repo: str, number: int, owner: str, team_name: str) -> str:
    """Several teams can share one GitHub account. Who holds this account's claim, if it is not `team_name`.

    Empty when it is this team's, or when nothing says which team made it.
    """
    claims = _active_claim_comments(repo, number)
    mark = _CLAIM_MARK_RE.search(claims[0]["body"]) if claims else None
    if not mark or mark.group(1) != owner:
        return ""
    named = _CLAIM_TEAM_RE.search(claims[0]["body"])
    held = named.group(1) if named else ""
    if held.lower() == team_name.lower():
        return ""
    return f"{held} (@{owner})" if held else f"@{owner} without a team name"


def claim_issue(
    repo: str, number: int, owner: str, work_branch: str = "", files: str = "", team_name: str = ""
) -> Tuple[bool, str]:
    """Claim an issue. If several callers try at once, the earliest claim comment wins."""

    def holder() -> Dict[str, Any]:
        issue = gh_api(f"repos/{repo}/issues/{number}")
        if issue.get("state") != "open" or "pull_request" in issue:
            return {"owner": "closed", "label": "nobody: it is not an open issue"}
        return issue_claim(issue.get("labels"), issue.get("assignees") or [])

    current = holder()
    if current["owner"] == owner:
        theirs = other_team(repo, number, owner, team_name)
        if theirs:
            return False, f"Issue #{number} is held by {theirs}."
        return True, f"Issue #{number} is already claimed by you."
    if current["owner"]:
        return False, f"Issue #{number} is held by {current['label']}."

    who = f"{team_name} (@{owner})" if team_name else f"@{owner}"
    lines = [f"<!-- claim:{owner} -->\nClaimed by {who}."]
    if work_branch:
        lines.append(f"Working branch: `{work_branch}`.")
    if files:
        lines.append(f"Expected files: {files}.")
    mine = gh_api(f"repos/{repo}/issues/{number}/comments", "POST", {"body": " ".join(lines)})["id"]

    def back_off(winner: str) -> Tuple[bool, str]:
        gh_api(f"repos/{repo}/issues/comments/{mine}", "DELETE")
        return False, f"Issue #{number} is held by {winner}."

    time.sleep(CLAIM_SETTLE_SECONDS)  # let a claim made at the same moment become visible
    first = _active_claim_comments(repo, number)[0]
    if first["id"] != mine:
        name = _CLAIM_MARK_RE.search(first["body"]).group(1)
        return back_off(other_team(repo, number, name, team_name) or f"@{name}")
    label = f"{CLAIM_LABEL_PREFIX}{owner}"
    tags = [label] + ([f"{TEAM_LABEL_PREFIX}{team_name[5:]}"] if team_name else [])
    add_labels(repo, number, tags)
    # A tag may have been added by hand in the same moment. Then theirs stands.
    after = holder()
    if after["owner"] != owner or after["conflict"]:
        for tag in tags:
            remove_label(repo, number, tag)
        return back_off("somebody else")
    return True, f"Claimed issue #{number}."


def release_claim(repo: str, number: int, owner: str, as_admin: bool = False, reason: str = "") -> Tuple[bool, str]:
    issue = gh_api(f"repos/{repo}/issues/{number}")
    current = issue_claim(issue.get("labels"), issue.get("assignees") or [])
    if current["owner"] and current["owner"] != owner and not as_admin:
        return False, f"Issue #{number} is held by {current['label']}. Only they or Admin can release it."
    for name in label_names(issue.get("labels")):
        if name.lower().startswith((CLAIM_LABEL_PREFIX, TEAM_LABEL_PREFIX)) or name.lower() == PAUSED_LABEL:
            remove_label(repo, number, name)
    if current["owner"] or _active_claim_comments(repo, number):
        who = f"Claim by {current['label']}" if current["owner"] else "Unfinished claim"
        add_comment(repo, number, f"{CLAIM_RELEASED_MARK}\n{who} released." + (f" {reason}" if reason else ""))
    return True, f"Released issue #{number}."


def set_paused(repo: str, number: int, owner: str, paused: bool) -> Tuple[bool, str]:
    issue = gh_api(f"repos/{repo}/issues/{number}")
    current = issue_claim(issue.get("labels"), issue.get("assignees") or [])
    if current["owner"] != owner:
        return False, f"Issue #{number} is not claimed by you."
    if paused:
        add_labels(repo, number, [PAUSED_LABEL])
    else:
        remove_label(repo, number, PAUSED_LABEL)
    return True, f"Issue #{number} {'paused, claim kept' if paused else 'resumed'}."


def find_failed_tests(repo: str, prs: Sequence[Dict[str, Any]]) -> None:
    """Mark the PRs whose latest commit failed the Tests workflow. A run that is still going does not count."""
    failures = ("failure", "timed_out", "startup_failure")
    for pr in prs:
        try:
            runs = (gh_api(f"repos/{repo}/commits/{pr['headSha']}/check-runs?check_name=tests&filter=all") or {}).get("check_runs") or []
        except GitHubError:
            continue
        done = [
            r for r in runs
            if r.get("conclusion") in ("success", *failures) and (r.get("app") or {}).get("slug") == "github-actions"
        ]
        latest = max(done, key=lambda r: str(r.get("completed_at") or ""), default={})
        pr["testsFailed"] = latest.get("conclusion") in failures
