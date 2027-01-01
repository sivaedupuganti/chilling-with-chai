#!/usr/bin/env python3
"""Comprehensive live multiplayer gameplay validation suite for Chilling with Chai.

Zero external dependencies (Python 3 standard library only).
Validates ALL published games (plus any newly published Bubble Hop) over real HTTP
and concurrent Server-Sent Events (SSE) streams against Staging, Production,
Green previews, an ephemeral local server (`--local`), or in-process (`--in-process`).

Games validated:
  1. great-minds           (blank-slate: spell-fix pair/crowd matching, split/merge, win)
  2. starshot              (starshot: tier privacy, bank matching, scrubbed, host judge override, win)
  3. melody-movie-maestro  (trivia+audio: host-only audioUrl isolation, speed bonus, win)
  4. trivia-showdown       (trivia: BOTH Solo Sprint & Team Blitz rapid-fire scribe modes)
  5. flag-quest            (trivia+flags: flag metadata, privacy, +3/0 scoring, win)
  6. quick-bluff           (prompt-vote: anonymous voting privacy, anti-self-vote, auto-score, win)
  7. english-codenames     (codenames: 4p+TV, key privacy, hints, turn rules, all_found & assassin)
  8. telugu-codenames      (codenames: bilingual Telugu script, key privacy, hints, dedup & wins)
  *  bubble-hop            (auto-tested whenever published in /api/arcade/games)

Usage:
  python3 scripts/validate_gameplay.py --in-process
  python3 scripts/validate_gameplay.py --local
  python3 scripts/validate_gameplay.py --base-url https://great-minds-staging-4tmq3f3fcq-uc.a.run.app
  python3 scripts/validate_gameplay.py --base-url https://chillinwithchai.fun --json
  python3 scripts/validate_gameplay.py --games great-minds,english-codenames --report /tmp/val.json
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

# Ensure repository root is importable for deterministic prompt-bank lookup
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

DEFAULT_BASE_URL = "https://great-minds-staging-4tmq3f3fcq-uc.a.run.app"
USER_AGENT = "ChillingWithChai-GameplayValidator/2.0"

PUBLISHED_EXPECTED_GAMES = [
    "great-minds",
    "starshot",
    "melody-movie-maestro",
    "trivia-showdown",
    "flag-quest",
    "quick-bluff",
    "english-codenames",
    "telugu-codenames",
    "imposter-word",
    "most-likely-to",
    "keep-one",
    "mind-dial",
    "hidden-artist",
]

DEFAULT_GAME_RETRIES = 2

# Optional local bank lookups for 100% deterministic answer selection
_STARSHOT_BY_ID: Dict[str, Dict[str, Any]] = {}
_MELODY_BY_ID: Dict[str, Dict[str, Any]] = {}
_TRIVIA_BY_ID: Dict[str, Dict[str, Any]] = {}
_FLAG_BY_ID: Dict[str, Dict[str, Any]] = {}


def _load_local_banks() -> None:
    if _STARSHOT_BY_ID or _TRIVIA_BY_ID:
        return
    try:
        from server.starshot_bank import STARSHOT_QUESTIONS

        for q in STARSHOT_QUESTIONS:
            if q.get("id"):
                _STARSHOT_BY_ID[str(q["id"])] = q
    except Exception:
        pass
    try:
        from server.melody_bank import MELODY_QUESTIONS

        for q in MELODY_QUESTIONS:
            if q.get("id"):
                _MELODY_BY_ID[str(q["id"])] = q
    except Exception:
        pass
    try:
        from server.trivia_bank import TRIVIA_QUESTIONS

        for q in TRIVIA_QUESTIONS:
            if q.get("id"):
                _TRIVIA_BY_ID[str(q["id"])] = q
    except Exception:
        pass
    try:
        from server.flag_bank import FLAG_QUESTIONS

        for q in FLAG_QUESTIONS:
            if q.get("id"):
                _FLAG_BY_ID[str(q["id"])] = q
    except Exception:
        pass


class CheckFailure(AssertionError):
    """Raised when a gameplay assertion fails."""


@dataclass
class CheckResult:
    game: str
    name: str
    passed: bool
    detail: str = ""
    duration_ms: int = 0


@dataclass
class GameSummary:
    game_id: str
    template: str
    passed: bool = True
    checks_passed: int = 0
    checks_failed: int = 0
    duration_ms: int = 0
    room_code: str = ""
    error: str = ""
    retries: int = 0
    first_error: str = ""


@dataclass
class ValidationReport:
    base_url: str
    started_at: float
    health_before: Dict[str, Any] = field(default_factory=dict)
    health_after: Dict[str, Any] = field(default_factory=dict)
    checks: List[CheckResult] = field(default_factory=list)
    games: Dict[str, GameSummary] = field(default_factory=dict)
    rooms_used: Dict[str, str] = field(default_factory=dict)

    def add(self, game: str, name: str, passed: bool, detail: str = "", duration_ms: int = 0) -> None:
        self.checks.append(
            CheckResult(game=game, name=name, passed=passed, detail=detail, duration_ms=duration_ms)
        )
        if game in self.games:
            gs = self.games[game]
            if passed:
                gs.checks_passed += 1
            else:
                gs.checks_failed += 1
                gs.passed = False
                if not gs.error:
                    gs.error = f"{name}: {detail}"

    def forget_game(self, game: str) -> None:
        """Drop a game's results so it can be run again."""
        self.checks = [c for c in self.checks if c.game != game]
        self.games.pop(game, None)

    @property
    def passed_count(self) -> int:
        return sum(1 for c in self.checks if c.passed)

    @property
    def failed_count(self) -> int:
        return sum(1 for c in self.checks if not c.passed)

    @property
    def ok(self) -> bool:
        return self.failed_count == 0 and len(self.checks) > 0

    def to_dict(self) -> Dict[str, Any]:
        elapsed_ms = int((time.time() - self.started_at) * 1000)
        game_list = [
            {
                "gameId": gs.game_id,
                "template": gs.template,
                "passed": gs.passed,
                "checksPassed": gs.checks_passed,
                "checksFailed": gs.checks_failed,
                "durationMs": gs.duration_ms,
                "roomCode": gs.room_code,
                "error": gs.error,
                "retries": gs.retries,
                "firstError": gs.first_error,
            }
            for gs in self.games.values()
        ]
        failed_games = [g["gameId"] for g in game_list if not g["passed"]]
        passed_games = [g["gameId"] for g in game_list if g["passed"]]
        return {
            "ok": self.ok,
            "validatedAt": int(time.time() * 1000),
            "validatedAtIso": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "baseUrl": self.base_url,
            "elapsedMs": elapsed_ms,
            "revision": str(self.health_before.get("revision") or ""),
            "environment": str(self.health_before.get("environment") or ""),
            "gitRef": str(self.health_before.get("gitRef") or ""),
            "gitSha": str(self.health_before.get("gitSha") or ""),
            "passed": self.passed_count,
            "failed": self.failed_count,
            "totalGames": len(game_list),
            "passedGames": passed_games,
            "failedGames": failed_games,
            "flakyGames": [gs.game_id for gs in self.games.values() if gs.passed and gs.retries],
            "roomsUsed": dict(self.rooms_used),
            "healthBefore": self.health_before,
            "healthAfter": self.health_after,
            "games": game_list,
            "checks": [
                {
                    "game": c.game,
                    "name": c.name,
                    "passed": c.passed,
                    "detail": c.detail,
                    "durationMs": c.duration_ms,
                }
                for c in self.checks
            ],
        }


class ArcadeClient:
    """HTTP client matching browser Origin/User-Agent headers with transient retry on GET."""

    def __init__(self, base_url: str, timeout: float = 12.0):
        self.base_url = base_url.rstrip("/")
        self.parsed = urllib.parse.urlparse(self.base_url)
        self.timeout = timeout
        self.origin = f"{self.parsed.scheme}://{self.parsed.netloc}"
        self.ssl_ctx = ssl.create_default_context() if self.parsed.scheme == "https" else None

    def create_sse(self, room_code: str, client_id: str, timeout: float) -> Any:
        return SSEListener(self.base_url, room_code, client_id, timeout=timeout)

    def get_json(self, path: str, retries: int = 2) -> Tuple[int, Any]:
        url = f"{self.base_url}{path}"
        last_exc: Optional[Exception] = None
        for attempt in range(retries + 1):
            req = urllib.request.Request(
                url,
                method="GET",
                headers={"Accept": "application/json", "User-Agent": USER_AGENT},
            )
            try:
                status, body = self._send(req, expect_json=True)
                if status in (502, 503, 504) and attempt < retries:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                return status, body
            except CheckFailure as exc:
                last_exc = exc
                if attempt < retries:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                raise
        raise last_exc or CheckFailure(f"GET {path} failed")

    def get_text(self, path: str, retries: int = 2) -> Tuple[int, str]:
        url = f"{self.base_url}{path}"
        for attempt in range(retries + 1):
            req = urllib.request.Request(
                url,
                method="GET",
                headers={"Accept": "text/html, */*", "User-Agent": USER_AGENT},
            )
            try:
                status, text = self._send(req, expect_json=False)
                if status in (502, 503, 504) and attempt < retries:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                return status, text
            except CheckFailure:
                if attempt < retries:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                raise
        raise CheckFailure(f"GET {path} failed")

    def action(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        url = f"{self.base_url}/api/action"
        raw = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Origin": self.origin,
                "User-Agent": USER_AGENT,
            },
        )
        status, body = self._send(req, expect_json=True)
        return status, body if isinstance(body, dict) else {"raw": body}

    def _send(self, req: urllib.request.Request, expect_json: bool) -> Tuple[int, Any]:
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self.ssl_ctx) as resp:
                status = getattr(resp, "status", 200)
                text = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            status = err.code
            text = err.read().decode("utf-8", errors="replace")
        except Exception as exc:
            raise CheckFailure(f"HTTP error for {req.full_url}: {exc}") from exc

        if not expect_json:
            return status, text
        try:
            return status, json.loads(text) if text else {}
        except json.JSONDecodeError:
            return status, {"_raw": text[:400]}


class SSEListener:
    """Background Server-Sent Events listener for a single room client."""

    def __init__(self, base_url: str, room_code: str, client_id: str, timeout: float = 12.0):
        self.base_url = base_url.rstrip("/")
        self.room_code = room_code
        self.client_id = client_id
        self.timeout = timeout
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._cond = threading.Condition()
        self._events: List[Dict[str, Any]] = []
        self._latest_room: Optional[Dict[str, Any]] = None
        self._error: Optional[str] = None
        self._conn: Optional[http.client.HTTPConnection] = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> Dict[str, Any]:
        self._thread.start()
        if not self._ready.wait(timeout=self.timeout):
            raise CheckFailure(
                f"SSE stream for {self.client_id} in room {self.room_code} did not receive initial state"
                + (f" (error: {self._error})" if self._error else "")
            )
        if self._error and self._latest_room is None:
            raise CheckFailure(f"SSE error for {self.client_id}: {self._error}")
        assert self._latest_room is not None
        return self._latest_room

    @property
    def latest_room(self) -> Optional[Dict[str, Any]]:
        with self._cond:
            return self._latest_room

    def wait_for(
        self,
        predicate: Callable[[Dict[str, Any], Optional[Dict[str, Any]]], bool],
        timeout: Optional[float] = None,
        desc: str = "matching SSE update",
    ) -> Dict[str, Any]:
        deadline = time.monotonic() + (timeout or self.timeout)
        with self._cond:
            while True:
                if self._latest_room is not None:
                    last_ev = self._events[-1] if self._events else None
                    if predicate(self._latest_room, last_ev):
                        return self._latest_room
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CheckFailure(
                        f"Timed out waiting for {desc} on SSE client {self.client_id} "
                        f"(received {len(self._events)} events, error={self._error})"
                    )
                self._cond.wait(timeout=min(remaining, 0.4))

    def close(self) -> None:
        self._stop.set()
        conn = self._conn
        if conn is not None:
            try:
                if conn.sock is not None:
                    conn.sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
        self._thread.join(timeout=1.5)

    def _run(self) -> None:
        parsed = urllib.parse.urlparse(self.base_url)
        host = parsed.hostname or "localhost"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        qs = urllib.parse.urlencode({"room": self.room_code, "clientId": self.client_id})
        path = f"{parsed.path.rstrip('/')}/api/events?{qs}"

        try:
            if parsed.scheme == "https":
                conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                    host, port, timeout=self.timeout, context=ssl.create_default_context()
                )
            else:
                conn = http.client.HTTPConnection(host, port, timeout=self.timeout)
            self._conn = conn
            conn.request(
                "GET",
                path,
                headers={
                    "Accept": "text/event-stream",
                    "Cache-Control": "no-cache",
                    "User-Agent": USER_AGENT,
                },
            )
            resp = conn.getresponse()
            if resp.status != 200:
                self._error = f"HTTP {resp.status}"
                self._ready.set()
                return

            if resp.fp and hasattr(resp.fp, "raw") and hasattr(resp.fp.raw, "_sock") and resp.fp.raw._sock:
                resp.fp.raw._sock.settimeout(25.0)

            while not self._stop.is_set():
                raw_line = resp.readline()
                if not raw_line:
                    break
                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or line.startswith(":"):
                    continue
                if line.startswith("data:"):
                    payload_str = line[5:].strip()
                    try:
                        msg = json.loads(payload_str)
                    except json.JSONDecodeError:
                        continue
                    with self._cond:
                        self._events.append(msg)
                        if isinstance(msg, dict) and isinstance(msg.get("room"), dict):
                            self._latest_room = msg["room"]
                            self._ready.set()
                        self._cond.notify_all()
        except Exception as exc:
            if not self._stop.is_set():
                self._error = str(exc)
                self._ready.set()
        finally:
            try:
                if self._conn is not None:
                    self._conn.close()
            except Exception:
                pass


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise CheckFailure(msg)


def run_check(
    report: ValidationReport,
    game: str,
    name: str,
    fn: Callable[[], str],
    verbose: bool = True,
) -> bool:
    t0 = time.monotonic()
    try:
        detail = fn() or "ok"
        ms = int((time.monotonic() - t0) * 1000)
        report.add(game, name, True, detail, ms)
        if verbose:
            print(f"  [PASS] [{game}] {name} ({ms}ms) — {detail}")
        return True
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        report.add(game, name, False, str(exc), ms)
        if verbose:
            print(f"  [FAIL] [{game}] {name} ({ms}ms) — {exc}")
        return False


