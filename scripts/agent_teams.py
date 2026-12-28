"""Who the teams' agents are, when they last ran, and which team checks which PR.

The register is `.agents/teams/<team>.json`. Runs are comments on the open issue labeled `agent-status`, one
per agent, and that issue's text is the overview. Guide: docs/AGENT_TEAMS.md. Commands: release_pipeline.py.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from scripts import release_support as support
from scripts.release_support import GitHubError, PipelineError
from server.claims import STATUS_LABEL, issue_claim, label_names, linked_issue_numbers

TEAMS_DIR = support.REPO_ROOT / ".agents" / "teams"
ROLES_DIR = support.REPO_ROOT / ".agents" / "agents"
CHECK_LABEL_PREFIX = "check:"
REWORK_LABEL = "needs-rework"
BACKUP_TEAM = "masala"  # check.yml can start its checker at once, and it takes over what others leave
TAKEOVER_HOURS = 2
CHECKER_ROLE = "goal-validator"
RESULTS = ("ok", "idle", "problem")
MAX_RUNS = 50
# Admin merges changes to these, so that agents cannot loosen their own limits.
ADMIN_PATHS = (".github/", ".agents/", "AGENTS.md", "SECURITY.md", "Dockerfile", "scripts/deploy_", "scripts/request_approval.sh", "scripts/agent_teams.py")

_LOGIN_RE = re.compile(r"[a-z\d](?:[a-z\d-]{0,38})", re.I)
_ID_RE = re.compile(r"[a-z\d]+(?:-[a-z\d]+)*")
_RUNS_MARK_RE = re.compile(r"<!-- agent-runs:([\w-]+/[\w-]+) -->")
_RUN_ROW_RE = re.compile(r"^\| (\d{4}-\d\d-\d\d \d\d:\d\d) \| (ok|idle|problem) \| (.*) \|$", re.M)
_CHECK_MARK_RE = re.compile(r"\A<!-- check:([\w-]+):(pass|rework):([0-9a-f]{40}) -->")
_ATTENTION_RE = re.compile(r"<!-- attention:(.*?) -->")
_IDLE_COUNT_RE = re.compile(r"Nothing to do \((\d+) runs in a row\)")

Run = Tuple[datetime, str, str]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _time(text: Any) -> datetime:
    return datetime.fromisoformat(str(text).replace("Z", "+00:00"))


def _login(item: Dict[str, Any]) -> str:
    return str((item.get("user") or {}).get("login") or "").lower()


# ---------------------------------------------------------------------------
# The register
# ---------------------------------------------------------------------------


def load_teams(folder: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Every registered team by id. The id is the file name: a team name, or a contributor's GitHub login."""
    teams = {}
    for path in sorted((folder or TEAMS_DIR).glob("*.json")):
        try:
            teams[path.stem] = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise PipelineError(f"{path.name} is not valid JSON: {exc}") from exc
    return teams


