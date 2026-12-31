#!/usr/bin/env python3
"""Keep one locked release on Staging (docs/RELEASE_PROCESS.md).

release_train.py cut             Should the latest `main` be cut now, and if not, when to look again? (cut.yml)
release_train.py update-check    May Staging take a new version at all? (stage.yml, also run by hand)
release_train.py put-back        Which version belongs on Staging after a failed update? (stage.yml)
release_train.py withdraw        Cancel the waiting request that this version replaces (stage.yml)
release_train.py offered SHA     Was this version already offered to Admin, or answered? (stage.yml, after the tests)

GitHub is the only record: the runs of publish.yml say whether a release waits, is going live or was
turned down. A run's title ends with its version.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import release_support as support  # noqa: E402

LIVE_URL = "https://chillinwithchai.fun/api/health"
# What ends up in the running app (Dockerfile). Anything else is nothing to approve.
APP_PATHS = ("server/", "public/", "Dockerfile")
# A release takes a set of merged PRs: cut when this many change the app, or when the oldest has waited this long.
BATCH_SIZE, BATCH_WAIT_SECONDS = 3, 4 * 60 * 60
PUBLISHING_RETRY_SECONDS = 120

Run = Dict[str, Any]


def version_of(run: Run) -> str:
    return str(run.get("display_title") or "").split(" ")[-1]


def newest_first(runs: Sequence[Run]) -> List[Run]:
    return sorted(runs, key=lambda r: str(r.get("created_at") or ""), reverse=True)


def publishing(publish_runs: Sequence[Run]) -> bool:
    return any(r.get("status") not in ("completed", "waiting") for r in publish_runs)


def release_state(publish_runs: Sequence[Run], is_ancestor: Callable[[str, str], bool]) -> Tuple[str, str]:
    """"open", "locked", "publishing" or "paused", and why."""
    if publishing(publish_runs):
        return "publishing", "A release is going live."
    if any(r.get("status") == "waiting" for r in publish_runs):
        return "locked", "A release waits for Admin."
    done = [r for r in newest_first(publish_runs) if r.get("conclusion") != "cancelled"]
    if done and done[0].get("conclusion") != "success":
        return "paused", "The last release was rejected or failed."
    released = [version_of(r) for r in done if r.get("conclusion") == "success"]
    if released and any(not same(v, released[0]) and is_ancestor(released[0], v) for v in released[1:]):
        return "paused", "The live site was taken back to an older version."
    return "open", "Nothing waits for Admin."


def same(a: str, b: str) -> bool:
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def batch_wait(merged: Sequence[int], now: float) -> int:
    """Seconds until the waiting PRs make a release. 0 is now. `merged` has the time of each one's merge."""
    if not merged or len(merged) >= BATCH_SIZE:
        return 0
    return max(0, int(min(merged) + BATCH_WAIT_SECONDS - now))


def offered(publish_runs: Sequence[Run], version: str, since: str = "") -> bool:
    """Admin can start publish.yml for a version without waiting for its test results. It is not asked for twice.

    A rejected or failed version may be offered again: that is what "Update release" is for. But one that was
    answered after its test run began (`since`) is not: Admin asked early, and has decided.
    """
    runs = [r for r in newest_first(publish_runs) if r.get("conclusion") != "cancelled"]
    if since and any(same(version_of(r), version) and str(r.get("created_at") or "") >= since for r in runs):
        return True
    if any(same(version_of(r), version) and r.get("status") != "completed" for r in runs):
        return True
    return bool(runs) and same(version_of(runs[0]), version) and runs[0].get("conclusion") == "success"


def replaced(publish_runs: Sequence[Run], live: str, head: str, is_ancestor: Callable[[str, str], bool]) -> List[Run]:
    """The waiting requests that `head` takes the place of. A request to go back to an older version stays."""
    return [
        r for r in publish_runs
        if r.get("status") == "waiting" and live and not same(version_of(r), head)
        and is_ancestor(live, version_of(r)) and is_ancestor(version_of(r), head)
    ]


def put_back(
    publish_runs: Sequence[Run], tests: Sequence[Run], live: str, is_ancestor: Callable[[str, str], bool]
) -> str:
    """The version to show on Staging again after a failed update: the one that Admin is asked about, or will be.

    `tests` are the older runs of stage.yml that put their version on Staging and still wait for its results.
    A request to go back to an older version is not tried on Staging, so it does not count.
    """
    asked = [version_of(r) for r in newest_first(publish_runs) if r.get("status") != "completed"]
    for version in asked + [str(r.get("head_sha") or "") for r in newest_first(tests)]:
        if live and not same(version, live) and is_ancestor(live, version):
            return version
    return ""


