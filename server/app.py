"""Zero-dependency Python 3 server for the Community Game Arcade (HTTP + SSE)."""

import html
import json
import mimetypes
import os
import queue
import re
import signal
import socket
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse
import urllib.request

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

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
    merge_groups,
    remove_player,
    rename_player,
    reset_game,
    serialize_room_for_client,
    skip_prompt,
    split_player_from_group,
    starshot_needs_live_validation,
    starshot_override_tier,
    start_round,
    submit_answer,
    submit_vote,
    trivia_randomize_teams,
    trivia_set_scribe,
    trivia_set_team,
    trivia_update_mode,
    unlock_answer,
)
from server.github_feedback import feedback_service
from server.live_validator import validate_new_answer_realtime
from server.prompts import create_shuffled_deck
from server.room_persistence import room_snapshots
from server.security import (
    abuse_guard,
    is_allowed_origin,
    is_probe_path,
    is_suspicious_user_agent,
    rate_limiter,
    resolve_client_ip,
)
from server.store import ADMIN_EMAIL, THEMES, store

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


def _parse_pr_numbers(raw: str) -> List[int]:
    nums = set()
    for part in str(raw or "").replace(" ", ",").split(","):
        clean = part.strip().lstrip("#")
        if clean.isdigit():
            val = int(clean)
            if val > 0:
                nums.add(val)
    return sorted(nums)


def get_deploy_git_info() -> Dict:
    single_pr = (os.environ.get("STAGING_PR_NUMBER") or os.environ.get("DEPLOY_PR_NUMBER") or "").strip()[:20]
    multi_prs = (os.environ.get("STAGING_PR_NUMBERS") or os.environ.get("DEPLOY_PR_NUMBERS") or "").strip()[:200]
    staged_prs = _parse_pr_numbers(f"{multi_prs},{single_pr}")
    resolved_single = single_pr or (str(staged_prs[0]) if len(staged_prs) == 1 else "")
    return {
        "gitRef": (os.environ.get("STAGING_GIT_REF") or os.environ.get("DEPLOY_GIT_REF") or "").strip()[:120],
        "gitSha": (os.environ.get("STAGING_GIT_SHA") or os.environ.get("DEPLOY_GIT_SHA") or "").strip()[:64],
        "prNumber": resolved_single,
        "stagedPrNumbers": staged_prs,
    }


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


def _build_staging_validation_snapshot(git_sha: str, current_rev: str) -> Dict:
    val = store.get_staging_validation()
    val_sha = str(val.get("gitSha") or "").strip()
    val_rev = str(val.get("revision") or "").strip()
    stale = False
    if val.get("status") == "validated":
        if val_sha and git_sha and val_sha != git_sha:
            stale = True
        elif not val_sha and val_rev and current_rev and val_rev != current_rev:
            stale = True
    return {**val, "stale": stale}


def get_effective_staging_info(force_refresh: bool = False) -> Dict:
    """Return live Staging deployment info (from local env on Staging, or Staging /api/health on Production)."""
    git_info = get_deploy_git_info()
    if is_staging_env():
        cur_rev = (os.environ.get("K_REVISION") or "local").strip()
        return {
            "stagedPrNumbers": list(git_info["stagedPrNumbers"]),
            "revision": cur_rev,
            "gitRef": git_info["gitRef"],
            "gitSha": git_info["gitSha"],
            "reachable": True,
            "gameplayValidation": _build_staging_validation_snapshot(git_info["gitSha"], cur_rev),
        }
    sh = fetch_staging_health(force_refresh=force_refresh)
    raw_prs = sh.get("stagedPrNumbers")
    staged_prs: List[int] = []
    if isinstance(raw_prs, list):
        staged_prs = sorted(
            {
                int(x)
                for x in raw_prs
                if str(x).strip().lstrip("#").isdigit() and int(str(x).strip().lstrip("#")) > 0
            }
        )
    elif sh.get("prNumber"):
        staged_prs = _parse_pr_numbers(str(sh.get("prNumber")))
    if not staged_prs and git_info["stagedPrNumbers"]:
        staged_prs = list(git_info["stagedPrNumbers"])
    gp_val = sh.get("gameplayValidation") if isinstance(sh.get("gameplayValidation"), dict) else None
    return {
        "stagedPrNumbers": staged_prs,
        "revision": str(sh.get("revision") or "").strip(),
        "gitRef": str(sh.get("gitRef") or "").strip(),
        "gitSha": str(sh.get("gitSha") or "").strip(),
        "reachable": bool(sh.get("status")),
        "gameplayValidation": gp_val,
    }
ALLOWED_ORIGINS = tuple(
    o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()
)
_live_validator_sem = threading.BoundedSemaphore(16)

state_lock = threading.RLock()
rooms: Dict[str, Dict] = {}
subscribers: Dict[str, List[Tuple[str, "queue.Queue"]]] = {}
sse_ip_counts: Dict[str, int] = {}
SERVER_STARTED_AT = time.time()
is_draining = False