def register_problems(teams: Dict[str, Dict[str, Any]], roles_dir: Optional[Path] = None) -> List[str]:
    """What is wrong with the register, in words its author can act on. The tests run this on every PR."""
    problems: List[str] = []
    team_fields = {"name": str, "contact": str, "logins": list, "checks_prs": bool, "merges": bool, "agents": list}
    agent_fields = {"id": str, "role": str, "does": str, "runs": str}
    for team_id, team in teams.items():
        where = f"{team_id}.json"
        if not _LOGIN_RE.fullmatch(team_id) or team_id != team_id.lower():
            problems.append(f"{where}: name the file after your GitHub login, in lower case")
        wrong = [f for f, kind in team_fields.items() if not isinstance(team.get(f), kind)] if isinstance(team, dict) else ["everything"]
        if wrong:
            problems.append(f"{where}: missing or wrong: {', '.join(wrong)}")
            continue
        for login in [team["contact"], *team["logins"]]:
            if not _LOGIN_RE.fullmatch(str(login)):
                problems.append(f"{where}: {login!r} is not a GitHub login")
        if not team["logins"]:
            problems.append(f"{where}: name at least one GitHub login that its agents use")
        seen = set()
        for agent in team["agents"]:
            wrong = [f for f, kind in agent_fields.items() if not isinstance(agent.get(f), kind)]
            gap = agent.get("max_gap_hours", "missing")
            if gap is not None and (isinstance(gap, bool) or not isinstance(gap, (int, float)) or gap <= 0):
                wrong.append("max_gap_hours (hours, or null for an agent without a schedule)")
            if wrong:
                problems.append(f"{where}: an agent has missing or wrong: {', '.join(wrong)}")
                continue
            if not _ID_RE.fullmatch(agent["id"]) or agent["id"] in seen:
                problems.append(f"{where}: agent id {agent['id']!r} must be unique, in lower case with dashes")
            seen.add(agent["id"])
            if agent["role"] and not ((roles_dir or ROLES_DIR) / f"{agent['role']}.md").is_file():
                problems.append(f"{where}: there is no .agents/agents/{agent['role']}.md")
            if not agent["does"].strip() or not agent["runs"].strip():
                problems.append(f"{where}: say what {agent['id']} does and when it runs")
        if team["checks_prs"] and not _checkers(team):
            problems.append(f"{where}: checks_prs needs an agent with the role {CHECKER_ROLE} and max_gap_hours")
    return problems


def _checkers(team: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [a for a in team["agents"] if a["role"] == CHECKER_ROLE and a["max_gap_hours"]]


def _logins(team: Dict[str, Any]) -> List[str]:
    return [str(x).lower() for x in team["logins"]]


def _need_team(teams: Dict[str, Dict[str, Any]], team_id: str) -> Dict[str, Any]:
    if team_id not in teams:
        raise PipelineError(f"{team_id} is not registered. Add .agents/teams/{team_id}.json, as docs/AGENT_TEAMS.md says")
    return teams[team_id]


def _signed_in_as(team_id: str, team: Dict[str, Any]) -> str:
    """The login that posts. A post from a login that is not registered would not count, so refuse it here."""
    try:
        login = str((support.gh_api("user") or {}).get("login") or "").lower()
    except GitHubError:
        return ""  # some sign-ins may not ask who they are
    if login and login not in _logins(team):
        raise PipelineError(f"You are signed in as {login}, which .agents/teams/{team_id}.json does not list")
    return login


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


def find_status_issue(repo: str) -> int:
    found = support.gh_list(f"repos/{repo}/issues?state=open&labels={STATUS_LABEL}")
    return min((int(i["number"]) for i in found if "pull_request" not in i), default=0)


def _parse_runs(body: str) -> List[Run]:
    return [
        (datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc), result, note)
        for when, result, note in _RUN_ROW_RE.findall(body.replace("\r", ""))
    ]


def read_runs(comments: Iterable[Dict[str, Any]], teams: Dict[str, Dict[str, Any]]) -> Dict[str, List[Run]]:
    """Runs by `team/agent`, newest first. Only comments by a login of that team count."""
    runs: Dict[str, List[Run]] = {}
    for comment in comments:
        body = str(comment.get("body") or "")
        mark = _RUNS_MARK_RE.match(body)
        if mark and _login(comment) in _logins(teams.get(mark.group(1).split("/")[0], {"logins": []})):
            runs.setdefault(mark.group(1), []).extend(_parse_runs(body))
    return {key: sorted(items, key=lambda r: r[0], reverse=True) for key, items in runs.items()}


def _clean_note(text: str) -> str:
    """One plain line: no table breaks, HTML, or mentions that would notify somebody."""
    return " ".join(re.sub(r"[|<>`@]", " ", str(text)).split())[:160]


def _add_run(runs: List[Run], run: Run) -> List[Run]:
    """Newest first. Several idle runs in a row become one line, so that the history shows the real work."""
    when, result, note = run
    if result == "idle":
        note = "Nothing to do"
        if runs and runs[0][1] == "idle":
            count = _IDLE_COUNT_RE.search(runs[0][2])
            note = f"Nothing to do ({int(count.group(1)) + 1 if count else 2} runs in a row)"
            runs = runs[1:]
    return [(when, result, note), *runs][:MAX_RUNS]