class RoomSession:
    """Managed multiplayer room with guaranteed SSE + leave_room cleanup."""

    def __init__(self, client: ArcadeClient, report: ValidationReport, game_id: str, timeout: float):
        self.client = client
        self.report = report
        self.game_id = game_id
        self.timeout = timeout
        self.run_tag = uuid.uuid4().hex[:6]
        self.room_code: Optional[str] = None
        self.player_ids: List[str] = []
        self.sse: Dict[str, Any] = {}

    def pid(self, suffix: str) -> str:
        return f"qa-{self.run_tag}-{suffix}"

    def create(self, host_suffix: str, host_name: str, join_as_player: bool = True) -> Tuple[str, str]:
        hid = self.pid(host_suffix)
        payload: Dict[str, Any] = {
            "type": "create_room",
            "clientId": hid,
            "gameId": self.game_id,
            "joinAsPlayer": join_as_player,
            "testRoom": True,
        }
        if join_as_player:
            payload["name"] = host_name
        st, res = self.client.action(payload)
        require(st == 200 and res.get("code"), f"create_room failed for {self.game_id}: {st} {res}")
        self.room_code = str(res["code"])
        self.report.rooms_used[self.game_id] = self.room_code
        if self.game_id in self.report.games:
            self.report.games[self.game_id].room_code = self.room_code
        if join_as_player:
            self.player_ids.append(hid)
        return hid, self.room_code

    def join(self, suffix: str, name: str) -> str:
        assert self.room_code
        cid = self.pid(suffix)
        st, res = self.client.action(
            {"type": "join_room", "code": self.room_code, "clientId": cid, "name": name}
        )
        require(st == 200 and res.get("type") == "joined", f"join_room failed for {name}: {st} {res}")
        self.player_ids.append(cid)
        return cid

    def join_display(self, suffix: str = "tv") -> str:
        assert self.room_code
        cid = self.pid(suffix)
        st, res = self.client.action(
            {"type": "join_room", "code": self.room_code, "clientId": cid, "asDisplay": True}
        )
        require(st == 200 and res.get("role") == "display", f"TV display join failed: {st} {res}")
        return cid

    def connect_sse(self, client_ids: List[str]) -> None:
        assert self.room_code
        for cid in client_ids:
            listener = self.client.create_sse(self.room_code, cid, timeout=self.timeout)
            initial = listener.start()
            require(initial.get("code") == self.room_code, f"SSE initial room mismatch for {cid}")
            self.sse[cid] = listener

    def state(self, cid: str) -> Dict[str, Any]:
        assert self.room_code
        st, res = self.client.action({"type": "rejoin", "code": self.room_code, "clientId": cid})
        require(st == 200 and isinstance(res.get("room"), dict), f"rejoin failed for {cid}: {st} {res}")
        return res["room"]

    def act(self, cid: str, action_type: str, **extra: Any) -> Tuple[int, Dict[str, Any]]:
        assert self.room_code
        payload = {"type": action_type, "code": self.room_code, "clientId": cid, **extra}
        return self.client.action(payload)

    def cleanup(self) -> None:
        for listener in self.sse.values():
            listener.close()
        self.sse.clear()
        if self.room_code:
            for cid in reversed(self.player_ids):
                try:
                    self.client.action({"type": "leave_room", "code": self.room_code, "clientId": cid})
                except Exception:
                    pass


# ---------------------------------------------------------------------------
# Preflight & Postflight
# ---------------------------------------------------------------------------


def verify_preflight(
    client: ArcadeClient,
    report: ValidationReport,
    verbose: bool,
) -> Dict[str, Dict[str, Any]]:
    catalog: Dict[str, Dict[str, Any]] = {}

    def check_health() -> str:
        st, data = client.get_json("/api/health")
        require(st == 200, f"Expected 200 from /api/health, got {st}: {data}")
        require(data.get("status") == "ok", f"Unexpected health status: {data.get('status')}")
        require(not data.get("draining"), "Server is currently draining")
        report.health_before = data
        return (
            f"env={data.get('environment')} rev={data.get('revision') or 'local'} "
            f"sha={(data.get('gitSha') or '')[:8] or 'n/a'} "
            f"activeRooms={data.get('activeRooms')} activeSse={data.get('activeSse')}"
        )

    def check_catalog() -> str:
        st, data = client.get_json("/api/arcade/games")
        require(st == 200, f"Expected 200 from /api/arcade/games, got {st}")
        for g in data.get("games") or []:
            if isinstance(g, dict) and g.get("id"):
                catalog[str(g["id"])] = g
        missing = [gid for gid in PUBLISHED_EXPECTED_GAMES if gid not in catalog]
        require(not missing, f"Missing published games in /api/arcade/games: {missing}")
        for gid, g in sorted(catalog.items()):
            require(int(g.get("maxPlayers") or 0) >= 40, f"{gid} maxPlayers={g.get('maxPlayers')} < 40")
            st2, detail_data = client.get_json(f"/api/arcade/game?id={urllib.parse.quote(gid)}")
            require(st2 == 200 and isinstance(detail_data.get("game"), dict), f"/api/arcade/game?id={gid} failed: {st2}")
        return f"{len(catalog)} published games verified (all {len(PUBLISHED_EXPECTED_GAMES)} core games present, maxPlayers>=40)"

    def check_static_assets() -> str:
        st, html = client.get_text("/")
        require(st == 200, f"Expected 200 from GET /, got {st}")
        require("app.js" in html and "styles.css" in html, "SPA index.html missing app.js or styles.css")
        assets = re.findall(r'(?:src|href)="(/[\w.-]+\.(?:js|css))[?"]', html)
        for asset in assets:
            ast, text = client.get_text(asset)
            require(ast == 200 and len(text) > 100, f"Static asset {asset} failed: HTTP {ast} ({len(text)} bytes)")
        return f"SPA shell + all {len(assets)} of its scripts and stylesheets returned HTTP 200"

    run_check(report, "preflight", "/api/health", check_health, verbose)
    run_check(report, "preflight", "/api/arcade/games catalog", check_catalog, verbose)
    run_check(report, "preflight", "SPA & static assets", check_static_assets, verbose)
    return catalog


def verify_postflight(client: ArcadeClient, report: ValidationReport, verbose: bool) -> None:
    def check_health_after() -> str:
        st, data = client.get_json("/api/health")
        require(st == 200 and data.get("status") == "ok", f"Post-flight /api/health failed: {st} {data}")
        require(not data.get("draining"), "Server entered draining state during validation")
        report.health_after = data
        return (
            f"status=ok activeRooms={data.get('activeRooms')} "
            f"activePlayers={data.get('activePlayers')} activeSse={data.get('activeSse')}"
        )

    run_check(report, "postflight", "/api/health & cleanup", check_health_after, verbose)


# ---------------------------------------------------------------------------
# 1. Think Alike (blank-slate)
# ---------------------------------------------------------------------------