def get_or_restore_room(code: str) -> Optional[Dict]:
    """Return an active room from memory, lazily hydrating from shared snapshot storage on Blue/Green cutover."""
    clean = str(code or "").strip().upper()
    if not clean:
        return None
    room = rooms.get(clean)
    if room is not None:
        return room
    restored = room_snapshots.load_room(clean)
    if restored is not None:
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
        active_sse = sum(sse_ip_counts.values())
        unique_ips = len(sse_ip_counts)
    current_rev = os.environ.get("K_REVISION") or "local"
    staging_env = is_staging_env()
    git_info = get_deploy_git_info()
    promo = store.get_promotion_approval()
    approved_rev = promo.get("revision") or ""
    if staging_env:
        promo_pending = (
            promo.get("status") == "approved"
            and bool(approved_rev)
            and approved_rev == current_rev
        )
    else:
        promo_pending = promo.get("status") == "approved" and bool(approved_rev)
    promo_pr_nums = (
        sorted(
            {
                int(p["number"])
                for p in (promo.get("approvedPrs") or [])
                if isinstance(p, dict) and str(p.get("number") or "").isdigit() and int(p["number"]) > 0
            }
        )
        if promo_pending
        else []
    )
    if promo_pending and not promo_pr_nums:
        fallback_pr = promo.get("prNumber") or git_info["prNumber"]
        if str(fallback_pr or "").isdigit() and int(fallback_pr) > 0:
            promo_pr_nums = [int(fallback_pr)]
    promo_pr_single = (
        str(promo_pr_nums[0])
        if promo_pr_nums
        else ((promo.get("prNumber") or git_info["prNumber"]) if promo_pending else "")
    )
    payload = {
        "status": "draining" if is_draining else "ok",
        "environment": "staging" if staging_env else "production",
        "revision": current_rev,
        "gitRef": git_info["gitRef"],
        "gitSha": git_info["gitSha"],
        "prNumber": git_info["prNumber"],
        "stagedPrNumbers": git_info["stagedPrNumbers"],
        "draining": bool(is_draining),
        "activeRooms": active_rooms,
        "activePlayers": active_players,
        "activeSse": active_sse,
        "uniqueLiveIps": unique_ips,
        "uptimeSeconds": int(max(0, time.time() - SERVER_STARTED_AT)),
        "promotionPending": promo_pending,
        "promotionRevision": approved_rev if promo_pending else "",
        "promotionGitRef": (promo.get("gitRef") or git_info["gitRef"]) if promo_pending else "",
        "promotionGitSha": (promo.get("gitSha") or git_info["gitSha"]) if promo_pending else "",
        "promotionPrNumber": promo_pr_single,
        "promotionPrNumbers": promo_pr_nums,
    }
    if staging_env:
        payload["gameplayValidation"] = _build_staging_validation_snapshot(git_info["gitSha"], current_rev)
    return payload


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
            players = room.get("players") or []
            connected = sum(1 for p in players if p.get("connected", True))
            sse_cnt = len(subscribers.get(code, []))
            gid = str(room.get("gameId") or "")
            raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
            live_rooms_list.append(
                {
                    "code": code,
                    "gameId": gid,
                    "gameTitle": room.get("gameTitle") or gid or "Party Game",
                    "gameIcon": room.get("gameIcon") or "🎮",
                    "template": room.get("template") or "",
                    "phase": room.get("phase") or Phases.LOBBY,
                    "round": int(room.get("round") or 0),
                    "playerCount": len(players),
                    "connectedCount": connected,
                    "sseCount": sse_cnt,
                    "maxPlayers": max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max))),
                    "createdAt": int(room.get("createdAt") or now_ms),
                    "updatedAt": int(room.get("updatedAt") or now_ms),
                    "idleSeconds": max(0, int((now_ms - int(room.get("updatedAt") or now_ms)) / 1000)),
                }
            )
            if gid:
                slot = live_by_game.setdefault(gid, {"rooms": 0, "players": 0})
                slot["rooms"] += 1
                slot["players"] += len(players)

    live_rooms_list.sort(key=lambda r: (-r["playerCount"], -r["updatedAt"]))
    for g in store_data.get("games", []):
        live_slot = live_by_game.get(g["id"]) or {"rooms": 0, "players": 0}
        g["liveRooms"] = live_slot["rooms"]
        g["livePlayers"] = live_slot["players"]

    # Feedback snapshot (non-blocking, uses cached list unless force_refresh=True)
    closed_issues_list: List[Dict] = []
    try:
        closed_res = feedback_service.list_closed_issues(limit=20, force_refresh=force_refresh)
        closed_issues_list = list(closed_res.get("issues") or [])
    except Exception:
        closed_issues_list = []

    try:
        fb = feedback_service.list_open_issues(limit=30, force_refresh=force_refresh)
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
        }

    promo = store.get_promotion_approval()
    staging_env = is_staging_env()
    git_info = get_deploy_git_info()
    staging_info = get_effective_staging_info(force_refresh=force_refresh)
    raw_staged_pr_nums = list(staging_info["stagedPrNumbers"])
    raw_approved_pr_nums = list(health.get("promotionPrNumbers") or [])
    approved_pr_meta = {
        int(p["number"]): p
        for p in (promo.get("approvedPrs") or [])
        if isinstance(p, dict) and str(p.get("number") or "").isdigit()
    }

    open_prs_raw: List[Dict] = []
    merged_prs_list: List[Dict] = []
    gh_repo = "sivaedupuganti/chilling-with-chai"
    open_github_ok = False
    open_pr_nums = set()
    try:
        pr_res = feedback_service.list_open_pull_requests(limit=25, force_refresh=force_refresh)
        gh_repo = pr_res.get("repo") or gh_repo
        open_github_ok = bool(pr_res.get("githubOk"))
        for pr in pr_res.get("pullRequests") or []:
            num = int(pr["number"])
            open_pr_nums.add(num)
            open_prs_raw.append(pr)
    except Exception:
        open_pr_nums = set()

    merged_pr_nums = set()
    try:
        merged_res = feedback_service.list_merged_pull_requests(limit=20, force_refresh=force_refresh)
        gh_repo = merged_res.get("repo") or gh_repo
        for pr in merged_res.get("pullRequests") or []:
            num = int(pr["number"])
            merged_pr_nums.add(num)
            merged_prs_list.append(
                {
                    "number": num,
                    "title": pr.get("title") or f"PR #{num}",
                    "summary": pr.get("summary") or "",
                    "branch": pr.get("branch") or "",
                    "sha": pr.get("sha") or "",
                    "url": pr.get("url") or f"https://github.com/{gh_repo}/pull/{num}",
                    "mergedAt": pr.get("mergedAt") or "",
                    "updatedAt": pr.get("updatedAt") or "",
                    "labels": list(pr.get("labels") or []),
                    "linkedIssueNumber": int(pr.get("linkedIssueNumber") or 0),
                }
            )
    except Exception:
        pass

    # Filter out already-merged (or closed) PRs so Staging never displays PRs already shipped to Prod
    if open_github_ok:
        staged_pr_nums = [n for n in raw_staged_pr_nums if n in open_pr_nums and n not in merged_pr_nums]
        active_approved_pr_nums = [n for n in raw_approved_pr_nums if n in open_pr_nums and n not in merged_pr_nums]
    else:
        staged_pr_nums = [n for n in raw_staged_pr_nums if n not in merged_pr_nums]
        active_approved_pr_nums = [n for n in raw_approved_pr_nums if n not in merged_pr_nums]

    staged_pr_set = set(staged_pr_nums)
    approved_pr_set = set(active_approved_pr_nums)
    if raw_approved_pr_nums and not active_approved_pr_nums:
        health["promotionPending"] = False
        health["promotionPrNumbers"] = []
        health["promotionPrNumber"] = ""
    elif active_approved_pr_nums != raw_approved_pr_nums:
        health["promotionPrNumbers"] = active_approved_pr_nums
        health["promotionPrNumber"] = str(active_approved_pr_nums[0]) if active_approved_pr_nums else ""

    open_prs_list: List[Dict] = []
    for pr in open_prs_raw:
        num = int(pr["number"])
        open_prs_list.append(
            {
                "number": num,
                "title": pr.get("title") or f"PR #{num}",
                "summary": pr.get("summary") or "",
                "branch": pr.get("branch") or "",
                "sha": pr.get("sha") or "",
                "draft": bool(pr.get("draft")),
                "url": pr.get("url") or f"https://github.com/{gh_repo}/pull/{num}",
                "updatedAt": pr.get("updatedAt") or "",
                "labels": list(pr.get("labels") or []),
                "linkedIssueNumber": int(pr.get("linkedIssueNumber") or 0),
                "onStaging": num in staged_pr_set,
                "approved": num in approved_pr_set,
            }
        )

    # Only fall back to staged_pr_nums when GitHub API is unavailable, and never re-add already merged PRs
    if not open_github_ok:
        for num in staged_pr_nums:
            if num not in open_pr_nums and num not in merged_pr_nums:
                meta = approved_pr_meta.get(num) or {}
                open_prs_list.append(
                    {
                        "number": num,
                        "title": meta.get("title") or f"PR #{num}",
                        "summary": "",
                        "branch": meta.get("branch") or (git_info["gitRef"] if len(staged_pr_nums) == 1 else ""),
                        "sha": meta.get("sha") or (git_info["gitSha"] if len(staged_pr_nums) == 1 else ""),
                        "draft": True,
                        "url": f"https://github.com/{gh_repo}/pull/{num}",
                        "updatedAt": "",
                        "labels": [],
                        "linkedIssueNumber": 0,
                        "onStaging": True,
                        "approved": num in approved_pr_set,
                    }
                )
    open_prs_list.sort(key=lambda p: (0 if p["onStaging"] else 1, -int(p["number"])))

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
        "liveRooms": live_rooms_list,
        "summary": store_data["summary"],
        "timeline": store_data["timeline"],
        "games": store_data["games"],
        "ranking": store_data["ranking"],
        "growth": store_data["growth"],
        "feedback": feedback_summary,
        "deployment": {
            "environment": "staging" if staging_env else "production",
            "isStaging": staging_env,
            "productionUrl": PRODUCTION_URL,
            "stagingUrl": STAGING_URL,
            "gitRef": git_info["gitRef"],
            "gitSha": git_info["gitSha"],
            "prNumber": git_info["prNumber"],
            "stagedPrNumbers": staged_pr_nums,
            "stagingSynced": len(staged_pr_nums) == 0,
            "stagingRevision": staging_info["revision"],
            "stagingGitRef": staging_info["gitRef"],
            "stagingGitSha": staging_info["gitSha"],
            "stagingReachable": staging_info["reachable"],
            "stagingValidation": staging_info.get("gameplayValidation"),
            "openPrs": open_prs_list,
            "mergedPrs": merged_prs_list,
            "promotion": promo,
        },
    }