def report_run(repo: str, team_id: str, agent_id: str, result: str, note: str) -> str:
    team = _need_team(load_teams(), team_id)
    if agent_id not in {a["id"] for a in team["agents"]}:
        raise PipelineError(f"{agent_id} is not in .agents/teams/{team_id}.json")
    note = _clean_note(note)
    if result != "idle" and not note:
        raise PipelineError("Say in one line what happened: --note \"...\"")
    login = _signed_in_as(team_id, team)
    issue = find_status_issue(repo)
    if not issue:
        raise PipelineError(f"There is no open issue labeled {STATUS_LABEL}. The Agents workflow creates it")
    mark = f"<!-- agent-runs:{team_id}/{agent_id} -->"
    allowed = [login] if login else _logins(team)
    mine = next((c for c in support.list_comments(repo, issue) if str(c.get("body") or "").startswith(mark) and _login(c) in allowed), None)
    runs = _add_run(_parse_runs(str(mine["body"])) if mine else [], (_now(), result, note))
    body = "\n".join([
        mark, f"**{team['name']} · {agent_id}**, newest run first (UTC)", "", "| When | Result | What happened |", "| --- | --- | --- |",
        *(f"| {when:%Y-%m-%d %H:%M} | {res} | {text} |" for when, res, text in runs),
    ])
    if mine:
        support.gh_api(f"repos/{repo}/issues/comments/{mine['id']}", "PATCH", {"body": body})
    else:
        support.add_comment(repo, issue, body)
    return f"Reported {team_id}/{agent_id}: {result}"


def _is_late(agent: Dict[str, Any], runs: Sequence[Run], now: datetime) -> bool:
    return bool(agent["max_gap_hours"] and runs and now - runs[0][0] > timedelta(hours=agent["max_gap_hours"]))


def agent_state(agent: Dict[str, Any], runs: Sequence[Run], now: datetime) -> str:
    if not runs:
        return "No report yet"
    if _is_late(agent, runs, now):
        return "**Late**"
    return "**Problem**" if runs[0][1] == "problem" else "OK"


# ---------------------------------------------------------------------------
# PR checks
# ---------------------------------------------------------------------------


def _is_ready(pr: Dict[str, Any]) -> bool:
    return not pr["isDraft"] and pr["baseRefName"] == "main" and REWORK_LABEL not in {n.lower() for n in label_names(pr["labels"])}


def assigned_team(pr: Dict[str, Any]) -> str:
    return next((n[len(CHECK_LABEL_PREFIX):].lower() for n in label_names(pr["labels"]) if n.lower().startswith(CHECK_LABEL_PREFIX)), "")


def authors(repo: str, pr: Dict[str, Any], teams: Dict[str, Dict[str, Any]]) -> Set[str]:
    """Every team that may have written a PR: who holds its issues, and each team that uses its author's login."""
    login = pr["author"]["login"].lower()
    found = {login, *(t for t, team in teams.items() if login in _logins(team))}
    for number in linked_issue_numbers(pr["headRefName"], pr["title"], pr["body"]):
        with support.ignore_missing():
            issue = support.gh_api(f"repos/{repo}/issues/{number}") or {}
            found.add(issue_claim(issue.get("labels"), issue.get("assignees") or [])["owner"])
    return found - {""}


def may_check(teams: Dict[str, Dict[str, Any]], team_id: str, wrote: Set[str]) -> bool:
    """Nobody checks their own team's PR. Only the backup team may, with a separate agent, so that no PR gets stuck."""
    return bool(teams.get(team_id, {}).get("checks_prs")) and (team_id not in wrote or team_id == BACKUP_TEAM)


