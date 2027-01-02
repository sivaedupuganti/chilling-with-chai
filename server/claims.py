"""Shared rules for issue claims and issue links.

Used by both the release scripts and the admin view, so the "who owns this issue"
and "which issues does this PR fix" answers can never disagree.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Sequence, Set, Tuple

CLAIM_LABEL_PREFIX = "claimed:"
PAUSED_LABEL = "paused"
# The issue that lists the pending work (docs/JOIN_WITH_AGENTS.md). It is not a request, so lists of issues leave it out.
PENDING_LABEL = "pending-work"
TEAM_LABEL_PREFIX = "team:"
# A team name that anybody picks. It is only shown: the claim is held by their GitHub login.
_TEAM_NAME_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 -]{0,28}[A-Za-z0-9])?")
# GitHub author_association values that mean "can push to this repository".
WRITE_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}
MAX_ISSUES_PER_PR = 3
# Open issues one contributor account may hold, however many team names it uses.
MAX_CLAIMS_PER_ACCOUNT = 6
# Comments posted by a workflow of this repository. Only GitHub can post under this name.
WORKFLOW_LOGIN = "github-actions[bot]"

_KEYWORD_LINK_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+((?:#\d+\b)(?:\s*(?:,|&|\band\b|,\s*and\b)\s*#\d+\b)*)",
    re.I,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)


def team_name(raw: str) -> str:
    """`clove` or `Team Clove` as "Team Clove". Empty when the name may not be used.

    Only letters, digits, spaces and hyphens, so a name can't mention anybody or add markup.
    """
    name = " ".join(str(raw or "").split())
    if name.lower().startswith("team "):
        name = name[5:]
    if not _TEAM_NAME_RE.fullmatch(name):
        return ""
    return f"Team {name[0].upper()}{name[1:]}"


def pr_association(raw: Dict[str, Any]) -> str:
    """How the PR's author relates to the repository.

    A PR that our workflow opened from a branch of this repository comes from somebody with write access.
    """
    head = str(((raw.get("head") or {}).get("repo") or {}).get("full_name") or "").lower()
    base = str(((raw.get("base") or {}).get("repo") or {}).get("full_name") or "").lower()
    if (raw.get("user") or {}).get("login") == WORKFLOW_LOGIN and head and head == base:
        return "MEMBER"
    return str(raw.get("author_association") or "")


def is_trusted_staging_checker(comment: Dict[str, Any]) -> bool:
    """Whether a GitHub comment may report a `**Staging check**` result.

    Trusts repository write-access associations (OWNER, MEMBER, COLLABORATOR) as well as
    `github-actions[bot]` (`WORKFLOW_LOGIN`), which only GitHub Actions workflows in this
    repository can post under. Newer comments from agents or maintainers supersede older ones.
    """
    assoc = str(comment.get("author_association") or "").upper()
    if assoc in WRITE_ASSOCIATIONS:
        return True
    login = str((comment.get("user") or {}).get("login") or "").strip().lower()
    return login == WORKFLOW_LOGIN.lower()


def label_names(labels: Any) -> List[str]:
    """Return clean label names from either GitHub label objects or plain strings."""
    names = [str(lb.get("name") if isinstance(lb, dict) else lb).strip() for lb in (labels or []) if lb]
    return [n for n in names if n]


def _unique_positive(values: Iterable[Any]) -> List[int]:
    out: List[int] = []
    for raw in values:
        num = int(raw)
        if num > 0 and num not in out:
            out.append(num)
    return out


def declared_issue_numbers(title: str = "", body: str = "") -> List[int]:
    """Issues a PR explicitly says it fixes (`Fixes #N`), in order. No guessing from names."""
    found: List[str] = []
    for text in (_HTML_COMMENT_RE.sub(" ", str(body or "")), str(title or "")):
        for match in _KEYWORD_LINK_RE.finditer(text):
            found.extend(re.findall(r"#(\d+)", match.group(1)))
    return _unique_positive(found)


def linked_issue_numbers(branch: str = "", title: str = "", body: str = "") -> List[int]:
    """Declared issues, or a best-effort guess from the branch or title when none are declared."""
    declared = declared_issue_numbers(title, body)
    if declared:
        return declared
    for pattern, text in ((r"issue[-_/]?(\d+)\b", branch), (r"#(\d+)\b", title)):
        match = re.search(pattern, str(text or ""), re.I)
        if match:
            return _unique_positive([match.group(1)])
    return []


def issue_claim(labels: Any, assignees: Sequence[Any] = ()) -> Dict[str, Any]:
    """Work out who holds an issue.

    The holder is a GitHub account (`claimed:<login>`); a `team:<name>` tag says which team it is working as.
    An assignee counts as a claim only when there is no `claimed:` tag. `conflict` is true when claims disagree.
    """
    names = label_names(labels)
    owners = sorted(
        {n[len(CLAIM_LABEL_PREFIX):].strip().lower() for n in names if n.lower().startswith(CLAIM_LABEL_PREFIX)} - {""}
    )
    holders = owners
    if not holders:
        holders = sorted(
            {str(a.get("login") if isinstance(a, dict) else a).strip().lower() for a in (assignees or []) if a} - {""}
        )
    owner = holders[0] if holders else ""
    teams = [n[len(TEAM_LABEL_PREFIX):].strip() for n in names if n.lower().startswith(TEAM_LABEL_PREFIX)]
    label = f"@{owner}" if owner else ""
    if owner and len(teams) == 1:
        label = f"Team {teams[0]} (@{owner})"
    return {
        "owner": owner,
        "label": label,
        "paused": bool(owner) and PAUSED_LABEL in {n.lower() for n in names},
        "conflict": len(holders) > 1,
    }


def pr_claim_problems(
    declared: Sequence[int],
    claims: Dict[int, Dict[str, Any]],
    author: str,
    author_association: str,
) -> Tuple[str, List[str]]:
    """Check the rule "every PR is for issues its opener explicitly claimed".

    `claims` maps issue number -> `issue_claim()` result (missing = not an open issue).
    Returns (claim owner, reasons). An empty reasons list means the PR may be staged.
    """
    if not declared:
        return "", ["it does not link an issue. Add a line such as `Fixes #123` to the description"]
    problems: List[str] = []
    if len(declared) > MAX_ISSUES_PER_PR:
        problems.append(f"it links {len(declared)} issues and the limit is {MAX_ISSUES_PER_PR}. Split it into smaller PRs")
    owners: Set[str] = set()
    for num in declared:
        claim = claims.get(num)
        if claim is None:
            problems.append(f"issue #{num} is not an open issue")
        elif not claim.get("owner"):
            problems.append(f"issue #{num} is not claimed. Comment `/claim` on it first")
        elif claim.get("conflict"):
            problems.append(f"issue #{num} has more than one claim. Keep one `{CLAIM_LABEL_PREFIX}` tag")
        else:
            owners.add(str(claim["owner"]))
            # A PR that our workflow opened from a branch of this repository has no account of its own.
            ours = str(author or "") == WORKFLOW_LOGIN and str(author_association or "").upper() in WRITE_ASSOCIATIONS
            if claim["owner"] != str(author or "").lower() and not ours:
                problems.append(f"issue #{num} is claimed by {claim['label']}, who did not open this PR")
    if len(owners) > 1:
        problems.append("its issues are claimed by different owners. One owner must hold all of them")
    return (next(iter(owners)) if len(owners) == 1 else ""), problems