def begin_graceful_drain() -> int:
    """Flush all active rooms to shared storage and instruct SSE clients to seamlessly reconnect."""
    global is_draining
    is_draining = True
    with state_lock:
        snapshot_copy = dict(rooms)
        saved = room_snapshots.flush_dirty(snapshot_copy, force_all=True)
        for subs in list(subscribers.values()):
            for _cid, q in list(subs):
                try:
                    q.put_nowait({"type": "reconnect"})
                except queue.Full:
                    pass
    return saved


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


def _maybe_record_room_activated(room: Dict) -> None:
    if room.get("isPreview") or room.get("_funnelActivated"):
        return
    real_players = sum(1 for p in room.get("players", []) if not p.get("isBot"))
    if real_players >= 2 and int(room.get("round") or 0) >= 1:
        room["_funnelActivated"] = True
        store.record_funnel_event(
            "room_activated",
            attribution=room.get("attribution"),
            game_id=str(room.get("gameId") or ""),
        )


def _maybe_record_game_completed(room: Dict) -> None:
    if room.get("isPreview") or room.get("_funnelCompleted"):
        return
    if room.get("phase") == Phases.FINISHED:
        room["_funnelCompleted"] = True
        store.record_funnel_event(
            "game_completed",
            attribution=room.get("attribution"),
            game_id=str(room.get("gameId") or ""),
        )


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
            "room": serialize_room_for_client(room, client_id),
            "event": event,
            "payload": payload,
        }
        try:
            q.put_nowait(message)
        except queue.Full:
            pass


