"""Tell Admin when releases stop or are held up: one comment that mentions them, on the page of pending work.

pending.yml runs this through pending_work.update_page. GitHub then notifies Admin like for any mention.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Sequence, Tuple

from scripts import release_support as support
from scripts import release_train as train
from scripts.release_changes import LATE_SECONDS, WAIT_SECONDS
from server.claims import WORKFLOW_LOGIN, WRITE_ASSOCIATIONS

MARK = "<!-- release-notice:{} -->"


def notices(
    publish_runs: Sequence[train.Run],
    stage_runs: Sequence[train.Run],
    staged_at: Callable[[train.Run], str],
    now: datetime,
    is_ancestor: Callable[[str, str], bool],
) -> List[Tuple[str, str]]:
    """What Admin has to know now: a key that names the event, so that it is told once, and the text."""
    found = []
    state, why = train.release_state(publish_runs, is_ancestor)
    if state == "paused":
        last = next(r for r in train.newest_first(publish_runs) if r.get("conclusion") != "cancelled")
        found.append((
            f"paused:{last['id']}",
            f"**Releases are paused.** {why} Nothing new goes to Staging until you run **Update release**, "
            f"once it is fixed or reverted. [The release]({last['html_url']})",
        ))
    # A cancelled update changes nothing, so the run before it still counts.
    tested = [r for r in train.newest_first(stage_runs) if r.get("conclusion") != "cancelled"]
    if not tested:
        return found
    newest, version = tested[0], str(tested[0].get("head_sha") or "")[:7]
    if newest.get("status") == "completed" and newest.get("conclusion") != "success":
        found.append((
            f"failed:{newest['id']}",
            f"**Version `{version}` did not get through Staging**, and it will not be offered to you. A version that still "
            f"waits for you is not affected. [What failed]({newest['html_url']})",
        ))
    elif newest.get("status") != "completed" and (since := staged_at(newest)):
        waited = now - datetime.fromisoformat(since.replace("Z", "+00:00"))
        if waited >= timedelta(seconds=LATE_SECONDS):
            found.append((
                f"late:{newest['id']}",
                f"**The Staging results of version `{version}` are late.** You are asked to approve it after "
                f"{WAIT_SECONDS // 3600} hours at most, and what has no result is then marked not tested. "
                f"[The run]({newest['html_url']})",
            ))
    return found


def tell_admin(repo: str, page: int, comments: Sequence[Dict[str, Any]], now: datetime) -> List[str]:
    """Comment each notice once. Trouble here must not stop the page from being updated."""
    # Anyone can comment, so only marks of the workflow and of people with write access count.
    told = "\n".join(
        str(c.get("body") or "") for c in comments
        if (c.get("user") or {}).get("login") == WORKFLOW_LOGIN or c.get("author_association") in WRITE_ASSOCIATIONS
    )
    log = []
    # The run that failed starts pending.yml as its last job, so GitHub still shows it as running.
    failed = os.environ.get("FAILED_RUN", "")

    def runs(workflow: str) -> List[train.Run]:
        return [{**r, "status": "completed", "conclusion": "failure"} if failed and str(r["id"]) == failed else r
                for r in train.runs(repo, workflow)]

    try:
        found = notices(runs("publish"), runs("stage"),
                        lambda run: train.staged_at(repo, run), now, train.is_ancestor)
        for key, text in found:
            mark = MARK.format(key)
            if mark not in told:
                support.add_comment(repo, page, f"{mark}\n@{repo.split('/')[0]} {text}")
                log.append(f"Told Admin: {key}")
    except (support.PipelineError, KeyError, ValueError) as exc:
        log.append(f"::warning::Could not look at the releases: {exc}")
    return log