def validate_great_minds(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "great-minds"
    sess = RoomSession(client, report, gid, timeout)
    p1 = p2 = p3 = p4 = tv = ""
    try:
        def step_setup() -> str:
            nonlocal p1, p2, p3, p4, tv
            p1, code = sess.create("h1", "QA-Maya")
            p2 = sess.join("p2", "QA-Leo")
            p3 = sess.join("p3", "QA-Sam")
            p4 = sess.join("p4", "QA-Zoe")
            tv = sess.join_display()
            st_prev, prev = client.get_json(f"/api/room/preview?code={code}")
            require(st_prev == 200 and prev.get("exists") is True and prev.get("playerCount") == 4, f"preview mismatch: {prev}")
            sess.connect_sse([p1, p2, p3, p4, tv])
            require(sess.state(p2)["gameTitle"] == "Think Alike", "The lobby should show the new game name")
            require(sess.state(p2)["settings"].get("greatMindsScoring") == "matches", "Match points must be the default")
            st_nh, _ = sess.act(p2, "start_game")
            require(st_nh == 403, f"Non-host start_game should be 403, got {st_nh}")
            st_us, _ = sess.act(p2, "update_settings", targetScore=5)
            require(st_us == 403, f"Non-host update_settings should be 403, got {st_us}")
            st_set, payload = sess.act(p1, "update_settings", targetScore=3, timerSeconds=45, greatMindsScoring="herd")
            require(st_set == 200, f"Host update_settings failed: {st_set}")
            require(payload["room"]["settings"].get("greatMindsScoring") == "matches", "Legacy scoring must not be selectable")
            return f"room={code}, 4 players + TV + 5 SSE live, fixed scoring and host guards (403) OK"

        if not run_check(report, gid, "setup, preview, SSE & host guards", step_setup, verbose):
            return

        def step_round1_spellfix_merge_split() -> str:
            st, _ = sess.act(p1, "start_game")
            require(st == 200, f"start_game failed: {st}")
            for cid in (p1, p2, p3, p4):
                r = sess.sse[cid].wait_for(lambda rm, _e: rm.get("phase") == "writing" and rm.get("round") == 1, desc="round 1 start")
                require(bool(r.get("currentPrompt")), "Missing currentPrompt in round 1")

            st, _ = sess.act(p1, "submit_answer", answer="Choclate")
            require(st == 200, f"p1 submit_answer failed: {st}")
            p2_mid = sess.sse[p2].wait_for(
                lambda rm, _e: any(p["id"] == p1 and p["locked"] for p in rm.get("players", [])),
                desc="p1 locked broadcast",
            )
            p1_from_p2 = next(p for p in p2_mid["players"] if p["id"] == p1)
            require(p1_from_p2.get("answer") == "", f"LEAKED p1 answer during writing: {p1_from_p2.get('answer')}")

            for cid, ans in ((p2, "Chocolate"), (p3, "Pizza"), (p4, "Moon")):
                st, _ = sess.act(cid, "submit_answer", answer=ans)
                require(st == 200, f"submit_answer failed for {cid}: {st}")

            rev = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "reveal", desc="auto-reveal")
            groups = rev.get("groups") or []
            choc = next((g for g in groups if set(g["playerIds"]) == {p1, p2}), None)
            require(choc is not None, f"Auto spell-fix failed to pair Choclate+Chocolate: {groups}")
            require(choc["label"] == "CHOCOLATE" and choc["points"] == 1, f"Unexpected pair group: {choc}")

            st_ns, _ = sess.act(p2, "split_player", groupId=choc["id"], playerId=p2)
            require(st_ns == 403, f"Non-host split_player should be 403, got {st_ns}")
            st_nl, _ = sess.act(p2, "lock_scores")
            require(st_nl == 403, f"Non-host lock_scores should be 403, got {st_nl}")

            st_sp, _ = sess.act(p1, "split_player", groupId=choc["id"], playerId=p2)
            require(st_sp == 200, f"Host split_player failed: {st_sp}")
            after_split = sess.sse[p1].wait_for(
                lambda rm, _e: len(rm.get("groups") or []) == 4,
                desc="split_player broadcast",
            )
            g_p1 = next(g for g in after_split["groups"] if p1 in g["playerIds"])
            g_p2 = next(g for g in after_split["groups"] if p2 in g["playerIds"])
            st_mg, _ = sess.act(p1, "merge_groups", sourceGroupId=g_p2["id"], targetGroupId=g_p1["id"])
            require(st_mg == 200, f"Host merge_groups failed: {st_mg}")
            sess.sse[p1].wait_for(lambda rm, _e: len(rm.get("groups") or []) == 3, desc="merge_groups broadcast")

            st_lk, _ = sess.act(p1, "lock_scores")
            require(st_lk == 200, f"lock_scores failed: {st_lk}")
            scored = sess.sse[p3].wait_for(lambda rm, _e: rm.get("phase") == "scored", desc="round 1 scored")
            scores = {p["id"]: p["score"] for p in scored["players"]}
            require(scores[p1] == 1 and scores[p2] == 1 and scores[p3] == 0 and scores[p4] == 0, f"Score mismatch: {scores}")
            return "writing privacy, spell-fix pair (+1), split/merge & lock_scores verified"

        if not run_check(report, gid, "round 1 privacy, spell-fix, merge/split & scoring", step_round1_spellfix_merge_split, verbose):
            return

        def step_round2_crowd_win_reset() -> str:
            st, _ = sess.act(p1, "next_round")
            require(st == 200, f"next_round failed: {st}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "writing" and rm.get("round") == 2, desc="round 2 start")
            for cid, ans in ((p1, "Coffee"), (p2, "Coffee"), (p3, "Coffee"), (p4, "Tea")):
                st, _ = sess.act(cid, "submit_answer", answer=ans)
                require(st == 200, f"round 2 submit_answer failed: {st}")
            reveal = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "reveal" and rm.get("round") == 2, desc="round 2 reveal")
            require({g["label"]: g["points"] for g in reveal["groups"]} == {"COFFEE": 2, "TEA": 0}, "Larger groups must score more")
            st, _ = sess.act(p1, "lock_scores")
            require(st == 200, f"round 2 lock_scores failed: {st}")
            fin = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "finished" and rm.get("round") == 2, desc="game finished")
            winner_ids = {w["id"] for w in fin.get("winners") or []}
            require(winner_ids == {p1, p2}, f"Expected winners {{p1, p2}}, got {winner_ids}")

            st, _ = sess.act(p1, "reset_game")
            require(st == 200, f"reset_game failed: {st}")
            lob = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("round") == 0, desc="reset to lobby")
            require(all(p["score"] == 0 for p in lob["players"]), "Scores not reset to 0")
            return "group of 3 (+2 each), targetScore finish, winners & reset_game -> lobby OK"

        if not run_check(report, gid, "round 2 crowd match, finish & reset", step_round2_crowd_win_reset, verbose):
            return

        def step_equal_groups_and_full_match() -> str:
            st, _ = sess.act(p1, "update_settings", targetScore=4)
            require(st == 200, f"Set target score failed: {st}")
            players = (p1, p2, p3, p4)
            for round_no, answers, points, phase in (
                (1, ("Pizza", "Pizza", "Coffee", "Coffee"), 1, "scored"),
                (2, ("Apple", "Apple", "Apple", "Apple"), 3, "finished"),
            ):
                st, _ = sess.act(p1, "start_game" if round_no == 1 else "next_round")
                require(st == 200, f"Round {round_no} did not start: {st}")
                for cid, answer in zip(players, answers):
                    st_answer, _ = sess.act(cid, "submit_answer", answer=answer)
                    require(st_answer == 200, f"Answer failed: {st_answer}")
                expected = dict.fromkeys(players, points)
                for viewer in (p2, tv):
                    reveal = sess.sse[viewer].wait_for(
                        lambda rm, _e: rm.get("phase") == "reveal" and rm.get("round") == round_no,
                        desc="match points reveal",
                    )
                    preview = {pid: g["points"] for g in reveal["groups"] for pid in g["playerIds"]}
                    require(preview == expected, f"Round {round_no} preview: {preview}")
                st_lock, _ = sess.act(p1, "lock_scores")
                require(st_lock == 200, f"Could not award points: {st_lock}")
                scored = sess.sse[p2].wait_for(
                    lambda rm, _e: rm.get("phase") == phase and rm.get("round") == round_no,
                    desc="match points awarded",
                )
                deltas = {p["id"]: p["lastDelta"] for p in scored["players"]}
                require(deltas == expected, f"Round {round_no} applied points: {deltas}")
            require({w["id"] for w in scored["winners"]} == set(players), "All matching players should win")
            return "both pairs score +1 each, group of 4 scores +3 each, phone and TV agree"

        run_check(report, gid, "equal groups and full-room match scoring", step_equal_groups_and_full_match, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# 2. Shooting Stars (starshot)
# ---------------------------------------------------------------------------


def _pick_starshot_answers(prompt_id: str) -> Tuple[Optional[str], Optional[str]]:
    q = _STARSHOT_BY_ID.get(prompt_id)
    if not q:
        return None, None
    tiers = q.get("tiers") or {}
    low_ans = None
    for t in ("liftoff", "stratosphere", "low_orbit"):
        entries = tiers.get(t) or []
        if entries:
            e = entries[0]
            low_ans = e["name"] if isinstance(e, dict) else str(e)
            break
    high_ans = None
    for t in ("supernova", "interplanetary", "lunar", "low_orbit"):
        entries = tiers.get(t) or []
        if entries:
            e = entries[0]
            cand = e["name"] if isinstance(e, dict) else str(e)
            if cand != low_ans:
                high_ans = cand
                break
    return low_ans, high_ans


def validate_starshot(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "starshot"
    sess = RoomSession(client, report, gid, timeout)
    p1 = p2 = p3 = ""
    try:
        def step_setup() -> str:
            nonlocal p1, p2, p3
            p1, code = sess.create("h1", "QA-Astro1")
            p2 = sess.join("p2", "QA-Astro2")
            p3 = sess.join("p3", "QA-Astro3")
            sess.join_display()
            sess.connect_sse([p1, p2, p3])
            st, _ = sess.act(p1, "update_settings", targetScore=100, timerSeconds=30, liveValidation=False)
            require(st == 200, f"update_settings failed: {st}")
            return f"room={code}, 3 players + TV + 3 SSE live (liveValidation=False, target=100)"

        if not run_check(report, gid, "setup, SSE & deterministic settings", step_setup, verbose):
            return

        def step_gameplay_privacy_override_win() -> str:
            st, _ = sess.act(p1, "start_game")
            require(st == 200, f"start_game failed: {st}")
            r1 = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="starshot round 1")
            prompt = r1.get("currentPrompt") or {}
            require(bool(prompt.get("id")) and bool(prompt.get("text")), f"Missing starshot prompt: {prompt}")
            require("tiers" not in prompt, "LEAKED starshot answer tiers during writing!")

            low_ans, high_ans = _pick_starshot_answers(str(prompt.get("id")))
            ans1 = low_ans or "Earth"
            ans2 = high_ans or "Mars"
            ans3 = "xyzzy_not_a_real_answer_999"

            st, _ = sess.act(p1, "submit_answer", answer=ans1)
            require(st == 200, f"p1 submit failed: {st}")
            p2_mid = sess.sse[p2].wait_for(
                lambda rm, _e: any(p["id"] == p1 and p["locked"] for p in rm.get("players", [])),
                desc="p1 locked SSE",
            )
            p1_view = next(p for p in p2_mid["players"] if p["id"] == p1)
            require(p1_view.get("answer") == "", f"LEAKED p1 answer during writing: {p1_view.get('answer')}")

            for cid, ans in ((p2, ans2), (p3, ans3)):
                st, _ = sess.act(cid, "submit_answer", answer=ans)
                require(st == 200, f"submit_answer failed for {cid}: {st}")

            rev = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "reveal", desc="starshot reveal")
            results = {r["playerId"]: r for r in rev.get("starshotResults") or []}
            require(len(results) == 3, f"Expected 3 starshotResults, got {len(results)}")
            if low_ans:
                require(results[p1]["matched"] and results[p1]["points"] > 0, f"Known low-tier answer failed to match: {results[p1]}")
            if high_ans:
                require(results[p2]["matched"] and results[p2]["points"] >= results[p1]["points"], f"Known high-tier mismatch: {results[p2]}")
            require(results[p3]["tier"] == "scrubbed" and results[p3]["points"] == 0, f"Invalid answer should be scrubbed: {results[p3]}")

            st_nh, _ = sess.act(p2, "starshot_override_tier", playerId=p3, tier="supernova")
            require(st_nh == 403, f"Non-host starshot_override_tier should be 403, got {st_nh}")

            st_ov, _ = sess.act(p1, "starshot_override_tier", playerId=p3, tier="supernova")
            require(st_ov == 200, f"Host starshot_override_tier failed: {st_ov}")
            rev2 = sess.sse[p3].wait_for(
                lambda rm, _e: any(
                    r["playerId"] == p3 and r["tier"] == "supernova" and r["points"] == 100
                    for r in (rm.get("starshotResults") or [])
                ),
                desc="starshot override SSE",
            )
            p3_res = next(r for r in rev2["starshotResults"] if r["playerId"] == p3)
            require(p3_res.get("overridden") is True, "Expected overridden=True after Host Judge")

            st_lk, _ = sess.act(p1, "lock_scores")
            require(st_lk == 200, f"lock_scores failed: {st_lk}")
            fin = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "finished", desc="starshot finish")
            winner_ids = {w["id"] for w in fin.get("winners") or []}
            require(p3 in winner_ids, f"Expected p3 in winners, got {winner_ids}")

            st_rs, _ = sess.act(p1, "reset_game")
            require(st_rs == 200, f"reset_game failed: {st_rs}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("round") == 0, desc="starshot reset")
            return f"tier privacy, bank match (p1={results[p1]['tier']}, p2={results[p2]['tier']}), scrubbed, judge override -> finish & reset OK"

        run_check(report, gid, "privacy, bank scoring, host override, finish & reset", step_gameplay_privacy_override_win, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# 3. Melody Maestro (trivia + audioHostOnly)
# ---------------------------------------------------------------------------


def validate_melody_maestro(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "melody-movie-maestro"
    sess = RoomSession(client, report, gid, timeout)
    p1 = p2 = p3 = ""
    try:
        def step_setup() -> str:
            nonlocal p1, p2, p3
            p1, code = sess.create("h1", "QA-DJ")
            p2 = sess.join("p2", "QA-Listener1")
            p3 = sess.join("p3", "QA-Listener2")
            sess.connect_sse([p1, p2, p3])
            st, _ = sess.act(p1, "update_settings", targetScore=3, timerSeconds=30)
            require(st == 200, f"update_settings failed: {st}")
            return f"room={code}, 3 players + 3 SSE live"

        if not run_check(report, gid, "setup & SSE connect", step_setup, verbose):
            return

        def step_audio_privacy_and_scoring() -> str:
            st, _ = sess.act(p1, "start_game")
            require(st == 200, f"start_game failed: {st}")

            host_r = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="host melody start")
            p2_r = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="p2 melody start")
            p3_r = sess.sse[p3].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="p3 melody start")

            hp = host_r.get("currentPrompt") or {}
            p2p = p2_r.get("currentPrompt") or {}
            p3p = p3_r.get("currentPrompt") or {}

            require(hp.get("hasAudio") is True, f"Host missing hasAudio=True: {hp}")
            require(str(hp.get("audioUrl") or "").startswith("http"), f"Host missing audioUrl: {hp}")
            require(int(hp.get("clipSeconds") or 0) == 15, f"Unexpected clipSeconds: {hp.get('clipSeconds')}")
            require("answerIndex" not in hp and "songTitle" not in hp, f"LEAKED answer/songTitle to host during writing: {hp}")

            for label, pp in (("p2", p2p), ("p3", p3p)):
                require(pp.get("hasAudio") is True, f"{label} missing hasAudio=True")
                require(pp.get("audioUrl") == "", f"LEAKED audioUrl to non-host {label}: {pp.get('audioUrl')}")
                require("answerIndex" not in pp and "songTitle" not in pp, f"LEAKED answer/songTitle to {label}")

            q_local = _MELODY_BY_ID.get(str(hp.get("id") or ""))
            correct_idx = int(q_local["answerIndex"]) if q_local is not None else 0
            wrong_idx = (correct_idx + 1) % max(2, len(hp.get("options") or [0, 1, 2, 3]))

            for cid, idx in ((p1, correct_idx), (p2, wrong_idx), (p3, correct_idx)):
                st, _ = sess.act(cid, "submit_answer", answer=str(idx))
                require(st == 200, f"submit_answer failed for {cid}: {st}")

            rev = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "reveal", desc="melody reveal")
            rev_p = rev.get("currentPrompt") or {}
            require("answerIndex" in rev_p, "Reveal should expose answerIndex")
            require(bool(rev_p.get("songTitle")), "Reveal should expose songTitle")
            correct_groups = [g for g in (rev.get("groups") or []) if g.get("isCorrect")]
            require(len(correct_groups) == 1, f"Expected exactly 1 correct option group, got {len(correct_groups)}")

            st, _ = sess.act(p1, "lock_scores")
            require(st == 200, f"lock_scores failed: {st}")
            after = sess.sse[p1].wait_for(
                lambda rm, _e: rm.get("phase") in ("scored", "finished"),
                desc="melody scored/finished",
            )
            if q_local is not None:
                scores = {p["id"]: p["score"] for p in after["players"]}
                require(scores[p1] >= 3 and scores[p3] >= 3 and scores[p2] == 0, f"Melody score mismatch: {scores}")
                require(after["phase"] == "finished", f"Expected finished after hitting targetScore=3, got {after['phase']}")

            st, _ = sess.act(p1, "reset_game")
            require(st == 200, f"reset_game failed: {st}")
            sess.sse[p3].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("round") == 0, desc="melody reset")
            return "host-only audioUrl isolation, songTitle reveal, speed bonus & finish OK"

        run_check(report, gid, "audioHostOnly privacy, reveal, speed bonus & finish", step_audio_privacy_and_scoring, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# 4. Trivia Showdown (Solo Sprint + Team Blitz)
# ---------------------------------------------------------------------------


def validate_trivia_showdown(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "trivia-showdown"
    sess = RoomSession(client, report, gid, timeout)
    p1 = p2 = p3 = p4 = ""
    try:
        def step_solo_sprint() -> str:
            nonlocal p1, p2, p3
            p1, code = sess.create("h1", "QA-Quiz1")
            p2 = sess.join("p2", "QA-Quiz2")
            p3 = sess.join("p3", "QA-Quiz3")
            sess.connect_sse([p1, p2, p3])
            st, _ = sess.act(p1, "update_settings", playMode="solo", targetScore=3, timerSeconds=20)
            require(st == 200, f"solo update_settings failed: {st}")
            st, _ = sess.act(p1, "start_game")
            require(st == 200, f"solo start_game failed: {st}")

            r1 = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="solo writing")
            pr1 = r1.get("currentPrompt") or {}
            require("answerIndex" not in pr1, "LEAKED answerIndex in trivia writing phase!")
            first_id = pr1.get("id")

            st, _ = sess.act(p1, "skip_prompt")
            require(st == 200, f"skip_prompt failed: {st}")
            r_skip = sess.sse[p1].wait_for(
                # p1's listener may still hold the lobby snapshot, where currentPrompt is None.
                lambda rm, _e: rm.get("phase") == "writing"
                and (rm.get("currentPrompt") or {}).get("id") not in (None, first_id),
                desc="skip_prompt rotated question",
            )
            pr = r_skip["currentPrompt"]
            q_local = _TRIVIA_BY_ID.get(str(pr.get("id") or ""))
            correct_idx = int(q_local["answerIndex"]) if q_local is not None else 0
            wrong_idx = (correct_idx + 1) % max(2, len(pr.get("options") or [0, 1, 2, 3]))

            for cid, idx in ((p1, correct_idx), (p2, correct_idx), (p3, wrong_idx)):
                st, _ = sess.act(cid, "submit_answer", answer=str(idx))
                require(st == 200, f"solo submit failed: {st}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "reveal", desc="solo reveal")
            st, _ = sess.act(p1, "lock_scores")
            require(st == 200, f"solo lock_scores failed: {st}")
            fin = sess.sse[p3].wait_for(lambda rm, _e: rm.get("phase") in ("scored", "finished"), desc="solo scored")
            if q_local is not None:
                require(fin["phase"] == "finished", f"Expected Solo Sprint finished (target=3), got {fin['phase']}")
            return f"room={code}, Solo Sprint privacy, skip_prompt, speed bonus & finish OK"

        if not run_check(report, gid, "Solo Sprint mode (privacy, skip, speed bonus, finish)", step_solo_sprint, verbose):
            return

        def step_team_blitz() -> str:
            nonlocal p4
            st, _ = sess.act(p1, "reset_game")
            require(st == 200, f"reset_game failed: {st}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("round") == 0, desc="reset before Team Blitz")

            p4 = sess.join("p4", "QA-Quiz4")
            sess.connect_sse([p4])

            st, _ = sess.act(p1, "update_settings", playMode="team", teamCount=2, roundsPerTeam=1, timerSeconds=30)
            require(st == 200, f"team mode update_settings failed: {st}")
            lob = sess.sse[p4].wait_for(
                lambda rm, _e: (rm.get("settings") or {}).get("lightningMode") is True,
                desc="team blitz settings SSE",
            )
            require(lob["settings"].get("teamMode") and lob["settings"].get("scribeMode"), "Team Blitz flags not set")

            st_nh1, _ = sess.act(p2, "trivia_randomize_teams")
            require(st_nh1 == 403, f"Non-host trivia_randomize_teams should be 403, got {st_nh1}")
            st_nh2, _ = sess.act(p2, "trivia_set_team", playerId=p3, team="red")
            require(st_nh2 == 403, f"Non-host trivia_set_team for other should be 403, got {st_nh2}")

            st_sh, _ = sess.act(p1, "trivia_randomize_teams")
            require(st_sh == 200, f"trivia_randomize_teams failed: {st_sh}")
            for pid, team in ((p1, "red"), (p2, "red"), (p3, "blue"), (p4, "blue")):
                st_t, _ = sess.act(p1, "trivia_set_team", playerId=pid, team=team)
                require(st_t == 200, f"trivia_set_team failed for {pid}: {st_t}")
            for scribe_id in (p1, p3):
                st_s, _ = sess.act(p1, "trivia_set_scribe", playerId=scribe_id)
                require(st_s == 200, f"trivia_set_scribe failed for {scribe_id}: {st_s}")

            st, _ = sess.act(p1, "start_game")
            require(st == 200, f"Team Blitz start_game failed: {st}")
            t1_room = sess.sse[p1].wait_for(
                lambda rm, _e: rm.get("phase") == "writing" and bool(rm.get("activeTurnTeam")),
                desc="Team Blitz Turn 1",
            )
            t1_team = t1_room["activeTurnTeam"]
            t2_team = "blue" if t1_team == "red" else "red"
            t1_scribe, t1_member = (p1, p2) if t1_team == "red" else (p3, p4)
            t2_scribe = p3 if t1_team == "red" else p1

            sess.act(t2_scribe, "submit_answer", answer="0")
            sess.act(t1_member, "submit_answer", answer="0")
            after_bad = sess.state(p1)
            require(
                (after_bad.get("lightningTurnStats") or {}).get("answered", 0) == 0,
                f"Off-turn or non-scribe answer was accepted: {after_bad.get('lightningTurnStats')}",
            )

            for expected_n in (1, 2):
                cur = sess.state(t1_scribe)
                pr = cur.get("currentPrompt") or {}
                q_local = _TRIVIA_BY_ID.get(str(pr.get("id") or ""))
                ans_idx = int(q_local["answerIndex"]) if q_local is not None else 0
                st, _ = sess.act(t1_scribe, "submit_answer", answer=str(ans_idx))
                require(st == 200, f"Rapid-fire answer #{expected_n} failed: {st}")
                updated = sess.sse[p4].wait_for(
                    lambda rm, _e, n=expected_n: (rm.get("lightningTurnStats") or {}).get("answered") == n,
                    desc=f"rapid-fire answer #{expected_n} SSE",
                )
                require(updated["phase"] == "writing", "Team Blitz should stay in writing during rapid-fire")

            st, _ = sess.act(p1, "reveal_now")
            require(st == 200, f"Turn 1 reveal_now failed: {st}")
            sess.sse[p3].wait_for(lambda rm, _e: rm.get("phase") == "scored", desc="Team Blitz Turn 1 scored")

            st, _ = sess.act(p1, "next_round")
            require(st == 200, f"Turn 2 next_round failed: {st}")
            t2_room = sess.sse[p3].wait_for(
                lambda rm, _e: rm.get("phase") == "writing" and rm.get("round") == 2 and rm.get("activeTurnTeam") == t2_team,
                desc="Team Blitz Turn 2 activeTurnTeam switch",
            )
            pr2 = t2_room.get("currentPrompt") or {}
            q2_local = _TRIVIA_BY_ID.get(str(pr2.get("id") or ""))
            wrong2 = (int(q2_local["answerIndex"]) + 1) % 4 if q2_local is not None else 0
            sess.act(t2_scribe, "submit_answer", answer=str(wrong2))
            sess.sse[p1].wait_for(
                lambda rm, _e: rm.get("round") == 2 and (rm.get("lightningTurnStats") or {}).get("answered") == 1,
                desc="Turn 2 scribe answer",
            )

            st, _ = sess.act(p1, "reveal_now")
            require(st == 200, f"Turn 2 reveal_now failed: {st}")
            fin = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "finished", desc="Team Blitz finished")
            require(bool(fin.get("winningTeams")), f"Missing winningTeams: {fin}")
            require(isinstance(fin.get("teamScores"), dict), f"Missing teamScores: {fin}")
            if q2_local is not None:
                require(fin["winningTeams"] == [t1_team], f"Expected winningTeams=[{t1_team}], got {fin['winningTeams']}")

            st, _ = sess.act(p1, "reset_game")
            require(st == 200, f"reset_game failed: {st}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("round") == 0, desc="Team Blitz reset")
            return f"Team Blitz 2-team scribe enforcement, rapid-fire x2, turn switch & {fin['winningTeams']} win OK"

        run_check(report, gid, "Team Blitz mode (scribes, rapid-fire, turns, finish)", step_team_blitz, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# 5. Flag Quest (trivia + flags)
# ---------------------------------------------------------------------------


def validate_flag_quest(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "flag-quest"
    sess = RoomSession(client, report, gid, timeout)
    p1 = p2 = ""
    try:
        def step_full_flow() -> str:
            nonlocal p1, p2
            p1, code = sess.create("h1", "QA-Vex1")
            p2 = sess.join("p2", "QA-Vex2")
            sess.connect_sse([p1, p2])
            st, _ = sess.act(p1, "update_settings", targetScore=3, timerSeconds=20)
            require(st == 200, f"update_settings failed: {st}")

            st, _ = sess.act(p1, "start_game")
            require(st == 200, f"start_game failed: {st}")
            r1 = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="flag writing")
            pr = r1.get("currentPrompt") or {}
            require(len(str(pr.get("flagCode") or "")) == 2, f"Invalid flagCode: {pr}")
            require(bool(pr.get("flagEmoji")), f"Missing flagEmoji: {pr}")
            require(len(pr.get("options") or []) == 4, f"Expected 4 flag options: {pr}")
            require("answerIndex" not in pr, "LEAKED answerIndex in Flag Quest writing phase!")

            q_local = _FLAG_BY_ID.get(str(pr.get("id") or ""))
            correct_idx = int(q_local["answerIndex"]) if q_local is not None else 0
            wrong_idx = (correct_idx + 1) % 4

            st1, _ = sess.act(p1, "submit_answer", answer=str(correct_idx))
            st2, _ = sess.act(p2, "submit_answer", answer=str(wrong_idx))
            require(st1 == 200 and st2 == 200, f"Flag submit_answer failed: {st1}, {st2}")

            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "reveal", desc="flag reveal")
            st, _ = sess.act(p1, "lock_scores")
            require(st == 200, f"lock_scores failed: {st}")
            after = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") in ("scored", "finished"), desc="flag scored")
            if q_local is not None:
                scores = {p["id"]: p["score"] for p in after["players"]}
                require(scores[p1] == 3 and scores[p2] == 0, f"Flag Quest scoring mismatch: {scores}")
                require(after["phase"] == "finished", f"Expected Flag Quest finished at 3 pts, got {after['phase']}")

            st, _ = sess.act(p1, "reset_game")
            require(st == 200, f"reset_game failed: {st}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("round") == 0, desc="flag reset")
            return f"room={code}, flagCode={pr['flagCode']}, privacy, +3/0 scoring & finish OK"

        run_check(report, gid, "flag metadata, privacy, scoring & finish", step_full_flow, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# 6. Quick Bluff (prompt-vote)
# ---------------------------------------------------------------------------


def validate_quick_bluff(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "quick-bluff"
    sess = RoomSession(client, report, gid, timeout)
    p1 = p2 = p3 = ""
    try:
        def step_full_flow() -> str:
            nonlocal p1, p2, p3
            p1, code = sess.create("h1", "QA-Bluff1")
            p2 = sess.join("p2", "QA-Bluff2")
            p3 = sess.join("p3", "QA-Bluff3")
            sess.join_display()
            sess.connect_sse([p1, p2, p3])
            st, _ = sess.act(p1, "update_settings", targetScore=4, timerSeconds=45)
            require(st == 200, f"update_settings failed: {st}")

            st, _ = sess.act(p1, "start_game")
            require(st == 200, f"start_game failed: {st}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="quick-bluff writing")

            st, _ = sess.act(p1, "submit_answer", answer="QA Bluff Alpha")
            require(st == 200, f"p1 submit failed: {st}")
            p2_mid = sess.sse[p2].wait_for(
                lambda rm, _e: any(p["id"] == p1 and p["locked"] for p in rm.get("players", [])),
                desc="p1 locked SSE",
            )
            p1_seen = next(p for p in p2_mid["players"] if p["id"] == p1)
            require(p1_seen.get("answer") == "", f"LEAKED answer during writing: {p1_seen.get('answer')}")

            for cid, ans in ((p2, "QA Bluff Beta"), (p3, "QA Bluff Gamma")):
                st, _ = sess.act(cid, "submit_answer", answer=ans)
                require(st == 200, f"submit_answer failed for {cid}: {st}")

            v1 = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "voting", desc="voting phase p1")
            v2 = sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "voting", desc="voting phase p2")
            entries1 = v1.get("voteEntries") or []
            require(len(entries1) == 3, f"Expected 3 voteEntries, got {len(entries1)}")
            for e in entries1:
                require(e.get("playerId") == "", f"LEAKED author playerId during voting: {e}")
                require(e.get("votes") == 0, f"LEAKED vote count during voting: {e}")
            mine1 = [e for e in entries1 if e.get("isMine")]
            require(len(mine1) == 1 and mine1[0]["text"] == "QA Bluff Alpha", f"isMine mismatch for p1: {entries1}")

            sess.act(p1, "submit_vote", entryId=mine1[0]["id"])
            p1_after_self = next(p for p in sess.state(p1)["players"] if p["id"] == p1)
            require(not p1_after_self.get("voted"), "Self-vote was erroneously accepted!")

            alpha_id = next(e["id"] for e in v2["voteEntries"] if e["text"] == "QA Bluff Alpha")
            beta_id = next(e["id"] for e in entries1 if e["text"] == "QA Bluff Beta")
            for cid, eid in ((p2, alpha_id), (p3, alpha_id), (p1, beta_id)):
                st, _ = sess.act(cid, "submit_vote", entryId=eid)
                require(st == 200, f"submit_vote failed for {cid}: {st}")

            fin = sess.sse[p3].wait_for(lambda rm, _e: rm.get("phase") == "finished", desc="quick-bluff finish")
            scores = {p["id"]: p["score"] for p in fin["players"]}
            require(scores[p1] == 4 and scores[p2] == 2 and scores[p3] == 0, f"Vote scores mismatch: {scores}")
            winner_ids = {w["id"] for w in fin.get("winners") or []}
            require(winner_ids == {p1}, f"Expected winner p1, got {winner_ids}")
            require(all(bool(e.get("playerId")) for e in fin.get("voteEntries") or []), "Authors not revealed after finish")

            st, _ = sess.act(p1, "reset_game")
            require(st == 200, f"reset_game failed: {st}")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("round") == 0, desc="quick-bluff reset")
            return f"room={code}, writing+voting anonymity, anti-self-vote, auto-score (+4/+2/0) & finish OK"

        run_check(report, gid, "writing/voting privacy, anti-self-vote, scoring & finish", step_full_flow, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# 7 & 8. English Codenames & Telugu Codenames (codenames)
# ---------------------------------------------------------------------------


def validate_codenames(
    client: ArcadeClient,
    report: ValidationReport,
    game_id: str,
    timeout: float,
    verbose: bool,
) -> None:
    sess = RoomSession(client, report, game_id, timeout)
    p_rs = p_ro = p_bs = p_bo = p_tv = ""

    def assert_operative_privacy(op_room: Dict[str, Any], label: str) -> None:
        cn = op_room.get("codenames") or {}
        require(not cn.get("viewerCanSeeKey"), f"{label}: operative leaked viewerCanSeeKey=True")
        require(not cn.get("viewerIsSpymaster"), f"{label}: operative leaked viewerIsSpymaster=True")
        require(cn.get("hints") == [], f"{label}: operative leaked hints: {cn.get('hints')}")
        require(cn.get("hintsLeft") == 0, f"{label}: operative leaked hintsLeft={cn.get('hintsLeft')}")
        for card in cn.get("board") or []:
            if not card.get("revealed"):
                require(
                    card.get("role") == "hidden",
                    f"{label}: LEAKED unrevealed card #{card.get('index')} ({card.get('word')}) role={card.get('role')}",
                )

    def assert_spymaster_key(spy_room: Dict[str, Any], label: str) -> None:
        cn = spy_room.get("codenames") or {}
        require(cn.get("viewerCanSeeKey") is True, f"{label}: spymaster missing viewerCanSeeKey")
        require(cn.get("viewerIsSpymaster") is True, f"{label}: spymaster missing viewerIsSpymaster")
        roles = [c.get("role") for c in (cn.get("board") or [])]
        require("hidden" not in roles, f"{label}: spymaster saw hidden cards!")

    def team_actors(team: str) -> Tuple[str, str]:
        return (p_rs, p_ro) if team == "red" else (p_bs, p_bo)

    try:
        def step_setup_and_roles() -> str:
            nonlocal p_rs, p_ro, p_bs, p_bo, p_tv
            p_rs, code = sess.create("rs", "QA-RedSpy")
            p_ro = sess.join("ro", "QA-RedOp")
            p_bs = sess.join("bs", "QA-BlueSpy")
            p_bo = sess.join("bo", "QA-BlueOp")
            p_tv = sess.join_display()

            st_prev, prev = client.get_json(f"/api/room/preview?code={code}")
            require(st_prev == 200 and prev.get("exists") and prev.get("template") == "codenames", f"preview mismatch: {prev}")
            sess.connect_sse([p_rs, p_ro, p_bs, p_bo])

            st1, _ = sess.act(p_ro, "start_game")
            require(st1 == 403, f"Non-host start_game should be 403, got {st1}")
            st2, _ = sess.act(p_ro, "cn_randomize_teams")
            require(st2 == 403, f"Non-host cn_randomize_teams should be 403, got {st2}")
            st3, _ = sess.act(p_ro, "cn_set_role", playerId=p_bo, team="red", cnRole="operative")
            require(st3 == 403, f"Non-host cn_set_role for other should be 403, got {st3}")

            st_sh, _ = sess.act(p_rs, "cn_randomize_teams")
            require(st_sh == 200, f"cn_randomize_teams failed: {st_sh}")
            after_sh = sess.state(p_rs)
            for t in ("red", "blue"):
                spies = [p for p in after_sh["players"] if p.get("team") == t and p.get("cnRole") == "spymaster"]
                require(len(spies) == 1, f"Expected 1 {t} spymaster after shuffle, got {len(spies)}")

            sess.act(p_rs, "cn_set_role", playerId=p_rs, team="red", cnRole="spymaster")
            sess.act(p_rs, "cn_set_role", playerId=p_ro, team="red", cnRole="spymaster")
            dem = sess.state(p_rs)
            pr_rs = next(p for p in dem["players"] if p["id"] == p_rs)
            pr_ro = next(p for p in dem["players"] if p["id"] == p_ro)
            require(pr_rs["cnRole"] == "operative" and pr_ro["cnRole"] == "spymaster", "Single-spymaster demotion failed")

            for pid, team, role in (
                (p_rs, "red", "spymaster"),
                (p_ro, "red", "operative"),
                (p_bs, "blue", "spymaster"),
                (p_bo, "blue", "operative"),
            ):
                st_r, _ = sess.act(pid, "cn_set_role", playerId=pid, team=team, cnRole=role)
                require(st_r == 200, f"cn_set_role failed for {pid}: {st_r}")
            st_rn, _ = sess.act(p_bo, "rename_player", name="QA-BlueOp2")
            require(st_rn == 200, f"rename_player failed: {st_rn}")
            sess.sse[p_rs].wait_for(
                lambda rm, _e: any(p["id"] == p_bo and p["name"] == "QA-BlueOp2" for p in rm.get("players", [])),
                desc="rename_player broadcast",
            )
            return f"room={code}, 4p+TV+4 SSE, 403 guards, shuffle, demotion & rename OK"

        if not run_check(report, game_id, "setup, roles, auth guards & rename", step_setup_and_roles, verbose):
            return

        game1_words: Set[str] = set()

        def step_board_privacy_and_hints() -> str:
            st, _ = sess.act(p_rs, "start_game")
            require(st == 200, f"start_game failed: {st}")

            spy_r = sess.sse[p_rs].wait_for(lambda rm, _e: rm.get("phase") == "writing" and isinstance(rm.get("codenames"), dict), desc="Red Spy start")
            op_r = sess.sse[p_ro].wait_for(lambda rm, _e: rm.get("phase") == "writing" and isinstance(rm.get("codenames"), dict), desc="Red Op start")
            spy_b = sess.sse[p_bs].wait_for(lambda rm, _e: rm.get("phase") == "writing" and isinstance(rm.get("codenames"), dict), desc="Blue Spy start")
            op_b = sess.sse[p_bo].wait_for(lambda rm, _e: rm.get("phase") == "writing" and isinstance(rm.get("codenames"), dict), desc="Blue Op start")
            tv_r = sess.state(p_tv)

            assert_spymaster_key(spy_r, "Red Spymaster")
            assert_spymaster_key(spy_b, "Blue Spymaster")
            assert_operative_privacy(op_r, "Red Operative")
            assert_operative_privacy(op_b, "Blue Operative")
            assert_operative_privacy(tv_r, "TV Display")

            cn = spy_r["codenames"]
            board = cn["board"]
            require(len(board) == 25, f"Expected 25 cards, got {len(board)}")
            words = [c["word"] for c in board]
            require(len(set(words)) == 25, "Duplicate words on 5x5 board!")
            game1_words.update(words)
            if game_id == "telugu-codenames":
                missing_te = [c["word"] for c in board if not (c.get("telugu") or "").strip()]
                require(not missing_te, f"Telugu cards missing Telugu script: {missing_te[:5]}")

            starting = cn["startingTeam"]
            other = "blue" if starting == "red" else "red"
            roles = [c["role"] for c in board]
            require(
                roles.count(starting) == 9 and roles.count(other) == 8 and roles.count("neutral") == 7 and roles.count("assassin") == 1,
                f"Board role distribution invalid: starting={starting}",
            )

            act_spy, act_op = team_actors(starting)
            oth_spy, _ = team_actors(other)
            require(sess.act(oth_spy, "cn_give_clue", word="WRONG", count=2)[0] == 400, "Off-turn spymaster clue should be 400")
            require(sess.act(act_op, "cn_give_clue", word="OPCLUE", count=1)[0] == 400, "Operative clue should be 400")
            require(sess.act(act_op, "cn_request_hint")[0] == 400, "Operative hint should be 400")
            require(sess.act(act_op, "cn_guess", index=0)[0] == 400, "Operative guess in clue phase should be 400")

            st_h, hres = sess.act(act_spy, "cn_request_hint")
            require(st_h == 200 and hres.get("ok"), f"Active spymaster hint failed: {st_h} {hres}")
            hints = hres.get("hints") or []
            assassin_word = next(c["word"].upper() for c in board if c["role"] == "assassin")
            for h in hints:
                require(assassin_word not in {str(w).upper() for w in (h.get("words") or [])}, f"Hint hit assassin {assassin_word}!")
            expected_left = 1 if hints else 2
            require(sess.state(act_spy)["codenames"]["hintsLeft"] == expected_left, "hintsLeft did not decrement cleanly")
            sess.act(act_spy, "cn_request_hint")
            require(sess.state(act_spy)["codenames"]["hintsLeft"] == expected_left, "Duplicate hint double-charged!")
            assert_operative_privacy(sess.state(act_op), "Operative after hint")
            return f"25 unique cards ({starting} 9v8), key isolated, {len(hints)} safe hint(s)"

        if not run_check(report, game_id, "board integrity, key privacy & safe hints", step_board_privacy_and_hints, verbose):
            return

        def step_full_game_and_game2() -> str:
            cn = sess.state(p_rs)["codenames"]
            t1 = cn["turn"]
            t2 = "blue" if t1 == "red" else "red"
            t1_spy, t1_op = team_actors(t1)
            t2_spy, t2_op = team_actors(t2)

            require(sess.act(t1_spy, "cn_give_clue", word="QAONE", count=2)[0] == 200, "t1 clue failed")
            op1 = sess.sse[t1_op].wait_for(
                lambda rm, _e: (rm.get("codenames") or {}).get("turnPhase") == "guess"
                and ((rm.get("codenames") or {}).get("clue") or {}).get("word") == "QAONE",
                desc="t1 clue SSE",
            )
            require(op1["codenames"]["guessesLeft"] == 3, "Expected guessesLeft=3")
            require(sess.state(t1_spy)["codenames"]["hints"] == [], "Hints not cleared after clue")

            board = sess.state(p_rs)["codenames"]["board"]
            own_idx = next(c["index"] for c in board if c["role"] == t1 and not c["revealed"])
            require(sess.act(t1_spy, "cn_guess", index=own_idx)[0] == 400, "Spymaster guess should be 400")
            require(sess.act(t2_op, "cn_guess", index=own_idx)[0] == 400, "Off-turn op guess should be 400")

            st_g, g1 = sess.act(t1_op, "cn_guess", index=own_idx)
            require(st_g == 200 and g1.get("role") == t1, f"Own guess failed: {st_g} {g1}")
            op1_after = sess.sse[t1_op].wait_for(
                lambda rm, _e: (rm.get("codenames") or {}).get("guessesLeft") == 2
                and any(c["index"] == own_idx and c["revealed"] for c in (rm.get("codenames") or {}).get("board") or []),
                desc="own guess SSE",
            )
            assert_operative_privacy(op1_after, "Operative after 1st reveal")
            require(sess.act(t1_op, "cn_guess", index=own_idx)[0] == 400, "Re-guessing revealed card should be 400")

            neutral_idx = next(c["index"] for c in board if c["role"] == "neutral" and not c["revealed"])
            st_n, gn = sess.act(t1_op, "cn_guess", index=neutral_idx)
            require(st_n == 200 and gn.get("role") == "neutral", f"Neutral guess failed: {st_n} {gn}")
            sess.sse[t2_spy].wait_for(
                lambda rm, _e: (rm.get("codenames") or {}).get("turn") == t2
                and (rm.get("codenames") or {}).get("turnPhase") == "clue"
                and any(c["index"] == neutral_idx and c["revealed"] for c in (rm.get("codenames") or {}).get("board") or []),
                desc="neutral turn switch",
            )

            require(sess.act(t2_spy, "cn_give_clue", word="QATWO", count=2)[0] == 200, "t2 clue failed")
            board = sess.state(p_rs)["codenames"]["board"]
            t2_own = next(c["index"] for c in board if c["role"] == t2 and not c["revealed"])
            require(sess.act(t2_op, "cn_guess", index=t2_own)[0] == 200, "t2 own guess failed")
            require(sess.act(t2_op, "cn_end_turn")[0] == 200, "t2 cn_end_turn failed")
            sess.sse[t1_spy].wait_for(
                lambda rm, _e: (rm.get("codenames") or {}).get("turn") == t1
                and (rm.get("codenames") or {}).get("turnPhase") == "clue"
                and any(e.get("type") == "pass" for e in (rm.get("codenames") or {}).get("log") or []),
                desc="end_turn switch",
            )

            require(sess.act(t1_spy, "cn_give_clue", word="QATHREE", count=1)[0] == 200, "t1 turn 3 clue failed")
            before_opp = sess.state(p_rs)["codenames"]
            t2_rem_key = "redRemaining" if t2 == "red" else "blueRemaining"
            t2_rem_before = before_opp[t2_rem_key]
            t2_card = next(c["index"] for c in before_opp["board"] if c["role"] == t2 and not c["revealed"])
            require(sess.act(t1_op, "cn_guess", index=t2_card)[0] == 200, "opponent card guess failed")
            after_opp = sess.sse[t2_spy].wait_for(
                lambda rm, _e: (rm.get("codenames") or {}).get("turn") == t2
                and (rm.get("codenames") or {}).get("turnPhase") == "clue"
                and any(c["index"] == t2_card and c["revealed"] for c in (rm.get("codenames") or {}).get("board") or []),
                desc="opp switch",
            )
            require(after_opp["codenames"][t2_rem_key] == t2_rem_before - 1, "Opponent remaining count mismatch")

            require(sess.act(t2_spy, "cn_give_clue", word="QAFINISH", count=0)[0] == 200, "unlimited clue failed")
            cur_cn = sess.state(t2_spy)["codenames"]
            require(cur_cn["guessesLeft"] == 99, f"Expected guessesLeft=99, got {cur_cn['guessesLeft']}")
            for idx in [c["index"] for c in cur_cn["board"] if c["role"] == t2 and not c["revealed"]]:
                st_f, g_f = sess.act(t2_op, "cn_guess", index=idx)
                require(st_f == 200 and g_f.get("role") == t2, f"Final clearing guess failed: {st_f} {g_f}")
            fin1 = sess.sse[t1_op].wait_for(lambda rm, _e: rm.get("phase") == "finished", desc="Game 1 all_found")
            require(
                fin1["codenames"]["winner"] == t2
                and fin1["codenames"]["winReason"] == "all_found"
                and all(c["revealed"] for c in fin1["codenames"]["board"]),
                "Game 1 all_found end state invalid",
            )

            require(sess.act(p_rs, "next_round")[0] == 200, "next_round failed")
            spy2 = sess.sse[p_rs].wait_for(lambda rm, _e: rm.get("phase") == "writing" and rm.get("round", 0) >= 2, desc="Game 2 start")
            op2 = sess.sse[p_ro].wait_for(lambda rm, _e: rm.get("phase") == "writing" and rm.get("round", 0) >= 2, desc="Game 2 op")
            assert_operative_privacy(op2, "Game 2 Operative")

            cn2 = spy2["codenames"]
            g2_words = {c["word"] for c in cn2["board"]}
            require(len(g2_words) == 25 and not game1_words.intersection(g2_words), "Game 2 repeated words from Game 1!")
            require(cn2["hintsLeft"] == 2, f"Game 2 hintsLeft did not reset: {cn2['hintsLeft']}")

            g2_turn = cn2["turn"]
            g2_other = "blue" if g2_turn == "red" else "red"
            g2_spy, g2_op = team_actors(g2_turn)
            require(sess.act(g2_spy, "cn_give_clue", word="QADANGER", count=1)[0] == 200, "Game 2 clue failed")
            ass_idx = next(c["index"] for c in cn2["board"] if c["role"] == "assassin")
            st_a, ares = sess.act(g2_op, "cn_guess", index=ass_idx)
            require(st_a == 200 and ares.get("role") == "assassin", f"Assassin guess failed: {st_a} {ares}")
            fin2 = sess.sse[g2_op].wait_for(
                lambda rm, _e: rm.get("phase") == "finished" and (rm.get("codenames") or {}).get("winReason") == "assassin",
                desc="Game 2 assassin finish",
            )
            require(fin2["codenames"]["winner"] == g2_other, "Assassin winner mismatch")

            require(sess.act(p_rs, "reset_game")[0] == 200, "reset_game failed")
            sess.sse[p_bo].wait_for(lambda rm, _e: rm.get("phase") == "lobby" and rm.get("codenames") is None, desc="reset to lobby")
            return f"all_found ({t2.upper()}), 0/25 dedup, assassin ({g2_other.upper()}) & reset OK"

        run_check(report, game_id, "full game loop (all_found, dedup, assassin & reset)", step_full_game_and_game2, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# Optional: Bubble Hop (bubble-pop, runs automatically if published)
# ---------------------------------------------------------------------------


def validate_bubble_hop(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "bubble-hop"
    sess = RoomSession(client, report, gid, timeout)
    p1 = p2 = ""
    try:
        def step_full_flow() -> str:
            nonlocal p1, p2
            p1, code = sess.create("h1", "QA-Hop1")
            p2 = sess.join("p2", "QA-Hop2")
            sess.connect_sse([p1, p2])
            require(sess.act(p1, "start_game")[0] == 200, "bubble-hop start_game failed")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="bubble-hop writing")
            require(sess.act(p1, "bubble_pop", bonus=3)[0] == 200, "bubble_pop failed")
            for _ in range(3):
                require(sess.act(p2, "bubble_burst")[0] == 200, "bubble_burst failed")
            fin = sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "finished", desc="bubble-hop elimination finish")
            winner_ids = {w["id"] for w in fin.get("winners") or []}
            require(winner_ids == {p1}, f"Expected survivor p1 to win, got {winner_ids}")
            require(sess.act(p1, "reset_game")[0] == 200, "reset_game failed")
            sess.sse[p2].wait_for(lambda rm, _e: rm.get("phase") == "lobby", desc="bubble-hop reset")
            return f"room={code}, bubble_pop, 3-burst elimination & survivor victory OK"

        run_check(report, gid, "pop, burst elimination, survivor win & reset", step_full_flow, verbose)
    finally:
        sess.cleanup()


def validate_imposter_word(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "imposter-word"
    sess = RoomSession(client, report, gid, timeout)
    host = p1 = p2 = p3 = p4 = ""
    imp_id = ""
    crew_ids: List[str] = []
    secret_word = ""
    try:
        def step_setup_and_guards() -> str:
            nonlocal host, p1, p2, p3, p4
            host, code = sess.create("tv", None)
            p1 = sess.join("p1", "QA-Imp1")
            p2 = sess.join("p2", "QA-Imp2")
            # Fewer than 3 players must fail to start
            st_min, _ = sess.act(host, "start_game")
            require(st_min == 400, f"Expected 400 when starting with 2 players, got {st_min}")
            p3 = sess.join("p3", "QA-Imp3")
            p4 = sess.join("p4", "QA-Imp4")
            sess.connect_sse([host, p1, p2, p3, p4])

            # Host-only guards
            st_nonhost, _ = sess.act(p1, "imp_update_settings", pack="food")
            require(st_nonhost == 403, f"Expected 403 for non-host imp_update_settings, got {st_nonhost}")

            # Voting timer must be >= 30s
            st_bad_timer, _ = sess.act(host, "imp_update_settings", votingTimerSeconds=15)
            require(st_bad_timer == 400, f"Expected 400 for votingTimerSeconds=15, got {st_bad_timer}")

            st_cfg, _ = sess.act(host, "imp_update_settings", pack="food", imposterCount=1, votingTimerSeconds=45)
            require(st_cfg == 200, f"Expected 200 for valid imp_update_settings, got {st_cfg}")
            st_target, _ = sess.act(host, "update_settings", targetScore=3)
            require(st_target == 200, f"Expected 200 for targetScore=3, got {st_target}")
            return f"room={code}, 3-player min guard, 403 host guard & votingTimerSeconds>=30 OK"

        def step_start_privacy_and_clue_turn() -> str:
            nonlocal imp_id, crew_ids, secret_word
            require(sess.act(host, "start_game")[0] == 200, "imposter-word start_game failed")
            tv_rm = sess.sse[host].wait_for(lambda rm, _e: rm.get("phase") == "writing", desc="imposter writing phase")
            tv_imp = tv_rm.get("imposter") or {}
            require(tv_imp.get("viewerRole") == "spectator", "TV host should be spectator")
            require(tv_imp.get("secretWord") == "", "TV host leaked secretWord during clues")
            require(tv_imp.get("categoryName") == "", "TV host leaked categoryName during clues")
            require(tv_imp.get("imposterIds") == [], "TV host leaked imposterIds during clues")

            roles: Dict[str, Dict[str, Any]] = {}
            for pid in (p1, p2, p3, p4):
                rm = sess.sse[pid].wait_for(lambda r, _e: r.get("phase") == "writing", desc=f"imposter writing {pid}")
                roles[pid] = rm.get("imposter") or {}

            imps = [pid for pid, info in roles.items() if info.get("viewerRole") == "imposter"]
            crews = [pid for pid, info in roles.items() if info.get("viewerRole") == "crew"]
            require(len(imps) == 1 and len(crews) == 3, f"Expected 1 imposter & 3 crew, got {len(imps)}/{len(crews)}")
            imp_id = imps[0]
            crew_ids = crews

            require(roles[imp_id].get("secretWord") == "", "Imposter leaked secretWord during clues")
            require(roles[imp_id].get("imposterIds") == [], "Imposter leaked imposterIds during clues")
            secret_word = roles[crew_ids[0]].get("secretWord") or ""
            require(bool(secret_word), "Crewmate did not receive secretWord")
            for cid in crew_ids:
                require(roles[cid].get("secretWord") == secret_word, "Crewmates received mismatched secretWord")
                require(roles[cid].get("imposterIds") == [], "Crewmate leaked imposterIds during clues")

            # Active speaker posts clue -> turn MUST auto-advance to next speaker!
            order = tv_imp.get("speakingOrder") or []
            require(len(order) == 4, f"Expected 4 players in speakingOrder, got {len(order)}")
            first_speaker = order[0]
            st_clue, _ = sess.act(first_speaker, "imp_submit_clue", clue="savory dish")
            require(st_clue == 200, f"imp_submit_clue failed: {st_clue}")
            after_clue = sess.sse[host].wait_for(
                lambda rm, _e: (rm.get("imposter") or {}).get("speakerIndex") == 1
                and (rm.get("imposter") or {}).get("clues", {}).get(first_speaker) == "savory",
                desc="speaker auto-advance after clue",
            )
            require(after_clue["imposter"]["speakerIndex"] == 1, "Speaker turn did not auto-advance")

            # Non-host cannot advance speaker manually
            st_adv, _ = sess.act(p1, "imp_advance_speaker")
            require(st_adv == 403, f"Expected 403 for non-host imp_advance_speaker, got {st_adv}")
            return f"privacy verified (TV/Imp/Crew), 1-word clue trimmed & turn auto-advanced (0→1)"

        def step_voting_timer_and_win() -> str:
            st_nh, _ = sess.act(p1, "imp_start_voting")
            require(st_nh == 403, f"Expected 403 for non-host imp_start_voting, got {st_nh}")
            require(sess.act(host, "imp_start_voting")[0] == 200, "imp_start_voting failed")

            v_tv = sess.sse[host].wait_for(lambda rm, _e: rm.get("phase") == "voting", desc="imposter voting phase")
            require(bool(v_tv.get("roundEndsAt")), "Voting phase did not start a countdown timer (roundEndsAt)")
            require(v_tv["settings"].get("votingTimerSeconds") == 45, "Expected votingTimerSeconds=45")
            require(v_tv["imposter"].get("votes") == {}, "Votes leaked on TV during voting")
            require(v_tv["imposter"].get("voteCounts") == {}, "voteCounts leaked on TV during voting")

            # Self-vote rejected
            st_self, _ = sess.act(crew_ids[0], "imp_cast_vote", targetId=crew_ids[0])
            require(st_self == 400, f"Expected 400 for self-vote, got {st_self}")

            # Crew votes out imposter -> enters last_chance
            for cid in crew_ids:
                require(sess.act(cid, "imp_cast_vote", targetId=imp_id)[0] == 200, "crew imp_cast_vote failed")
            require(sess.act(imp_id, "imp_cast_vote", targetId=crew_ids[0])[0] == 200, "imposter imp_cast_vote failed")

            lc_imp = sess.sse[imp_id].wait_for(
                lambda rm, _e: (rm.get("imposter") or {}).get("subPhase") == "last_chance",
                desc="imposter last_chance subPhase",
            )
            require(lc_imp["imposter"].get("secretWord") == "", "secretWord leaked to imposter during last_chance")
            # Crewmate cannot submit last-chance guess
            st_bad_guess, _ = sess.act(crew_ids[0], "imp_last_chance_guess", guess=secret_word)
            require(st_bad_guess == 400, f"Expected 400 for crew last-chance guess, got {st_bad_guess}")

            # Wrong guess -> crew wins match (targetScore=3 reached!)
            require(sess.act(imp_id, "imp_last_chance_guess", guess="not-the-word-xyz")[0] == 200, "last_chance_guess failed")
            fin_tv = sess.sse[host].wait_for(lambda rm, _e: rm.get("phase") == "finished", desc="imposter match finished")
            require(fin_tv["imposter"].get("winnerSide") == "crew", "Expected crew victory")
            require(fin_tv["imposter"].get("secretWord") == secret_word, "TV should reveal secretWord at round end")
            require(fin_tv["imposter"].get("imposterIds") == [imp_id], "TV should reveal imposterIds at round end")

            require(sess.act(host, "reset_game")[0] == 200, "reset_game failed")
            sess.sse[p1].wait_for(lambda rm, _e: rm.get("phase") == "lobby", desc="imposter reset to lobby")
            return "voting timer active (45s), self-vote blocked, last-chance guess, crew win & reset OK"

        run_check(report, gid, "setup, 3-player min, 403 guards & voting timer>=30s", step_setup_and_guards, verbose)
        run_check(report, gid, "SSE privacy & clue turn auto-advance", step_start_privacy_and_clue_turn, verbose)
        run_check(report, gid, "timed voting, last-chance steal guard, win & reset", step_voting_timer_and_win, verbose)
    finally:
        sess.cleanup()


def validate_hidden_artist(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "hidden-artist"
    sess = RoomSession(client, report, gid, timeout)
    ids: List[str] = []
    tv = ""

    def _string_values(obj: Any) -> List[str]:
        if isinstance(obj, str):
            return [obj]
        if isinstance(obj, dict):
            vals: List[str] = []
            for v in obj.values():
                vals.extend(_string_values(v))
            return vals
        if isinstance(obj, list):
            vals = []
            for item in obj:
                vals.extend(_string_values(item))
            return vals
        return []

    def assert_secret(viewers: List[str], artist: str, secret_word: str, label: str) -> None:
        for viewer in viewers:
            room = sess.state(viewer)
            ha = room["hiddenArtist"]
            require(room["currentPrompt"] is None, f"currentPrompt leaked in hidden-artist ({label})")
            require(ha["result"] is None, f"Result leaked to {viewer} ({label})")
            if viewer == artist:
                if ha["step"] == "pick":
                    require(len(ha["wordChoices"]) == 3, f"Artist missing 3 word choices ({label})")
                else:
                    require(ha["secretWord"] == secret_word, f"Artist missing secret word ({label})")
            else:
                require(ha["wordChoices"] == [], f"LEAKED wordChoices to {viewer} ({label})")
                require(ha["secretWord"] == "", f"LEAKED secretWord to {viewer} ({label})")
                if secret_word:
                    str_vals = _string_values(room)
                    pat = re.compile(rf"\b{re.escape(secret_word)}\b", re.IGNORECASE)
                    require(
                        not any(pat.search(s) for s in str_vals),
                        f"LEAKED word text '{secret_word}' to {viewer} ({label})",
                    )
            for p in room["players"]:
                require(not p["answer"], f"LEAKED player.answer to {viewer} ({label}): {p}")

    def close_guess_for(word: str) -> str:
        # Produce a 1-edit typo guaranteed to trigger private "almost".
        if len(word) >= 4:
            return word[:-1] + ("z" if word[-1].lower() != "z" else "x")
        return word + "s"

    def play_round(number: int, test_strokes: bool = False) -> Dict[str, Any]:
        opened = sess.sse[tv].wait_for(
            lambda rm, _e: rm["phase"] == "writing" and rm["round"] == number and rm["hiddenArtist"]["step"] == "pick",
            desc=f"round {number} pick step",
        )
        artist = opened["hiddenArtist"]["artistId"]
        guessers = [c for c in ids if c != artist]
        assert_secret(ids + [tv], artist, "", f"round {number} pick")

        choices = sess.state(artist)["hiddenArtist"]["wordChoices"]
        require(len(choices) == 3, f"Expected 3 word choices, got {choices}")
        secret_word = choices[0]["word"]

        st, _ = sess.act(guessers[0], "ha_pick_word", index=0)
        require(st == 403, f"Non-artist ha_pick_word should return 403, got {st}")
        st, _ = sess.act(artist, "ha_pick_word", index=0)
        require(st == 200, f"Artist ha_pick_word failed: {st}")

        sess.sse[tv].wait_for(
            lambda rm, _e: rm["hiddenArtist"]["step"] == "draw" and rm["round"] == number,
            desc=f"round {number} draw step",
        )
        assert_secret(ids + [tv], artist, secret_word, f"round {number} draw")

        if test_strokes:
            st, _ = sess.act(guessers[0], "ha_stroke", strokeId="bad", color="#111827", size=5, pts=[10, 10, 40, 40])
            require(st == 403, f"Non-artist ha_stroke should return 403, got {st}")
            st, _ = sess.act(guessers[0], "ha_clear")
            require(st == 403, f"Non-artist ha_clear should return 403, got {st}")
            st, _ = sess.act(guessers[0], "ha_undo")
            require(st == 403, f"Non-artist ha_undo should return 403, got {st}")

            st, body = sess.act(artist, "ha_stroke", strokeId="s1", color="#2563eb", size=5, pts=[20, 20, 120, 80])
            require(st == 200 and body.get("ok"), f"Artist ha_stroke failed: {st} {body}")
            seq = int(body["strokeSeq"])
            sess.sse[tv].wait_for(
                lambda _rm, _e: any(
                    isinstance(ev, dict) and ev.get("type") == "ha_draw" and ev.get("op") == "stroke" and ev.get("seq") == seq
                    for ev in sess.sse[tv]._events
                ),
                desc="live ha_draw stroke on TV",
            )
            # Mid-round reconnect/join receives full stroke replay.
            st, rej = sess.act(tv, "rejoin")
            require(st == 200 and len(rej["room"]["hiddenArtist"]["strokes"]) == 1, "Reconnect lost strokes")

            # Artist undo & host clear work cleanly.
            st, _ = sess.act(artist, "ha_stroke", strokeId="s2", color="#e11d48", size=14, pts=[200, 100, 300, 200])
            require(st == 200, f"Second stroke failed: {st}")
            st, _ = sess.act(artist, "ha_undo")
            require(st == 200, f"Undo failed: {st}")
            st, rej = sess.act(tv, "rejoin")
            require(len(rej["room"]["hiddenArtist"]["strokes"]) == 1, "Undo did not pop stroke")
            st, _ = sess.act(tv, "ha_clear")
            require(st == 403, f"Non-host display ha_clear should return 403, got {st}")
            st, _ = sess.act(ids[0], "ha_clear")
            require(st == 200, f"Host clear failed: {st}")
            sess.sse[tv].wait_for(
                lambda _rm, _e: any(
                    isinstance(ev, dict) and ev.get("type") == "ha_draw" and ev.get("op") == "clear"
                    for ev in sess.sse[tv]._events
                ),
                desc="live ha_draw clear on TV",
            )
            st, rej = sess.act(tv, "rejoin")
            require(len(rej["room"]["hiddenArtist"]["strokes"]) == 0, "Clear did not empty strokes")

        # Private "almost" check
        almost_word = close_guess_for(secret_word)
        if almost_word.lower() != secret_word.lower():
            st, body = sess.act(guessers[0], "submit_answer", answer=almost_word)
            require(st == 200 and body.get("outcome") == "almost", f"Expected almost for '{almost_word}' vs '{secret_word}', got {body}")
            require(sess.state(guessers[0])["hiddenArtist"]["myFeedback"]["status"] == "almost", "Guesser missing private almost")
            for other in [c for c in ids + [tv] if c != guessers[0]]:
                o_ha = sess.state(other)["hiddenArtist"]
                require(not o_ha["myFeedback"] or o_ha["myFeedback"]["status"] != "almost", f"LEAKED almost to {other}")
                require(all(almost_word.lower() not in (f.get("text") or "").lower() for f in o_ha["guessFeed"]), f"LEAKED almost guess text to {other}")

        # Solve with all guessers; last solve ends the round immediately.
        for g in guessers:
            st, body = sess.act(g, "submit_answer", answer=secret_word)
            require(st == 200 and body.get("outcome") == "correct", f"Correct guess failed: {st} {body}")
        out = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] != "writing" and rm["round"] == number, desc="round reveal")
        require(out["hiddenArtist"]["result"]["word"] == secret_word, "Reveal word mismatch")
        require(out["hiddenArtist"]["result"]["solvedCount"] == len(guessers), "Solved count mismatch")
        return out

    try:
        def step_setup_and_guards() -> str:
            nonlocal tv
            h, code = sess.create("h1", "QA-Draw1")
            ids.append(h)
            for n in (2, 3):
                ids.append(sess.join(f"p{n}", f"QA-Draw{n}"))
            tv = sess.join_display()
            sess.connect_sse(ids + [tv])
            for action in ("start_game", "update_settings", "reset_game"):
                st, _ = sess.act(ids[1], action, turnsPerPlayer=1)
                require(st == 403, f"non-host {action} should return 403, got {st}")
            st, _ = sess.act(h, "update_settings", turnsPerPlayer=1, difficulty="all", timerSeconds=60)
            require(st == 200, f"update_settings failed: {st}")
            return f"room={code}, 3 players + TV & host guards OK"

        def step_play_full_game() -> str:
            h = ids[0]
            sess.act(h, "start_game")
            # Host skip_prompt guard & reset to pick step
            first = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "writing", desc="round 1")
            for action in ("skip_prompt", "reveal_now", "ha_pass_artist"):
                st, _ = sess.act(ids[1], action)
                require(st == 403, f"non-host {action} should return 403, got {st}")
            artists = set()
            for number in (1, 2, 3):
                out = play_round(number, test_strokes=(number == 1))
                artists.add(out["hiddenArtist"]["artistId"])
                require(out["phase"] == ("reveal" if number == 3 else "scored"), f"Unexpected phase {out['phase']}")
                if number < 3:
                    st, _ = sess.act(ids[1], "next_round")
                    require(st == 403, f"non-host next_round should return 403, got {st}")
                    sess.act(h, "next_round")
            require(artists == set(ids), f"Not everyone drew: {artists}")
            st, _ = sess.act(ids[1], "lock_scores")
            require(st == 403, f"non-host lock_scores should return 403, got {st}")
            sess.act(h, "lock_scores")
            fin = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "finished", desc="finish")
            require(len(fin["winners"]) >= 1, "No winners computed")
            sess.act(h, "reset_game")
            reset = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "lobby", desc="reset")
            require(
                reset["round"] == 0
                and reset["hiddenArtist"]["artistId"] == ""
                and reset["hiddenArtist"]["strokes"] == []
                and reset["hiddenArtist"]["result"] is None,
                "Reset did not clear hiddenArtist",
            )
            return "privacy, live strokes, undo/clear, reconnect replay, private almost, rotation, scoring & reset OK"

        run_check(report, gid, "room setup & host guards", step_setup_and_guards, verbose)
        run_check(report, gid, "full game: secrecy, live drawing, almost & finish", step_play_full_game, verbose)
    finally:
        sess.cleanup()


def validate_mind_dial(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "mind-dial"
    sess = RoomSession(client, report, gid, timeout)
    ids: List[str] = []
    tv = ""

    def points(distance: int) -> int:
        return 4 if distance <= 4 else 3 if distance <= 10 else 2 if distance <= 17 else 0

    def assert_secret(viewers: List[str], giver: str, label: str) -> None:
        for viewer in viewers:
            room = sess.state(viewer)
            md = room["mindDial"]
            require((md["secretTarget"] is not None) == (viewer == giver), f"Secret spot wrong for {viewer} ({label}): {md}")
            require(md["result"] is None, f"LEAKED the result to {viewer} ({label})")
            for p in room["players"]:
                require(p["id"] == viewer or not p["answer"], f"LEAKED a dial to {viewer} ({label}): {p}")

    def play_round(number: int, offsets: List[int]) -> Dict[str, Any]:
        """Everyone but the clue giver turns the dial this far from the spot."""
        opened = sess.sse[tv].wait_for(
            lambda rm, _e: rm["phase"] == "writing" and rm["round"] == number and rm["mindDial"]["step"] == "clue",
            desc=f"round {number}",
        )
        giver = opened["mindDial"]["clueGiverId"]
        assert_secret(ids + [tv], giver, "clue step")
        target = sess.state(giver)["mindDial"]["secretTarget"]
        dialers = [c for c in ids if c != giver]
        st, _ = sess.act(dialers[0], "md_give_clue", clue="Mine")
        require(st == 403, f"md_give_clue by another player should return 403, got {st}")
        sess.act(dialers[0], "submit_answer", answer="50")
        st, _ = sess.act(giver, "md_give_clue", clue="50%")
        require(st == 400, f"A number was accepted as a clue: {st}")
        st, _ = sess.act(giver, "md_give_clue", clue="Paper airplane")
        require(st == 200, f"md_give_clue failed: {st}")
        out = sess.sse[tv].wait_for(lambda rm, _e: rm["mindDial"]["step"] == "dial", desc="dials open")
        require(out["mindDial"]["clue"] == "Paper airplane", f"Clue mismatch: {out['mindDial']}")
        sess.act(giver, "submit_answer", answer=str(target))
        values = {}
        for cid, offset in zip(dialers, offsets):
            values[cid] = target + offset if target + offset <= 100 else target - offset
        for cid in dialers[:-1]:
            sess.act(cid, "submit_answer", answer=str(values[cid]))
        assert_secret(ids + [tv], giver, "dial step")
        sess.act(dialers[-1], "submit_answer", answer=str(values[dialers[-1]]))
        out = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] != "writing" and rm["round"] == number, desc="reveal")
        result = out["mindDial"]["result"]
        require(result["target"] == target, f"Target mismatch: {result} vs {target}")
        require({p["playerId"]: p["value"] for p in result["pins"]} == values, f"Pins mismatch: {result} vs {values}")
        for pin in result["pins"]:
            require(pin["points"] == points(abs(pin["value"] - target)), f"Points mismatch: {pin} for {target}")
        return out

    try:
        def step_setup_and_guards() -> str:
            nonlocal tv
            h, code = sess.create("h1", "QA-Dial1")
            ids.append(h)
            for n in (2, 3, 4):
                ids.append(sess.join(f"p{n}", f"QA-Dial{n}"))
            tv = sess.join_display()
            sess.connect_sse(ids + [tv])
            for action in ("start_game", "update_settings", "reset_game"):
                st, _ = sess.act(ids[1], action, roundCount=4)
                require(st == 403, f"non-host {action} should return 403, got {st}")
            st, _ = sess.act(h, "update_settings", roundCount=4, timerSeconds=0)
            require(st == 200 and sess.state(h)["settings"]["roundCount"] == 4, "roundCount was not saved")
            return f"room={code}, 4 players + TV & host guards OK"

        def step_free_for_all() -> str:
            h = ids[0]
            sess.act(h, "start_game")
            first = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "writing", desc="first card")
            giver = first["mindDial"]["clueGiverId"]
            other = next(c for c in ids[1:] if c != giver)
            for action in ("skip_prompt", "reveal_now", "md_pass_clue"):
                for cid in (other, tv):
                    st, _ = sess.act(cid, action)
                    require(st == 403, f"non-host {action} should return 403, got {st}")
            sess.act(h, "reveal_now")
            require(sess.state(h)["phase"] == "writing", "A round without a clue was revealed")
            sess.act(h, "md_pass_clue")
            passed = sess.sse[tv].wait_for(lambda rm, _e: rm["mindDial"]["clueGiverId"] != giver, desc="new clue giver")
            require(passed["round"] == 1, "Passing the clue changed the round")

            givers = set()
            for number in (1, 2, 3, 4):
                out = play_round(number, [0, 7, 40])
                givers.add(out["mindDial"]["clueGiverId"])
                deltas = {p["id"]: p["lastDelta"] for p in out["players"]}
                require(sorted(deltas.values()) == [0, 2, 3, 4], f"Round points mismatch: {deltas}")
                require(deltas[out["mindDial"]["clueGiverId"]] == 2, f"Clue giver bonus mismatch: {deltas}")
                require(out["phase"] == ("reveal" if number == 4 else "scored"), f"Phase mismatch: {out['phase']}")
                if number < 4:
                    st, _ = sess.act(ids[1], "next_round")
                    require(st == 403, f"non-host next_round should return 403, got {st}")
                    sess.act(h, "next_round")
            require(givers == set(ids), f"Not everyone gave a clue: {givers}")
            st, _ = sess.act(ids[1], "lock_scores")
            require(st == 403, f"non-host lock_scores should return 403, got {st}")
            sess.act(h, "lock_scores")
            fin = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "finished", desc="finish")
            best = max(p["score"] for p in fin["players"])
            require({w["id"] for w in fin["winners"]} == {p["id"] for p in fin["players"] if p["score"] == best}, "Winners mismatch")
            return "secret spot & dials for 4 players + TV, zones, clue-giver bonus, turns & winners OK"

        def step_teams() -> str:
            h = ids[0]
            sess.act(h, "reset_game")
            sess.act(h, "update_settings", playMode="team")
            room = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "lobby" and rm["teamScores"], desc="team lobby")
            teams = {p["id"]: p["team"] for p in room["players"]}
            require(sorted(teams.values()) == ["blue", "blue", "red", "red"], f"Unbalanced teams: {teams}")
            mover = next(c for c in ids if teams[c] == "blue")
            sess.act(mover, "trivia_set_team", team="red")
            st, _ = sess.act(h, "start_game")
            require(st == 400, f"start with one player in a team returned {st}")
            sess.act(mover, "trivia_set_team", team="blue")
            sess.act(h, "start_game")
            expected = {"red": 0, "blue": 0}
            for number in (1, 2, 3, 4):
                out = play_round(number, [0, 0, 0])
                active = "red" if number % 2 else "blue"
                require(out["mindDial"]["team"] == active, f"Wrong team on turn {number}: {out['mindDial']['team']}")
                expected[active] += 4
                require(out["teamScores"] == expected, f"Team scores mismatch: {out['teamScores']} vs {expected}")
                if number < 4:
                    sess.act(h, "next_round")
            sess.act(h, "lock_scores")
            fin = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "finished", desc="team finish")
            require(sorted(fin["winningTeams"]) == ["blue", "red"], f"Tie mismatch: {fin['winningTeams']}")
            sess.act(h, "reset_game")
            again = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "lobby", desc="reset")
            require(again["round"] == 0 and again["teamScores"] == {"red": 0, "blue": 0}, "reset kept the last game")
            return "team balance, minimum, alternating turns, team needles, tie & reset OK"

        run_check(report, gid, "room setup & host guards", step_setup_and_guards, verbose)
        run_check(report, gid, "free-for-all: secrecy, scoring & finish", step_free_for_all, verbose)
        run_check(report, gid, "two teams: turns, scoring & reset", step_teams, verbose)
    finally:
        sess.cleanup()