def ensure_room_host(room: Dict) -> None:
    connected_ids = {cid for cid, _ in subscribers.get(room["code"], [])}
    if room["hostId"] in connected_ids:
        return
    if connected_ids:
        room["hostId"] = next(iter(connected_ids))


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


def background_ticker() -> None:
    last_cleanup = time.time()
    last_rank_check = time.time()
    last_snapshot_flush = time.time()
    while True:
        time.sleep(0.3)
        now_ms = int(time.time() * 1000)
        to_broadcast = []
        with state_lock:
            for room in list(rooms.values()):
                if room.get("roundEndsAt") and now_ms >= room["roundEndsAt"]:
                    if room["phase"] == Phases.WRITING:
                        enter_reveal(room)
                        trigger_pending_starshot_validations(room)
                        to_broadcast.append((room, "reveal" if room["phase"] == Phases.REVEAL else "voting_started"))
                    elif room["phase"] == Phases.VOTING:
                        finalize_round_scores(room)
                        to_broadcast.append((room, "game_finished" if room["phase"] == Phases.FINISHED else "scored"))

            if time.time() - last_cleanup > 600:
                last_cleanup = time.time()
                max_age_ms = 6 * 60 * 60 * 1000
                for code in list(rooms.keys()):
                    if not subscribers.get(code) and now_ms - rooms[code]["updatedAt"] > max_age_ms:
                        rooms.pop(code, None)
                        subscribers.pop(code, None)
                        room_snapshots.mark_deleted(code)
                room_snapshots.cleanup_expired_files(now_ms=now_ms)

            if time.time() - last_snapshot_flush >= 2.0:
                last_snapshot_flush = time.time()
                snapshot_copy = dict(rooms)
            else:
                snapshot_copy = None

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