def choose_checker(teams: Dict[str, Dict[str, Any]], runs: Dict[str, List[Run]], wrote: Set[str], number: int, now: datetime) -> str:
    """Take turns between the teams that check PRs, did not write this one, and whose checker is running."""
    def running(team_id: str) -> bool:
        return any(
            runs.get(f"{team_id}/{a['id']}") and not _is_late(a, runs[f"{team_id}/{a['id']}"], now) for a in _checkers(teams[team_id])
        )

    turn = [t for t in sorted(teams) if t not in wrote and may_check(teams, t, wrote) and (t == BACKUP_TEAM or running(t))]
    return turn[number % len(turn)] if turn else BACKUP_TEAM


def find_result(comments: Iterable[Dict[str, Any]], teams: Dict[str, Dict[str, Any]], wrote: Set[str], sha: str) -> Dict[str, Any]:
    """The newest check result for exactly this commit, from a team that may give one."""
    found: Dict[str, Any] = {}
    for comment in sorted(comments, key=lambda c: int(c["id"])):
        mark = _CHECK_MARK_RE.match(str(comment.get("body") or ""))
        if not mark or mark.group(3) != sha:
            continue
        team_id = mark.group(1)
        if may_check(teams, team_id, wrote) and _login(comment) in _logins(teams[team_id]):
            found = {"team": team_id, "result": mark.group(2), "at": comment.get("created_at")}
    return found


def _set_checker(repo: str, pr: Dict[str, Any], team_id: str) -> None:
    label = CHECK_LABEL_PREFIX + team_id
    for name in label_names(pr["labels"]):
        if name.lower().startswith(CHECK_LABEL_PREFIX) and name.lower() != label:
            support.remove_label(repo, pr["number"], name)
    if label not in label_names(pr["labels"]):
        support.add_labels(repo, pr["number"], [label])


def assign_check(repo: str, number: int) -> str:
    """Give a ready PR to a team, once. It stays with that team after a fix, because that team knows the PR."""
    teams = load_teams()
    pr = support.normalize_pr(support.gh_api(f"repos/{repo}/pulls/{number}"), repo)
    wrote = authors(repo, pr, teams)
    team_id = assigned_team(pr)
    if not may_check(teams, team_id, wrote):
        issue = find_status_issue(repo)
        runs = read_runs(support.list_comments(repo, issue), teams) if issue else {}
        team_id = choose_checker(teams, runs, wrote, number, _now())
        _set_checker(repo, pr, team_id)
    return team_id


def needs_admin(repo: str, pr: Dict[str, Any]) -> bool:
    paths = ADMIN_PATHS if pr["sameRepo"] else (*ADMIN_PATHS, "scripts/")
    files = support.gh_list(f"repos/{repo}/pulls/{pr['number']}/files")
    return any(str(f.get(key) or "").startswith(paths) for f in files for key in ("filename", "previous_filename"))


def plan_checks(repo: str, team_id: str) -> List[Dict[str, Any]]:
    """What this team has to do now: PRs to check, and PRs that passed and that it merges."""
    teams = load_teams()
    team = _need_team(teams, team_id)
    if not team["checks_prs"]:
        raise PipelineError(f"{team['name']} does not check PRs. Set checks_prs in .agents/teams/{team_id}.json, and Admin decides on it")
    plan: List[Dict[str, Any]] = []
    for pr in filter(_is_ready, support.list_open_prs(repo)):
        wrote, assigned = authors(repo, pr, teams), assigned_team(pr)
        done = find_result(support.list_comments(repo, pr["number"]), teams, wrote, pr["headSha"])
        if done.get("result") == "pass":
            merger = done["team"] if teams[done["team"]]["merges"] else BACKUP_TEAM
            if merger != team_id:
                continue
            action = "admin-merges" if needs_admin(repo, pr) else "merge"
        elif done or not may_check(teams, team_id, wrote) or (assigned or BACKUP_TEAM) != team_id:
            continue
        else:
            action = "check"
        plan.append({
            "number": pr["number"], "action": action, "commit": pr["headSha"], "author": pr["author"]["login"], "title": pr["title"], "url": pr["url"],
            "fromFork": not pr["sameRepo"], "checkedBy": done.get("team", ""),
        })
    return plan


