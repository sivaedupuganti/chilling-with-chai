#!/usr/bin/env python3
"""Say what is new between two versions of `main`: the issues, with their PRs and the Staging tester's results.

release_changes.py OLD NEW     Markdown list for the approval page (request_approval.sh). With a third word, `removed`,
                               it leaves the test results out: going back takes these changes away
release_changes.py --json OLD NEW  JSON summary of issues, PRs, and touched files between OLD and NEW (stage-evidence.yml)
release_changes.py --title NEW  One line for the title of the approval request, compared with the live site (stage.yml)
release_changes.py --wait NEW   Wait until each issue that changes the app has a result, for 2 hours at most (stage.yml)
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import release_support as support  # noqa: E402
from scripts.release_train import APP_PATHS  # noqa: E402
from server.claims import declared_issue_numbers, is_trusted_staging_checker  # noqa: E402
from server.github_feedback import STAGING_CHECK_LINE  # noqa: E402

LIVE_URL = "https://chillinwithchai.fun/api/health"
MAX_TITLE_ISSUES = 3
WAIT_SECONDS, ASK_EVERY_SECONDS = 2 * 60 * 60, 2 * 60
LATE_SECONDS = 90 * 60  # Admin is told when results are still missing after this long (release_notices.py)


def _get(repo: str, path: str) -> Dict[str, Any]:
    """An empty answer when GitHub does not have it: the list then shows the commit's own text."""
    try:
        return support.gh_api(f"repos/{repo}/{path}") or {}
    except (support.PipelineError, ValueError):
        return {}


def changes(repo: str, old: str, new: str) -> List[Dict[str, Any]]:
    """One entry for each issue, and for each PR or commit that names no issue, newest first.

    `app` says whether any of its PRs changes the app. If none does, Staging has nothing to test.
    """
    log = subprocess.run(
        ["git", "-c", "core.quotePath=false", "log", "--first-parent", "-m", "--no-renames", "--name-only", "--format=%x00%s", f"{old}..{new}"],
        check=True, capture_output=True, text=True,
    ).stdout
    found: List[Dict[str, Any]] = []
    by_issue: Dict[int, Dict[str, Any]] = {}
    for commit in log.split("\0")[1:]:
        subject, *files = commit.splitlines()
        clean_files = [f for f in files if f]
        app = any(path.startswith(APP_PATHS) for path in clean_files)
        match = re.search(r"\(#(\d+)\)$|^Merge pull request #(\d+) ", subject)
        number = int(match.group(1) or match.group(2)) if match else 0
        pr = _get(repo, f"pulls/{number}") if number else {}
        if not pr:
            found.append({"issue": 0, "pr": 0, "title": subject, "app": app, "files": clean_files})
            continue
        issues = declared_issue_numbers(pr.get("title") or "", pr.get("body") or "")
        for issue in issues:
            if issue in by_issue:
                by_issue[issue]["app"] |= app
                existing = set(by_issue[issue].get("files") or [])
                by_issue[issue]["files"] = sorted(existing | set(clean_files))
            else:
                title = _get(repo, f"issues/{issue}").get("title") or pr["title"]
                by_issue[issue] = {"issue": issue, "pr": number, "title": title, "app": app, "files": sorted(set(clean_files))}
                found.append(by_issue[issue])
        if not issues:
            found.append({"issue": 0, "pr": number, "title": pr["title"], "app": app, "files": sorted(set(clean_files))})
    return found


def staging_check(repo: str, issue: int, version: str) -> Dict[str, str]:
    """The Staging tester's newest result for this issue and version. Empty when there is none.

    Anyone can comment on a public repository, so only comments from write-access accounts or
    this repository's workflows (`github-actions[bot]`) count. Newer comments win, so an agent can
    always supersede an automated check.
    """
    for comment in reversed(support.list_comments(repo, issue)):
        found = STAGING_CHECK_LINE.match(str(comment.get("body") or ""))
        if found and version.startswith(found[1][:7]) and is_trusted_staging_checker(comment):
            return {"result": found[2].lower(), "url": str(comment.get("html_url") or "")}
    return {}


def add_checks(repo: str, items: List[Dict[str, Any]], version: str) -> None:
    """Look up the results that are still missing. When GitHub does not answer, they stay missing."""
    for item in items:
        if item["issue"] and not item.get("check"):
            try:
                item["check"] = staging_check(repo, item["issue"], version)
            except (support.PipelineError, ValueError) as exc:
                print(f"No answer about #{item['issue']}: {exc}", file=sys.stderr)


def wait_for_checks(
    repo: str,
    items: List[Dict[str, Any]],
    version: str,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    when_late: Callable[[], None] = lambda: None,
) -> List[int]:
    """Wait until each issue that changes the app has a result. Returns those that have none when the time is up.

    `when_late` is called once, if results are still missing after LATE_SECONDS.
    """
    start, told = clock(), False
    end = start + WAIT_SECONDS
    while True:
        add_checks(repo, items, version)
        missing = [i["issue"] for i in items if i["issue"] and i.get("app", True) and not i.get("check")]
        if not missing or clock() >= end:
            return missing
        if not told and clock() >= start + LATE_SECONDS:
            told = True
            when_late()
        print(f"No result yet for {', '.join(f'#{n}' for n in missing)}.", flush=True)
        sleep(ASK_EVERY_SECONDS)


