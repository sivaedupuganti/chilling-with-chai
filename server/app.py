"""Zero-dependency Python 3 server for the Community Game Arcade (HTTP + SSE)."""

import hashlib
import hmac
import html
import ipaddress
import json
import mimetypes
import os
import queue
import secrets
import re
import signal
import socket
import sys
import threading
import time
from datetime import date, datetime, timezone
import traceback
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from server import cube_count, daily, geo, hidden_artist, hold_the_clock, insights as insights_mod, keep_one, mind_dial, most_likely, two_thirds, tipping_point
from server.identity import hide_keys, keys_from_ids
from server.auth import (
    ADMIN_INVITE_CODE,
    GOOGLE_CLIENT_ID,
    SESSION_TTL_SEC,
    create_session_token,
    verify_google_id_token,
    verify_session_token,
)
from server.game_logic import (
    Phases,
    add_bot_players,
    add_or_reconnect_player,
    all_active_players_locked,
    all_voters_done,
    build_room_deck,
    apply_starshot_live_verdict,
    auto_play_bots_for_phase,
    bubble_burst,
    bubble_pop,
    codenames_assign_role,
    codenames_end_turn,
    codenames_give_clue,
    codenames_guess_card,
    codenames_randomize_teams,
    codenames_request_hint,
    codenames_validate_start,
    create_room,
    enter_reveal,
    finalize_round_scores,
    generate_room_code,
    imposter_advance_speaker,
    mind_dial_give_clue,
    mind_dial_set_mode,
    imposter_cast_vote,
    imposter_finish_voting,
    imposter_last_chance_guess,
    imposter_skip_guess,
    imposter_start_voting,
    imposter_submit_clue,
    imposter_update_settings,
    imposter_validate_start,
    merge_groups,
    leave_finished_game,
    remove_player,
    rename_player,
    required_players,
    reset_game,
    serialize_room_for_client,
    skip_prompt,
    split_player_from_group,
    starshot_needs_live_validation,
    starshot_override_tier,
    start_round,
    submit_answer,
    submit_vote,
    update_waiting,
    set_melody_language,
    set_theme_pack,
    switch_room_game,
    trivia_randomize_teams,
    trivia_set_scribe,
    trivia_set_team,
    trivia_update_mode,
    unlock_answer,
)
from server.github_feedback import feedback_service, get_github_repo
from server.live_validator import validate_new_answer_realtime
from server.room_persistence import room_snapshots
from server.security import (
    abuse_guard,
    is_allowed_origin,
    is_probe_path,
    is_suspicious_user_agent,
    rate_limiter,
    resolve_client_ip,
)
from server.seo_pages import (
    RENAMED_GAME_SLUGS,
    get_seo_landing_route,
    list_seo_sitemap_paths,
    render_privacy_page,
    render_seo_landing_page,
)
from server.staging_evidence import (
    EvidenceError,
    MAX_REPORT_BYTES,
    MAX_SCREEN_BYTES,
    MIN_EVIDENCE_KEY_LENGTH,
    PayloadTooLargeError,
    ScreenLimitError,
    is_valid_screen_filename,
    is_valid_sha,
    render_evidence_html,
    staging_evidence,
)
from server.store import (
    ADMIN_EMAIL, CODE_RUSH_TAGLINE, CODE_RUSH_TITLES, HOST_SILENT_DEFAULT_SECONDS, HOST_SILENT_MAX_SECONDS,
    HOST_SILENT_MIN_SECONDS, SAME_ANSWER_TAGLINE, SAME_ANSWER_TITLE, THEMES, store,
)

PUBLIC_DIR = ROOT_DIR / "public"
PORT = int(os.environ.get("PORT", "3000"))

# Defensive limits against bots, automation, and resource-exhaustion attacks
MAX_ROOMS = int(os.environ.get("MAX_ROOMS", "2000"))
MAX_SSE_GLOBAL = int(os.environ.get("MAX_SSE_GLOBAL", "3000"))
MAX_SSE_PER_ROOM = int(os.environ.get("MAX_SSE_PER_ROOM", "120"))
MAX_SSE_PER_IP = int(os.environ.get("MAX_SSE_PER_IP", "200"))
DEFAULT_MAX_PLAYERS = int(os.environ.get("DEFAULT_MAX_PLAYERS", "40"))
MAX_PLAYERS_PER_ROOM = int(os.environ.get("MAX_PLAYERS_PER_ROOM", "50"))
PRODUCTION_URL = (os.environ.get("PRODUCTION_URL") or "https://chillinwithchai.fun").strip().rstrip("/")
STAGING_URL = (
    os.environ.get("STAGING_URL") or "https://great-minds-staging-4tmq3f3fcq-uc.a.run.app"
).strip().rstrip("/")


def is_staging_env() -> bool:
    app_env = (os.environ.get("APP_ENV") or "").strip().lower()
    if app_env == "staging":
        return True
    k_service = (os.environ.get("K_SERVICE") or "").strip().lower()
    return k_service == "great-minds-staging" or k_service.endswith("-staging")


def is_passcode_fallback_allowed() -> bool:
    flag = (os.environ.get("ALLOW_ADMIN_PASSCODE_FALLBACK") or "").strip().lower()
    return flag in ("1", "true", "yes")


def get_deploy_git_info() -> Dict:
    return {
        "gitRef": (os.environ.get("STAGING_GIT_REF") or os.environ.get("DEPLOY_GIT_REF") or "").strip()[:120],
        "gitSha": (os.environ.get("STAGING_GIT_SHA") or os.environ.get("DEPLOY_GIT_SHA") or "").strip()[:64],
    }


def release_paused(merged_prs: List[Dict], runs: List[Dict]) -> bool:
    """Whether the hourly cut waits for Admin's "Update release".

    The rule of scripts/release_train.py (`release_state`), which is not part of the app. Versions are
    compared by when their PR was merged, because the app has no git history.
    """
    publishes = [run for run in runs if run["workflow"] == "publish"]
    if any(run["status"] != "completed" for run in publishes):
        return False
    done = [run for run in publishes if run["conclusion"] != "cancelled"]
    done.sort(key=lambda run: run["createdAt"], reverse=True)
    if not done:
        return False
    if done[0]["conclusion"] != "success":
        return True

    def merged_at(sha: str) -> str:
        return next((pr["mergedAt"] for pr in merged_prs if sha and str(pr.get("sha") or "").startswith(sha)), "")

    released = [merged_at(run["sha"]) for run in done if run["conclusion"] == "success"]
    return bool(released[0]) and any(at > released[0] for at in released[1:])


def waiting_version_not_on_staging(merged_prs: List[Dict], live_sha: str, staging_sha: str, runs: List[Dict]) -> str:
    """The version that Admin is asked to approve, if Staging shows another one. Otherwise empty.

    A request to go back to an older version is never on Staging, so it does not count. A version that is
    not among the latest merged PRs is older than all of them, so it is such a request too.
    """
    waiting = [run for run in runs if run["workflow"] == "publish" and run["status"] == "waiting"]
    waiting.sort(key=lambda run: run["createdAt"], reverse=True)

    def merged_at(sha: str) -> str:
        return next((pr["mergedAt"] for pr in merged_prs if sha and str(pr.get("sha") or "").startswith(sha)), "")

    live_at = merged_at(live_sha)
    for run in waiting:
        sha, at = run["sha"], merged_at(run["sha"])
        if not at or (live_at and at <= live_at):
            continue
        same = bool(sha and staging_sha) and (sha.startswith(staging_sha) or staging_sha.startswith(sha))
        return "" if same or not staging_sha else sha
    return ""


def _staged_issue_numbers(merged_prs: List[Dict]) -> List[int]:
    """Return sorted issue numbers linked to merged PRs currently in the Staging release."""
    numbers = set()
    for pr in merged_prs:
        if pr.get("live") is not False:
            continue
        release_state = (pr.get("release") or {}).get("state")
        if not (pr.get("onStaging") or release_state in ("ready", "publishing")):
            continue
        linked: List[int] = []
        for raw_num in pr.get("linkedIssueNumbers") or []:
            try:
                num = int(raw_num)
            except (TypeError, ValueError):
                continue
            if num > 0:
                linked.append(num)
        if not linked:
            try:
                single = int(pr.get("linkedIssueNumber") or 0)
            except (TypeError, ValueError):
                single = 0
            if single > 0:
                linked = [single]
        numbers.update(linked)
    return sorted(numbers)


def with_release_state(merged_prs: List[Dict], live_sha: str, staging_sha: str, runs: List[Dict]) -> List[Dict]:
    """Say for each merged PR if it is live, if Staging has it, and what its release is waiting for.

    A version has every PR that was merged up to its own commit. A live version that is not in the list
    is older than it or unknown, so nothing is held back.
    """
    def merged_at(sha: str) -> str:
        return next((pr["mergedAt"] for pr in merged_prs if sha and str(pr.get("sha") or "").startswith(sha)), "")

    live_at, staging_at = merged_at(live_sha), merged_at(staging_sha)
    dated_runs = [(merged_at(run["sha"]), run) for run in runs]

    def release(pr: Dict) -> Dict:
        having = [run for at, run in dated_runs if at >= pr["mergedAt"] and run["conclusion"] != "cancelled"]
        having.sort(key=lambda run: run["createdAt"], reverse=True)
        publishes = [run for run in having if run["workflow"] == "publish"]
        for run in publishes:
            if run["status"] == "waiting":
                return {"state": "ready", "url": run["url"]}
        for run in publishes:
            if run["status"] != "completed":
                return {"state": "publishing", "url": run["url"]}
        for run in having[:1]:
            if run["workflow"] == "publish":
                state = "" if run["conclusion"] == "success" else "not-released"
            elif run["status"] == "completed" and run["conclusion"] != "success":
                state = "failed"
            else:
                state = "testing"
            return {"state": state, "url": run["url"]}
        # No run includes it, so it waits for the next cut.
        return {"state": "queued" if runs else "", "url": ""}

    out = []
    for pr in merged_prs:
        live = not live_at or pr["mergedAt"] <= live_at
        state = {} if live else {"onStaging": bool(staging_at) and pr["mergedAt"] <= staging_at, "release": release(pr)}
        out.append({**pr, "live": live, **state})
    return out


_staging_health_lock = threading.Lock()
_staging_health_cache: Dict = {"ts": 0.0, "data": {}}
STAGING_HEALTH_CACHE_TTL_SEC = 10.0


def fetch_staging_health(force_refresh: bool = False) -> Dict:
    """Fetch Staging /api/health (read-only) so Production's single Admin UI knows what is staged."""
    if is_staging_env() or not STAGING_URL:
        return {}
    now = time.time()
    with _staging_health_lock:
        if not force_refresh and (now - _staging_health_cache["ts"]) < STAGING_HEALTH_CACHE_TTL_SEC:
            return dict(_staging_health_cache["data"])
    data: Dict = {}
    try:
        req = urllib.request.Request(
            f"{STAGING_URL}/api/health",
            headers={"Accept": "application/json", "User-Agent": "ChillingWithChai-Admin/1.0"},
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            if getattr(resp, "status", 200) == 200:
                parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(parsed, dict):
                    data = parsed
    except Exception:
        data = {}
    with _staging_health_lock:
        _staging_health_cache["ts"] = time.time()
        _staging_health_cache["data"] = dict(data)
    return data


def get_staging_version(force_refresh: bool = False) -> Dict:
    """The version on Staging. Production asks Staging's /api/health."""
    if is_staging_env():
        return {"gitSha": get_deploy_git_info()["gitSha"], "reachable": True}
    sh = fetch_staging_health(force_refresh=force_refresh)
    return {"gitSha": str(sh.get("gitSha") or "").strip()[:64], "reachable": bool(sh.get("status"))}
ALLOWED_ORIGINS = tuple(
    o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()
)
_live_validator_sem = threading.BoundedSemaphore(16)

state_lock = threading.RLock()
rooms: Dict[str, Dict] = {}
subscribers: Dict[str, List[Tuple[str, "queue.Queue"]]] = {}
sse_ip_counts: Dict[str, int] = {}
sse_seen_clients: Dict[str, set] = {}
sse_handoff_consumed: Dict[str, set] = {}
MAX_SSE_CLIENT_ID_LEN = 120
MAX_SSE_SEEN_PER_ROOM = 128
_VALID_SSE_CLIENT_ID_RE = re.compile(r"^[\x21-\x7e]{1,120}$")


def _is_room_member(room: Dict, client_id: str) -> bool:
    """Return True if client_id is the room host, an active player, or a registered TV display."""
    if not room or not client_id:
        return False
    if client_id == room.get("hostId"):
        return True
    if any(p.get("id") == client_id and not p.get("left") for p in (room.get("players") or [])):
        return True
    return client_id in (room.get("_displayIds") or [])
SERVER_STARTED_AT = time.time()
RECENT_PLAY_SECONDS = 15 * 60
# Browsers replace a stream that was silent for STREAM_SILENT_MS (public/connection.js), so keep this well below it.
SSE_PING_SECONDS = 5
is_draining = False


def get_or_restore_room(code: str) -> Optional[Dict]:
    """Return an active room from memory, lazily hydrating from shared snapshot storage on Blue/Green cutover."""
    clean = str(code or "").strip().upper()
    if not clean:
        return None
    room = rooms.get(clean)
    if room is not None:
        return room
    restored = room_snapshots.load_room(clean, on_expired=_maybe_record_room_dropoff)
    if restored is not None:
        # A room handed off from the previous release can still carry its old display name.
        if title := CODE_RUSH_TITLES.get(restored.get("gameId")):
            restored["gameTitle"] = title
            restored["gameTagline"] = CODE_RUSH_TAGLINE
        if restored.get("gameId") == "great-minds" and restored.get("template") == "blank-slate":
            restored["gameTitle"] = SAME_ANSWER_TITLE
            settings = restored["settings"]
            if restored["phase"] == Phases.LOBBY and not restored["round"]:
                settings["greatMindsScoring"] = "matches"
            else:
                # A game already in progress keeps its scoring through the replay boundary.
                settings.setdefault("greatMindsScoring", "pairs")
            restored["gameTagline"] = {
                "pairs": "Pairs earn 3 points each. Groups of 3 or more earn 1 each.",
                "herd": "The largest matching group earns 1 point each. A tie earns 0.",
            }.get(settings["greatMindsScoring"], SAME_ANSWER_TAGLINE)
        rooms[clean] = restored
        return restored
    return None


def get_health_payload() -> Dict:
    """Return live server health and activity metrics for Blue/Green deployment checks."""
    with state_lock:
        active_rooms = sum(
            1
            for code, r in rooms.items()
            if not r.get("isPreview") and (bool(r.get("players")) or bool(subscribers.get(code)))
        )
        active_players = sum(len(r.get("players") or []) for r in rooms.values() if not r.get("isPreview"))
        # Someone actually playing: activeSse keeps counting connections for a while after they close,
        # and activePlayers includes people who left without saying so.
        recent_cutoff = int((time.time() - RECENT_PLAY_SECONDS) * 1000)
        recent_players = sum(
            len(r.get("players") or [])
            for r in rooms.values()
            if not r.get("isPreview") and int(r.get("updatedAt") or 0) >= recent_cutoff
        )
        active_sse = sum(sse_ip_counts.values())
        unique_ips = len(sse_ip_counts)
    current_rev = os.environ.get("K_REVISION") or "local"
    staging_env = is_staging_env()
    git_info = get_deploy_git_info()
    payload = {
        "status": "draining" if is_draining else "ok",
        "environment": "staging" if staging_env else "production",
        "revision": current_rev,
        "gitRef": git_info["gitRef"],
        "gitSha": git_info["gitSha"],
        "draining": bool(is_draining),
        "activeRooms": active_rooms,
        "activePlayers": active_players,
        "activeSse": active_sse,
        "recentPlayers": recent_players,
        "uniqueLiveIps": unique_ips,
        "uptimeSeconds": int(max(0, time.time() - SERVER_STARTED_AT)),
    }
    return payload


_ADMIN_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_approved_admin(user: Optional[Dict]) -> bool:
    if not user or user.get("role") != "admin":
        return False
    email = str(user.get("email") or "").strip().lower()
    return email == ADMIN_EMAIL or bool(str(user.get("adminGrantedBy") or "").strip())


def _has_admin_invite_email_and_expiry(invite: Optional[Dict]) -> bool:
    if not invite:
        return False
    clean_email = str(invite.get("email") or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return False
    expires_at = invite.get("expiresAt")
    if expires_at is None or isinstance(expires_at, bool):
        return False
    try:
        return int(expires_at) > int(time.time() * 1000)
    except (TypeError, ValueError):
        return False


_GITHUB_LOGIN_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_approvers_cache: Dict = {"at": 0.0, "logins": None}


def production_approvers() -> Optional[List[str]]:
    """Lower-case logins GitHub lets approve a release, or None if it did not say. Read only."""
    if time.time() - _approvers_cache["at"] < 60:
        return _approvers_cache["logins"]
    status, data = feedback_service._github_request(
        "GET", f"/repos/{get_github_repo()}/environments/production", timeout=4.0
    )
    logins = None
    if status == 200 and isinstance(data, dict):
        logins = [
            str((entry.get("reviewer") or {}).get("login") or "").lower()
            for rule in data.get("protection_rules") or []
            if rule.get("type") == "required_reviewers"
            for entry in rule.get("reviewers") or []
        ]
    _approvers_cache.update(at=time.time(), logins=logins)
    return logins


def build_admin_access_payload() -> Dict:
    admins: List[Dict] = []
    seen = set()
    owner_user = store.get_user(ADMIN_EMAIL)
    admins.append(
        {
            "email": ADMIN_EMAIL,
            "name": (owner_user or {}).get("name") or "Arcade Admin",
            "isOwner": True,
            "grantedBy": "",
            "grantedAt": int((owner_user or {}).get("createdAt") or 0),
        }
    )
    seen.add(ADMIN_EMAIL)
    invited_admins: List[Dict] = []
    for u in store.list_users():
        email = str(u.get("email") or "").strip().lower()
        if not email or email in seen:
            continue
        if _is_approved_admin(u):
            invited_admins.append(
                {
                    "email": email,
                    "name": u.get("name") or email.split("@")[0],
                    "isOwner": False,
                    "grantedBy": str(u.get("adminGrantedBy") or "").strip().lower(),
                    "grantedAt": int(u.get("adminGrantedAt") or u.get("createdAt") or 0),
                    "githubLogin": str(u.get("githubLogin") or "") if u.get("releaseApprover") else "",
                }
            )
            seen.add(email)
    invited_admins.sort(key=lambda a: (a["grantedAt"], a["email"]))
    admins.extend(invited_admins)
    pending_invites = [
        {
            "code": inv["code"],
            "email": inv.get("email") or "",
            "createdBy": inv.get("createdBy") or "",
            "createdAt": int(inv.get("createdAt") or 0),
            "expiresAt": int(inv.get("expiresAt") or 0),
            "githubLogin": inv.get("githubLogin") or "",
            "invitePath": _admin_invite_path(inv),
        }
        for inv in store.list_pending_admin_invites()
    ]
    # Ask GitHub only once somebody other than the owner has been named as an approver.
    known = {str(u.get("githubLogin") or "") for u in store.list_users()} - {""}
    stale: List[str] = []
    if known:
        approvers = production_approvers()
        wanted = set()
        for admin in invited_admins:
            login = admin["githubLogin"].lower()
            if login:
                wanted.add(login)
                admin["approval"] = "unknown" if approvers is None else "ready" if login in approvers else "waiting"
        stale = sorted(login for login in known if login.lower() in (approvers or []) and login.lower() not in wanted)
    return {
        "admins": admins,
        "pendingInvites": pending_invites,
        "staleApprovers": stale,
        "repo": get_github_repo(),
    }


def _admin_invite_path(invite: Dict) -> str:
    return f"/admin?invite={invite['code']}" + ("&approve=1" if invite.get("githubLogin") else "")


ADMIN_RECENT_ROOMS_MS = 60 * 60 * 1000  # the longest time in the admin view's filter for rooms


def _admin_room_row(room: Dict, now_ms: int, sse_count: int = 0, in_memory: bool = False, closed: bool = False) -> Dict:
    """One room in the admin view. Only a room in memory can have somebody connected."""
    players = room.get("players") or []
    connected = sum(1 for p in players if p.get("connected", True)) if in_memory else 0
    updated_at = int(room.get("updatedAt") or now_ms)
    idle_seconds = max(0, int((now_ms - updated_at) / 1000))
    is_test = not _counts_toward_analytics(room)
    left_at = room.get("leftAt") if closed else (room.get("_leftAt") or {}).values()
    gid = str(room.get("gameId") or "")
    raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
    return {
        "code": room["code"],
        "gameId": gid,
        "gameTitle": room.get("gameTitle") or gid or "Party Game",
        "gameIcon": room.get("gameIcon") or "🎮",
        "template": room.get("template") or "",
        "phase": "closed" if closed else room.get("phase") or Phases.LOBBY,
        "round": int(room.get("round") or 0),
        "playerCount": len(players),
        "connectedCount": connected,
        "leftSecondsAgo": [max(0, int((now_ms - int(at)) / 1000)) for at in left_at or []],
        "sseCount": sse_count,
        "maxPlayers": max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max))),
        "createdAt": int(room.get("createdAt") or now_ms),
        "updatedAt": updated_at,
        "idleSeconds": idle_seconds,
        "isTest": is_test,
        # A forgotten tab stays connected for hours, so a connection alone does not mean that somebody plays.
        "activeNow": not is_test and connected > 0 and idle_seconds <= RECENT_PLAY_SECONDS,
    }