# ---------------------------------------------------------------------------
# In-process transport (`--in-process`) for zero-socket CI / sandbox runs
# ---------------------------------------------------------------------------


def validate_keep_one(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "keep-one"
    sess = RoomSession(client, report, gid, timeout)
    ids: List[str] = []
    tv = ""

    def seat(room: Dict[str, Any], player: str) -> Dict[str, Any]:
        return next(s for s in room["keepOne"]["players"] if s["id"] == player)

    def play_round(shown: Dict[str, str], kept: Dict[str, str], round_no: int, phase: str) -> Dict[str, Any]:
        sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "writing" and rm["round"] == round_no, desc=f"round {round_no}")
        order = list(shown)
        for cid in order[:-1]:
            st, _ = sess.act(cid, "submit_answer", answer=shown[cid])
            require(st == 200, f"pick failed: {st}")
        for viewer in order + [tv]:
            state = sess.state(viewer)
            for other in order:
                if other != viewer:
                    require(seat(state, other)["shownCards"] == [], f"LEAKED {other}'s cards to {viewer} while picking")
                    p = next(p for p in state["players"] if p["id"] == other)
                    require(not p["answer"], f"LEAKED {other}'s answer to {viewer} while picking")
        sess.act(order[-1], "submit_answer", answer=shown[order[-1]])
        sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "voting" and rm["round"] == round_no, desc="cards shown")
        for cid in order[:-1]:
            st, _ = sess.act(cid, "submit_vote", entryId=kept[cid])
            require(st == 200, f"keep failed: {st}")
        for viewer in order + [tv]:
            state = sess.state(viewer)
            for other in order:
                require(len(seat(state, other)["shownCards"]) == 2, f"{viewer} cannot see {other}'s shown cards")
                if other != viewer:
                    require(seat(state, other)["keptCard"] is None, f"LEAKED {other}'s kept card to {viewer}")
            require(state["keepOne"]["result"] is None, f"LEAKED the result to {viewer}")
        sess.act(order[-1], "submit_vote", entryId=kept[order[-1]])
        return sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == phase and rm["round"] == round_no, desc=f"{phase} {round_no}")

    try:
        def step_setup_and_guards() -> str:
            nonlocal tv
            h, code = sess.create("h1", "QA-Keep1")
            ids.append(h)
            ids.append(sess.join("p2", "QA-Keep2"))
            st, _ = sess.act(h, "start_game")
            if st == 200:  # Staging fills up with simulated players
                sess.act(h, "reset_game")
                for p in sess.state(h)["players"]:
                    if p["id"] not in ids:
                        sess.act(h, "kick_player", playerId=p["id"])
            else:
                require(st == 400, f"start with 2 players returned {st}")
            ids.append(sess.join("p3", "QA-Keep3"))
            tv = sess.join_display()
            sess.connect_sse(ids + [tv])
            for action in ("start_game", "update_settings", "reset_game"):
                st, _ = sess.act(ids[1], action, roundCount=5)
                require(st == 403, f"non-host {action} should return 403, got {st}")
            st, _ = sess.act(h, "update_settings", roundCount=5, timerSeconds=0)
            require(st == 200 and sess.state(h)["settings"]["roundCount"] == 5, "roundCount was not saved")
            return f"room={code}, 3 players + TV, 3-player minimum & host guards OK"

        def step_full_game() -> str:
            h, p2, p3 = ids
            sess.act(h, "start_game")
            start = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "writing", desc="start")
            require(start["keepOne"]["handSize"] == 8, f"hand size: {start['keepOne']['handSize']}")
            for bad in ("1,1", "0,2", "1,9", "1", "a,b"):
                sess.act(p2, "submit_answer", answer=bad)
            require(not any(p["locked"] for p in sess.state(h)["players"]), "An invalid pick was accepted")
            st, _ = sess.act(p2, "reveal_now")
            require(st == 403, f"non-host reveal_now should return 403, got {st}")
            one = play_round({h: "1,5", p2: "1,2", p3: "2,3"}, {h: "5", p2: "1", p3: "3"}, 1, "scored")
            require(one["keepOne"]["result"]["winnerId"] == p2, f"winner mismatch: {one['keepOne']['result']}")
            for number in (2, 3, 4, 5):
                st, _ = sess.act(p2, "next_round")
                require(st == 403, f"non-host next_round should return 403, got {st}")
                sess.act(h, "next_round")
                out = play_round({h: "1,5", p2: "1,2", p3: "2,3"}, {h: "5", p2: "2", p3: "2"}, number, "reveal" if number == 5 else "scored")
                require(out["keepOne"]["result"]["winnerId"] == h, "two equal cards should cancel")
            st, _ = sess.act(p2, "lock_scores")
            require(st == 403, f"non-host lock_scores should return 403, got {st}")
            sess.act(h, "lock_scores")
            fin = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "finished", desc="finish")
            scores = {p["id"]: p["score"] for p in fin["players"]}
            require(scores == {h: 4, p2: 1, p3: 0}, f"Final scores mismatch: {scores}")
            require([w["id"] for w in fin["winners"]] == [h], f"Winners mismatch: {fin['winners']}")
            sess.act(h, "reset_game")
            again = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "lobby", desc="reset")
            require(again["round"] == 0 and again["keepOne"]["result"] is None, "reset kept the last game")
            return "two cards hidden, kept card hidden, collisions, finish & reset OK"

        run_check(report, gid, "room setup, minimum players & host guards", step_setup_and_guards, verbose)
        run_check(report, gid, "secret picks, collisions, scoring & finish", step_full_game, verbose)
    finally:
        sess.cleanup()