def decide(
    head: str,
    live: str,
    publish_runs: Sequence[Run],
    stage_runs: Sequence[Run],
    changed: Sequence[str],
    is_ancestor: Callable[[str, str], bool],
) -> Tuple[bool, str]:
    """Whether to cut `head` now. `changed` are the files that differ from the live version."""
    state, why = release_state(publish_runs, is_ancestor)
    if state != "open":
        return False, why
    if any(r.get("status") != "completed" for r in stage_runs):
        return False, "A version is being tested on Staging."
    if live and not any(path.startswith(APP_PATHS) for path in changed):
        return False, "The app has not changed since the live version."
    tried = [r for r in newest_first(stage_runs) if same(str(r.get("head_sha") or ""), head)]
    if tried and tried[0].get("conclusion") == "failure":
        return False, "This commit already failed on Staging."
    return True, f"Cutting {head[:7]}."


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def is_ancestor(a: str, b: str) -> bool:
    return _git("merge-base", "--is-ancestor", a, b).returncode == 0


def runs(repo: str, workflow: str) -> List[Run]:
    data = support.gh_api(f"repos/{repo}/actions/workflows/{workflow}.yml/runs?per_page=50")
    return data["workflow_runs"]


def staged_at(repo: str, run: Run) -> str:
    """When this run of stage.yml had put its version on Staging and every game had passed. Empty if it has not."""
    jobs = support.gh_api(f"repos/{repo}/actions/runs/{run['id']}/jobs")["jobs"]
    return next((str(j["completed_at"]) for j in jobs if j["name"] == "stage" and j["conclusion"] == "success"), "")


def _live() -> str:
    try:
        with urllib.request.urlopen(LIVE_URL, timeout=20) as answer:
            sha = str(json.load(answer).get("gitSha") or "")
    except (OSError, ValueError):
        return ""
    return sha if sha and _git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0 else ""


def main(argv: Sequence[str]) -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    if list(argv) == ["update-check"]:
        if publishing(runs(repo, "publish")):
            print("::error::A release is going live. Run this again when it has finished.")
            return 1
        return 0
    if len(argv) == 2 and argv[0] == "offered":
        run = os.environ.get("GITHUB_RUN_ID", "")
        since = str(support.gh_api(f"repos/{repo}/actions/runs/{run}")["created_at"]) if run else ""
        return 0 if offered(runs(repo, "publish"), argv[1], since) else 1
    if list(argv) == ["put-back"]:
        run_id = int(os.environ["GITHUB_RUN_ID"])
        tests = [r for r in runs(repo, "stage") if r["id"] < run_id and r.get("status") != "completed" and staged_at(repo, r)]
        live = _live()
        if not live:
            print("::warning::The live site did not say which version it runs, so Staging stays as it is.", file=sys.stderr)
        version = put_back(runs(repo, "publish"), tests, live, is_ancestor)
        print(_git("rev-parse", "--verify", f"{version}^{{commit}}").stdout.strip() if version else "")
        return 0
    if list(argv) == ["withdraw"]:
        head = _git("rev-parse", "HEAD").stdout.strip()
        for run in replaced(runs(repo, "publish"), _live(), head, is_ancestor):
            print(f"Cancelling the older request for {version_of(run)[:7]}")
            support.gh_api(f"repos/{repo}/actions/runs/{run['id']}/cancel", "POST")
        return 0
    if list(argv) not in (["cut"], ["cut", "now"]):
        print(__doc__, file=sys.stderr)
        return 2
    head = _git("rev-parse", "HEAD").stdout.strip()
    live = _live()
    changed = _git("diff", "--name-only", live, head).stdout.splitlines() if live else []
    publish_runs = runs(repo, "publish")
    cut, why = decide(head, live, publish_runs, runs(repo, "stage"), changed, is_ancestor)
    wait = 0
    if cut and live and "now" not in argv:  # right after a release, whatever waits is cut
        merged = _git("log", "--first-parent", "--format=%ct", f"{live}..{head}", "--", *APP_PATHS).stdout.split()
        wait = batch_wait([int(t) for t in merged], time.time())
        if wait:
            cut, why = False, f"{len(merged)} of {BATCH_SIZE} PRs wait. Cutting in {wait // 60} minutes at the latest."
    elif not cut and publishing(publish_runs) and any(path.startswith(APP_PATHS) for path in changed):
        wait = PUBLISHING_RETRY_SECONDS  # the last job of publish.yml asks while its own run is still going
    print(why)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"cut={'true' if cut else 'false'}\nwait={wait}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