def build_admin_analytics_payload(days: int = 30, force_refresh: bool = False) -> Dict:
    """Build complete real-time + historical analytics payload for the /admin dashboard."""
    now_ms = int(time.time() * 1000)
    health = get_health_payload()
    store_data = store.get_analytics_summary(days=days)

    live_rooms_list: List[Dict] = []
    live_by_game: Dict[str, Dict[str, int]] = {}
    with state_lock:
        for code, room in rooms.items():
            if room.get("isPreview"):
                continue
            row = _admin_room_row(room, now_ms, sse_count=len(subscribers.get(code, [])), in_memory=True)
            live_rooms_list.append(row)
            if row["gameId"] and row["activeNow"]:
                slot = live_by_game.setdefault(row["gameId"], {"rooms": 0, "players": 0})
                slot["rooms"] += 1
                slot["players"] += row["connectedCount"]
        open_codes = set(rooms)

    # Read files outside state_lock, so that players never wait for the admin view.
    since_ms = now_ms - ADMIN_RECENT_ROOMS_MS
    live_rooms_list += [_admin_room_row(r, now_ms) for r in room_snapshots.recent_rooms(since_ms, open_codes)]
    live_rooms_list += [_admin_room_row(r, now_ms, closed=True) for r in room_snapshots.closed_rooms(since_ms)]

    live_rooms_list.sort(key=lambda r: (-r["playerCount"], -r["updatedAt"]))
    for g in store_data.get("games", []):
        live_slot = live_by_game.get(g["id"]) or {"rooms": 0, "players": 0}
        g["liveRooms"] = live_slot["rooms"]
        g["livePlayers"] = live_slot["players"]

    # Feedback snapshot (non-blocking, uses cached list unless force_refresh=True)
    closed_issues_list: List[Dict] = []
    rejected_issues_list: List[Dict] = []
    try:
        closed_res = feedback_service.list_closed_issues(limit=20, force_refresh=force_refresh)
        closed_issues_list = list(closed_res.get("issues") or [])
        rejected_issues_list = list(closed_res.get("rejectedIssues") or [])
    except Exception:
        closed_issues_list = []
        rejected_issues_list = []

    try:
        fb = feedback_service.list_open_issues(limit=100, force_refresh=force_refresh)
        fb_issues = fb.get("issues") or []
        bugs_cnt = sum(1 for i in fb_issues if i.get("kind") == "bug")
        feat_cnt = sum(1 for i in fb_issues if i.get("kind") != "bug")
        prio_cnt = sum(1 for i in fb_issues if i.get("isPrioritized"))
        feedback_summary = {
            "total": int(fb.get("total", len(fb_issues))),
            "bugs": bugs_cnt,
            "features": feat_cnt,
            "prioritized": prio_cnt,
            "githubConfigured": bool(fb.get("githubConfigured")),
            "repoIssuesUrl": fb.get("repoIssuesUrl") or "",
            "recent": fb_issues[:10],
            "issues": fb_issues,
            "closedIssues": closed_issues_list,
            "rejectedIssues": rejected_issues_list,
        }
    except Exception:
        feedback_summary = {
            "total": 0,
            "bugs": 0,
            "features": 0,
            "prioritized": 0,
            "githubConfigured": False,
            "repoIssuesUrl": "",
            "recent": [],
            "issues": [],
            "closedIssues": closed_issues_list,
            "rejectedIssues": rejected_issues_list,
        }

    staging = get_staging_version(force_refresh=force_refresh)
    try:
        open_prs = feedback_service.list_open_pull_requests(limit=25, force_refresh=force_refresh).get("pullRequests") or []
    except Exception:
        open_prs = []
    try:
        merged_prs = feedback_service.list_merged_pull_requests(
            limit=20, force_refresh=force_refresh, since_sha=get_deploy_git_info()["gitSha"]
        ).get("pullRequests") or []
    except Exception:
        merged_prs = []
    try:
        release_runs = feedback_service.list_release_runs(force_refresh=force_refresh)
    except Exception:
        release_runs = []
    live_sha = get_deploy_git_info()["gitSha"]
    merged_prs_with_state = with_release_state(merged_prs, live_sha, staging["gitSha"], release_runs)
    try:
        staging_checks = feedback_service.list_staging_checks(
            staging["gitSha"],
            force_refresh=force_refresh,
            issue_numbers=_staged_issue_numbers(merged_prs_with_state),
        )
    except Exception:
        staging_checks = {}

    return {
        "generatedAt": now_ms,
        "health": health,
        "limits": {
            "maxRooms": MAX_ROOMS,
            "maxSseGlobal": MAX_SSE_GLOBAL,
            "maxSsePerRoom": MAX_SSE_PER_ROOM,
            "maxSsePerIp": MAX_SSE_PER_IP,
            "defaultMaxPlayers": DEFAULT_MAX_PLAYERS,
            "maxPlayersPerRoom": MAX_PLAYERS_PER_ROOM,
        },
        "hostSilent": {
            "seconds": store.host_silent_seconds(),
            "min": HOST_SILENT_MIN_SECONDS,
            "max": HOST_SILENT_MAX_SECONDS,
            "default": HOST_SILENT_DEFAULT_SECONDS,
        },
        "liveRooms": live_rooms_list,
        "summary": store_data["summary"],
        "timeline": store_data["timeline"],
        "games": store_data["games"],
        "ranking": store_data["ranking"],
        "growth": store_data["growth"],
        "places": store_data["places"],
        "insights": store_data["insights"],
        "testRoomsExcludedFrom": store_data["testRoomsExcludedFrom"],
        "feedback": feedback_summary,
        "deployment": {
            "stagingUrl": STAGING_URL,
            "stagingGitSha": staging["gitSha"],
            "stagingReachable": staging["reachable"],
            "approvalUrl": f"https://github.com/{get_github_repo()}/actions/workflows/publish.yml",
            "updateUrl": f"https://github.com/{get_github_repo()}/actions/workflows/stage.yml",
            "stagingChecks": staging_checks,
            "stagingEvidenceUrl": (
                f"/admin/evidence/{staging['gitSha']}"
                if staging["gitSha"] and staging_evidence.has_evidence(staging["gitSha"])
                else ""
            ),
            "stagingReportUrl": store.staging_report_url(),
            "releasePaused": release_paused(merged_prs, release_runs),
            "waitingShaNotOnStaging": waiting_version_not_on_staging(
                merged_prs, live_sha, staging["gitSha"], release_runs
            ),
            "openPrs": open_prs,
            "mergedPrs": merged_prs_with_state,
        },
        "adminAccess": build_admin_access_payload(),
    }


MIN_GROWTH_KEY_LENGTH = 32


def growth_report_key() -> bytes:
    """The key for /api/growth-report. A missing or short one keeps the report off."""
    key = os.environ.get("GROWTH_REPORT_KEY", "").strip().encode("utf-8")
    return key if len(key) >= MIN_GROWTH_KEY_LENGTH else b""


def staging_evidence_key() -> bytes:
    """The key for POST /api/staging-evidence/*. A missing or short one keeps ingestion off."""
    key = os.environ.get("STAGING_EVIDENCE_KEY", "").strip().encode("utf-8")
    return key if len(key) >= MIN_EVIDENCE_KEY_LENGTH else b""


_EVIDENCE_REPORT_POST_RE = re.compile(r"^/api/staging-evidence/([^/]+)$")
_EVIDENCE_SCREEN_POST_RE = re.compile(r"^/api/staging-evidence/([^/]+)/screen/([^/]+)$")
_ADMIN_EVIDENCE_PAGE_RE = re.compile(r"^/admin/evidence/([^/]+)/?$")
_ADMIN_EVIDENCE_SCREEN_RE = re.compile(r"^/admin/evidence/([^/]+)/([^/]+)$")


def build_growth_report() -> Dict:
    """Growth totals of the last 30 days for a scheduled check. Each field is named here, so nothing else gets out."""
    stats = store.get_analytics_summary(days=30)
    growth = stats["growth"]
    counts = ("visits", "roomsCreated", "activatedRooms", "completedGames", "replays", "shareClicks", "uniqueDevices")
    sources = []
    for row in growth["attribution30d"]:
        labels = {key: row[key] for key in ("utmSource", "utmMedium", "utmCampaign", "referrerHost")}
        try:
            ipaddress.ip_address(labels["referrerHost"])
            labels["referrerHost"] = "ip-address"
        except ValueError:
            pass
        sources.append({**labels, **{key: row[key] for key in counts}})
    return {
        "from": growth["timeline"][0]["date"],
        "to": growth["timeline"][-1]["date"],
        "uniqueDevicesSince": growth["uniqueDevicesSince"],
        "daily": [{"date": day["date"], **{key: day[key] for key in (*counts, "repeatHosts")}} for day in growth["timeline"]],
        "totals": {key: growth["last30d"][key] for key in (*counts, "repeatHosts")},
        "sources": sources,
        "games": [
            {"id": game["id"], "title": game["title"], "last7d": game["last7d"], "last30d": game["last30d"]}
            for game in stats["games"]
            if game["published"]
        ],
    }


def push_message(q: "queue.Queue", message: Optional[Dict]) -> None:
    """Queue a message for one browser. When its queue is full, drop the oldest message, never the newest.

    Every state message holds the whole room, so a browser that fell behind only needs the last one.
    """
    while True:
        try:
            q.put_nowait(message)
            return
        except queue.Full:
            try:
                q.get_nowait()
            except queue.Empty:
                pass


def begin_graceful_drain() -> int:
    """Flush all active rooms to shared storage and instruct SSE clients to seamlessly reconnect."""
    global is_draining
    is_draining = True
    with state_lock:
        sse_handoff_consumed.clear()
        snapshot_copy = dict(rooms)
        saved = room_snapshots.flush_dirty(snapshot_copy, force_all=True)
        for subs in list(subscribers.values()):
            for _cid, q in list(subs):
                push_message(q, {"type": "reconnect"})
    return saved


LIVE_CHECK_SECONDS = 2.0


def live_revision() -> str:
    """The revision that answers this site's address now, or "" when it can't be read."""
    url = STAGING_URL if is_staging_env() else PRODUCTION_URL
    try:
        req = urllib.request.Request(f"{url}/api/health", headers={"User-Agent": "ChillingWithChai-Live/1.0"})
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            return str(json.loads(resp.read().decode("utf-8")).get("revision") or "")
    except Exception:  # any broken answer: the watcher has to keep running
        return ""


def hand_off_rooms() -> int:
    """Let go of every room because another version is live now, and tell browsers to reconnect to it.

    The rooms are also dropped from memory. The live version changes them from here on, so a copy kept here
    would be out of date when it is saved at shutdown, or after a rollback to this version.
    """
    with state_lock:
        moving = {code: room for code, room in rooms.items() if not room.get("isPreview")}
        # Only unsaved changes: the live version may already have saved newer ones for the other rooms.
        room_snapshots.flush_dirty(moving)
        for code in moving:
            rooms.pop(code, None)
            sse_handoff_consumed.pop(code, None)
            for _cid, q in subscribers.get(code, []):
                push_message(q, {"type": "reconnect"})
    return len(moving)


def watch_live_revision() -> None:
    """After a release or a rollback, move open games from this version to the one that is live."""
    own = os.environ.get("K_REVISION") or ""
    was_live = False  # a new version is tested on its own address before it goes live
    while own:
        time.sleep(LIVE_CHECK_SECONDS)
        if is_draining or not rooms:
            continue
        live = live_revision()
        if live == own:
            was_live = True
        elif live and was_live:
            moved = hand_off_rooms()
            if moved:
                print(f"[blue-green] {live} is live now: moved {moved} room(s) to it", flush=True)


def get_lan_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("192.0.2.1", 80))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        sock.close()
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "localhost"


def get_base_url(host_header: Optional[str], forwarded_proto: Optional[str] = None) -> str:
    host = (host_header or f"localhost:{PORT}").strip()
    if host.startswith("localhost") or host.startswith("127.0.0.1"):
        return f"http://{get_lan_ip()}:{PORT}"
    proto = (forwarded_proto or "").split(",")[0].strip().lower()
    if proto not in ("http", "https"):
        proto = (
            "https"
            if not (host.startswith("192.168.") or host.startswith("10.") or host.startswith("172."))
            else "http"
        )
    return f"{proto}://{host}"


ROOM_IDLE_DROPOFF_MS = 30 * 60 * 1000
ROOM_EVICT_AGE_MS = 6 * 60 * 60 * 1000

_AUTOMATED_AGENT = re.compile(
    insights_mod.AUTOMATED_AGENT_PATTERN,
    re.I,
)


def _counts_toward_analytics(room: Dict) -> bool:
    return not (room.get("isPreview") or room.get("_testRoom"))