def record_check(repo: str, team_id: str, number: int, commit: str, result: str, body: str) -> str:
    teams = load_teams()
    team = _need_team(teams, team_id)
    pr = support.normalize_pr(support.gh_api(f"repos/{repo}/pulls/{number}"), repo)
    if pr["state"] != "open":
        raise PipelineError(f"PR #{number} is not open")
    if commit != pr["headSha"]:
        raise PipelineError(f"PR #{number} is now at {pr['headSha']}. Check that commit, and give its full id")
    if not may_check(teams, team_id, authors(repo, pr, teams)):
        raise PipelineError(f"{team['name']} may not check PR #{number}: it wrote it, or it is not registered to check PRs")
    _signed_in_as(team_id, team)
    heading = "Check passed" if result == "pass" else "Needs rework"
    support.add_comment(repo, number, f"<!-- check:{team_id}:{result}:{commit} -->\n**{heading}** for `{commit}`, checked by {team['name']}.\n\n{body.strip()}")
    if result == "rework":
        try:
            support.add_labels(repo, number, [REWORK_LABEL])
        except GitHubError as exc:
            if exc.status not in (403, 404):
                raise
            return f"Recorded. GitHub adds the {REWORK_LABEL} label to PR #{number} in a minute"
    return f"Recorded: {heading.lower()} for PR #{number}"


def _last_event(events: Iterable[Dict[str, Any]], *wanted: Tuple[str, str]) -> Optional[datetime]:
    times = [_time(e["created_at"]) for e in events if (e.get("event"), str((e.get("label") or {}).get("name") or "")) in wanted]
    return max(times, default=None)


def _is_fixed(repo: str, pr: Dict[str, Any]) -> bool:
    """A PR from a fork that was sent back and has a new commit since. Its author may not remove the label."""
    if pr["sameRepo"] or pr["isDraft"] or REWORK_LABEL not in label_names(pr["labels"]):
        return False
    marks = [_CHECK_MARK_RE.match(str(c.get("body") or "")) for c in support.list_comments(repo, pr["number"])]
    sent_back = {m.group(3) for m in marks if m and m.group(2) == "rework"}
    return bool(sent_back) and pr["headSha"] not in sent_back


def sync_check(repo: str, pr: Dict[str, Any], teams: Dict[str, Dict[str, Any]], runs: Dict[str, List[Run]], now: datetime) -> Dict[str, str]:
    """Bring one PR up to date: label a sent-back one, give a new one to a team, and replace a team that doesn't answer."""
    number, wrote, assigned = pr["number"], authors(repo, pr, teams), assigned_team(pr)
    done = find_result(support.list_comments(repo, number), teams, wrote, pr["headSha"])
    events = support.gh_list(f"repos/{repo}/issues/{number}/events")
    if done.get("result") == "rework":
        labeled = _last_event(events, ("labeled", REWORK_LABEL))
        if not labeled or labeled < _time(done["at"]):  # the checker may not set labels
            support.add_labels(repo, number, [REWORK_LABEL])
        return {}
    if done:
        return {"team": done["team"], "state": "Passed, not merged yet"}
    if not may_check(teams, assigned, wrote):
        assigned = choose_checker(teams, runs, wrote, number, now)
        _set_checker(repo, pr, assigned)
    elif assigned != BACKUP_TEAM:
        commit = support.gh_api(f"repos/{repo}/commits/{pr['headSha']}") or {}
        since = [
            _last_event(events, ("labeled", CHECK_LABEL_PREFIX + assigned), ("unlabeled", REWORK_LABEL), ("ready_for_review", "")),
            _time(commit["commit"]["committer"]["date"]) if commit.get("commit") else None,
        ]
        waiting = [t for t in since if t and t <= now]
        if waiting and now - max(waiting) > timedelta(hours=TAKEOVER_HOURS):
            assigned = BACKUP_TEAM
            _set_checker(repo, pr, assigned)
    return {"team": assigned, "state": "Waits for the check"}


# ---------------------------------------------------------------------------
# The overview
# ---------------------------------------------------------------------------