def handle_action(data: Dict, user: Optional[Dict] = None) -> Tuple[int, Dict]:
    action_type = str(data.get("type") or "").strip()
    client_id = str(data.get("clientId") or "").strip() or f"c-{int(time.time() * 1000)}"
    code = str(data.get("code") or "").upper().strip()

    with state_lock:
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
                joined_host = bool(data.get("joinAsPlayer") and data.get("name"))
                store.record_game_activity(game_id, rooms=1, players=1 if joined_host else 0)

            new_code = generate_room_code(set(rooms.keys()))
            room = create_room(new_code, client_id, game_config=game_config)
            room["attribution"] = store.normalize_attribution(data.get("attribution"))
            room["_funnelActivated"] = False
            room["_funnelCompleted"] = False
            rooms[new_code] = room
            if not room.get("isPreview"):
                store.record_funnel_event(
                    "room_created",
                    attribution=room["attribution"],
                    game_id=game_id,
                    host_id=client_id,
                )
            if data.get("joinAsPlayer") and data.get("name"):
                add_or_reconnect_player(room, client_id, data.get("name", ""))
            room_snapshots.mark_dirty(new_code)
            return 200, {
                "type": "joined",
                "code": new_code,
                "clientId": client_id,
                "role": "host",
                "room": serialize_room_for_client(room, client_id),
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
                ensure_room_host(room)
                resp = {
                    "type": "joined",
                    "code": clean_code,
                    "clientId": client_id,
                    "role": "display",
                    "room": serialize_room_for_client(room, client_id),
                }
                broadcast_room(room)
                return 200, resp

            raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
            max_players = max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max)))
            already_in = any(p["id"] == client_id for p in room["players"])
            if not already_in and len(room["players"]) >= max_players:
                return 409, {"type": "error", "message": f"This room is full ({max_players} players max)."}
            player = add_or_reconnect_player(room, client_id, data.get("name", ""))
            if not already_in and not room.get("isPreview") and room.get("gameId"):
                store.record_game_activity(room["gameId"], players=1)
            _maybe_record_room_activated(room)
            broadcast_room(room, event="player_joined", payload={"name": player["name"]})
            return 200, {
                "type": "joined",
                "code": clean_code,
                "clientId": client_id,
                "role": "player",
                "room": serialize_room_for_client(room, client_id),
            }

        room = get_or_restore_room(code)
        if not room:
            if action_type == "rejoin":
                return 200, {"type": "session_expired"}
            return 404, {"type": "error", "message": "Room not found or expired."}

        if action_type == "rejoin":
            player = next((p for p in room["players"] if p["id"] == client_id), None)
            if player:
                player["connected"] = True
                broadcast_room(room)
            return 200, {"type": "state", "room": serialize_room_for_client(room, client_id)}

        if action_type == "leave_room":
            was_host = client_id == room["hostId"]
            remove_player(room, client_id)
            if was_host:
                ensure_room_host(room)
            room_code = room.get("code") or code
            if not room["players"] and not subscribers.get(room_code):
                rooms.pop(room_code, None)
                subscribers.pop(room_code, None)
                room_snapshots.mark_deleted(room_code)
            else:
                broadcast_room(room)
            return 200, {"type": "left"}

        if action_type == "update_settings":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can change settings."}
            target = data.get("targetScore")
            if isinstance(target, int) and 3 <= target <= 1000:
                room["settings"]["targetScore"] = target
            timer = data.get("timerSeconds")
            timer_provided = isinstance(timer, int) and timer in (0, 15, 20, 25, 30, 45, 60, 90)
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
            custom = data.get("customPrompts")
            if isinstance(custom, list):
                room["settings"]["customPrompts"] = [
                    str(s or "").strip() for s in custom if str(s or "").strip()
                ][:50]
                if room["phase"] == Phases.LOBBY and room.get("template") == "blank-slate":
                    room["deck"] = create_shuffled_deck(room["settings"]["customPrompts"])
                    room["deckIndex"] = 0
            room["updatedAt"] = int(time.time() * 1000)
            broadcast_room(room)
            return 200, {"ok": True, "room": serialize_room_for_client(room, client_id)}

        if action_type == "join_as_player":
            raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or DEFAULT_MAX_PLAYERS
            max_players = max(2, min(MAX_PLAYERS_PER_ROOM, int(raw_max)))
            already_in = any(p["id"] == client_id for p in room["players"])
            if not already_in and len(room["players"]) >= max_players:
                return 409, {"type": "error", "message": f"This room is full ({max_players} players max)."}
            player = add_or_reconnect_player(room, client_id, data.get("name", ""))
            if not already_in and not room.get("isPreview") and room.get("gameId"):
                store.record_game_activity(room["gameId"], players=1)
            _maybe_record_room_activated(room)
            broadcast_room(room, event="player_joined", payload={"name": player["name"]})
            return 200, {"ok": True, "room": serialize_room_for_client(room, client_id)}

        if action_type == "rename_player":
            player = rename_player(room, client_id, data.get("name", ""))
            if not player:
                return 400, {"type": "error", "message": "Enter a valid name."}
            broadcast_room(room, event="player_renamed", payload={"name": player["name"]})
            return 200, {"ok": True, "room": serialize_room_for_client(room, client_id)}

        if action_type == "kick_player":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can remove players."}
            remove_player(room, str(data.get("playerId") or ""))
            broadcast_room(room)
            return 200, {"ok": True}

        if action_type == "add_bots":
            if not room.get("isPreview"):
                return 403, {"type": "error", "message": "Simulated players are only available while testing in the design stage."}
            added = add_bot_players(room, count=int(data.get("count") or 2))
            if room["phase"] in (Phases.WRITING, Phases.VOTING):
                auto_play_bots_for_phase(room)
            broadcast_room(room, event="player_joined", payload={"name": f"{len(added)} bot(s)"})
            return 200, {"ok": True, "room": serialize_room_for_client(room, client_id)}

        if action_type in ("start_game", "next_round"):
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can start the game."}
            if room.get("template") == "codenames":
                ok_start, start_err = codenames_validate_start(room)
                if not ok_start:
                    return 400, {"type": "error", "message": start_err}
            elif len(room["players"]) < 2:
                add_bot_players(room, count=2 - len(room["players"]))
            if action_type == "start_game" and room["phase"] != Phases.LOBBY:
                if not room.get("isPreview") and (room.get("_funnelCompleted") or int(room.get("round") or 0) >= 1):
                    store.record_funnel_event(
                        "replay",
                        attribution=room.get("attribution"),
                        game_id=str(room.get("gameId") or ""),
                    )
                room["_funnelCompleted"] = False
                reset_game(room)
            start_round(room)
            if not room.get("isPreview") and room.get("gameId"):
                store.record_game_activity(room["gameId"], rounds=1)
            _maybe_record_room_activated(room)
            auto_play_bots_for_phase(room)
            broadcast_room(room, event="round_started")
            return 200, {"ok": True}

        if action_type == "skip_prompt":
            if skip_prompt(room):
                auto_play_bots_for_phase(room)
                broadcast_room(room, event="prompt_skipped")
            return 200, {"ok": True}

        if action_type == "submit_answer":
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

        if action_type == "reveal_now":
            if room["phase"] == Phases.WRITING:
                enter_reveal(room)
                trigger_pending_starshot_validations(room)
                broadcast_room(
                    room,
                    event="voting_started" if room["phase"] == Phases.VOTING else "reveal",
                )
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

        if action_type in ("reset_game", "play_again"):
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can reset the game."}
            if not room.get("isPreview") and (room.get("_funnelCompleted") or int(room.get("round") or 0) >= 1):
                store.record_funnel_event(
                    "replay",
                    attribution=room.get("attribution"),
                    game_id=str(room.get("gameId") or ""),
                )
            room["_funnelCompleted"] = False
            reset_game(room)
            broadcast_room(room, event="game_reset")
            return 200, {"ok": True}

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
        if gid:
            entries.append((f"{origin}/game/{gid}", "weekly", "0.8"))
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

    def log_message(self, format, *args):
        if args and str(args[1]).startswith(("4", "5")):
            super().log_message(format, *args)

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
        if (
            user
            and user.get("role") == "admin"
            and str(user.get("email") or "").strip().lower() == ADMIN_EMAIL
        ):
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

    def _read_json(self) -> Optional[Dict]:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            return None
        if length <= 0 or length > 512 * 1024:
            return None
        try:
            parsed = json.loads(self.rfile.read(length).decode("utf-8"))
            return parsed if isinstance(parsed, dict) else None
        except (ValueError, UnicodeDecodeError):
            return None

    def _client_ip(self) -> str:
        remote = self.client_address[0] if self.client_address else "unknown"
        return resolve_client_ip(remote, self.headers.get("X-Forwarded-For") or "")

    def _send_security_headers(self, frame_options: str = "DENY") -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", frame_options)
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
        self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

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
            with state_lock:
                room = get_or_restore_room(code)
                if not room or not client_id:
                    self._send_json(404, {"type": "session_expired"})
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
                player = next((p for p in room["players"] if p["id"] == client_id), None)
                if player:
                    player["connected"] = True
                initial = {
                    "type": "state",
                    "room": serialize_room_for_client(room, client_id),
                    "event": None,
                }
                broadcast_room(room)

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
                        msg = q.get(timeout=15)
                        self.wfile.write(f"data: {json.dumps(msg)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        if msg.get("type") == "reconnect":
                            break
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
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
                        ensure_room_host(room)
                        broadcast_room(room)
            return

        if pathname in ("/admin", "/analytics", "/releases", "/issues") and is_staging_env() and PRODUCTION_URL:
            self.send_response(302)
            self.send_header("Location", f"{PRODUCTION_URL}/admin#releases")
            self.send_header("Content-Length", "0")
            self._send_security_headers()
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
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

        if pathname in ("/", "/tv", "/play", "/host", "/feedback", "/report", "/bugs", "/ideas", "/studio", "/invites", "/admin", "/analytics", "/releases", "/issues") or pathname.startswith(("/studio/", "/game/", "/room/", "/play/")):
            index_path = PUBLIC_DIR / "index.html"
            if not index_path.is_file():
                self.send_error(404, "Not found")
                return
            rendered = render_seo_index_html(
                index_path.read_text(encoding="utf-8"),
                pathname=pathname,
                query=parsed.query,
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

        body = self._read_json()
        if body is None:
            self._send_json(400, {"error": "Invalid JSON body."})
            return

        # --- Admin Analytics Auth & Controls (strictly owner-only, Production only) ---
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
            google_on = bool(GOOGLE_CLIENT_ID)

            admin_user = None
            if id_token:
                if not google_on:
                    self._send_json(400, {"error": "Google sign-in is not configured."})
                    return
                info = verify_google_id_token(id_token)
                if not info or not info.get("email"):
                    self._send_json(401, {"error": "Invalid Google sign-in token."})
                    return
                if info["email"].lower() != ADMIN_EMAIL:
                    self._send_json(403, {"error": "Access restricted to the arcade owner."})
                    return
                admin_user = store.upsert_user(
                    ADMIN_EMAIL,
                    info.get("name") or "Arcade Admin",
                    "admin",
                    info.get("picture") or "",
                )
            elif code_val:
                if google_on and not is_passcode_fallback_allowed():
                    self._send_json(403, {"error": "Please sign in with the owner Google account."})
                    return
                import hmac as _hmac

                if not ADMIN_INVITE_CODE or not _hmac.compare_digest(code_val, ADMIN_INVITE_CODE):
                    self._send_json(401, {"error": "Invalid admin passcode."})
                    return
                admin_user = store.upsert_user(ADMIN_EMAIL, "Arcade Admin", "admin")
            else:
                self._send_json(400, {"error": "Owner authentication required."})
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

        if pathname == "/api/analytics/promotion":
            if not self._check_rate_limit("analytics_write", self._client_ip(), 20, 60, strike=False):
                return
            admin_user = self._current_admin()
            if not admin_user:
                self._send_json(401, {"error": "Admin sign-in required."})
                return
            action = str(body.get("action") or "").strip().lower()
            git_info = get_deploy_git_info()
            staging_info = get_effective_staging_info(force_refresh=True)
            server_rev = (os.environ.get("K_REVISION") or "").strip()
            rev = (
                staging_info["revision"]
                or (server_rev if (is_staging_env() and server_rev) else "")
                or str(body.get("revision") or server_rev or "local").strip()
            )
            admin_email = admin_user.get("email") or ADMIN_EMAIL

            if action == "approve_pr":
                try:
                    pr_num = int(body.get("prNumber") or 0)
                except (TypeError, ValueError):
                    pr_num = 0
                if pr_num <= 0:
                    self._send_json(400, {"error": "Valid prNumber is required."})
                    return
                staged_prs = staging_info["stagedPrNumbers"]
                if staged_prs and pr_num not in staged_prs:
                    self._send_json(400, {"error": f"PR #{pr_num} is not deployed on Staging yet. Deploy it to Staging before approving."})
                    return
                try:
                    merged_res = feedback_service.list_merged_pull_requests(limit=15, force_refresh=False)
                    if any(int(p.get("number") or 0) == pr_num for p in (merged_res.get("pullRequests") or [])):
                        self._send_json(400, {"error": f"PR #{pr_num} is already merged and cannot be marked for publish."})
                        return
                except Exception:
                    pass
                pr_branch = str(body.get("branch") or "").strip()
                pr_sha = str(body.get("sha") or "").strip()
                pr_title = str(body.get("title") or "").strip()
                try:
                    store.approve_pr_for_promotion(
                        rev,
                        pr_num,
                        admin_email,
                        branch=pr_branch,
                        sha=pr_sha,
                        title=pr_title,
                        git_ref=staging_info["gitRef"] or git_info["gitRef"] or str(body.get("gitRef") or "").strip(),
                        git_sha=staging_info["gitSha"] or git_info["gitSha"] or str(body.get("gitSha") or "").strip(),
                    )
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, build_admin_analytics_payload(days=30))
                return

            if action == "unapprove_pr":
                try:
                    pr_num = int(body.get("prNumber") or 0)
                except (TypeError, ValueError):
                    pr_num = 0
                if pr_num <= 0:
                    self._send_json(400, {"error": "Valid prNumber is required."})
                    return
                store.unapprove_pr_for_promotion(pr_num)
                self._send_json(200, build_admin_analytics_payload(days=30))
                return

            if action == "reject_pr":
                try:
                    pr_num = int(body.get("prNumber") or 0)
                except (TypeError, ValueError):
                    pr_num = 0
                if pr_num <= 0:
                    self._send_json(400, {"error": "Valid prNumber is required."})
                    return
                feedback_text = str(body.get("feedback") or body.get("reason") or body.get("notes") or "").strip()
                if len(feedback_text) < 3:
                    self._send_json(400, {"error": "Please enter a brief description of what still needs to be fixed."})
                    return
                try:
                    linked_issue_num = int(body.get("issueNumber") or 0)
                except (TypeError, ValueError):
                    linked_issue_num = 0
                st_code, rej_res = feedback_service.reject_pull_request(
                    pr_num,
                    feedback_text,
                    admin_email=admin_email,
                    linked_issue_number=linked_issue_num,
                )
                if st_code != 200:
                    self._send_json(st_code, rej_res)
                    return
                store.unapprove_pr_for_promotion(pr_num)
                payload = build_admin_analytics_payload(days=30, force_refresh=True)
                payload["rejection"] = rej_res
                self._send_json(200, payload)
                return

            if action in ("approve", "approve_all"):
                git_ref = staging_info["gitRef"] or git_info["gitRef"] or str(body.get("gitRef") or "").strip()
                git_sha = staging_info["gitSha"] or git_info["gitSha"] or str(body.get("gitSha") or "").strip()
                pr_number = git_info["prNumber"] or str(body.get("prNumber") or "").strip()
                notes = str(body.get("notes") or "").strip()
                approved_prs = body.get("approvedPrs") if isinstance(body.get("approvedPrs"), list) else None
                if not approved_prs:
                    target_nums = staging_info["stagedPrNumbers"]
                    if not target_nums and isinstance(body.get("prNumbers"), list):
                        target_nums = _parse_pr_numbers(",".join(str(x) for x in body["prNumbers"]))
                    if target_nums:
                        pr_lookup = {}
                        open_ok = False
                        try:
                            open_res = feedback_service.list_open_pull_requests(limit=25)
                            open_ok = bool(open_res.get("githubOk"))
                            for pr in (open_res.get("pullRequests") or []):
                                pr_lookup[int(pr["number"])] = pr
                        except Exception:
                            pass
                        merged_set = set()
                        try:
                            for pr in (feedback_service.list_merged_pull_requests(limit=20).get("pullRequests") or []):
                                merged_set.add(int(pr["number"]))
                        except Exception:
                            pass
                        if open_ok:
                            target_nums = [n for n in target_nums if n in pr_lookup and n not in merged_set]
                        else:
                            target_nums = [n for n in target_nums if n not in merged_set]
                        if not target_nums:
                            self._send_json(400, {"error": "No open staged PRs are waiting to be published."})
                            return
                        approved_prs = [
                            {
                                "number": n,
                                "branch": (pr_lookup.get(n) or {}).get("branch") or (git_ref if len(target_nums) == 1 else ""),
                                "sha": (pr_lookup.get(n) or {}).get("sha") or (git_sha if len(target_nums) == 1 else ""),
                                "title": (pr_lookup.get(n) or {}).get("title") or "",
                            }
                            for n in target_nums
                        ]
                try:
                    store.approve_promotion(
                        rev,
                        admin_email,
                        notes=notes,
                        git_ref=git_ref,
                        git_sha=git_sha,
                        pr_number=pr_number,
                        approved_prs=approved_prs,
                    )
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                self._send_json(200, build_admin_analytics_payload(days=30))
                return

            if action == "reject_release":
                raw_items = body.get("rejectPrs")
                shared_fb = str(body.get("feedback") or body.get("reason") or body.get("notes") or "").strip()
                val_summary = str(body.get("validationSummary") or "").strip()
                close_prs = body.get("closePrs", True) is not False
                reject_items: List[Dict] = []
                if isinstance(raw_items, list) and raw_items:
                    for it in raw_items:
                        if isinstance(it, dict):
                            reject_items.append(it)
                        elif str(it).strip().lstrip("#").isdigit():
                            reject_items.append({"prNumber": int(str(it).strip().lstrip("#")), "feedback": shared_fb})
                elif isinstance(body.get("prNumbers"), list):
                    for n in body["prNumbers"]:
                        if str(n).strip().lstrip("#").isdigit():
                            reject_items.append({"prNumber": int(str(n).strip().lstrip("#")), "feedback": shared_fb})
                if not reject_items:
                    self._send_json(400, {"error": "Select at least one PR to reject from the Staging release."})
                    return
                rejected_num_set = {
                    int(it.get("prNumber") or it.get("number") or 0)
                    for it in reject_items
                    if str(it.get("prNumber") or it.get("number") or "").isdigit()
                }
                kept_prs = [n for n in staging_info["stagedPrNumbers"] if n not in rejected_num_set]
                st_code, rej_res = feedback_service.reject_release_prs(
                    reject_items,
                    admin_email=admin_email,
                    shared_feedback=shared_fb,
                    kept_prs=kept_prs,
                    validation_summary=val_summary,
                    close_prs=close_prs,
                )
                if st_code != 200:
                    self._send_json(st_code, rej_res)
                    return
                for rej_entry in rej_res.get("rejected") or []:
                    try:
                        store.unapprove_pr_for_promotion(int(rej_entry["prNumber"]))
                    except Exception:
                        pass
                payload = build_admin_analytics_payload(days=30, force_refresh=True)
                payload["releaseRejection"] = rej_res
                self._send_json(200, payload)
                return

            if action == "cancel":
                store.cancel_promotion()
                self._send_json(200, build_admin_analytics_payload(days=30))
                return
            self._send_json(
                400,
                {
                    "error": "Unsupported promotion action. Use 'approve', 'approve_all', 'approve_pr', 'unapprove_pr', 'reject_pr', 'reject_release', or 'cancel'."
                },
            )
            return

        # --- Privacy-safe GTM funnel & attribution event tracking (no PII/cookies) ---
        if pathname in ("/api/track", "/api/analytics/event"):
            if not self._check_rate_limit("track_event", self._client_ip(), 300, 60, strike=False):
                return
            ev = str(body.get("event") or "").strip().lower()
            if ev not in ("visit", "share_click"):
                self._send_json(400, {"error": "Unsupported tracking event."})
                return
            attr = body.get("attribution") if isinstance(body.get("attribution"), dict) else body
            gid = str(body.get("gameId") or "").strip()[:64]
            store.record_funnel_event(ev, attribution=attr, game_id=gid)
            self._send_json(200, {"ok": True})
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
            store.record_game_activity(gid, rooms=1, players=1)
            self._send_json(200, {"ok": True})
            return

        # --- Room actions ---
        if pathname == "/api/action":
            client_ip = self._client_ip()
            if not self._check_rate_limit("action", client_ip, 1800, 60, strike=False):
                return
            action_type = str(body.get("type") or "").strip()
            if action_type == "create_room" and not self._check_rate_limit("create_room", client_ip, 100, 60, strike=False):
                return
            if action_type == "join_room" and not self._check_rate_limit("join_room", client_ip, 300, 60, strike=False):
                return
            if action_type in ("dd_revalidate", "starshot_revalidate") and not self._check_rate_limit("starshot_revalidate", client_ip, 100, 60, strike=False):
                return
            status, resp = handle_action(body, user=self._current_user())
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
                honeypot=str(body.get("website") or ""),
                actor_key=actor_key,
            )
            self._send_json(status, resp)
            return

        if pathname == "/api/feedback/upvote":
            if not self._check_rate_limit("feedback_upvote", self._client_ip(), 100, 60, strike=False):
                return
            ctx = body.get("context") if isinstance(body.get("context"), dict) else None
            status, resp = feedback_service.upvote_issue(
                issue_id=str(body.get("issueId") or body.get("number") or ""),
                client_id=str(body.get("clientId") or ""),
                extra_details=str(body.get("details") or ""),
                context=ctx,
                contact=str(body.get("contact") or ""),
                is_auto_merge=False,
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


def run_server():
    ticker = threading.Thread(target=background_ticker, daemon=True)
    ticker.start()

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