def _parse_utc_day(day_str: str) -> Optional[date]:
    text = str(day_str or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _init_game_session_analytics(room: Dict, today: Optional[date] = None) -> date:
    day_obj = today or datetime.now(timezone.utc).date()
    room["_gameSessionDay"] = day_obj.isoformat()
    room["_gameFunnelActivated"] = False
    room["_gameFunnelCompleted"] = False
    room["_gameFunnelReplayed"] = False
    room["_gameDropOffRecorded"] = False
    room["_gameDropOffPhase"] = ""
    room["_gameDropOffDay"] = ""
    room["_gameActivatedPlayerCount"] = 0
    room["_gameActivatedDay"] = ""
    room["_gameSessionRounds"] = 0
    return day_obj


def _classify_room_dropoff_phase(room: Dict) -> str:
    if room.get("phase") == Phases.FINISHED:
        return "finished"
    current_round = int(room.get("round") or 0)
    if current_round <= 0:
        return "lobby"
    if room.get("template") == "codenames" and current_round == 1:
        cn = room.get("codenames") or {}
        clue_turns = sum(
            1
            for entry in (cn.get("log") or [])
            if isinstance(entry, dict) and entry.get("type") == "clue"
        )
        if clue_turns >= 2:
            return "midGame"
    if current_round == 1:
        return "round1"
    return "midGame"


def _clear_room_dropoff(room: Dict) -> None:
    if not room.get("_gameDropOffRecorded"):
        return
    gid = str(room.get("gameId") or "").strip()
    prev_phase = str(room.get("_gameDropOffPhase") or "")
    target_day = _parse_utc_day(str(room.get("_gameDropOffDay") or room.get("_gameSessionDay") or ""))
    if _counts_toward_analytics(room) and gid and prev_phase:
        store.record_room_dropoff(gid, "", prev_phase=prev_phase, today=target_day)
    room["_gameDropOffRecorded"] = False
    room["_gameDropOffPhase"] = ""
    room["_gameDropOffDay"] = ""


def _maybe_record_room_dropoff(room: Dict, *, today: Optional[date] = None) -> bool:
    if not _counts_toward_analytics(room):
        return False
    gid = str(room.get("gameId") or "").strip()
    if not gid:
        return False
    session_day = _parse_utc_day(str(room.get("_gameSessionDay") or ""))
    if session_day is None and today is None:
        return False
    phase = _classify_room_dropoff_phase(room)
    prev_phase = str(room.get("_gameDropOffPhase") or "")
    if room.get("_gameDropOffRecorded"):
        if prev_phase == phase:
            return False
        target_day = _parse_utc_day(str(room.get("_gameDropOffDay") or "")) or session_day or today
        store.record_room_dropoff(gid, phase, prev_phase=prev_phase, today=target_day)
        room["_gameDropOffPhase"] = phase
        return True
    day_obj = session_day or today
    day_str = (day_obj or datetime.now(timezone.utc).date()).isoformat()
    if store.record_room_dropoff(gid, phase, today=day_obj):
        room["_gameDropOffRecorded"] = True
        room["_gameDropOffPhase"] = phase
        room["_gameDropOffDay"] = day_str
        return True
    return False


def _maybe_record_game_replay(room: Dict) -> None:
    if not _counts_toward_analytics(room):
        return
    gid = str(room.get("gameId") or "").strip()
    session_day = _parse_utc_day(str(room.get("_gameSessionDay") or ""))
    if not gid or session_day is None or room.get("_gameFunnelReplayed"):
        return
    if room.get("_gameFunnelCompleted"):
        room["_gameFunnelReplayed"] = True
        store.record_game_funnel_delta(gid, replays=1, today=session_day)


def _record_player_device(room: Dict, client_id: str, data: Dict) -> None:
    if _counts_toward_analytics(room):
        attribution = data.get("attribution") if isinstance(data.get("attribution"), dict) else room.get("attribution")
        store.record_device(client_id, attribution=attribution)


def _maybe_record_room_activated(room: Dict) -> None:
    if not _counts_toward_analytics(room):
        return
    real_players = sum(1 for p in room.get("players", []) if not p.get("isBot"))
    gid = str(room.get("gameId") or "").strip()
    in_play = int(room.get("round") or 0) >= 1

    with store.batch_save():
        if not room.get("_funnelActivated"):
            if real_players >= 2 and in_play:
                today_day = datetime.now(timezone.utc).date()
                room["_funnelActivated"] = True
                room["_funnelActivatedDay"] = today_day.isoformat()
                store.record_funnel_event(
                    "room_activated",
                    attribution=room.get("attribution"),
                    game_id=gid,
                    today=today_day,
                )
                room["_partySizePeak"] = real_players
                room["_partySizeBucket"] = store.record_party_size(real_players, today=today_day)
        else:
            prev_peak = int(room.get("_partySizePeak") or 0)
            if real_players > prev_peak and real_players >= 2:
                room["_partySizePeak"] = real_players
                prev_bucket = str(room.get("_partySizeBucket") or "")
                act_day = _parse_utc_day(str(room.get("_funnelActivatedDay") or ""))
                room["_partySizeBucket"] = store.record_party_size(
                    real_players, prev_bucket=prev_bucket, today=act_day
                )

        session_day = _parse_utc_day(str(room.get("_gameSessionDay") or ""))
        if not gid or session_day is None:
            return
        if not room.get("_gameFunnelActivated"):
            if real_players >= 2 and in_play:
                room["_gameFunnelActivated"] = True
                room["_gameActivatedDay"] = session_day.isoformat()
                room["_gameActivatedPlayerCount"] = real_players
                rounds_so_far = max(1, int(room.get("_gameSessionRounds") or int(room.get("round") or 1)))
                store.record_game_funnel_delta(
                    gid,
                    activated_rooms=1,
                    rounds_played=rounds_so_far,
                    activated_players=real_players,
                    today=session_day,
                )
        else:
            prev_game_peak = int(room.get("_gameActivatedPlayerCount") or 0)
            if real_players > prev_game_peak:
                delta = real_players - prev_game_peak
                room["_gameActivatedPlayerCount"] = real_players
                act_day = _parse_utc_day(str(room.get("_gameActivatedDay") or "")) or session_day
                store.record_game_funnel_delta(gid, activated_players=delta, today=act_day)


def _maybe_record_game_completed(room: Dict) -> None:
    if not _counts_toward_analytics(room):
        return
    if room.get("phase") != Phases.FINISHED:
        return
    gid = str(room.get("gameId") or "").strip()
    session_day = _parse_utc_day(str(room.get("_gameSessionDay") or ""))
    with store.batch_save():
        if not room.get("_funnelCompleted"):
            room["_funnelCompleted"] = True
            store.record_funnel_event(
                "game_completed",
                attribution=room.get("attribution"),
                game_id=gid,
            )
        if gid and session_day is not None and not room.get("_gameFunnelCompleted"):
            if room.get("_gameFunnelActivated"):
                room["_gameFunnelCompleted"] = True
                store.record_game_funnel_delta(gid, completed_games=1, today=session_day)
        _maybe_record_room_dropoff(room)


def room_view(room: Dict, viewer_id: str) -> Dict:
    """The room as this browser may see it. Everything sent to a browser goes through here."""
    view = serialize_room_for_client(room, viewer_id)
    if room["phase"] == Phases.FINISHED and viewer_id == room["hostId"]:
        view["nextGame"] = suggest_next_game(room)
    return hide_keys(room, view, viewer_id)


def suggest_next_game(room: Dict) -> Optional[Dict]:
    """One game the people in the room can play next, preferably one they haven't just played."""
    players = len(room.get("players") or [])
    current = str(room.get("gameId") or "")
    fits = [
        g for g in store.list_public_games()
        if g["id"] != current
        and g["template"] != "bubble-pop"
        # Don't offer a Telugu word game to a room that wasn't playing in Telugu.
        and (current.startswith("telugu-") or not g["id"].startswith("telugu-"))
        and int(g.get("minPlayers") or 2) <= players <= int(g.get("maxPlayers") or 40)
    ]
    recent = set(room.get("recentGames") or [])
    pick = next((g for g in fits if g["id"] not in recent), fits[0] if fits else None)
    return {"id": pick["id"], "title": pick["title"], "icon": pick["icon"]} if pick else None


# What still works while a game waits for more players.
ALLOWED_WHILE_WAITING = {
    "rejoin", "leave_room", "join_as_player", "rename_player", "kick_player", "add_bots",
    "update_settings", "start_game", "switch_game", "trivia_set_team", "cn_set_role", "end_game",
}


def broadcast_room(room: Dict, event: Optional[str] = None, payload: Optional[Dict] = None) -> None:
    code = room["code"]
    if not room.get("isPreview"):
        if room.get("phase") == Phases.FINISHED:
            _maybe_record_game_completed(room)
        room_snapshots.mark_dirty(code)
    subs = list(subscribers.get(code, []))
    for client_id, q in subs:
        message = {
            "type": "state",
            "room": room_view(room, client_id),
            "event": event,
            "payload": payload,
        }
        push_message(q, message)


def send_room_to_client(room: Dict, target_id: str, event: Optional[str] = None, payload: Optional[Dict] = None) -> None:
    """Push a private viewer-scoped room state update to one client only."""
    code = room["code"]
    if not room.get("isPreview"):
        room_snapshots.mark_dirty(code)
    message = {
        "type": "state",
        "room": room_view(room, target_id),
        "event": event,
        "payload": payload,
    }
    for client_id, q in list(subscribers.get(code, [])):
        if client_id == target_id:
            push_message(q, message)


def broadcast_drawing_delta(room: Dict, delta: Dict) -> None:
    """Broadcast a lightweight stroke/undo/clear delta without re-serializing the whole room."""
    code = room["code"]
    if not room.get("isPreview"):
        room_snapshots.mark_dirty(code)
    for _client_id, q in list(subscribers.get(code, [])):
        push_message(q, delta)


def _host_name(room: Dict) -> str:
    """The host's player name, or "" for a screen that only shows the room."""
    return next((p["name"] for p in room["players"] if p["id"] == room.get("hostId")), "")


def note_host_change(room: Dict, previous: str, name: str, reason: str, seconds: int = 0) -> None:
    """Remember why the room has a new host, so that players can be told."""
    if previous and room.get("hostId") and room["hostId"] != previous:
        room["_hostChange"] = {"from": previous, "name": name, "reason": reason, "seconds": seconds}


def ensure_room_host(room: Dict, leaving: str = "") -> None:
    # A player who leaves still has an open stream for a while, so it must not count.
    removed = set(room.get("_removedIds", []))
    connected_ids = {
        cid for cid, _ in subscribers.get(room["code"], [])
        if cid != leaving and (cid not in removed or _is_room_member(room, cid))
    }
    if room["hostId"] in connected_ids:
        return
    # Prefer a player: other open streams are screens that only show the room, or people who just left.
    players = [p["id"] for p in room["players"] if p["id"] in connected_ids]
    if players or connected_ids:
        prev_host = room.get("hostId")
        if prev_host and prev_host != leaving and len(prev_host) <= MAX_SSE_CLIENT_ID_LEN:
            displays = room.setdefault("_displayIds", [])
            if prev_host not in displays and len(displays) < MAX_SSE_SEEN_PER_ROOM:
                displays.append(prev_host)
        name = _host_name(room)
        room["hostId"] = players[0] if players else next(iter(connected_ids))
        if not leaving:
            host_page_closed.pop(room["code"], None)
            note_host_change(room, prev_host, name, "disconnected")


# room code -> (the host who was last heard from, when). Not saved with the room.
host_seen: Dict[str, Tuple[str, float]] = {}
host_page_closed: Dict[str, Tuple[str, float]] = {}
# A reload or quick return can reconnect before the room is handed on.
HOST_PAGE_CLOSE_GRACE_SECONDS = 5


def hear_from_host(room: Dict, client_id: str) -> None:
    player = next((p for p in room["players"] if p["id"] == client_id), None)
    if client_id == room.get("hostId"):
        host_seen[room["code"]] = (client_id, time.monotonic())
        host_page_closed.pop(room["code"], None)
    if player and not player.get("connected", True) and not player.get("left"):
        player["connected"] = True
        broadcast_room(room)


def drop_silent_host(room: Dict) -> None:
    """Hand the room on when the host's page closes or goes quiet but its stream stays open.

    A close notification can use a short grace period. Without it, honor the Admin inactivity
    setting so a brief loss of signal or a glance at another app does not transfer the room.
    """
    code = room["code"]
    host = room.get("hostId")
    closed_page = host_page_closed.get(code)
    now = time.monotonic()
    if closed_page and closed_page[0] == host:
        if now < closed_page[1]:
            return
        reason, seconds = "disconnected", 0
    else:
        host_page_closed.pop(code, None)
        seen = host_seen.get(code)
        if not seen or seen[0] != host or now - seen[1] < store.host_silent_seconds():
            return
        reason, seconds = "silent", int(now - seen[1])
    name = _host_name(room)
    ensure_room_host(room, leaving=host)
    if room["hostId"] == host:
        return
    host_page_closed.pop(code, None)
    if reason == "disconnected":
        # Retire the closed page's streams so another handoff cannot pick that host again.
        live_streams = subscribers.get(code, [])
        subscribers[code] = [(client, q) for client, q in live_streams if client != host]
        for client, q in live_streams:
            if client == host:
                push_message(q, None)
    note_host_change(room, host, name, reason, seconds)
    player = next((p for p in room["players"] if p["id"] == host), None)
    if player:
        player["connected"] = False
    else:
        # A screen that only showed the room can still come back and watch.
        displays = room.setdefault("_displayIds", [])
        if host not in displays and len(displays) < MAX_SSE_SEEN_PER_ROOM:
            displays.append(host)
    # The next host has to be heard from too.
    host_seen[room["code"]] = (room["hostId"], time.monotonic())
    broadcast_room(room)


def trigger_starshot_live_validation(room: Dict, player_id: str, force: bool = False) -> bool:
    """Spawn a non-blocking background thread to validate an unlisted Starshot answer in real time."""
    if not force and not room.get("settings", {}).get("liveValidation", True):
        return False
    if force and room.get("template") == "starshot":
        player = next((p for p in room["players"] if p["id"] == player_id), None)
        if player and player.get("answer"):
            from server.starshot_bank import normalize_starshot_text
            norm_a = normalize_starshot_text(player["answer"])
            room.setdefault("starshotLiveCache", {}).pop((player_id, norm_a), None)
            if room.get("phase") == Phases.REVEAL:
                entry = next((r for r in room.get("starshotResults", []) if r["playerId"] == player_id), None)
                if entry:
                    entry["validating"] = True
                    entry["overridden"] = False
                    entry["validationReason"] = "Verifying accuracy in real time…"
    job = starshot_needs_live_validation(room, player_id, force=force)
    if not job:
        return False
    code = room["code"]
    round_num = job["round"]
    prompt_copy = dict(job["prompt"])
    prompt_id = str(prompt_copy.get("id") or "")
    raw_ans = job["rawAnswer"]

    def _worker() -> None:
        if not _live_validator_sem.acquire(blocking=False):
            return
        try:
            verdict = validate_new_answer_realtime(prompt_copy, raw_ans)
        finally:
            _live_validator_sem.release()
        should_broadcast = False
        target_room = None
        with state_lock:
            target_room = rooms.get(code)
            if target_room:
                should_broadcast = apply_starshot_live_verdict(
                    target_room, round_num, prompt_id, player_id, raw_ans, verdict
                )
        if should_broadcast and target_room:
            broadcast_room(target_room, event="starshot_validated")

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return True


def trigger_pending_starshot_validations(room: Dict) -> None:
    """Ensure every player with a pending unlisted answer in Reveal has a live validator running."""
    if room.get("template") != "starshot":
        return
    for r in room.get("starshotResults") or []:
        if r.get("validating"):
            trigger_starshot_live_validation(room, r["playerId"])


def _expire_room_timer(room: Dict, now_ms: int) -> Optional[str]:
    if hold_the_clock.is_hold_the_clock(room) and room["phase"] == Phases.WRITING:
        hold_the_clock.cap_expired_holds(room, now_ms)
        if hold_the_clock.should_auto_resolve(room, now_ms):
            enter_reveal(room)
            return "reveal"
    if not (room.get("roundEndsAt") and now_ms >= room["roundEndsAt"]):
        return None
    if room["phase"] == Phases.WRITING:
        enter_reveal(room)
        trigger_pending_starshot_validations(room)
        auto_play_bots_for_phase(room)
        if room["phase"] == Phases.FINISHED:
            return "game_finished"
        return "voting_started" if room["phase"] == Phases.VOTING else "reveal"
    if room["phase"] == Phases.VOTING:
        finalize_round_scores(room)
        if room.get("template") == "imposter":
            return (
                "game_finished"
                if room["phase"] == Phases.FINISHED
                else ("reveal" if room["phase"] == Phases.REVEAL else "imp_vote")
            )
        return "game_finished" if room["phase"] == Phases.FINISHED else "scored"
    return None


def cleanup_idle_rooms(now_ms: Optional[int] = None) -> int:
    """Record drop-off phases for idle rooms and evict stale rooms & snapshots."""
    now = int(time.time() * 1000) if now_ms is None else int(now_ms)
    evicted = 0
    evicted_codes: List[str] = []
    with state_lock:
        with store.batch_save():
            for code in list(rooms.keys()):
                room = rooms.get(code)
                if not room or subscribers.get(code):
                    continue
                idle_ms = now - int(room.get("updatedAt") or room.get("createdAt") or now)
                if idle_ms > ROOM_EVICT_AGE_MS:
                    _maybe_record_room_dropoff(room)
                    rooms.pop(code, None)
                    subscribers.pop(code, None)
                    host_seen.pop(code, None)
                    host_page_closed.pop(code, None)
                    room_snapshots.mark_deleted(code)
                    evicted_codes.append(code)
                    evicted += 1
                elif idle_ms > ROOM_IDLE_DROPOFF_MS:
                    if _maybe_record_room_dropoff(room):
                        room_snapshots.mark_dirty(code)
        active_codes = set(rooms.keys())
    for code in evicted_codes:
        room_snapshots.delete_room(code)
    # Read snapshot files on disk outside both state_lock and store.lock.
    expired_candidates = room_snapshots.find_expired_files(now_ms=now, skip_codes=active_codes)
    if expired_candidates:
        with state_lock:
            claimed_expired: List[Dict] = []
            for code, raw, mtime_ns in expired_candidates:
                if code in rooms:
                    continue
                if room_snapshots.claim_expired_file(code, expected_mtime_ns=mtime_ns):
                    claimed_expired.append(raw)
            if claimed_expired:
                with store.batch_save():
                    for raw in claimed_expired:
                        _maybe_record_room_dropoff(raw)
    return evicted


def background_ticker() -> None:
    last_cleanup = time.time()
    last_rank_check = time.time()
    last_snapshot_flush = time.time()
    while True:
        time.sleep(0.3)
        now_ms = int(time.time() * 1000)
        to_broadcast = []
        run_cleanup = False
        with state_lock:
            for room in list(rooms.values()):
                ev = _expire_room_timer(room, now_ms)
                if ev:
                    to_broadcast.append((room, ev))

            if time.time() - last_cleanup > 600:
                last_cleanup = time.time()
                run_cleanup = True

            if time.time() - last_snapshot_flush >= 2.0:
                last_snapshot_flush = time.time()
                snapshot_copy = dict(rooms)
            else:
                snapshot_copy = None

        if run_cleanup:
            try:
                cleanup_idle_rooms(now_ms=now_ms)
            except OSError as exc:
                print(f"[cleanup] idle room cleanup failed: {exc}", file=sys.stderr, flush=True)

        if snapshot_copy is not None:
            try:
                room_snapshots.flush_dirty(snapshot_copy)
            except Exception:
                pass

        if time.time() - last_rank_check > 60:
            last_rank_check = time.time()
            try:
                store.refresh_daily_ranking_if_needed()
            except Exception:
                pass

        for room, ev in to_broadcast:
            broadcast_room(room, event=ev)


def handle_action(
    data: Dict, user: Optional[Dict] = None, count_place: Optional[Callable[..., None]] = None
) -> Tuple[int, Dict]:
    action_type = str(data.get("type") or "").strip()
    client_id = str(data.get("clientId") or "").strip() or f"c-{secrets.token_hex(16)}"
    code = str(data.get("code") or "").upper().strip()

    with state_lock:
        if action_type == "host_alive":
            room = rooms.get(code)
            if room and _is_room_member(room, client_id):
                hear_from_host(room, client_id)
            return 200, {"type": "ok"}

        if action_type == "host_page_closed":
            room = rooms.get(code)
            if room and room.get("hostId") == client_id:
                closed_page = host_page_closed.get(code)
                if not closed_page or closed_page[0] != client_id:
                    host_page_closed[code] = (client_id, time.monotonic() + HOST_PAGE_CLOSE_GRACE_SECONDS)
                    # Another tab can share the host's ID. Ask its page to answer before handing off.
                    for subscriber, stream in subscribers.get(code, []):
                        if subscriber == client_id:
                            push_message(stream, {"type": "host_presence_check"})
            return 200, {"type": "ok"}

        if action_type == "create_room":
            if len(rooms) >= MAX_ROOMS:
                return 503, {"type": "error", "message": "Arcade is at room capacity right now. Please try again shortly."}
            game_id = str(data.get("gameId") or "great-minds").strip()
            game_record = store.get_game(game_id)
            game_config = None
            if game_record:
                if not game_record.get("published"):
                    return 404, {"type": "error", "message": "Game is not published."}
                game_config = game_record["live"]

            new_code = generate_room_code(set(rooms.keys()))
            room = create_room(new_code, client_id, game_config=game_config)
            theme_pack = data.get("themePack")
            if isinstance(theme_pack, str):
                set_theme_pack(room, theme_pack)
            room["_testRoom"] = data.get("testRoom") is True
            room["attribution"] = store.normalize_attribution(data.get("attribution"))
            room["_funnelActivated"] = False
            room["_funnelCompleted"] = False
            room["_funnelActivatedDay"] = ""
            room["_partySizePeak"] = 0
            room["_partySizeBucket"] = ""
            session_day = _init_game_session_analytics(room)
            rooms[new_code] = room
            joined_host = bool(data.get("joinAsPlayer") and data.get("name"))
            if _counts_toward_analytics(room):
                actual_game_id = str(room.get("gameId") or game_id).strip()
                with store.batch_save():
                    if game_record:
                        store.record_game_activity(game_id, rooms=1, players=1 if joined_host else 0)
                    if actual_game_id:
                        store.record_game_funnel_delta(actual_game_id, rooms_created=1, today=session_day)
                    store.record_funnel_event(
                        "room_created",
                        attribution=room["attribution"],
                        game_id=game_id,
                        host_id=client_id,
                    )
                    new_today = store.record_device(client_id, attribution=room["attribution"])
                    if count_place:
                        count_place(rooms=1, devices=int(new_today))
            if joined_host:
                add_or_reconnect_player(room, client_id, data.get("name", ""))
            room_snapshots.mark_dirty(new_code)
            return 200, {
                "type": "joined",
                "code": new_code,
                "clientId": client_id,
                "role": "host",
                "room": room_view(room, client_id),
            }

        if action_type == "join_room":
            clean_code = "".join(ch for ch in code if ch.isalnum())[:6]
            room = get_or_restore_room(clean_code)
            if not room:
                return 404, {
                    "type": "error",
                    "message": f'Room "{clean_code or "????"}" not found. Check the 4-letter code on the TV screen.',
                }
            if data.get("asDisplay"):
                if len(client_id) <= MAX_SSE_CLIENT_ID_LEN:
                    displays = room.setdefault("_displayIds", [])
                    if client_id not in displays and len(displays) < MAX_SSE_PER_ROOM:
                        displays.append(client_id)
                ensure_room_host(room)
                resp = {
                    "type": "joined",
                    "code": clean_code,
                    "clientId": client_id,
                    "role": "display",
                    "room": room_view(room, client_id),
                }
                broadcast_room(room)
                return 200, resp

            raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
            max_players = max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max)))
            already_in = any(p["id"] == client_id for p in room["players"])
            if not already_in and len(room["players"]) >= max_players:
                return 409, {"type": "error", "message": f"This room is full ({max_players} players max)."}
            player = add_or_reconnect_player(room, client_id, data.get("name", ""))
            if not already_in:
                with store.batch_save():
                    if _counts_toward_analytics(room) and room.get("gameId"):
                        store.record_game_activity(room["gameId"], players=1)
                    _record_player_device(room, client_id, data)
                    update_waiting(room)
                    _maybe_record_room_activated(room)
            else:
                update_waiting(room)
                _maybe_record_room_activated(room)
            broadcast_room(room, event="player_joined", payload={"name": player["name"]})
            return 200, {
                "type": "joined",
                "code": clean_code,
                "clientId": client_id,
                "role": "player",
                "room": room_view(room, client_id),
            }

        room = get_or_restore_room(code)
        if not room:
            if action_type == "rejoin":
                return 200, {"type": "session_expired"}
            return 404, {"type": "error", "message": "Room not found or expired."}

        data = keys_from_ids(room, data)

        if room.get("waitingForPlayers") and action_type not in ALLOWED_WHILE_WAITING:
            message = f"Waiting for more players to join. This game needs at least {required_players(room)} players."
            return 400, {"type": "error", "message": message}

        if action_type == "rejoin":
            if not _is_room_member(room, client_id):
                return 200, {"type": "session_expired", "reason": "not_in_room"}
            if client_id == room.get("hostId"):
                host_page_closed.pop(code, None)
            player = next((p for p in room["players"] if p["id"] == client_id), None)
            if player:
                player["connected"] = True
                player.pop("left", None)
                if hold_the_clock.is_hold_the_clock(room) and room["phase"] == Phases.WRITING:
                    now_rj = int(time.time() * 1000)
                    hold_the_clock.stop_active_hold(room, client_id, now_rj)
                    if hold_the_clock.should_auto_resolve(room, now_rj):
                        enter_reveal(room)
                broadcast_room(room)
            return 200, {"type": "state", "room": room_view(room, client_id)}

        if action_type == "leave_room":
            was_host = client_id == room["hostId"]
            host_name = _host_name(room)
            displays = room.get("_displayIds")
            if isinstance(displays, list) and client_id in displays:
                displays[:] = [cid for cid in displays if cid != client_id]
            if not leave_finished_game(room, client_id):
                remove_player(room, client_id)
            update_waiting(room)
            if was_host:
                # The host may say who is next. If that player is gone by now, one is picked.
                chosen = str(data.get("playerId") or "")
                if chosen != client_id and any(
                    p["id"] == chosen and p.get("connected", True) and not p.get("left") for p in room["players"]
                ):
                    room["hostId"] = chosen
                ensure_room_host(room, leaving=client_id)
                if room.get("hostId") == client_id:
                    active_players = [p["id"] for p in room["players"] if not p.get("left")]
                    room["hostId"] = active_players[0] if active_players else (displays[0] if displays else "")
                note_host_change(room, client_id, host_name, "left")
            room_code = room.get("code") or code
            if not room["players"] and not subscribers.get(room_code):
                _maybe_record_room_dropoff(room)
                if _counts_toward_analytics(room):
                    room_snapshots.note_closed(room, int(time.time() * 1000) - ADMIN_RECENT_ROOMS_MS)
                rooms.pop(room_code, None)
                subscribers.pop(room_code, None)
                host_seen.pop(room_code, None)
                host_page_closed.pop(room_code, None)
                room_snapshots.delete_room(room_code)
            else:
                broadcast_room(room)
            return 200, {"type": "left"}

        if action_type == "update_settings":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can change settings."}
            target = data.get("targetScore")
            if isinstance(target, int) and 3 <= target <= 1000:
                room["settings"]["targetScore"] = target
            if (
                keep_one.is_keep_one(room)
                and room["phase"] == Phases.LOBBY
                and data.get("roundCount") in keep_one.ROUND_CHOICES
            ):
                room["settings"]["roundCount"] = int(data["roundCount"])
            if (
                most_likely.is_most_likely(room)
                and room["phase"] == Phases.LOBBY
                and data.get("roundCount") in most_likely.ROUND_CHOICES
            ):
                room["settings"]["roundCount"] = int(data["roundCount"])
            if (
                tipping_point.is_tipping_point(room)
                and room["phase"] == Phases.LOBBY
                and not isinstance(data.get("roundCount"), bool)
                and data.get("roundCount") in tipping_point.ROUND_CHOICES
            ):
                room["settings"]["roundCount"] = int(data["roundCount"])
            if (
                two_thirds.is_two_thirds(room)
                and room["phase"] == Phases.LOBBY
                and data.get("roundCount") in two_thirds.ROUND_CHOICES
            ):
                room["settings"]["roundCount"] = int(data["roundCount"])
            timer = data.get("timerSeconds")
            timer_provided = isinstance(timer, int) and not isinstance(timer, bool) and (
                timer in hold_the_clock.TIMER_CHOICES
                if hold_the_clock.is_hold_the_clock(room)
                else timer in (0, 15, 20, 25, 30, 45, 60, 90)
            )
            if timer_provided:
                room["settings"]["timerSeconds"] = timer
            if isinstance(data.get("liveValidation"), bool):
                room["settings"]["liveValidation"] = data["liveValidation"]
            play_mode = data.get("playMode")
            team_count = data.get("teamCount")
            rounds_per_team = data.get("roundsPerTeam")
            if room.get("template") == "trivia" and room.get("phase") == Phases.LOBBY and (
                play_mode in ("solo", "team")
                or (isinstance(team_count, int) and 2 <= team_count <= 4)
                or (isinstance(rounds_per_team, int) and 1 <= rounds_per_team <= 5)
            ):
                trivia_update_mode(
                    room,
                    play_mode=play_mode if play_mode in ("solo", "team") else None,
                    team_count=team_count if isinstance(team_count, int) else None,
                    rounds_per_team=rounds_per_team if isinstance(rounds_per_team, int) else None,
                    timer_provided=timer_provided,
                )
            if mind_dial.is_mind_dial(room) and room["phase"] == Phases.LOBBY:
                mind_dial_set_mode(room, str(play_mode or ""))
                if data.get("roundCount") in mind_dial.ROUND_CHOICES:
                    room["settings"]["roundCount"] = int(data["roundCount"])
            if hidden_artist.is_hidden_artist(room) and room["phase"] == Phases.LOBBY:
                if data.get("turnsPerPlayer") in hidden_artist.TURNS_CHOICES and not isinstance(data.get("turnsPerPlayer"), bool):
                    room["settings"]["turnsPerPlayer"] = int(data["turnsPerPlayer"])
                    room["settings"]["roundCount"] = 0
                elif data.get("roundCount") in hidden_artist.ROUND_CHOICES and not isinstance(data.get("roundCount"), bool):
                    room["settings"]["roundCount"] = int(data["roundCount"])
                if data.get("difficulty") in hidden_artist.DIFFICULTY_CHOICES:
                    room["settings"]["difficulty"] = str(data["difficulty"])
                if isinstance(data.get("acceptCloseAnswers"), bool):
                    room["settings"]["acceptCloseAnswers"] = data["acceptCloseAnswers"]
            if hold_the_clock.is_hold_the_clock(room) and room["phase"] == Phases.LOBBY:
                if data.get("roundCount") in hold_the_clock.ROUND_CHOICES and not isinstance(data.get("roundCount"), bool):
                    room["settings"]["roundCount"] = int(data["roundCount"])
                if data.get("timeBankSeconds") in hold_the_clock.TIME_BANK_CHOICES and not isinstance(data.get("timeBankSeconds"), bool):
                    room["settings"]["timeBankSeconds"] = int(data["timeBankSeconds"])
            melody_language = data.get("melodyLanguage")
            if isinstance(melody_language, str):
                set_melody_language(room, melody_language)
            theme_pack = data.get("themePack")
            if isinstance(theme_pack, str):
                set_theme_pack(room, theme_pack)
            custom = data.get("customPrompts")
            if isinstance(custom, list):
                room["settings"]["customPrompts"] = [
                    str(s or "").strip() for s in custom if str(s or "").strip()
                ][:50]
                if room["phase"] == Phases.LOBBY and room.get("template") == "blank-slate":
                    room["deck"] = build_room_deck(room)
                    room["deckIndex"] = 0
            room["updatedAt"] = int(time.time() * 1000)
            broadcast_room(room)
            return 200, {"ok": True, "room": room_view(room, client_id)}

        if action_type == "join_as_player":
            raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
            max_players = max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max)))
            already_in = any(p["id"] == client_id for p in room["players"])
            if not already_in and len(room["players"]) >= max_players:
                return 409, {"type": "error", "message": f"This room is full ({max_players} players max)."}
            player = add_or_reconnect_player(room, client_id, data.get("name", ""))
            if not already_in:
                with store.batch_save():
                    if _counts_toward_analytics(room) and room.get("gameId"):
                        store.record_game_activity(room["gameId"], players=1)
                    _record_player_device(room, client_id, data)
                    update_waiting(room)
                    _maybe_record_room_activated(room)
            else:
                update_waiting(room)
                _maybe_record_room_activated(room)
            broadcast_room(room, event="player_joined", payload={"name": player["name"]})
            return 200, {"ok": True, "room": room_view(room, client_id)}

        if action_type == "rename_player":
            player = rename_player(room, client_id, data.get("name", ""))
            if not player:
                return 400, {"type": "error", "message": "Enter a valid name."}
            broadcast_room(room, event="player_renamed", payload={"name": player["name"]})
            return 200, {"ok": True, "room": room_view(room, client_id)}

        if action_type == "kick_player":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can remove players."}
            removed_id = str(data.get("playerId") or "")
            remove_player(room, removed_id)
            update_waiting(room)
            if removed_id != room["hostId"]:
                displays = room.get("_displayIds")
                if isinstance(displays, list) and removed_id in displays:
                    displays.remove(removed_id)
            if removed_id and removed_id != room["hostId"]:
                # Their stream stays open, so they get updates if they join again. Remember not to make them host.
                room["_removedIds"] = (room.get("_removedIds", []) + [removed_id])[-MAX_SSE_SEEN_PER_ROOM:]
            broadcast_room(room)
            return 200, {"ok": True}

        if action_type == "add_bots":
            if not (room.get("isPreview") or is_staging_env()):
                return 403, {"type": "error", "message": "Simulated players are only available in Staging."}
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can add simulated players."}
            raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
            max_players = max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max)))
            remaining_slots = max_players - len(room["players"])
            if remaining_slots <= 0:
                return 409, {"type": "error", "message": f"This room is full ({max_players} players max)."}
            try:
                requested = int(data.get("count") or 2)
            except (TypeError, ValueError):
                requested = 2
            requested = max(1, min(10, requested))
            added = add_bot_players(room, count=min(requested, remaining_slots), max_players=max_players)
            update_waiting(room)
            if room["phase"] in (Phases.WRITING, Phases.VOTING):
                auto_play_bots_for_phase(room)
            broadcast_room(room, event="player_joined", payload={"name": f"{len(added)} bot(s)"})
            return 200, {"ok": True, "addedCount": len(added), "room": room_view(room, client_id)}

        if action_type in ("start_game", "next_round"):
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can start the game."}
            if (room.get("template") == cube_count.TEMPLATE and action_type == "next_round"
                    and room["phase"] != Phases.SCORED):
                return 409, {"type": "error", "message": "Finish this round first."}
            if room.get("template") == "codenames":
                ok_start, start_err = codenames_validate_start(room)
                if not ok_start:
                    return 400, {"type": "error", "message": start_err}
            elif room.get("template") == "imposter":
                ok_start, start_err = imposter_validate_start(room)
                if not ok_start:
                    return 400, {"type": "error", "message": start_err}
            else:
                missing = required_players(room) - len(room["players"])
                if missing > 0 and (room.get("isPreview") or is_staging_env()):
                    add_bot_players(room, count=missing)
                elif missing > 0 and (action_type == "start_game" or not room["players"]):
                    # A game that lost players may go on with those who stayed.
                    needed = required_players(room)
                    return 400, {
                        "type": "error",
                        "message": f"Need at least {needed} player{'' if needed == 1 else 's'} to start.",
                    }
                problem = mind_dial.start_problem(room) if action_type == "start_game" else ""
                if problem:
                    return 400, {"type": "error", "message": problem}
            if action_type == "start_game" and room["phase"] != Phases.LOBBY:
                with store.batch_save():
                    if _counts_toward_analytics(room) and (room.get("_funnelCompleted") or int(room.get("round") or 0) >= 1):
                        store.record_funnel_event(
                            "replay",
                            attribution=room.get("attribution"),
                            game_id=str(room.get("gameId") or ""),
                        )
                    _maybe_record_game_replay(room)
                    _clear_room_dropoff(room)
                room["_funnelCompleted"] = False
                reset_game(room)
            start_round(room)
            room["_gameSessionRounds"] = int(room.get("_gameSessionRounds") or 0) + 1
            with store.batch_save():
                if _counts_toward_analytics(room) and room.get("gameId"):
                    store.record_game_activity(room["gameId"], rounds=1)
                    if room.get("_gameFunnelActivated"):
                        act_day = _parse_utc_day(str(room.get("_gameActivatedDay") or room.get("_gameSessionDay") or ""))
                        if act_day is not None:
                            store.record_game_funnel_delta(room["gameId"], rounds_played=1, today=act_day)
                _maybe_record_room_activated(room)
            auto_play_bots_for_phase(room)
            broadcast_room(room, event="round_started")
            return 200, {"ok": True}

        # One place for every game. In Mind Dial the clue giver may also change their card.
        if action_type in ("skip_prompt", "reveal_now", "md_pass_clue") and client_id != room["hostId"]:
            if not (action_type == "skip_prompt" and mind_dial.is_mind_dial(room) and mind_dial.may_change_card(room, client_id)):
                return 403, {"type": "error", "message": "Only the host can do that."}

        if hidden_artist.is_hidden_artist(room) and action_type in ("skip_prompt", "reveal_now", "ha_pass_artist"):
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can do that."}

        if hold_the_clock.is_hold_the_clock(room) and action_type in ("skip_prompt", "reveal_now"):
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can do that."}

        if action_type == "ha_pass_artist":
            if hidden_artist.is_hidden_artist(room) and room["phase"] == Phases.WRITING and hidden_artist.pass_artist(room):
                auto_play_bots_for_phase(room)
                broadcast_room(room, event="prompt_skipped")
            return 200, {"ok": True}

        if action_type == "ha_count_guess":
            if not hidden_artist.is_hidden_artist(room) or client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can count a guess."}
            player_id = data.get("playerId")
            guess_seq = data.get("guessSeq")
            round_number = data.get("round")
            if not (
                isinstance(player_id, str)
                and type(guess_seq) is int
                and type(round_number) is int
            ):
                return 400, {"type": "error", "message": "Choose a guess to count."}
            if hidden_artist.count_guess(room, player_id, guess_seq, round_number):
                broadcast_room(room, event="scored")
            return 200, {"ok": True}

        if action_type == "ha_pick_word":
            if not hidden_artist.is_hidden_artist(room) or not hidden_artist.is_artist(room, client_id):
                return 403, {"type": "error", "message": "Only the artist can pick the word."}
            try:
                raw_idx = data.get("index")
                if isinstance(raw_idx, bool) or raw_idx is None:
                    raise ValueError("invalid index")
                if isinstance(raw_idx, int):
                    idx = raw_idx
                elif isinstance(raw_idx, str):
                    idx = int(raw_idx.strip())
                else:
                    raise ValueError("invalid index")
            except (TypeError, ValueError, OverflowError):
                return 400, {"type": "error", "message": "Choose one of the three words."}
            if not hidden_artist.pick_word(room, client_id, idx):
                return 400, {"type": "error", "message": "Choose one of the three words."}
            auto_play_bots_for_phase(room)
            if all_active_players_locked(room):
                enter_reveal(room)
                broadcast_room(room, event="reveal")
            else:
                broadcast_room(room, event="ha_word_picked")
            return 200, {"ok": True}

        if action_type == "ha_stroke":
            if not hidden_artist.is_hidden_artist(room) or not hidden_artist.is_artist(room, client_id):
                return 403, {"type": "error", "message": "Only the artist can draw."}
            delta = hidden_artist.add_stroke(
                room,
                client_id,
                data.get("strokeId"),
                data.get("color"),
                data.get("size"),
                data.get("pts"),
            )
            limit_status = hidden_artist.drawing_limit_status(room.get("hiddenArtist") or {})
            if delta:
                broadcast_drawing_delta(room, delta)
                resp = {"ok": True, "strokeSeq": delta["seq"], **limit_status}
                if limit_status["limitReached"]:
                    resp["message"] = (
                        "Stroke limit reached — tap Undo or Clear to keep drawing."
                        if limit_status["limitReason"] == "strokes"
                        else "Drawing limit reached — tap Undo or Clear to keep drawing."
                    )
                return 200, resp
            resp = {"ok": False, **limit_status}
            if limit_status["limitReached"]:
                resp["message"] = (
                    "Stroke limit reached — tap Undo or Clear to keep drawing."
                    if limit_status["limitReason"] == "strokes"
                    else "Drawing limit reached — tap Undo or Clear to keep drawing."
                )
            return 200, resp

        if action_type == "ha_undo":
            if not hidden_artist.is_hidden_artist(room) or not hidden_artist.is_artist(room, client_id):
                return 403, {"type": "error", "message": "Only the artist can undo."}
            delta = hidden_artist.undo_stroke(room, client_id)
            if delta:
                broadcast_drawing_delta(room, delta)
            return 200, {"ok": True, **hidden_artist.drawing_limit_status(room.get("hiddenArtist") or {})}

        if action_type == "ha_clear":
            if not hidden_artist.is_hidden_artist(room) or (
                not hidden_artist.is_artist(room, client_id) and client_id != room["hostId"]
            ):
                return 403, {"type": "error", "message": "Only the artist or host can clear the drawing."}
            delta = hidden_artist.clear_drawing(room, client_id)
            if delta:
                broadcast_drawing_delta(room, delta)
            return 200, {"ok": True, **hidden_artist.drawing_limit_status(room.get("hiddenArtist") or {})}

        if action_type == "md_pass_clue":
            if mind_dial.is_mind_dial(room) and room["phase"] == Phases.WRITING and mind_dial.pass_clue(room):
                room["updatedAt"] = int(time.time() * 1000)
                auto_play_bots_for_phase(room)
                broadcast_room(room, event="prompt_skipped")
            return 200, {"ok": True}

        if action_type == "md_give_clue":
            if not mind_dial.is_mind_dial(room) or not mind_dial.is_clue_giver(room, client_id):
                return 403, {"type": "error", "message": "Only the clue giver can give the clue."}
            problem = mind_dial_give_clue(room, client_id, data.get("clue", ""))
            if problem:
                return 400, {"type": "error", "message": problem}
            auto_play_bots_for_phase(room)
            if all_active_players_locked(room):
                enter_reveal(room)
            broadcast_room(room, event="reveal" if room["phase"] != Phases.WRITING else "answer_locked")
            return 200, {"ok": True}

        if action_type == "md_set_dial":
            # Kept without telling the others, so that a dial that was never locked still counts.
            player = next((p for p in room["players"] if p["id"] == client_id), None)
            if player and mind_dial.is_mind_dial(room) and room["phase"] == Phases.WRITING:
                was_locked = player["locked"]
                if (not was_locked or data.get("unlock") is True) and mind_dial.set_dial(
                    room, player, data.get("value"), lock=False
                ):
                    room["updatedAt"] = int(time.time() * 1000)
                    if was_locked:
                        broadcast_room(room)
            return 200, {"ok": True}

        if action_type == "htc_hold_start":
            if not hold_the_clock.is_hold_the_clock(room) or room["phase"] != Phases.WRITING:
                return 400, {"type": "error", "message": "Bidding is not open right now."}
            now_ms = int(time.time() * 1000)
            ok, err = hold_the_clock.start_hold(room, client_id, now_ms=now_ms)
            if err == "round_expired":
                enter_reveal(room)
                broadcast_room(room, event="reveal")
                return 200, {"ok": False, "resolved": True}
            if not ok:
                return 400, {"type": "error", "message": err}
            # Send only to the holding player so SSE never leaks hold timing to TV or others.
            send_room_to_client(room, client_id, event="htc_hold")
            return 200, {
                "ok": True,
                "myState": hold_the_clock.serialize_my_state(room, client_id, now_ms=now_ms),
                "serverTime": now_ms,
            }

        if action_type == "htc_hold_end":
            if not hold_the_clock.is_hold_the_clock(room) or room["phase"] != Phases.WRITING:
                return 200, {"ok": True, "resolved": True}
            now_ms = int(time.time() * 1000)
            hold_the_clock.end_hold(room, client_id, now_ms=now_ms)
            hold_the_clock.cap_expired_holds(room, now_ms)
            if hold_the_clock.should_auto_resolve(room, now_ms):
                enter_reveal(room)
                broadcast_room(room, event="reveal")
                return 200, {"ok": True, "resolved": True}
            send_room_to_client(room, client_id, event="htc_hold")
            return 200, {
                "ok": True,
                "resolved": False,
                "myState": hold_the_clock.serialize_my_state(room, client_id, now_ms=now_ms),
                "serverTime": now_ms,
            }

        if action_type == "skip_prompt":
            if room.get("template") == cube_count.TEMPLATE:
                return 409, {"type": "error", "message": "Reveal the current stack to move on."}
            if skip_prompt(room):
                auto_play_bots_for_phase(room)
                broadcast_room(room, event="prompt_skipped")
            return 200, {"ok": True}

        if action_type == "submit_answer":
            if hidden_artist.is_hidden_artist(room):
                player = next((p for p in room["players"] if p["id"] == client_id), None)
                if player:
                    ok, outcome, is_public = hidden_artist.submit_guess(room, player, data.get("answer", ""))
                    if ok:
                        if all_active_players_locked(room):
                            enter_reveal(room)
                            broadcast_room(room, event="reveal")
                        elif is_public:
                            broadcast_room(room, event="ha_solved" if outcome == "correct" else "ha_guess")
                        else:
                            # Keep "almost" (and unsafe guesses) strictly private to this guesser.
                            send_room_to_client(room, client_id, event="ha_feedback")
                        # No room in this reply: it can arrive after a newer live update (the reveal)
                        # and put this phone back on the drawing screen.
                        return 200, {"ok": True, "outcome": outcome}
                return 200, {"ok": False}
            is_cube_count = room.get("template") == cube_count.TEMPLATE
            if is_cube_count and data.get("round") != room["round"]:
                return 409, {"type": "error", "message": "This stack has changed."}
            if submit_answer(room, client_id, data.get("answer", "")):
                if all_active_players_locked(room):
                    enter_reveal(room)
                    trigger_pending_starshot_validations(room)
                    auto_play_bots_for_phase(room)
                    broadcast_room(
                        room,
                        event="voting_started" if room["phase"] == Phases.VOTING else "reveal",
                    )
                else:
                    # Speculatively validate any unlisted Starshot answer while other players are still thinking!
                    if room.get("template") == "starshot":
                        trigger_starshot_live_validation(room, client_id)
                    broadcast_room(room, event="answer_locked")
            elif is_cube_count:
                return 400, {"type": "error", "message": "A guess must be 1 to 125 and can only be locked once."}
            return 200, {"ok": True}

        if action_type == "submit_vote":
            if submit_vote(room, client_id, str(data.get("entryId") or "")):
                if all_voters_done(room):
                    finalize_round_scores(room)
                    broadcast_room(
                        room,
                        event="game_finished" if room["phase"] == Phases.FINISHED else "scored",
                    )
                else:
                    broadcast_room(room, event="answer_locked")
            return 200, {"ok": True}

        if action_type == "unlock_answer":
            if unlock_answer(room, client_id):
                broadcast_room(room)
            return 200, {"ok": True}

        if action_type == "bubble_pop":
            if bubble_pop(room, client_id, int(data.get("bonus") or 0)):
                ev = "game_finished" if room["phase"] == Phases.FINISHED else "bubble_popped"
                broadcast_room(room, event=ev)
            return 200, {"ok": True}

        if action_type == "bubble_burst":
            if bubble_burst(room, client_id):
                ev = "game_finished" if room["phase"] == Phases.FINISHED else "bubble_burst"
                broadcast_room(room, event=ev)
            return 200, {"ok": True}

        if action_type == "trivia_set_team":
            target_id = str(data.get("playerId") or client_id).strip()
            if target_id != client_id and client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can move other players between teams."}
            if trivia_set_team(room, target_id, data.get("team", "")):
                broadcast_room(room, event="team_updated")
            return 200, {"ok": True}

        if action_type == "trivia_set_scribe":
            target_id = str(data.get("playerId") or client_id).strip()
            target_player = next((p for p in room["players"] if p["id"] == target_id), None)
            viewer_player = next((p for p in room["players"] if p["id"] == client_id), None)
            same_team = bool(target_player and viewer_player and target_player.get("team") == viewer_player.get("team"))
            if target_id != client_id and client_id != room["hostId"] and not same_team:
                return 403, {"type": "error", "message": "Only the host or a teammate can assign the Scribe."}
            if trivia_set_scribe(room, target_id):
                broadcast_room(room, event="team_updated")
            return 200, {"ok": True}

        if action_type == "trivia_randomize_teams":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can shuffle teams."}
            if trivia_randomize_teams(room):
                broadcast_room(room, event="team_updated")
            return 200, {"ok": True}

        if action_type == "cn_set_role":
            target_id = str(data.get("playerId") or client_id).strip()
            if target_id != client_id and client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can assign other players' roles."}
            playing = room["phase"] not in (Phases.LOBBY, Phases.FINISHED) and not room.get("isPreview")
            if playing and client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can change roles during a game."}
            if codenames_assign_role(room, target_id, data.get("team", ""), data.get("cnRole", "operative")):
                broadcast_room(room, event="cn_updated")
            return 200, {"ok": True}

        if action_type == "cn_randomize_teams":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can shuffle teams."}
            if codenames_randomize_teams(room):
                broadcast_room(room, event="cn_updated")
            return 200, {"ok": True}

        if action_type == "cn_give_clue":
            if codenames_give_clue(room, client_id, data.get("word", ""), data.get("count", 1)):
                broadcast_room(room, event="cn_clue")
                return 200, {"ok": True}
            return 400, {"type": "error", "message": "Wait for your team's clue turn and enter a one-word clue."}

        if action_type == "cn_guess":
            try:
                card_idx = int(data.get("index"))
            except (TypeError, ValueError):
                return 400, {"type": "error", "message": "Invalid card index."}
            role = codenames_guess_card(room, client_id, card_idx)
            if role:
                ev = "game_finished" if room["phase"] == Phases.FINISHED else ("cn_assassin" if role == "assassin" else "cn_guess")
                broadcast_room(room, event=ev, payload={"role": role})
                return 200, {"ok": True, "role": role}
            return 400, {"type": "error", "message": "Wait for your team's guessing turn or pick an unrevealed card."}

        if action_type == "cn_end_turn":
            if codenames_end_turn(room, client_id):
                broadcast_room(room, event="cn_end_turn")
            return 200, {"ok": True}

        if action_type == "cn_request_hint":
            hints = codenames_request_hint(room, client_id)
            if hints is not None:
                if hints:
                    broadcast_room(room, event="cn_hint")
                    return 200, {"ok": True, "hints": hints}
                return 200, {
                    "ok": True,
                    "hints": [],
                    "noHints": True,
                    "message": "No safe clue hints found for the remaining words — your hint charge wasn't used.",
                }
            return 400, {"type": "error", "message": "Hints are limited to 2 per game on your Spymaster clue turn."}

        if action_type == "imp_update_settings":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can change Imposter Word settings."}
            voting_timer_arg = data.get("votingTimerSeconds")
            if voting_timer_arg is not None:
                if isinstance(voting_timer_arg, bool) or not isinstance(voting_timer_arg, int) or voting_timer_arg < 30 or voting_timer_arg > 180:
                    return 400, {"type": "error", "message": "Voting timer must be at least 30 seconds (30–180s)."}
            if imposter_update_settings(
                room,
                pack=data.get("pack"),
                imposter_count=data.get("imposterCount") if isinstance(data.get("imposterCount"), int) and not isinstance(data.get("imposterCount"), bool) else None,
                imposter_hint=data.get("imposterHint") if isinstance(data.get("imposterHint"), bool) else None,
                timer_seconds=data.get("timerSeconds") if isinstance(data.get("timerSeconds"), int) and not isinstance(data.get("timerSeconds"), bool) else None,
                voting_timer_seconds=voting_timer_arg if isinstance(voting_timer_arg, int) and not isinstance(voting_timer_arg, bool) else None,
            ):
                broadcast_room(room, event="imp_updated")
            return 200, {"ok": True, "room": room_view(room, client_id)}

        if action_type == "imp_submit_clue":
            if imposter_submit_clue(room, client_id, data.get("clue", "")):
                broadcast_room(room, event="imp_clue")
                return 200, {"ok": True}
            return 400, {"type": "error", "message": "Enter a one-word clue during the clue round."}

        if action_type == "imp_advance_speaker":
            if imposter_advance_speaker(room, client_id):
                broadcast_room(room, event="imp_updated")
                return 200, {"ok": True}
            return 403, {"type": "error", "message": "Only the host can advance the speaking spotlight."}

        if action_type == "imp_start_voting":
            if imposter_start_voting(room, client_id):
                auto_play_bots_for_phase(room)
                ev = (
                    "game_finished"
                    if room["phase"] == Phases.FINISHED
                    else ("reveal" if room["phase"] == Phases.REVEAL else "voting_started")
                )
                broadcast_room(room, event=ev)
                return 200, {"ok": True}
            return 403, {"type": "error", "message": "Only the host can start voting."}

        if action_type == "imp_cast_vote":
            if imposter_cast_vote(room, client_id, str(data.get("targetId") or "")):
                ev = "game_finished" if room["phase"] == Phases.FINISHED else ("reveal" if room["phase"] == Phases.REVEAL else "imp_vote")
                broadcast_room(room, event=ev)
                return 200, {"ok": True}
            return 400, {"type": "error", "message": "Pick another player to vote for (you cannot vote for yourself)."}

        if action_type == "imp_finish_voting":
            if imposter_finish_voting(room, client_id):
                ev = "game_finished" if room["phase"] == Phases.FINISHED else ("reveal" if room["phase"] == Phases.REVEAL else "imp_vote")
                broadcast_room(room, event=ev)
                return 200, {"ok": True}
            return 403, {"type": "error", "message": "Only the host can close voting."}

        if action_type == "imp_last_chance_guess":
            if imposter_last_chance_guess(room, client_id, data.get("guess", "")):
                ev = "game_finished" if room["phase"] == Phases.FINISHED else "reveal"
                broadcast_room(room, event=ev)
                return 200, {"ok": True}
            return 400, {"type": "error", "message": "Only the caught Imposter can submit the last-chance word guess."}

        if action_type == "imp_skip_guess":
            if imposter_skip_guess(room, client_id):
                ev = "game_finished" if room["phase"] == Phases.FINISHED else "reveal"
                broadcast_room(room, event=ev)
                return 200, {"ok": True}
            return 403, {"type": "error", "message": "Only the caught Imposter or host can skip the guess."}

        if action_type == "reveal_now":
            if room["phase"] == Phases.WRITING:
                enter_reveal(room)
                trigger_pending_starshot_validations(room)
                auto_play_bots_for_phase(room)
                ev = (
                    "game_finished"
                    if room["phase"] == Phases.FINISHED
                    else ("voting_started" if room["phase"] == Phases.VOTING else "reveal")
                )
                broadcast_room(room, event=ev)
            elif room["phase"] == Phases.VOTING:
                finalize_round_scores(room)
                broadcast_room(
                    room,
                    event="game_finished" if room["phase"] == Phases.FINISHED else "scored",
                )
            return 200, {"ok": True}

        if action_type == "merge_groups":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can merge answer groups."}
            if merge_groups(room, str(data.get("sourceGroupId") or ""), str(data.get("targetGroupId") or "")):
                broadcast_room(room, event="groups_updated")
            return 200, {"ok": True}

        if action_type == "split_player":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can split answer groups."}
            if split_player_from_group(room, str(data.get("groupId") or ""), str(data.get("playerId") or "")):
                broadcast_room(room, event="groups_updated")
            return 200, {"ok": True}

        if action_type == "starshot_override_tier":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can adjust answer tiers."}
            if starshot_override_tier(room, str(data.get("playerId") or ""), str(data.get("tier") or "")):
                broadcast_room(room, event="groups_updated")
            return 200, {"ok": True}

        if action_type == "starshot_revalidate":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can trigger live verification."}
            pid = str(data.get("playerId") or "")
            if trigger_starshot_live_validation(room, pid, force=True):
                broadcast_room(room, event="groups_updated")
            return 200, {"ok": True}

        if action_type == "lock_scores":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can lock round scores."}
            if finalize_round_scores(room):
                has_pair = (
                    room.get("template") == "blank-slate"
                    and any(len(g["playerIds"]) == 2 for g in room["groups"])
                ) or (
                    room.get("template") == "starshot"
                    and any(r.get("tier") == "supernova" for r in room.get("starshotResults", []))
                )
                ev = (
                    "game_finished"
                    if room["phase"] == Phases.FINISHED
                    else ("pair_match" if has_pair else "scored")
                )
                broadcast_room(room, event=ev)
            return 200, {"ok": True}

        if action_type in ("reset_game", "play_again", "end_game"):
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can end or reset the game."}
            with store.batch_save():
                # Ending a game partway is not a replay.
                if action_type != "end_game":
                    if _counts_toward_analytics(room) and (room.get("_funnelCompleted") or int(room.get("round") or 0) >= 1):
                        store.record_funnel_event(
                            "replay",
                            attribution=room.get("attribution"),
                            game_id=str(room.get("gameId") or ""),
                        )
                    _maybe_record_game_replay(room)
                _clear_room_dropoff(room)
            room["_funnelCompleted"] = False
            reset_game(room)
            broadcast_room(room, event="game_reset")
            return 200, {"ok": True}

        if action_type == "switch_game":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can switch games."}
            game_id = str(data.get("gameId") or "").strip()
            if not game_id:
                return 400, {"type": "error", "message": "Select a game to switch to."}
            game_record = store.get_game(game_id)
            if not game_record or not game_record.get("published"):
                return 404, {"type": "error", "message": "Game not found or not published."}
            game_config = game_record.get("live")
            if not game_config:
                return 404, {"type": "error", "message": "Game configuration not available."}
            prev_game_id = str(room.get("gameId") or "")
            with store.batch_save():
                if _counts_toward_analytics(room):
                    _maybe_record_room_dropoff(room)
                    if prev_game_id and game_id and prev_game_id != game_id:
                        store.record_game_switch(prev_game_id, game_id)
                    store.record_funnel_event(
                        "replay",
                        attribution=room.get("attribution"),
                        game_id=game_id,
                    )
                    store.record_game_activity(
                        game_id,
                        rooms=1,
                        players=sum(1 for p in (room.get("players") or []) if not p.get("isBot")),
                    )
                room["_funnelCompleted"] = False
                switch_room_game(room, game_config)
                session_day = _init_game_session_analytics(room)
                if _counts_toward_analytics(room):
                    store.record_game_funnel_delta(
                        str(room.get("gameId") or game_id).strip(),
                        rooms_created=1,
                        today=session_day,
                    )
            room_snapshots.mark_dirty(room.get("code") or code)
            broadcast_room(
                room,
                event="game_switched",
                payload={
                    "gameId": game_id,
                    "gameTitle": room.get("gameTitle"),
                    "fromGameId": prev_game_id,
                },
            )
            return 200, {
                "ok": True,
                "type": "game_switched",
                "code": room.get("code") or code,
                "gameId": game_id,
                "room": room_view(room, client_id),
            }

    return 400, {"type": "error", "message": f"Unknown action: {action_type}"}