def validate_most_likely(client: ArcadeClient, report: ValidationReport, timeout: float, verbose: bool) -> None:
    gid = "most-likely-to"
    sess = RoomSession(client, report, gid, timeout)
    ids: List[str] = []
    tv = ""

    def assert_votes_secret(room: Dict[str, Any], viewer: str, label: str) -> None:
        finished = room["phase"] == "finished"
        for p in room["players"]:
            require(not p.get("answer") and "vote" not in p, f"LEAKED a vote to {viewer} ({label}): {p}")
            if p["id"] != viewer:
                require(p["lastDelta"] == 0, f"LEAKED a round point to {viewer} ({label}): {p}")
                require(finished or p["score"] == 0, f"LEAKED a score to {viewer} ({label}): {p}")
        ml = room["mostLikely"]
        if room["phase"] == "writing":
            require(ml["result"] is None, f"LEAKED totals to {viewer} while voting ({label})")
            others_voted = [p["id"] for p in room["players"] if p["locked"] and p["id"] != viewer]
            me = next((p for p in room["players"] if p["id"] == viewer), None)
            require(not ml["myVote"] or bool(me and me["locked"]), f"Vote shown to {viewer} without voting: {others_voted}")
        else:
            require(ml["myVote"] == "", f"Vote still stored for {viewer} ({label})")

    def play_round(votes: Dict[str, str], round_no: int, phase: str) -> Dict[str, Any]:
        sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "writing" and rm["round"] == round_no, desc=f"round {round_no}")
        voters = list(votes)
        for cid in voters[:-1]:
            st, _ = sess.act(cid, "submit_answer", answer=votes[cid])
            require(st == 200, f"vote failed: {st}")
        sess.sse[tv].wait_for(
            lambda rm, _e: sum(p["locked"] for p in rm["players"]) == len(voters) - 1, desc="everyone but one voted"
        )
        for viewer in ids + [tv]:
            state = sess.state(viewer)
            assert_votes_secret(state, viewer, "voting")
            mine = votes[viewer] if viewer in voters[:-1] else ""
            require(state["mostLikely"]["myVote"] == mine, f"myVote mismatch for {viewer}")
        sess.act(voters[-1], "submit_answer", answer=votes[voters[-1]])
        out = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == phase and rm["round"] == round_no, desc=f"{phase} {round_no}")
        for viewer in ids + [tv]:
            assert_votes_secret(sess.state(viewer), viewer, "result")
        return out

    try:
        def step_setup_and_guards() -> str:
            nonlocal tv
            h, code = sess.create("h1", "QA-Likely1")
            ids.append(h)
            ids.append(sess.join("p2", "QA-Likely2"))
            st, _ = sess.act(h, "start_game")
            if st == 200:  # Staging fills up with simulated players
                sess.act(h, "reset_game")
                for p in sess.state(h)["players"]:
                    if p["id"] not in ids:
                        sess.act(h, "kick_player", playerId=p["id"])
            else:
                require(st == 400, f"start with 2 players returned {st}")
            ids.append(sess.join("p3", "QA-Likely3"))
            ids.append(sess.join("p4", "QA-Likely4"))
            tv = sess.join_display()
            sess.connect_sse(ids + [tv])
            for action in ("start_game", "update_settings", "reset_game"):
                st, _ = sess.act(ids[1], action, roundCount=5)
                require(st == 403, f"non-host {action} should return 403, got {st}")
            st, _ = sess.act(h, "update_settings", roundCount=5, timerSeconds=0)
            require(st == 200 and sess.state(h)["settings"]["roundCount"] == 5, "roundCount was not saved")
            return f"room={code}, 4 players + TV, 3-player minimum & host guards OK"

        def step_full_game() -> str:
            h, p2, p3, p4 = ids
            sess.act(h, "start_game")
            first = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "writing", desc="first card")["currentPrompt"]["id"]
            for action in ("skip_prompt", "reveal_now"):
                for cid in (p2, tv):
                    st, _ = sess.act(cid, action)
                    require(st == 403, f"non-host {action} should return 403, got {st}")
            sess.act(p2, "submit_answer", answer=p3)
            st, _ = sess.act(h, "skip_prompt")
            require(st == 200, f"host skip failed: {st}")
            skipped = sess.sse[tv].wait_for(lambda rm, _e: rm["currentPrompt"]["id"] != first, desc="skipped card")
            require(skipped["round"] == 1 and not any(p["locked"] for p in skipped["players"]), "skip kept votes or the round")

            sess.act(p2, "submit_answer", answer="not-a-player")
            require(not any(p["locked"] for p in sess.state(h)["players"]), "A vote for nobody was accepted")

            one = play_round({h: p2, p2: p2, p3: p2, p4: p3}, 1, "scored")["mostLikely"]["result"]
            require(one["topIds"] == [p2] and [t["votes"] for t in one["totals"]] == [3, 1], f"Totals mismatch: {one}")
            require(set(one["totals"][0]) == {"playerId", "name", "color", "votes"}, f"Unexpected totals fields: {one}")
            mine = {cid: next(p for p in sess.state(cid)["players"] if p["id"] == cid) for cid in ids}
            require([mine[c]["score"] for c in ids] == [1, 1, 1, 0], f"Scores mismatch: {mine}")

            st, _ = sess.act(p2, "next_round")
            require(st == 403, f"non-host next_round should return 403, got {st}")
            sess.act(h, "next_round")
            two = play_round({h: p2, p2: p2, p3: p3, p4: p3}, 2, "scored")["mostLikely"]["result"]
            require(set(two["topIds"]) == {p2, p3}, f"Tie mismatch: {two}")
            for number in (3, 4, 5):
                sess.act(h, "next_round")
                last = play_round({h: p4, p2: p4, p3: p4, p4: h}, number, "reveal" if number == 5 else "scored")
            require(last["mostLikely"]["titles"] == [], "Titles were sent before the end")
            st, _ = sess.act(p2, "lock_scores")
            require(st == 403, f"non-host lock_scores should return 403, got {st}")
            sess.act(h, "lock_scores")
            fin = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "finished", desc="finish")
            assert_votes_secret(fin, tv, "finished")
            scores = {p["id"]: p["score"] for p in fin["players"]}
            require(scores == {h: 5, p2: 5, p3: 5, p4: 1}, f"Final scores mismatch: {scores}")
            require({w["id"] for w in fin["winners"]} == {h, p2, p3}, f"Winners mismatch: {fin['winners']}")
            titles = {t["playerId"]: len(t["titles"]) for t in fin["mostLikely"]["titles"]}
            require(titles == {h: 0, p2: 2, p3: 1, p4: 3}, f"Titles mismatch: {titles}")

            sess.act(h, "reset_game")
            again = sess.sse[tv].wait_for(lambda rm, _e: rm["phase"] == "lobby", desc="reset")
            require(again["round"] == 0 and again["mostLikely"]["result"] is None, "reset kept the last game")
            return "skip, secret votes for 4 players + TV, +1, tie, titles, co-winners & reset OK"

        run_check(report, gid, "room setup, minimum players & host guards", step_setup_and_guards, verbose)
        run_check(report, gid, "secret votes, totals, ties, titles & finish", step_full_game, verbose)
    finally:
        sess.cleanup()


