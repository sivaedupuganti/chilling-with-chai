#!/usr/bin/env python3
"""Say what is new between two versions of `main`: the issues, with their PRs.

release_changes.py OLD NEW     Markdown list for the approval page (request_approval.sh)
release_changes.py --title NEW  One line for the title of the approval request, compared with the live site (stage.yml)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import release_support as support  # noqa: E402
from server.claims import declared_issue_numbers  # noqa: E402

LIVE_URL = "https://chillinwithchai.fun/api/health"
MAX_TITLE_ISSUES = 3


def _get(repo: str, path: str) -> Dict[str, Any]:
    """An empty answer when GitHub does not have it: the list then shows the commit's own text."""
    try:
        return support.gh_api(f"repos/{repo}/{path}") or {}
    except (support.PipelineError, ValueError):
        return {}


def changes(repo: str, old: str, new: str) -> List[Dict[str, Any]]:
    """One entry for each issue, and for each PR or commit that names no issue, newest first."""
    log = subprocess.run(
        ["git", "log", "--first-parent", "--format=%s", f"{old}..{new}"], check=True, capture_output=True, text=True
    ).stdout
    found: List[Dict[str, Any]] = []
    seen = set()
    for subject in log.splitlines():
        match = re.search(r"\(#(\d+)\)$|^Merge pull request #(\d+) ", subject)
        number = int(match.group(1) or match.group(2)) if match else 0
        pr = _get(repo, f"pulls/{number}") if number else {}
        if not pr:
            found.append({"issue": 0, "pr": 0, "title": subject})
            continue
        issues = declared_issue_numbers(pr.get("title") or "", pr.get("body") or "")
        for issue in issues:
            if issue not in seen:
                seen.add(issue)
                title = _get(repo, f"issues/{issue}").get("title") or pr["title"]
                found.append({"issue": issue, "pr": number, "title": title})
        if not issues:
            found.append({"issue": 0, "pr": number, "title": pr["title"]})
    return found


def _plain(text: str) -> str:
    """Anyone can write an issue title, so nothing in it may work as Markdown or HTML on the approval page."""
    return re.sub(r"([^\w\s.,:'/-])", lambda m: f"&#{ord(m.group(1))};", " ".join(text.split())).replace("_", "&#95;")


def as_markdown(repo: str, items: List[Dict[str, Any]]) -> str:
    base = f"https://github.com/{repo}"
    lines = []
    for item in items:
        pr = f"[PR #{item['pr']}]({base}/pull/{item['pr']})"
        if item["issue"]:
            lines.append(f"- [#{item['issue']}]({base}/issues/{item['issue']}) {_plain(item['title'])} ({pr})")
        elif item["pr"]:
            lines.append(f"- {_plain(item['title'])} ({pr})")
        else:
            lines.append(f"- {_plain(item['title'])}")
    return "\n".join(lines)


def as_title(items: List[Dict[str, Any]], new: str) -> str:
    """The version stays last: the admin view and request_approval.sh read it from there."""
    parts = []
    for item in items[:MAX_TITLE_ISSUES]:
        text = " ".join(item["title"].split())
        text = text if len(text) <= 50 else text[:49].rstrip() + "…"
        number = item["issue"] or item["pr"]
        parts.append(f"#{number} {text}" if number else text)
    if len(items) > MAX_TITLE_ISSUES:
        parts.append(f"{len(items) - MAX_TITLE_ISSUES} more")
    return f"Publish {'; '.join(parts)} · {new[:7]}"


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    repo = os.environ["GITHUB_REPOSITORY"]
    if args[0] != "--title":
        print(as_markdown(repo, changes(repo, args[0], args[1])))
        return 0
    with urllib.request.urlopen(LIVE_URL, timeout=20) as resp:
        live = json.load(resp)["gitSha"]
    items = changes(repo, live, args[1])
    if items:
        print(as_title(items, args[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