def build_robots_txt(base_url: Optional[str] = None) -> str:
    """Generate robots.txt blocking private/ephemeral routes while exposing the hub & game pages."""
    origin = (base_url or PRODUCTION_URL or "https://chillinwithchai.fun").strip().rstrip("/")
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /admin",
        "Disallow: /analytics",
        "Disallow: /releases",
        "Disallow: /issues",
        "Disallow: /studio",
        "Disallow: /studio/",
        "Disallow: /room/",
        "Disallow: /api/",
        "",
        f"Sitemap: {origin}/sitemap.xml",
        "",
    ]
    return "\n".join(lines)


def build_sitemap_xml(base_url: Optional[str] = None) -> str:
    """Dynamically generate sitemap.xml covering the Arcade Hub and all published public game pages."""
    origin = (base_url or PRODUCTION_URL or "https://chillinwithchai.fun").strip().rstrip("/")
    entries: List[Tuple[str, str, str]] = [
        (f"{origin}/", "weekly", "1.0"),
    ]
    for game in store.list_public_games():
        gid = str(game.get("id") or "").strip()
        if gid and gid not in RENAMED_GAME_SLUGS:
            entries.append((f"{origin}/game/{gid}", "weekly", "0.8"))
    for path, changefreq, priority in list_seo_sitemap_paths():
        entries.append((f"{origin}{path}", changefreq, priority))
    entries.append((f"{origin}/feedback", "monthly", "0.5"))
    url_nodes = []
    for loc, changefreq, priority in entries:
        safe_loc = html.escape(loc, quote=True)
        url_nodes.append(
            "  <url>\n"
            f"    <loc>{safe_loc}</loc>\n"
            f"    <changefreq>{changefreq}</changefreq>\n"
            f"    <priority>{priority}</priority>\n"
            "  </url>"
        )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "\n".join(url_nodes)
        + "\n</urlset>\n"
    )