def _failed(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [i for i in items if (i.get("check") or {}).get("result") == "fail"]


def checks_summary(items: List[Dict[str, Any]]) -> str:
    """What the approver should know first: what failed, and what was not tested."""
    nothing = [
        i
        for i in items
        if i["issue"]
        and (
            (i.get("check") or {}).get("result") == "no app changes"
            or (not i.get("app", True) and (i.get("check") or {}).get("result", "not tested") == "not tested")
        )
    ]
    untested = [
        i
        for i in items
        if i["issue"] and i not in nothing and (i.get("check") or {}).get("result", "not tested") == "not tested"
    ]
    lines = [
        f"**{label}: {', '.join('#' + str(i['issue']) for i in found)}.**"
        for label, found in (("Failed on Staging", _failed(items)), ("Not tested on Staging", untested))
        if found
    ]
    if not lines and any(i["issue"] and i not in nothing for i in items):
        lines = [f"Every issue {'that changes the app ' if nothing else ''}passed its test on Staging."]
    if nothing:
        lines.append(f"Not tested, because the app does not change: {', '.join('#' + str(i['issue']) for i in nothing)}.")
    return "\n\n".join(lines)


def _plain(text: str) -> str:
    """Anyone can write an issue title, so nothing in it may work as Markdown or HTML on the approval page."""
    return re.sub(r"([^\w\s.,:'/-])", lambda m: f"&#{ord(m.group(1))};", " ".join(text.split())).replace("_", "&#95;")


def _result(item: Dict[str, Any]) -> str:
    if "check" not in item:
        return ""
    check = item["check"] or {"result": "not tested", "url": ""}
    text = "**fail**" if check["result"] == "fail" else check["result"]
    return f": [{text}]({check['url']})" if check["url"] else f": {text}"


def as_markdown(repo: str, items: List[Dict[str, Any]]) -> str:
    base = f"https://github.com/{repo}"
    lines = []
    for item in items:
        pr = f"[PR #{item['pr']}]({base}/pull/{item['pr']})"
        if item["issue"]:
            lines.append(f"- [#{item['issue']}]({base}/issues/{item['issue']}) {_plain(item['title'])} ({pr}){_result(item)}")
        elif item["pr"]:
            lines.append(f"- {_plain(item['title'])} ({pr})")
        else:
            lines.append(f"- {_plain(item['title'])}")
    return "\n".join(lines)


def as_title(items: List[Dict[str, Any]]) -> str:
    """publish.yml adds the version at the end."""
    parts = []
    for item in items[:MAX_TITLE_ISSUES]:
        text = " ".join(item["title"].split())
        text = text if len(text) <= 50 else text[:49].rstrip() + "…"
        number = item["issue"] or item["pr"]
        parts.append(f"#{number} {text}" if number else text)
    if len(items) > MAX_TITLE_ISSUES:
        parts.append(f"{len(items) - MAX_TITLE_ISSUES} more")
    failed = len(_failed(items))
    return f"Publish {f'({failed} failed) ' if failed else ''}{'; '.join(parts)}"


def _update_pending(repo: str) -> None:
    """Start pending.yml, which tells Admin. Its own timer is the backup, so trouble here must not end the wait."""
    try:
        support.gh_api(f"repos/{repo}/actions/workflows/pending.yml/dispatches", "POST", {"ref": "main"})
    except (support.PipelineError, ValueError) as exc:
        print(f"::warning::Could not say that the results are late: {exc}")


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    repo = os.environ["GITHUB_REPOSITORY"]
    if args[0] == "--json":
        old_sha, new_sha = args[1], args[2]
        items = changes(repo, old_sha, new_sha)
        print(json.dumps({"old": old_sha, "new": new_sha, "items": items}, indent=2))
        return 0
    if not args[0].startswith("--"):
        items = changes(repo, args[0], args[1])
        summary = ""
        if args[2:] != ["removed"]:
            add_checks(repo, items, args[1])
            summary = checks_summary(items)
        print("\n\n".join(text for text in (summary, as_markdown(repo, items)) if text))
        return 0
    with urllib.request.urlopen(LIVE_URL, timeout=20) as resp:
        live = json.load(resp)["gitSha"]
    items = changes(repo, live, args[1])
    if args[0] == "--wait":
        missing = wait_for_checks(repo, items, args[1], when_late=lambda: _update_pending(repo))
        print(f"::warning::No test result for {', '.join(f'#{n}' for n in missing)}." if missing else "Every issue that changes the app has a result.")
        return 0
    add_checks(repo, items, args[1])
    if items:
        print(as_title(items))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