def _name(teams: Dict[str, Dict[str, Any]], team_id: str) -> str:
    return teams.get(team_id, {}).get("name") or f"@{team_id}"


def render_overview(
    repo: str, teams: Dict[str, Dict[str, Any]], runs: Dict[str, List[Run]], checks: Sequence[Dict[str, Any]], now: datetime
) -> Tuple[str, List[str]]:
    """The status issue's text, and the agents (`team/agent`) that need somebody to look."""
    rows, attention, reasons = [], [], []
    for team_id, team in teams.items():
        for agent in team["agents"]:
            key = f"{team_id}/{agent['id']}"
            mine = runs.get(key, [])
            state = agent_state(agent, mine, now)
            last = f"{mine[0][0]:%b %d, %H:%M} · {mine[0][2]}" if mine else ""
            rows.append(f"| {team['name']} | {agent['id']} | {agent['does']} | {agent['runs']} | {last} | {state} |")
            if state.startswith("**"):
                attention.append(key)
                reasons.append(f"- {state} {team['name']} · {agent['id']}, last run {last}")
    lines = [
        "Every team's agents, when they run and how the last run went. A workflow rewrites this text every hour, so don't edit it.",
        f"The comments below hold each agent's earlier runs. How it works: [docs/AGENT_TEAMS.md](https://github.com/{repo}/blob/main/docs/AGENT_TEAMS.md).",
        "", "## Needs a look", *(reasons or ["Nothing right now."]),
        "", "## Agents", "| Team | Agent | What it does | Runs | Last run (UTC) | State |", "| --- | --- | --- | --- | --- | --- |", *rows,
        "", "## PRs in the check", *([f"- #{c['number']}: {_name(teams, c['team'])}. {c['state']}" for c in checks] or ["None."]),
        "", f"_Updated {now:%b %d, %H:%M} UTC_", f"<!-- attention:{','.join(attention)} -->",
    ]
    return "\n".join(lines), attention


def sync(repo: str) -> List[str]:
    """What the Agents workflow does: hand out checks, then rewrite the overview and tell a team when its agent stopped."""
    teams, now, log = load_teams(), _now(), []
    issue = find_status_issue(repo)
    runs = read_runs(support.list_comments(repo, issue), teams) if issue else {}
    checks = []
    for pr in support.list_open_prs(repo):
        try:
            if _is_fixed(repo, pr):
                support.remove_label(repo, pr["number"], REWORK_LABEL)
                pr["labels"] = [n for n in label_names(pr["labels"]) if n != REWORK_LABEL]
            if not _is_ready(pr):
                continue
            entry = sync_check(repo, pr, teams, runs, now)
        except PipelineError as exc:  # one PR must not stop the others or the overview
            log.append(f"PR #{pr['number']}: {exc}")
            continue
        if entry:
            checks.append({"number": pr["number"], **entry})
    body, attention = render_overview(repo, teams, runs, checks, now)
    if not issue:
        support.ensure_label(repo, STATUS_LABEL)
        made = support.gh_api(f"repos/{repo}/issues", "POST", {"title": "Agents: who runs, when, and how it went", "body": body, "labels": [STATUS_LABEL]})
        return [*log, f"Created issue #{made['number']}"]
    before = _ATTENTION_RE.search(str((support.gh_api(f"repos/{repo}/issues/{issue}") or {}).get("body") or ""))
    known = before.group(1).split(",") if before else []
    support.gh_api(f"repos/{repo}/issues/{issue}", "PATCH", {"body": body})
    for key in attention:
        if key not in known:
            team_id, agent_id = key.split("/")
            when, result, note = runs[key][0]
            what = f"reported a problem: {note}" if result == "problem" else "has stopped reporting"
            support.add_comment(repo, issue, f"@{teams[team_id]['contact']} {agent_id} of {teams[team_id]['name']} {what}. Its last run was {when:%b %d, %H:%M} UTC.")
            log.append(f"Told {teams[team_id]['contact']} about {key}")
    return [*log, f"Updated issue #{issue}, {len(checks)} PRs in the check"]