class InProcessSSEListener:
    """In-process equivalent of SSEListener subscribed directly to server.app.subscribers."""

    def __init__(self, app_mod: Any, room_code: str, client_id: str, timeout: float = 12.0):
        import queue as _queue

        self._app = app_mod
        self.room_code = room_code
        self.client_id = client_id
        self.timeout = timeout
        self._q: "_queue.Queue" = _queue.Queue(maxsize=200)
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._events: List[Dict[str, Any]] = []
        self._latest_room: Optional[Dict[str, Any]] = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> Dict[str, Any]:
        with self._app.state_lock:
            room = self._app.get_or_restore_room(self.room_code)
            require(room is not None, f"In-process room {self.room_code} not found for SSE")
            self._app.subscribers.setdefault(self.room_code, []).append((self.client_id, self._q))
            player = next((p for p in room["players"] if p["id"] == self.client_id), None)
            if player:
                player["connected"] = True
            initial_room = self._app.serialize_room_for_client(room, self.client_id)
            with self._cond:
                self._latest_room = initial_room
                self._events.append({"type": "state", "room": initial_room, "event": None})
            self._app.broadcast_room(room)
        self._thread.start()
        return initial_room

    def _run(self) -> None:
        import queue as _queue

        while not self._stop.is_set():
            try:
                msg = self._q.get(timeout=0.1)
            except _queue.Empty:
                continue
            if msg is None:
                break
            with self._cond:
                self._events.append(msg)
                if isinstance(msg, dict) and isinstance(msg.get("room"), dict):
                    self._latest_room = msg["room"]
                self._cond.notify_all()

    def wait_for(
        self,
        predicate: Callable[[Dict[str, Any], Optional[Dict[str, Any]]], bool],
        timeout: Optional[float] = None,
        desc: str = "matching SSE update",
    ) -> Dict[str, Any]:
        deadline = time.monotonic() + (timeout or self.timeout)
        with self._cond:
            while True:
                if self._latest_room is not None:
                    last_ev = self._events[-1] if self._events else None
                    if predicate(self._latest_room, last_ev):
                        return self._latest_room
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CheckFailure(
                        f"Timed out waiting for {desc} on in-process SSE client {self.client_id} "
                        f"(received {len(self._events)} events)"
                    )
                self._cond.wait(timeout=min(remaining, 0.25))

    def close(self) -> None:
        self._stop.set()
        try:
            self._q.put_nowait(None)
        except Exception:
            pass
        with self._app.state_lock:
            subs = self._app.subscribers.get(self.room_code, [])
            self._app.subscribers[self.room_code] = [(cid, qq) for cid, qq in subs if qq is not self._q]
        self._thread.join(timeout=1.0)