def _replace_head_meta(html_text: str, pattern: str, replacement: str) -> str:
    return re.sub(pattern, lambda _m: replacement, html_text, count=1, flags=re.IGNORECASE | re.DOTALL)


_ASSET_REF_RE = re.compile(r'((?:href|src)="/([\w.-]+\.(?:css|js)))(?:\?v=[^"]*)?"')
_asset_versions: Dict[Tuple[str, int, int], str] = {}


def stamp_asset_versions(page_html: str) -> str:
    """Give each script and stylesheet a version taken from its content.

    Browsers then fetch a file exactly when it changed, and PRs never have to edit the same
    version numbers in index.html, which made every pair of UI changes conflict.
    """

    def stamp(match: "re.Match[str]") -> str:
        path = PUBLIC_DIR / match.group(2)
        try:
            info = path.stat()
            key = (match.group(2), info.st_mtime_ns, info.st_size)
            if key not in _asset_versions:
                _asset_versions[key] = hashlib.sha256(path.read_bytes()).hexdigest()[:10]
        except OSError:
            return match.group(0)
        return f'{match.group(1)}?v={_asset_versions[key]}"'

    return _ASSET_REF_RE.sub(stamp, page_html)


def render_seo_index_html(
    base_html: str,
    pathname: str,
    query: str = "",
    base_url: Optional[str] = None,
) -> str:
    """Inject dynamic Open Graph, Twitter Card, canonical, and robots meta tags for room/game URLs."""
    origin = (base_url or PRODUCTION_URL or "https://chillinwithchai.fun").strip().rstrip("/")
    raw_room = ""
    if pathname.startswith("/room/"):
        raw_room = pathname[len("/room/"):].split("/", 1)[0]
    else:
        qs = parse_qs(query or "")
        raw_room = (qs.get("room", [""])[0] or "").strip()
    clean_code = "".join(ch for ch in raw_room if ch.isalnum()).upper()[:6]

    title: Optional[str] = None
    description: Optional[str] = None
    canonical_url: Optional[str] = None
    noindex = False

    if clean_code:
        with state_lock:
            room = get_or_restore_room(clean_code)
            room_game_title = str(room.get("gameTitle") or "").strip() if room else ""
            player_count = len(room.get("players") or []) if room else 0
        if room_game_title:
            title = f"Join {room_game_title} (Room {clean_code}) — Chilling with Chai"
            if player_count > 0:
                p_word = "player" if player_count == 1 else "players"
                description = (
                    f"Join our family game of {room_game_title} on Chilling with Chai "
                    f"({player_count} {p_word} in room {clean_code}) — tap to play free on your phone!"
                )
            else:
                description = (
                    f"Join our family game of {room_game_title} on Chilling with Chai "
                    "— tap to play free on your phone!"
                )
        else:
            title = f"Join Room {clean_code} — Chilling with Chai"
            description = (
                f"Join our family party game in Room {clean_code} on Chilling with Chai "
                "— tap to play free on your phone!"
            )
        canonical_url = (
            f"{origin}/room/{clean_code}"
            if pathname.startswith("/room/")
            else f"{origin}/?room={clean_code}"
        )
        noindex = True
    elif pathname.startswith("/game/"):
        gid = pathname[len("/game/"):].split("/", 1)[0].strip()
        game = store.get_game(gid) if gid else None
        if game and game.get("published"):
            live = game.get("live") or {}
            g_title = str(live.get("title") or gid).strip()
            g_tagline = str(live.get("tagline") or "").strip()
            title = f"{g_title} — Chilling with Chai"
            description = (
                g_tagline
                or f"Play {g_title} free with family & friends on Chilling with Chai — phones + TV, no downloads!"
            )
            if renamed_slug := RENAMED_GAME_SLUGS.get(gid):
                canonical_url = f"{origin}/games/{renamed_slug}"
            else:
                canonical_url = f"{origin}/game/{gid}"
    elif pathname in ("/admin", "/analytics", "/releases", "/issues", "/studio", "/invites") or pathname.startswith("/studio/"):
        noindex = True

    if not title and not description and not canonical_url and not noindex:
        return base_html

    out = base_html
    if title:
        esc_title = html.escape(title, quote=True)
        out = _replace_head_meta(out, r"<title>.*?</title>", f"<title>{esc_title}</title>")
        out = _replace_head_meta(
            out,
            r'<meta\s+property="og:title"\s+content="[^"]*"\s*/?>',
            f'<meta property="og:title" content="{esc_title}" />',
        )
        out = _replace_head_meta(
            out,
            r'<meta\s+name="twitter:title"\s+content="[^"]*"\s*/?>',
            f'<meta name="twitter:title" content="{esc_title}" />',
        )
    if description:
        esc_desc = html.escape(description, quote=True)
        out = _replace_head_meta(
            out,
            r'<meta\s+name="description"\s+content="[^"]*"\s*/?>',
            f'<meta name="description" content="{esc_desc}" />',
        )
        out = _replace_head_meta(
            out,
            r'<meta\s+property="og:description"\s+content="[^"]*"\s*/?>',
            f'<meta property="og:description" content="{esc_desc}" />',
        )
        out = _replace_head_meta(
            out,
            r'<meta\s+name="twitter:description"\s+content="[^"]*"\s*/?>',
            f'<meta name="twitter:description" content="{esc_desc}" />',
        )
    if canonical_url:
        esc_url = html.escape(canonical_url, quote=True)
        out = _replace_head_meta(
            out,
            r'<link\s+rel="canonical"\s+href="[^"]*"\s*/?>',
            f'<link rel="canonical" href="{esc_url}" />',
        )
        out = _replace_head_meta(
            out,
            r'<meta\s+property="og:url"\s+content="[^"]*"\s*/?>',
            f'<meta property="og:url" content="{esc_url}" />',
        )
    if noindex and 'name="robots"' not in out:
        out = _replace_head_meta(
            out,
            r"</head>",
            '    <meta name="robots" content="noindex, nofollow" />\n  </head>',
        )
    return out


class GreatMindsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        # With a body, the connection is kept only when _read_json has read all of it.
        self._keep_alive_if_read = None
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get("Transfer-Encoding") or [v.strip() for v in lengths] not in ([], ["0"]):
            if self.command == "POST" and len(lengths) == 1 and not self.headers.get("Transfer-Encoding"):
                self._keep_alive_if_read = self.close_connection
            self.close_connection = True
        return True

    def end_headers(self) -> None:
        if getattr(self, "close_connection", False):
            self.send_header("Connection", "close")
        super().end_headers()

    def address_string(self) -> str:
        return "-"  # the app's logs never hold an address

    def log_message(self, format, *args):
        if args and str(args[1]).startswith(("4", "5")):
            super().log_message(format, *args)

    def _record_place(self, **counts: int) -> None:
        """Count this request by rough place. The address is looked up and dropped."""
        if not self._is_analytics_automation():
            store.record_place(geo.lookup(self._client_ip()), **counts)

    def _current_user(self) -> Optional[Dict]:
        return self._current_admin()

    def _extract_admin_token(self) -> str:
        auth_hdr = (self.headers.get("Authorization") or "").strip()
        if auth_hdr.lower().startswith("bearer "):
            return auth_hdr[7:].strip()
        cookie_hdr = self.headers.get("Cookie") or ""
        if cookie_hdr:
            try:
                jar = SimpleCookie()
                jar.load(cookie_hdr)
                morsel = jar.get("chai_admin_session")
                if morsel and morsel.value:
                    return morsel.value.strip()
            except Exception:
                pass
        return ""

    def _current_admin(self) -> Optional[Dict]:
        tok = self._extract_admin_token()
        if not tok:
            return None
        user = verify_session_token(tok, store)
        if _is_approved_admin(user):
            return user
        return None

    def _cookie_flags(self) -> str:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        host = (self.headers.get("Host") or "").strip().lower()
        is_https = proto == "https" or (
            bool(host) and not host.startswith(("localhost", "127.0.0.1", "192.168.", "10.", "172."))
        )
        secure = "; Secure" if is_https else ""
        return f"Path=/; HttpOnly; SameSite=Lax{secure}"

    def _read_raw_body(self, max_bytes: int) -> Tuple[Optional[bytes], int]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return None, 400
        if length <= 0:
            return None, 400
        if length > max_bytes:
            self.close_connection = True
            return None, 413
        raw = self.rfile.read(length)
        if len(raw) != length:
            return None, 400
        if getattr(self, "_keep_alive_if_read", None) is not None:
            self.close_connection = self._keep_alive_if_read
        return raw, 200

    def _verify_evidence_key(self) -> bool:
        if is_staging_env():
            self._send_json(404, {"error": "Not found."})
            return False
        key = staging_evidence_key()
        if not key:
            self._send_json(404, {"error": "Not found."})
            return False
        client_ip = self._client_ip()
        if not self._check_rate_limit("staging_evidence_write", client_ip, 180, 60, strike=False):
            return False
        given = str(self.headers.get("X-Evidence-Key") or "").strip().encode("utf-8", "replace")
        if not hmac.compare_digest(given, key):
            if not self._check_rate_limit("staging_evidence_auth_fail", client_ip, 10, 60, strike=False):
                return False
            self._send_json(401, {"error": "Wrong or missing key."})
            return False
        return True

    def _read_json(self) -> Optional[Dict]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return None
        if length <= 0 or length > 512 * 1024:
            return None
        try:
            raw = self.rfile.read(length)
            if len(raw) == length and getattr(self, "_keep_alive_if_read", None) is not None:
                self.close_connection = self._keep_alive_if_read
            parsed = json.loads(raw.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, UnicodeDecodeError):
            return None

    def _client_ip(self) -> str:
        remote = self.client_address[0] if self.client_address else "unknown"
        return resolve_client_ip(remote, self.headers.get("X-Forwarded-For") or "")

    def _is_analytics_automation(self, body: Optional[Dict] = None) -> bool:
        """Single robot and automation check shared across the whole app."""
        return insights_mod.is_bot_or_automated(
            self.headers.get("User-Agent") or "",
            self.headers,
            body,
        )

    def _send_security_headers(self, frame_options: str = "DENY") -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", frame_options)
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    def _record_visit_insights(self, body: Dict, new_device_today: Optional[bool] = None) -> None:
        if self._is_analytics_automation(body):
            return
        store.record_insight_visit(
            user_agent=self.headers.get("User-Agent") or "",
            view_mode=body.get("viewMode") or "",
            language=body.get("language") or "",
            accept_language=self.headers.get("Accept-Language") or "",
            time_zone=body.get("timeZone") or "",
            landing_path=body.get("landingPath") or "/",
            device_id=body.get("visitorId") or "",
            new_device_today=new_device_today,
        )

    def _record_action_insights(
        self,
        action_type: str,
        body: Dict,
        status: int,
        resp: Dict,
        was_device_seen_before: bool = False,
    ) -> None:
        if status != 200 or action_type not in ("create_room", "join_room", "join_as_player", "reset_game", "play_again"):
            return
        if self._is_analytics_automation(body):
            return
        room_code = str(resp.get("code") or body.get("code") or "").strip().upper()
        actor_id = str(body.get("clientId") or resp.get("clientId") or "").strip()
        with state_lock:
            room = rooms.get(room_code)
            if not room or not _counts_toward_analytics(room):
                return
            joined_ids = room.setdefault("_insightJoinedIds", [])
            already_counted_in_room = bool(actor_id and actor_id in joined_ids)
            if action_type in ("create_room", "join_room", "join_as_player"):
                if already_counted_in_room:
                    return
                if actor_id and len(joined_ids) < MAX_SSE_SEEN_PER_ROOM:
                    joined_ids.append(actor_id)
        ua = self.headers.get("User-Agent") or ""
        accept_lang = self.headers.get("Accept-Language") or ""
        if action_type == "create_room":
            new_today = (not was_device_seen_before) and store.has_device_today(actor_id)
            store.record_insight_room_start(
                user_agent=ua,
                view_mode=body.get("viewMode") or "",
                language=body.get("language") or "",
                accept_language=accept_lang,
                time_zone=body.get("timeZone") or "",
                host_id=actor_id,
                from_daily=bool(body.get("fromDaily")),
                new_device_today=new_today,
            )
            return
        if action_type in ("reset_game", "play_again"):
            if actor_id and not was_device_seen_before:
                if store.record_device(actor_id):
                    lang = insights_mod.normalize_language(body.get("language") or "", accept_lang)
                    tz_region = insights_mod.normalize_timezone_region(body.get("timeZone") or "")
                    store.record_insight_lang_tz(lang=lang, tz_region=tz_region)
            return
        view_mode = "tv" if body.get("asDisplay") else (body.get("viewMode") or "")
        new_today = None if body.get("asDisplay") else ((not was_device_seen_before) and store.has_device_today(actor_id))
        store.record_insight_room_join(
            user_agent=ua,
            view_mode=view_mode,
            language=body.get("language") or "",
            accept_language=accept_lang,
            time_zone=body.get("timeZone") or "",
            device_id=actor_id,
            new_device_today=new_today,
        )

    def _pre_flight_guard(self, pathname: str) -> bool:
        """Block banned IPs, known scanner User-Agents, and automated probe paths."""
        ip = self._client_ip()
        banned, retry = abuse_guard.is_banned(ip)
        if banned:
            self.send_response(429)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Retry-After", str(retry))
            self._send_security_headers()
            raw = json.dumps({"error": f"Temporarily blocked due to abusive traffic. Try again in {retry}s."}).encode("utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return False
        ua = self.headers.get("User-Agent") or ""
        if is_suspicious_user_agent(ua):
            abuse_guard.record_strike(ip, weight=3)
            self._send_json(403, {"error": "Forbidden."})
            return False
        if is_probe_path(pathname):
            abuse_guard.record_strike(ip, weight=2)
            self._send_json(403, {"error": "Forbidden."})
            return False
        return True

    def _check_rate_limit(self, bucket: str, key: str, max_req: int, window_sec: int = 60, strike: bool = False) -> bool:
        allowed, retry = rate_limiter.allow(f"{bucket}:{key}", max_req, window_sec)
        if not allowed:
            if strike:
                abuse_guard.record_strike(self._client_ip(), weight=1)
            self.send_response(429)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Retry-After", str(retry))
            self._send_security_headers()
            raw = json.dumps({"error": f"Too many requests — please wait {retry}s and try again."}).encode("utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return False
        return True

    def _send_json(self, status: int, obj: Dict, extra_headers: Optional[List[Tuple[str, str]]] = None) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._send_security_headers()
        self.send_header("Cache-Control", "no-store")
        for hk, hv in (extra_headers or []):
            self.send_header(hk, hv)
        self.end_headers()
        self.wfile.write(raw)

    def _serve_file(self, path: Path) -> None:
        if not path.is_file():
            self.send_error(404, "Not found")
            return
        content = path.read_bytes()
        mime, _ = mimetypes.guess_type(str(path))
        if path.suffix == ".js":
            mime = "application/javascript"
        elif path.suffix == ".css":
            mime = "text/css"
        elif path.suffix == ".json":
            mime = "application/json"
        elif path.suffix == ".svg":
            mime = "image/svg+xml"
        mime = mime or "application/octet-stream"
        is_text_mime = mime.startswith("text/") or mime in (
            "application/javascript",
            "application/json",
            "application/xml",
            "image/svg+xml",
        )
        content_type = f"{mime}; charset=utf-8" if is_text_mime else mime
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self._send_security_headers()
        cache_hdr = "no-store, must-revalidate" if path.suffix == ".html" else "no-cache"
        self.send_header("Cache-Control", cache_hdr)
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        parsed = urlparse(self.path)
        pathname = parsed.path

        if not self._pre_flight_guard(pathname):
            return

        if pathname == "/api/health":
            self._send_json(200, get_health_payload())
            return

        if pathname.startswith("/api/analytics/") and is_staging_env():
            self._send_json(
                404,
                {
                    "error": "Admin and analytics are only available on Production.",
                    "productionAdminUrl": f"{PRODUCTION_URL}/admin#releases",
                },
            )
            return

        if pathname == "/api/analytics/config":
            if not self._check_rate_limit("analytics_cfg", self._client_ip(), 120, 60, strike=False):
                return
            admin_user = self._current_admin()
            google_on = bool(GOOGLE_CLIENT_ID)
            passcode_on = bool(ADMIN_INVITE_CODE) and (not google_on or is_passcode_fallback_allowed())
            self._send_json(
                200,
                {
                    "googleEnabled": google_on,
                    "googleClientId": GOOGLE_CLIENT_ID if google_on else "",
                    "passcodeEnabled": passcode_on,
                    "isStaging": is_staging_env(),
                    "authenticated": bool(admin_user),
                    "user": (
                        {"email": admin_user["email"], "name": admin_user["name"], "role": admin_user["role"]}
                        if admin_user
                        else None
                    ),
                },
            )
            return

        if pathname == "/api/analytics/overview":
            if not self._check_rate_limit("analytics_read", self._client_ip(), 120, 60, strike=False):
                return
            admin_user = self._current_admin()
            if not admin_user:
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            qs = parse_qs(parsed.query)
            try:
                days = int((qs.get("days", ["30"])[0] or "30").strip())
            except ValueError:
                days = 30
            force_refresh = str((qs.get("refresh", [""])[0] or "")).strip().lower() in ("1", "true", "yes")
            self._send_json(200, build_admin_analytics_payload(days=days, force_refresh=force_refresh))
            return

        if pathname == "/api/growth-report":
            key = growth_report_key()
            if not key:
                self._send_json(404, {"error": "Not found."})
                return
            if not self._check_rate_limit("growth_report", self._client_ip(), 10, 60, strike=False):
                return
            given = str(self.headers.get("X-Growth-Key") or "").strip().encode("utf-8", "replace")
            if not hmac.compare_digest(given, key):
                self._send_json(401, {"error": "Wrong or missing key."})
                return
            self._send_json(200, build_growth_report())
            return

        if pathname == "/api/server-info":
            if not self._check_rate_limit("server_info", self._client_ip(), 600, 60, strike=False):
                return
            self._send_json(
                200,
                {
                    "baseUrl": get_base_url(
                        self.headers.get("Host"),
                        self.headers.get("X-Forwarded-Proto"),
                    ),
                    "lanIp": get_lan_ip(),
                    "port": PORT,
                    "isStaging": is_staging_env(),
                    "productionUrl": PRODUCTION_URL,
                },
            )
            return

        if pathname == "/api/daily":
            if not self._check_rate_limit("daily", self._client_ip(), 120, 60, strike=False):
                return
            day = daily.parse_day(parse_qs(parsed.query).get("date", [""])[0])
            if not day:
                self._send_json(400, {"error": "Today's prompts are only there today. Check the date of your device."})
                return
            self._send_json(200, {"date": day.isoformat(), "prompts": daily.public_prompts(day)})
            return

        if pathname == "/api/room/preview":
            if not self._check_rate_limit("room_preview", self._client_ip(), 500, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            raw_code = (qs.get("code", [""])[0] or "").strip().upper()
            clean_code = "".join(ch for ch in raw_code if ch.isalnum())[:6]
            if not clean_code:
                self._send_json(400, {"exists": False, "error": "Missing room code."})
                return
            with state_lock:
                room = get_or_restore_room(clean_code)
                if not room:
                    self._send_json(200, {"exists": False, "code": clean_code})
                    return
                raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
                preview = {
                    "exists": True,
                    "code": room["code"],
                    "gameTitle": room.get("gameTitle") or "Party Game",
                    "gameIcon": room.get("gameIcon") or "🎮",
                    "gameTagline": room.get("gameTagline") or "",
                    "template": room.get("template") or "",
                    "phase": room.get("phase") or Phases.LOBBY,
                    "playerCount": len(room.get("players") or []),
                    "maxPlayers": max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max))),
                }
            self._send_json(200, preview)
            return

        if pathname == "/api/feedback/issues":
            if not self._check_rate_limit("feedback_read", self._client_ip(), 300, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            kind = (qs.get("kind", [""])[0] or "").strip()
            game = (qs.get("game", [""])[0] or "").strip()
            q = (qs.get("q", [""])[0] or "").strip()
            client_id = (qs.get("clientId", [""])[0] or "").strip()
            force_refresh = (qs.get("refresh", [""])[0] or "").strip().lower() in ("1", "true", "yes")
            # Only Admin may skip the cache: each skip spends a GitHub call.
            force_refresh = force_refresh and bool(self._current_admin())
            compact = (qs.get("compact", [""])[0] or "").strip().lower() in ("1", "true", "yes")
            relevant_only = (qs.get("relevantOnly", [""])[0] or "").strip().lower() in ("1", "true", "yes")
            res = feedback_service.list_open_issues(
                kind=kind,
                game=game,
                query=q,
                client_id=client_id,
                force_refresh=force_refresh,
                compact=compact,
                relevant_only=relevant_only,
            )
            self._send_json(200, res)
            return

        if pathname == "/api/feedback/similar":
            if not self._check_rate_limit("feedback_similar", self._client_ip(), 400, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            title = (qs.get("title", [""])[0] or qs.get("q", [""])[0] or "").strip()
            details = (qs.get("details", [""])[0] or "").strip()
            kind = (qs.get("kind", ["feature"])[0] or "feature").strip()
            game = (qs.get("game", [""])[0] or "").strip()
            client_id = (qs.get("clientId", [""])[0] or "").strip()
            # Keep live-typing preview fast (title-only relevant matches; AI gate runs on submit)
            matches = feedback_service.find_similar_issues(
                title=title,
                details=details,
                kind=kind,
                game=game,
                limit=3,
                allow_ai=False,
                client_id=client_id,
            )
            self._send_json(200, {"matches": matches, **feedback_service.get_config_info()})
            return

        if pathname == "/api/arcade/games":
            if not self._check_rate_limit("arcade_read", self._client_ip(), 800, 60, strike=False):
                return
            self._send_json(
                200,
                {
                    "games": store.list_public_games(),
                    "themes": THEMES,
                    "rankingDate": store.get_ranking_date(),
                },
            )
            return

        if pathname == "/api/arcade/game":
            if not self._check_rate_limit("arcade_read", self._client_ip(), 800, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            gid = (qs.get("id", [""])[0] or "").strip()
            game = store.get_game(gid)
            if not game or not game.get("published"):
                self._send_json(404, {"error": "Game not found."})
                return
            self._send_json(200, {"game": game["live"], "version": game.get("version", 1)})
            return

        if pathname == "/api/arcade/custom-html":
            if not self._check_rate_limit("custom_html", self._client_ip(), 500, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            gid = (qs.get("id", [""])[0] or "").strip()
            game = store.get_game(gid)
            if not game or not game.get("published"):
                self.send_error(404, "Game not found")
                return
            cfg = game["live"]
            html = (cfg.get("content") or {}).get("gameHtml") or ""
            if not html:
                self.send_error(404, "Game bundle not available.")
                return
            raw = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self._send_security_headers(frame_options="SAMEORIGIN")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data: https:; connect-src 'none'; frame-ancestors 'self';")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return

        if pathname.startswith(("/api/studio/", "/api/admin/", "/api/auth/")):
            self._send_json(
                410,
                {"error": "Creator Mode has been retired in favor of direct GitHub Feedback & Bug Reports (/feedback)."},
            )
            return

        if pathname == "/api/events":
            client_ip = self._client_ip()
            if not self._check_rate_limit("sse_connect", client_ip, 360, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            code = (qs.get("room", [""])[0] or "").upper().strip()
            client_id = (qs.get("clientId", [""])[0] or "").strip()
            if not client_id:
                self._send_json(404, {"type": "session_expired"})
                return
            if not _VALID_SSE_CLIENT_ID_RE.fullmatch(client_id):
                self._send_json(400, {"error": "Invalid clientId."})
                return
            is_handoff = (qs.get("handoff", [""])[0] or "") == "1"
            reconnect_hint = (qs.get("reconnect", [""])[0] or "") == "1" or bool(self.headers.get("Last-Event-ID"))
            is_bot_sse = self._is_analytics_automation()
            sse_room_opened = False
            sse_is_reconnect = False
            with state_lock:
                room = get_or_restore_room(code)
                if not room:
                    self._send_json(404, {"type": "session_expired"})
                    return
                if not _is_room_member(room, client_id):
                    self._send_json(403, {"error": "Not a member of this room."})
                    return
                total_sse = sum(sse_ip_counts.values())
                ip_sse = sse_ip_counts.get(client_ip, 0)
                room_sse = len(subscribers.get(code, []))
                if total_sse >= MAX_SSE_GLOBAL or ip_sse >= MAX_SSE_PER_IP or room_sse >= MAX_SSE_PER_ROOM:
                    self._send_json(429, {"error": "Too many live connections. Please try again shortly."})
                    return
                q = queue.Queue(maxsize=100)
                subscribers.setdefault(code, []).append((client_id, q))
                sse_ip_counts[client_ip] = ip_sse + 1
                if not is_bot_sse and _counts_toward_analytics(room) and _is_room_member(room, client_id):
                    if len(sse_seen_clients) > len(rooms) + 64:
                        for stale_code in [k for k in list(sse_seen_clients.keys()) if k not in rooms]:
                            sse_seen_clients.pop(stale_code, None)
                            sse_handoff_consumed.pop(stale_code, None)
                    seen_set = sse_seen_clients.setdefault(code, set())
                    consumed_set = sse_handoff_consumed.setdefault(code, set())
                    handoff_allowed = False
                    if is_handoff and client_id not in consumed_set:
                        handoff_allowed = True
                        if len(consumed_set) < MAX_SSE_SEEN_PER_ROOM:
                            consumed_set.add(client_id)
                    if not handoff_allowed and (client_id in seen_set or reconnect_hint):
                        sse_is_reconnect = True
                    if len(seen_set) < MAX_SSE_SEEN_PER_ROOM:
                        seen_set.add(client_id)
                    if not room.get("_sseTracked"):
                        room["_sseTracked"] = True
                        sse_room_opened = True
                player = next((p for p in room["players"] if p["id"] == client_id), None)
                if player:
                    player["connected"] = True
                initial = {
                    "type": "state",
                    "room": room_view(room, client_id),
                    "event": None,
                }
                broadcast_room(room)

            if sse_room_opened or sse_is_reconnect:
                store.record_sse_activity(room_opened=sse_room_opened, reconnect=sse_is_reconnect)

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self._send_security_headers()
            self.end_headers()

            try:
                self.wfile.write(f"data: {json.dumps(initial)}\n\n".encode("utf-8"))
                self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=SSE_PING_SECONDS)
                        if msg is None:
                            break
                        self.wfile.write(f"data: {json.dumps(msg)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        if msg.get("type") == "reconnect":
                            break
                    except queue.Empty:
                        # A real message, because browsers hide ": comment" lines from the page.
                        self.wfile.write(b'data: {"type": "ping"}\n\n')
                        self.wfile.flush()
                    with state_lock:
                        live = rooms.get(code)
                        if live:
                            drop_silent_host(live)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                with state_lock:
                    cur_cnt = sse_ip_counts.get(client_ip, 0)
                    if cur_cnt <= 1:
                        sse_ip_counts.pop(client_ip, None)
                    else:
                        sse_ip_counts[client_ip] = cur_cnt - 1
                    subs = subscribers.get(code, [])
                    subscribers[code] = [(cid, qq) for cid, qq in subs if qq is not q]
                    still_connected = any(cid == client_id for cid, _ in subscribers[code])
                    room = rooms.get(code)
                    if room and not still_connected:
                        player = next((p for p in room["players"] if p["id"] == client_id), None)
                        if player:
                            player["connected"] = False
                            if hold_the_clock.is_hold_the_clock(room) and room["phase"] == Phases.WRITING:
                                now_dc = int(time.time() * 1000)
                                hold_the_clock.stop_active_hold(room, client_id, now_dc)
                                if hold_the_clock.should_auto_resolve(room, now_dc):
                                    enter_reveal(room)
                        ensure_room_host(room)
                        broadcast_room(room)
            return

        if (
            pathname in ("/admin", "/analytics", "/releases", "/issues")
            or pathname == "/admin/evidence"
            or pathname.startswith("/admin/evidence/")
        ) and is_staging_env() and PRODUCTION_URL:
            target = f"{PRODUCTION_URL}/admin#releases"
            m_screen = _ADMIN_EVIDENCE_SCREEN_RE.match(pathname)
            m_page = _ADMIN_EVIDENCE_PAGE_RE.match(pathname)
            if m_screen and is_valid_sha(m_screen.group(1)) and is_valid_screen_filename(m_screen.group(2)):
                target = f"{PRODUCTION_URL}/admin/evidence/{m_screen.group(1)}/{m_screen.group(2)}"
            elif m_page and is_valid_sha(m_page.group(1)):
                target = f"{PRODUCTION_URL}/admin/evidence/{m_page.group(1)}"
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self._send_security_headers()
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return

        if pathname == "/admin/evidence" or pathname.startswith("/admin/evidence/"):
            if not self._check_rate_limit("admin_evidence_read", self._client_ip(), 240, 60, strike=False):
                return
            m_screen = _ADMIN_EVIDENCE_SCREEN_RE.match(pathname)
            m_page = _ADMIN_EVIDENCE_PAGE_RE.match(pathname)
            if not self._current_admin():
                if m_screen:
                    self._send_json(401, {"error": "Admin sign-in required."})
                else:
                    body_html = (
                        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                        "<meta name='robots' content='noindex, nofollow'>"
                        "<title>Admin sign-in required</title></head>"
                        "<body style='font-family:sans-serif;padding:2rem'>"
                        "<h1>Admin sign-in required</h1>"
                        "<p>Sign in at <a href='/admin#releases'>/admin#releases</a> to view Staging evidence.</p>"
                        "</body></html>"
                    ).encode("utf-8")
                    self.send_response(401)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body_html)))
                    self._send_security_headers()
                    self.send_header("Cache-Control", "no-store, private")
                    self.end_headers()
                    self.wfile.write(body_html)
                return
            if m_screen:
                sha, filename = m_screen.group(1), m_screen.group(2)
                raw = staging_evidence.get_screen(sha, filename)
                if raw is None:
                    self._send_json(404, {"error": "Screen not found."})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(raw)))
                self._send_security_headers()
                self.send_header("Cache-Control", "no-store, private")
                self.end_headers()
                self.wfile.write(raw)
                return
            if m_page:
                sha = m_page.group(1)
                report = staging_evidence.get_report(sha)
                if report is None:
                    self._send_json(404, {"error": "Staging evidence not found."})
                    return
                screens = staging_evidence.list_screens(sha)
                rendered = render_evidence_html(sha, report, screens).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(rendered)))
                self._send_security_headers()
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'",
                )
                self.send_header("Cache-Control", "no-store, private")
                self.end_headers()
                self.wfile.write(rendered)
                return
            self._send_json(404, {"error": "Not found."})
            return

        if pathname == "/robots.txt":
            raw = build_robots_txt().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self._send_security_headers()
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(raw)
            return

        if pathname == "/sitemap.xml":
            raw = build_sitemap_xml().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self._send_security_headers()
            self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            self.wfile.write(raw)
            return

        is_daily_page = pathname.rstrip("/") == daily.DAILY_PATH
        seo_route = get_seo_landing_route(pathname)
        if seo_route and seo_route[0] == "game_redirect":
            destination = f"/games/{seo_route[1]}"
            if parsed.query:
                destination += f"?{parsed.query}"
            self.send_response(301)
            self.send_header("Location", destination)
            self.send_header("Content-Length", "0")
            self._send_security_headers()
            self.end_headers()
            return

        if seo_route or is_daily_page or pathname == "/privacy":
            if seo_route and seo_route[0] == "game_not_found":
                self.send_error(404, "Not found")
                return
            if is_daily_page:
                seo_html = stamp_asset_versions(daily.render_daily_page(base_url=PRODUCTION_URL))
            elif pathname == "/privacy":
                seo_html = render_privacy_page(base_url=PRODUCTION_URL)
            else:
                seo_html = render_seo_landing_page(pathname, base_url=PRODUCTION_URL)
            if seo_html is None:
                self.send_error(404, "Not found")
                return
            rendered = seo_html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(rendered)))
            self._send_security_headers()
            self.send_header("Cache-Control", "public, max-age=300")
            self.end_headers()
            self.wfile.write(rendered)
            return

        if pathname in ("/", "/tv", "/play", "/host", "/feedback", "/report", "/bugs", "/ideas", "/studio", "/invites", "/admin", "/analytics", "/releases", "/issues") or pathname.startswith(("/studio/", "/game/", "/room/", "/play/")):
            index_path = PUBLIC_DIR / "index.html"
            if not index_path.is_file():
                self.send_error(404, "Not found")
                return
            rendered = stamp_asset_versions(
                render_seo_index_html(
                    index_path.read_text(encoding="utf-8"),
                    pathname=pathname,
                    query=parsed.query,
                )
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(rendered)))
            self._send_security_headers()
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.end_headers()
            self.wfile.write(rendered)
            return

        safe_rel = pathname.lstrip("/")
        candidate = (PUBLIC_DIR / safe_rel).resolve()
        if str(candidate).startswith(str(PUBLIC_DIR.resolve())) and candidate.is_file():
            self._serve_file(candidate)
            return

        self.send_error(404, "Not found")

    def do_POST(self):
        parsed = urlparse(self.path)
        pathname = parsed.path

        if not self._pre_flight_guard(pathname):
            return

        if not is_allowed_origin(
            self.headers.get("Origin") or "",
            self.headers.get("Host") or "",
            ALLOWED_ORIGINS,
        ):
            self._send_json(403, {"error": "Cross-origin request blocked."})
            return

        if pathname.startswith("/api/staging-evidence/"):
            m_screen = _EVIDENCE_SCREEN_POST_RE.match(pathname)
            m_report = _EVIDENCE_REPORT_POST_RE.match(pathname)
            if not m_screen and not m_report:
                self._send_json(404, {"error": "Not found."})
                return
            if not self._verify_evidence_key():
                return
            if m_screen:
                sha, filename = m_screen.group(1), m_screen.group(2)
                if not is_valid_sha(sha) or not is_valid_screen_filename(filename):
                    self._send_json(400, {"error": "Invalid SHA or screen filename."})
                    return
                raw, status_code = self._read_raw_body(MAX_SCREEN_BYTES)
                if raw is None:
                    msg = (
                        f"PNG exceeds maximum size of {MAX_SCREEN_BYTES} bytes."
                        if status_code == 413
                        else "Invalid or empty PNG body."
                    )
                    self._send_json(status_code, {"error": msg})
                    return
                try:
                    result = staging_evidence.save_screen(sha, filename, raw)
                except PayloadTooLargeError as exc:
                    self._send_json(413, {"error": str(exc)})
                    return
                except (ScreenLimitError, EvidenceError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, result)
                return
            sha = m_report.group(1)
            if not is_valid_sha(sha):
                self._send_json(400, {"error": "Invalid commit SHA."})
                return
            raw, status_code = self._read_raw_body(MAX_REPORT_BYTES)
            if raw is None:
                msg = (
                    f"Report exceeds maximum size of {MAX_REPORT_BYTES} bytes."
                    if status_code == 413
                    else "Invalid JSON body."
                )
                self._send_json(status_code, {"error": msg})
                return
            try:
                parsed_report = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": "Invalid JSON body."})
                return
            if not isinstance(parsed_report, dict):
                self._send_json(400, {"error": "Report payload must be a JSON object."})
                return
            try:
                result = staging_evidence.save_report(sha, parsed_report)
            except PayloadTooLargeError as exc:
                self._send_json(413, {"error": str(exc)})
                return
            except EvidenceError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, result)
            return

        body = self._read_json()
        if body is None:
            self._send_json(400, {"error": "Invalid JSON body."})
            return

        # --- Admin Analytics Auth & Controls (owner and invited admins, Production only) ---
        if pathname.startswith("/api/analytics/") and is_staging_env():
            self._send_json(
                404,
                {
                    "error": "Admin and analytics are only available on Production.",
                    "productionAdminUrl": f"{PRODUCTION_URL}/admin#releases",
                },
            )
            return

        if pathname == "/api/analytics/login":
            client_ip = self._client_ip()
            if not self._check_rate_limit("analytics_login", client_ip, 12, 60, strike=True):
                return
            id_token = str(body.get("idToken") or "").strip()
            code_val = str(body.get("code") or "").strip().upper()
            invite_code = str(body.get("inviteCode") or "").strip().upper()
            email_val = str(body.get("email") or "").strip().lower()
            name_val = str(body.get("name") or "").strip()
            google_on = bool(GOOGLE_CLIENT_ID)
            passcode_allowed = not google_on or is_passcode_fallback_allowed()

            admin_user = None
            if id_token:
                if not google_on:
                    self._send_json(400, {"error": "Google sign-in is not configured."})
                    return
                info = verify_google_id_token(id_token)
                if not info or not info.get("email"):
                    self._send_json(401, {"error": "Invalid Google sign-in token."})
                    return
                verified_email = info["email"].strip().lower()
                if verified_email == ADMIN_EMAIL:
                    admin_user = store.upsert_user(
                        ADMIN_EMAIL,
                        info.get("name") or "Arcade Admin",
                        "admin",
                        info.get("picture") or "",
                    )
                else:
                    existing = store.get_user(verified_email)
                    if _is_approved_admin(existing):
                        admin_user = store.upsert_user(
                            verified_email,
                            info.get("name") or existing.get("name") or verified_email.split("@")[0],
                            "admin",
                            info.get("picture") or "",
                        )
                    else:
                        if invite_code:
                            invite = store.find_active_invite(code=invite_code, role="admin")
                            if not invite or not _has_admin_invite_email_and_expiry(invite):
                                self._send_json(
                                    403,
                                    {"error": "This admin invite is invalid, expired, revoked, or already used."},
                                )
                                return
                            if str(invite["email"]).strip().lower() != verified_email:
                                self._send_json(
                                    403,
                                    {"error": "This invite was issued for a different email address."},
                                )
                                return
                        else:
                            invite = store.find_active_invite(email=verified_email, role="admin")
                            if not invite or not _has_admin_invite_email_and_expiry(invite):
                                self._send_json(
                                    403,
                                    {"error": "Access restricted to the arcade owner and invited admins."},
                                )
                                return
                        used = store.mark_invite_used(invite["code"], verified_email, role="admin")
                        if not used:
                            self._send_json(
                                403,
                                {"error": "This admin invite is invalid, expired, revoked, or already used."},
                            )
                            return
                        admin_user = store.grant_admin_access(
                            verified_email,
                            info.get("name") or verified_email.split("@")[0],
                            invite.get("createdBy") or ADMIN_EMAIL,
                            info.get("picture") or "",
                        )
                        if invite.get("githubLogin"):
                            admin_user = store.set_release_approver(verified_email, invite["githubLogin"])
            elif invite_code:
                if not passcode_allowed:
                    self._send_json(403, {"error": "Please sign in with Google to accept your admin invite."})
                    return
                if not email_val or len(email_val) > 254 or not _ADMIN_EMAIL_RE.match(email_val):
                    self._send_json(400, {"error": "Please enter the email address that was invited."})
                    return
                invite = store.find_active_invite(code=invite_code, role="admin")
                if not invite or not _has_admin_invite_email_and_expiry(invite):
                    self._send_json(
                        401,
                        {"error": "Invalid, expired, revoked, or already-used admin invite code."},
                    )
                    return
                if str(invite["email"]).strip().lower() != email_val:
                    self._send_json(403, {"error": "This invite was issued for a different email address."})
                    return
                used = store.mark_invite_used(invite["code"], email_val, role="admin")
                if not used:
                    self._send_json(
                        401,
                        {"error": "Invalid, expired, revoked, or already-used admin invite code."},
                    )
                    return
                admin_user = store.grant_admin_access(
                    email_val,
                    name_val or email_val.split("@")[0],
                    invite.get("createdBy") or ADMIN_EMAIL,
                )
                if invite.get("githubLogin"):
                    admin_user = store.set_release_approver(email_val, invite["githubLogin"])
            elif code_val:
                if not passcode_allowed:
                    self._send_json(403, {"error": "Please sign in with an approved Google account."})
                    return

                if not ADMIN_INVITE_CODE or not hmac.compare_digest(
                    code_val.encode("utf-8"), ADMIN_INVITE_CODE.encode("utf-8")
                ):
                    self._send_json(401, {"error": "Invalid admin passcode."})
                    return
                admin_user = store.upsert_user(ADMIN_EMAIL, "Arcade Admin", "admin")
            else:
                self._send_json(400, {"error": "Admin authentication required."})
                return

            tok = create_session_token(admin_user)
            cookie_val = f"chai_admin_session={tok}; Max-Age={SESSION_TTL_SEC}; {self._cookie_flags()}"
            self._send_json(
                200,
                {
                    "token": tok,
                    "user": {"email": admin_user["email"], "name": admin_user["name"], "role": admin_user["role"]},
                    "overview": build_admin_analytics_payload(days=30),
                },
                extra_headers=[("Set-Cookie", cookie_val)],
            )
            return

        if pathname == "/api/analytics/logout":
            clear_cookie = f"chai_admin_session=; Max-Age=0; {self._cookie_flags()}"
            self._send_json(200, {"ok": True}, extra_headers=[("Set-Cookie", clear_cookie)])
            return

        if pathname == "/api/analytics/refresh-ranking":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 20, 60, strike=False):
                return
            if not self._current_admin():
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            store.refresh_daily_ranking_if_needed(force=True)
            self._send_json(200, build_admin_analytics_payload(days=30))
            return

        if pathname == "/api/analytics/host-silent":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 20, 60, strike=False):
                return
            if not self._current_admin():
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            if not store.set_host_silent_seconds(body.get("seconds")):
                message = f"Enter a whole number from {HOST_SILENT_MIN_SECONDS} to {HOST_SILENT_MAX_SECONDS}."
                self._send_json(400, {"error": message})
                return
            self._send_json(200, build_admin_analytics_payload(days=30))
            return

        if pathname == "/api/analytics/staging-report":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 20, 60, strike=False):
                return
            if not self._current_admin():
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            if not store.set_staging_report_url(body.get("url")):
                self._send_json(400, {"error": "Enter a full link that starts with https://."})
                return
            self._send_json(200, build_admin_analytics_payload(days=30))
            return

        if pathname == "/api/analytics/issue-priority":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 30, 60, strike=False):
                return
            admin_user = self._current_admin()
            if not admin_user:
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            issue_num = body.get("issueNumber")
            priority = str(body.get("priority") or "").strip()
            st_code, res = feedback_service.set_issue_priority(issue_num, priority)
            if st_code != 200:
                self._send_json(st_code, res)
                return
            self._send_json(200, build_admin_analytics_payload(days=30))
            return

        if pathname in ("/api/analytics/issue-reject", "/api/analytics/issue-reopen"):
            if not self._check_rate_limit("analytics_write", self._client_ip(), 30, 60, strike=False):
                return
            if not self._current_admin():
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            if pathname.endswith("-reject"):
                st_code, res = feedback_service.reject_issue(body.get("issueNumber"), body.get("reason"))
            else:
                st_code, res = feedback_service.reopen_issue(body.get("issueNumber"))
            if st_code != 200:
                self._send_json(st_code, res)
                return
            self._send_json(200, build_admin_analytics_payload(days=30))
            return

        if pathname == "/api/analytics/admin-invites":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 20, 60, strike=False):
                return
            admin_user = self._current_admin()
            if not admin_user:
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            email = str(body.get("email") or "").strip().lower()
            if not email:
                self._send_json(400, {"error": "Please enter an email address."})
                return
            if email == ADMIN_EMAIL:
                self._send_json(400, {"error": "That email is already the owner."})
                return
            if len(email) > 254 or not _ADMIN_EMAIL_RE.match(email):
                self._send_json(400, {"error": "Please enter a valid email address."})
                return
            github_login = str(body.get("githubLogin") or "").strip().lstrip("@")
            if github_login and admin_user["email"] != ADMIN_EMAIL:
                self._send_json(403, {"error": "Only the owner can choose who approves releases."})
                return
            if github_login and not _GITHUB_LOGIN_RE.match(github_login):
                self._send_json(400, {"error": "That is not a GitHub username."})
                return
            if _is_approved_admin(store.get_user(email)):
                if not github_login:
                    self._send_json(409, {"error": "That email already has admin access."})
                    return
                store.set_release_approver(email, github_login)
                self._send_json(200, {"overview": build_admin_analytics_payload(days=30)})
                return
            inv = store.create_admin_invite(email, created_by=admin_user["email"], github_login=github_login)
            self._send_json(
                200,
                {
                    "invite": {
                        "code": inv["code"],
                        "email": inv["email"],
                        "createdBy": inv["createdBy"],
                        "createdAt": int(inv["createdAt"]),
                        "expiresAt": int(inv["expiresAt"]),
                        "githubLogin": inv["githubLogin"],
                        "invitePath": _admin_invite_path(inv),
                    },
                    "overview": build_admin_analytics_payload(days=30),
                },
            )
            return

        if pathname == "/api/analytics/admin-invites/revoke":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 30, 60, strike=False):
                return
            if not self._current_admin():
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            code = str(body.get("code") or "").strip().upper()
            if not code:
                self._send_json(400, {"error": "Invite code is required."})
                return
            if not store.revoke_invite(code, role="admin"):
                self._send_json(404, {"error": "Pending admin invite not found."})
                return
            self._send_json(200, {"overview": build_admin_analytics_payload(days=30)})
            return

        if pathname == "/api/analytics/admins/remove":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 20, 60, strike=False):
                return
            if not self._current_admin():
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            email = str(body.get("email") or "").strip().lower()
            if not email:
                self._send_json(400, {"error": "Admin email is required."})
                return
            if email == ADMIN_EMAIL:
                self._send_json(403, {"error": "The owner account cannot be removed."})
                return
            removed = store.remove_admin(email)
            if not removed:
                self._send_json(404, {"error": "Invited admin not found."})
                return
            self._send_json(200, {"overview": build_admin_analytics_payload(days=30)})
            return

        # --- Privacy-safe GTM funnel, Daily Challenge & attribution event tracking (no PII/cookies) ---
        if pathname in ("/api/track", "/api/analytics/event"):
            if not self._check_rate_limit("track_event", self._client_ip(), 300, 60, strike=False):
                return
            ev = str(body.get("event") or "").strip().lower()
            if ev in ("daily_start", "daily_complete"):
                if not self._is_analytics_automation(body):
                    store.record_daily_challenge_event(ev)
                self._send_json(200, {"ok": True})
                return
            if ev not in ("visit", "share_click"):
                self._send_json(400, {"error": "Unsupported tracking event."})
                return
            if self._is_analytics_automation(body):
                self._send_json(200, {"ok": True})
                return
            attr = body.get("attribution") if isinstance(body.get("attribution"), dict) else body
            gid = str(body.get("gameId") or "").strip()[:64]
            store.record_funnel_event(ev, attribution=attr, game_id=gid)
            if ev == "visit":
                new_today = store.record_device(body.get("visitorId"), attribution=attr)
                self._record_place(visits=1, devices=int(new_today))
                self._record_visit_insights(body, new_device_today=new_today)
            self._send_json(200, {"ok": True})
            return

        if pathname == "/api/daily/answer":
            if not self._check_rate_limit("daily_answer", self._client_ip(), 60, 60, strike=False):
                return
            day, index = daily.parse_day(body.get("date")), body.get("index")
            if not day:
                self._send_json(400, {"error": "A new day has started. Reload the page for the new prompts."})
                return
            if type(index) is not int or not 0 <= index < daily.PROMPTS_PER_DAY or not str(body.get("answer") or "").strip():
                self._send_json(400, {"error": "Type an answer first."})
                return
            self._send_json(200, daily.score_answer(day, index, body["answer"]))
            return

        # --- Track solo / standalone game play for daily popularity ranking ---
        if pathname == "/api/arcade/track-play":
            if not self._check_rate_limit("track_play", self._client_ip(), 300, 60, strike=False):
                return
            gid = str(body.get("gameId") or "").strip()
            g = store.get_game(gid) if gid else None
            if not g or not g.get("published"):
                self._send_json(404, {"error": "Game not found."})
                return
            if not self._is_analytics_automation():
                store.record_game_activity(gid, rooms=1, players=1)
            self._send_json(200, {"ok": True})
            return

        # --- Room switch-game REST endpoint (keep everyone in room) ---
        switch_match = re.match(r"^/api/rooms/([A-Za-z0-9]{2,8})/switch-game$", pathname)
        if switch_match:
            client_ip = self._client_ip()
            if not self._check_rate_limit("action", client_ip, 1800, 60, strike=False):
                return
            room_code = switch_match.group(1).upper()
            payload = dict(body)
            payload["type"] = "switch_game"
            payload["code"] = room_code
            status, resp = handle_action(payload, user=self._current_user())
            self._send_json(status, resp)
            return

        # --- Room actions ---
        if pathname == "/api/action":
            client_ip = self._client_ip()
            if not self._check_rate_limit("action", client_ip, 1800, 60, strike=False):
                return
            action_type = str(body.get("type") or "").strip()
            if action_type == "create_room":
                if not self._check_rate_limit("create_room", client_ip, 100, 60, strike=False):
                    return
                if self._is_analytics_automation(body):
                    body["testRoom"] = True
            if action_type == "join_room" and not self._check_rate_limit("join_room", client_ip, 300, 60, strike=False):
                return
            if action_type in ("dd_revalidate", "starshot_revalidate") and not self._check_rate_limit("starshot_revalidate", client_ip, 100, 60, strike=False):
                return
            actor_id = str(body.get("clientId") or "").strip()
            was_device_seen = (
                store.has_device_today(actor_id)
                if action_type in ("create_room", "join_room", "join_as_player", "reset_game", "play_again") and actor_id
                else False
            )
            status, resp = handle_action(body, user=self._current_user(), count_place=self._record_place)
            self._record_action_insights(action_type, body, status, resp, was_device_seen_before=was_device_seen)
            self._send_json(status, resp)
            return

        # --- Direct GitHub Feedback (Feature Requests & Bug Reports) ---
        if pathname in ("/api/feedback/submit", "/api/feature-request"):
            client_ip = self._client_ip()
            if not self._check_rate_limit("feedback_submit", client_ip, 30, 60, strike=False):
                return
            ctx = body.get("context") if isinstance(body.get("context"), dict) else {}
            if not ctx and (body.get("gameId") or body.get("gameTitle")):
                ctx = {
                    "gameId": body.get("gameId") or "",
                    "gameTitle": body.get("gameTitle") or "",
                }
            client_id = str(body.get("clientId") or "").strip()
            actor_key = f"{client_ip}:{client_id}" if client_id else client_ip
            status, resp = feedback_service.submit_feedback(
                kind=str(body.get("kind") or "feature"),
                title=str(body.get("title") or ""),
                details=str(body.get("details") or ""),
                context=ctx,
                contact=str(body.get("contact") or ""),
                client_id=client_id,
                force_new=bool(body.get("forceNew")),
                ask_first=bool(body.get("askFirst")),
                honeypot=str(body.get("website") or ""),
                actor_key=actor_key,
            )
            self._send_json(status, resp)
            return

        if pathname == "/api/feedback/upvote":
            client_ip = self._client_ip()
            if not self._check_rate_limit("feedback_upvote", client_ip, 30, 60, strike=False):
                return
            ctx = body.get("context") if isinstance(body.get("context"), dict) else None
            status, resp = feedback_service.upvote_issue(
                issue_id=str(body.get("issueId") or body.get("number") or ""),
                client_id=str(body.get("clientId") or ""),
                extra_details=str(body.get("details") or ""),
                context=ctx,
                contact=str(body.get("contact") or ""),
                is_auto_merge=False,
                actor_key=client_ip,
            )
            self._send_json(status, resp)
            return

        if pathname.startswith(("/api/studio/", "/api/admin/", "/api/auth/")):
            self._send_json(
                410,
                {"error": "Creator Mode has been retired in favor of direct GitHub Feedback & Bug Reports (/feedback)."},
            )
            return

        self._send_json(404, {"error": "Not found."})


class ArcadeHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        """The default report of a failed request names the peer. The logs never hold an address."""
        error = sys.exc_info()[1]
        if not isinstance(error, ConnectionError):
            print(f"[server] request failed: {type(error).__name__}", file=sys.stderr, flush=True)
            traceback.print_exc()


def run_server():
    ticker = threading.Thread(target=background_ticker, daemon=True)
    ticker.start()
    threading.Thread(target=watch_live_revision, daemon=True).start()

    server = ArcadeHTTPServer(("0.0.0.0", PORT), GreatMindsHandler)

    def _handle_shutdown(signum, _frame):
        saved = begin_graceful_drain()
        print(f"\n[blue-green] Received signal {signum}: flushed {saved} live room snapshot(s) and draining SSE...", flush=True)
        threading.Thread(target=server.shutdown, daemon=True).start()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _handle_shutdown)
        except (ValueError, OSError):
            pass

    lan_ip = get_lan_ip()
    print("")
    print("  Chilling with Chai is running!")
    print(f"  Local:   http://localhost:{PORT}")
    print(f"  Network: http://{lan_ip}:{PORT}  (open on TV, iPad, or phones!)")
    print("")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        begin_graceful_drain()
    finally:
        print("\nShutting down Arcade...", flush=True)
        server.server_close()


if __name__ == "__main__":
    run_server()