class InProcessArcadeClient:
    """Zero-socket client invoking server.app directly with an isolated temporary data dir."""

    def __init__(self, timeout: float = 12.0):
        self.base_url = "in-process://chilling-with-chai"
        self.timeout = timeout
        self._tmpdir = tempfile.TemporaryDirectory(prefix="cwc-inproc-")
        self._orig_store = None
        self._orig_snaps = None
        self._orig_rooms = None
        self._orig_subs = None
        self._app = None

    def __enter__(self) -> "InProcessArcadeClient":
        import server.app as app_mod
        from server.room_persistence import RoomSnapshotStore
        from server.store import ArcadeStore

        self._app = app_mod
        self._orig_store = app_mod.store
        self._orig_snaps = app_mod.room_snapshots
        self._orig_rooms = dict(app_mod.rooms)
        self._orig_subs = dict(app_mod.subscribers)

        tmp_root = Path(self._tmpdir.name)
        app_mod.store = ArcadeStore(tmp_root / "arcade.json")
        app_mod.room_snapshots = RoomSnapshotStore(tmp_root / "rooms")
        app_mod.rooms.clear()
        app_mod.subscribers.clear()
        app_mod.is_draining = False
        return self

    def __exit__(self, *_exc: Any) -> None:
        if self._app is not None:
            self._app.rooms.clear()
            self._app.rooms.update(self._orig_rooms or {})
            self._app.subscribers.clear()
            self._app.subscribers.update(self._orig_subs or {})
            self._app.store = self._orig_store
            self._app.room_snapshots = self._orig_snaps
        self._tmpdir.cleanup()

    def create_sse(self, room_code: str, client_id: str, timeout: float) -> InProcessSSEListener:
        return InProcessSSEListener(self._app, room_code, client_id, timeout=timeout)

    def get_json(self, path: str, retries: int = 0) -> Tuple[int, Any]:
        parsed = urllib.parse.urlparse(path)
        pathname = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if pathname == "/api/health":
            return 200, self._app.get_health_payload()
        if pathname == "/api/arcade/games":
            return 200, {
                "games": self._app.store.list_public_games(),
                "rankingDate": self._app.store.get_ranking_date(),
            }
        if pathname == "/api/arcade/game":
            gid = (qs.get("id", [""])[0] or "").strip()
            g = self._app.store.get_game(gid)
            if not g or not g.get("published"):
                return 404, {"error": "Game not found."}
            return 200, {"game": g["live"], "version": g.get("version", 1)}
        if pathname == "/api/room/preview":
            code = (qs.get("code", [""])[0] or "").upper().strip()
            with self._app.state_lock:
                room = self._app.get_or_restore_room(code)
                if not room:
                    return 404, {"exists": False}
                return 200, {
                    "exists": True,
                    "code": room["code"],
                    "gameId": room.get("gameId"),
                    "gameTitle": room.get("gameTitle"),
                    "template": room.get("template"),
                    "phase": room.get("phase"),
                    "playerCount": len(room.get("players") or []),
                }
        return 404, {"error": f"Unknown in-process route: {pathname}"}

    def get_text(self, path: str, retries: int = 0) -> Tuple[int, str]:
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        candidate = (self._app.PUBLIC_DIR / rel).resolve()
        if not candidate.is_file():
            return 404, ""
        return 200, candidate.read_text(encoding="utf-8", errors="replace")

    def action(self, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        return self._app.handle_action(payload)


# ---------------------------------------------------------------------------
# Ephemeral local server helper (`--local`)
# ---------------------------------------------------------------------------


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class EphemeralLocalServer:
    """Starts server/app.py on an unused local port with an isolated temp data dir."""

    def __init__(self):
        self.port = _find_free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._tmpdir = tempfile.TemporaryDirectory(prefix="cwc-validate-")
        self._proc: Optional[subprocess.Popen] = None

    def __enter__(self) -> str:
        env = dict(os.environ)
        env["PORT"] = str(self.port)
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["ARCADE_DATA_DIR"] = self._tmpdir.name
        env["APP_ENV"] = "staging"
        env["STAGING_URL"] = ""
        env["GEMINI_API_KEY"] = ""
        boot_code = (
            "import os, threading\n"
            "import server.app as m\n"
            "threading.Thread(target=m.background_ticker, daemon=True).start()\n"
            "srv = m.ArcadeHTTPServer(('127.0.0.1', int(os.environ['PORT'])), m.GreatMindsHandler)\n"
            "srv.serve_forever()\n"
        )
        self._proc = subprocess.Popen(
            [sys.executable, "-c", boot_code],
            cwd=str(REPO_ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                err = (self._proc.stderr.read().decode("utf-8", errors="replace") if self._proc.stderr else "")
                raise RuntimeError(f"Local server exited prematurely ({self._proc.returncode}): {err}")
            try:
                with urllib.request.urlopen(f"{self.base_url}/api/health", timeout=1.5) as resp:
                    if resp.status == 200:
                        return self.base_url
            except Exception:
                time.sleep(0.2)
        err_tail = ""
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                _, stderr_bytes = self._proc.communicate(timeout=2.0)
                err_tail = stderr_bytes.decode("utf-8", errors="replace")[:500]
            except Exception:
                pass
        raise RuntimeError(f"Timed out waiting for ephemeral local server on {self.base_url}: {err_tail}")

    def __exit__(self, *_exc: Any) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._tmpdir.cleanup()


# ---------------------------------------------------------------------------
# Orchestrator & CLI
# ---------------------------------------------------------------------------


GAME_VALIDATORS: Dict[str, Tuple[str, Callable[[ArcadeClient, ValidationReport, float, bool], None]]] = {
    "great-minds": ("blank-slate", validate_great_minds),
    "starshot": ("starshot", validate_starshot),
    "melody-movie-maestro": ("trivia", validate_melody_maestro),
    "trivia-showdown": ("trivia", validate_trivia_showdown),
    "flag-quest": ("trivia", validate_flag_quest),
    "quick-bluff": ("prompt-vote", validate_quick_bluff),
    "english-codenames": ("codenames", lambda c, r, t, v: validate_codenames(c, r, "english-codenames", t, v)),
    "telugu-codenames": ("codenames", lambda c, r, t, v: validate_codenames(c, r, "telugu-codenames", t, v)),
    "imposter-word": ("imposter", validate_imposter_word),
    "most-likely-to": ("most-likely", validate_most_likely),
    "keep-one": ("keep-one", validate_keep_one),
    "mind-dial": ("mind-dial", validate_mind_dial),
    "hidden-artist": ("hidden-artist", validate_hidden_artist),
    "bubble-hop": ("bubble-pop", validate_bubble_hop),
}


def run_validation_suite(
    base_url: str,
    selected_games: Optional[List[str]] = None,
    skip_games: Optional[Set[str]] = None,
    timeout: float = 12.0,
    verbose: bool = True,
    client_override: Any = None,
    retries: int = DEFAULT_GAME_RETRIES,
) -> ValidationReport:
    _load_local_banks()
    client = client_override if client_override is not None else ArcadeClient(base_url, timeout=timeout)
    report = ValidationReport(base_url=client.base_url, started_at=time.time())
    skip_set = skip_games or set()

    if verbose:
        print(f"=== Chilling with Chai — All-Games Multiplayer Validation: {client.base_url} ===")

    catalog = verify_preflight(client, report, verbose)

    if selected_games:
        target_games = [g for g in selected_games if g not in skip_set]
    else:
        target_games = [g for g in PUBLISHED_EXPECTED_GAMES if g not in skip_set]
        # Auto-discover EVERY published game returned by /api/arcade/games so no new game can ship unvalidated
        for gid in sorted(catalog.keys()):
            if gid not in target_games and gid not in skip_set:
                target_games.append(gid)

    for gid in target_games:
        if gid not in GAME_VALIDATORS:
            tpl = str((catalog.get(gid) or {}).get("template") or "unknown")
            msg = (
                f"Published game '{gid}' (template='{tpl}') has no multiplayer validator in "
                "scripts/validate_gameplay.py (GAME_VALIDATORS). Register a validator covering "
                "setup, SSE privacy, host guards, scoring, win & reset."
            )
            report.games[gid] = GameSummary(game_id=gid, template=tpl, passed=False, error=msg)
            report.add(gid, "validator registration", False, msg)
            if verbose:
                print(f"  [FAIL] [{gid}] validator registration (0ms) — {msg}")
            continue
        template, validator_fn = GAME_VALIDATORS[gid]
        first_error = ""
        for attempt in range(max(0, int(retries)) + 1):
            if attempt:
                first_error = first_error or report.games[gid].error
                if verbose:
                    print(f"  [RETRY] [{gid}] failed, running it again ({attempt}/{retries})")
                report.forget_game(gid)
            report.games[gid] = GameSummary(
                game_id=gid, template=template, retries=attempt, first_error=first_error
            )
            t0 = time.monotonic()
            validator_fn(client, report, timeout, verbose)
            report.games[gid].duration_ms = int((time.monotonic() - t0) * 1000)
            if report.games[gid].passed:
                break

    verify_postflight(client, report, verbose)
    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Live multiplayer gameplay validation suite for all Chilling with Chai games."
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"Target environment base URL (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Spin up an ephemeral local server on an unused port with temp data and validate against it",
    )
    parser.add_argument(
        "--in-process",
        action="store_true",
        help="Run the full multiplayer validation suite in-process (zero TCP sockets, ideal for sandboxed CI)",
    )
    parser.add_argument(
        "--games",
        default="",
        help="Comma-separated list of game IDs to test (default: all published games)",
    )
    parser.add_argument(
        "--skip-games",
        default="",
        help="Comma-separated list of game IDs to skip",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=12.0,
        help="Per-request / SSE wait timeout in seconds (default: 12)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_GAME_RETRIES,
        help=f"How many times to re-run a failed game before it counts as failed (default: {DEFAULT_GAME_RETRIES})",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON report to stdout",
    )
    parser.add_argument(
        "--report",
        default="",
        help="Optional path to write the structured JSON validation report",
    )
    args = parser.parse_args(argv)

    selected = [g.strip() for g in args.games.split(",") if g.strip()] if args.games else None
    skipped = {g.strip() for g in args.skip_games.split(",") if g.strip()} if args.skip_games else set()
    verbose = not args.json

    if args.in_process:
        with InProcessArcadeClient(timeout=args.timeout) as inproc:
            report = run_validation_suite(
                inproc.base_url,
                selected_games=selected,
                skip_games=skipped,
                timeout=args.timeout,
                verbose=verbose,
                client_override=inproc,
                retries=args.retries,
            )
    elif args.local:
        with EphemeralLocalServer() as local_url:
            report = run_validation_suite(
                local_url, selected_games=selected, skip_games=skipped, timeout=args.timeout, verbose=verbose,
                retries=args.retries,
            )
    else:
        report = run_validation_suite(
            args.base_url, selected_games=selected, skip_games=skipped, timeout=args.timeout, verbose=verbose,
            retries=args.retries,
        )

    payload = report.to_dict()
    if args.report:
        out_path = Path(args.report)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print("")
        status_word = "PASSED" if report.ok else "FAILED"
        games_summary = f"{len(payload['passedGames'])}/{payload['totalGames']} games passed"
        print(
            f"=== {status_word}: {report.passed_count}/{len(report.checks)} checks passed "
            f"({games_summary}) in {payload['elapsedMs']}ms ==="
        )
        if payload["failedGames"]:
            print(f"    Failed games: {', '.join(payload['failedGames'])}")
        if payload["flakyGames"]:
            print(f"    Flaky (passed on retry): {', '.join(payload['flakyGames'])}")
        if args.report:
            print(f"    Report written to: {args.report}")

    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
