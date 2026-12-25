"""Zero-dependency Python 3 server for the Community Game Arcade (HTTP + SSE)."""

import json
import mimetypes
import os
import queue
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from server.auth import (
    claim_invite_with_code,
    create_draft_preview_token,
    get_auth_config,
    sign_in_with_google,
    verify_draft_preview_token,
    verify_session_token,
)
from server.builder import (
    agent_build_and_verify_game,
    apply_editor_instruction,
    build_finalized_description,
    compute_description_diff,
    generate_new_game_from_instruction,
    generate_question_repository,
    get_agent_status,
    normalize_game_config,
    search_itunes_song_previews,
    studio_converse_new_game,
    verify_game_end_to_end,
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
    unlock_answer,
)
from server.live_validator import validate_new_answer_realtime
from server.prompts import create_shuffled_deck
from server.security import (
    abuse_guard,
    check_kids_friendly,
    is_allowed_origin,
    is_probe_path,
    is_suspicious_user_agent,
    rate_limiter,
    resolve_client_ip,
    sanitize_creator_input,
)
from server.store import TEMPLATES, THEMES, store

PUBLIC_DIR = ROOT_DIR / "public"
PORT = int(os.environ.get("PORT", "3000"))

# Defensive limits against bots, automation, and resource-exhaustion attacks
MAX_ROOMS = int(os.environ.get("MAX_ROOMS", "1000"))
MAX_SSE_GLOBAL = int(os.environ.get("MAX_SSE_GLOBAL", "1200"))
MAX_SSE_PER_ROOM = int(os.environ.get("MAX_SSE_PER_ROOM", "60"))
MAX_SSE_PER_IP = int(os.environ.get("MAX_SSE_PER_IP", "100"))
ALLOWED_ORIGINS = tuple(
    o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()
)
_live_validator_sem = threading.BoundedSemaphore(6)

state_lock = threading.RLock()
rooms: Dict[str, Dict] = {}
subscribers: Dict[str, List[Tuple[str, "queue.Queue"]]] = {}
sse_ip_counts: Dict[str, int] = {}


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


def broadcast_room(room: Dict, event: Optional[str] = None, payload: Optional[Dict] = None) -> None:
    code = room["code"]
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
                use_draft = bool(data.get("previewDraft")) and store.can_edit_game(user, game_record)
                if not game_record.get("published") and not use_draft:
                    return 404, {"type": "error", "message": "Game is not published."}
                game_config = game_record["draft"] if use_draft else game_record["live"]
                if not use_draft:
                    joined_host = bool(data.get("joinAsPlayer") and data.get("name"))
                    store.record_game_activity(game_id, rooms=1, players=1 if joined_host else 0)

            new_code = generate_room_code(set(rooms.keys()))
            room = create_room(new_code, client_id, game_config=game_config)
            rooms[new_code] = room
            if data.get("joinAsPlayer") and data.get("name"):
                add_or_reconnect_player(room, client_id, data.get("name", ""))
            if use_draft:
                # Playtest rooms auto-seat the creator + 2 simulated bot players so testing works solo!
                creator_name = (user or {}).get("name") or "Creator"
                add_or_reconnect_player(room, client_id, creator_name)
                add_bot_players(room, count=2)
                room["isPreview"] = True
            return 200, {
                "type": "joined",
                "code": new_code,
                "clientId": client_id,
                "role": "host",
                "room": serialize_room_for_client(room, client_id),
            }

        if action_type == "join_room":
            clean_code = "".join(ch for ch in code if ch.isalnum())[:6]
            room = rooms.get(clean_code)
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

            max_players = max(2, min(24, int(room.get("maxPlayers") or 20)))
            already_in = any(p["id"] == client_id for p in room["players"])
            if not already_in and len(room["players"]) >= max_players:
                return 409, {"type": "error", "message": f"This room is full ({max_players} players max)."}
            player = add_or_reconnect_player(room, client_id, data.get("name", ""))
            if not already_in and not room.get("isPreview") and room.get("gameId"):
                store.record_game_activity(room["gameId"], players=1)
            broadcast_room(room, event="player_joined", payload={"name": player["name"]})
            return 200, {
                "type": "joined",
                "code": clean_code,
                "clientId": client_id,
                "role": "player",
                "room": serialize_room_for_client(room, client_id),
            }

        room = rooms.get(code)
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
            broadcast_room(room)
            return 200, {"type": "left"}

        if action_type == "update_settings":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can change settings."}
            target = data.get("targetScore")
            if isinstance(target, int) and 3 <= target <= 1000:
                room["settings"]["targetScore"] = target
            timer = data.get("timerSeconds")
            if isinstance(timer, int) and timer in (0, 15, 20, 25, 30, 45, 60, 90):
                room["settings"]["timerSeconds"] = timer
            if isinstance(data.get("liveValidation"), bool):
                room["settings"]["liveValidation"] = data["liveValidation"]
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
            max_players = max(2, min(24, int(room.get("maxPlayers") or 20)))
            already_in = any(p["id"] == client_id for p in room["players"])
            if not already_in and len(room["players"]) >= max_players:
                return 409, {"type": "error", "message": f"This room is full ({max_players} players max)."}
            player = add_or_reconnect_player(room, client_id, data.get("name", ""))
            if not already_in and not room.get("isPreview") and room.get("gameId"):
                store.record_game_activity(room["gameId"], players=1)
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
            if len(room["players"]) < 2:
                add_bot_players(room, count=2 - len(room["players"]))
            if action_type == "start_game" and room["phase"] != Phases.LOBBY:
                reset_game(room)
            start_round(room)
            if not room.get("isPreview") and room.get("gameId"):
                store.record_game_activity(room["gameId"], rounds=1)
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

        if action_type == "reset_game":
            if client_id != room["hostId"]:
                return 403, {"type": "error", "message": "Only the host can reset the game."}
            reset_game(room)
            broadcast_room(room, event="game_reset")
            return 200, {"ok": True}

    return 400, {"type": "error", "message": f"Unknown action: {action_type}"}


class GreatMindsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        if args and str(args[1]).startswith(("4", "5")):
            super().log_message(format, *args)

    def _current_user(self) -> Optional[Dict]:
        auth_header = self.headers.get("Authorization") or ""
        if auth_header.startswith("Bearer "):
            return verify_session_token(auth_header[7:].strip(), store)
        return None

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

    def _send_json(self, status: int, obj: Dict) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._send_security_headers()
        self.send_header("Cache-Control", "no-store")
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
        self.send_response(200)
        self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self._send_security_headers()
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        parsed = urlparse(self.path)
        pathname = parsed.path

        if not self._pre_flight_guard(pathname):
            return

        if pathname == "/api/server-info":
            if not self._check_rate_limit("server_info", self._client_ip(), 240, 60, strike=False):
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
                },
            )
            return

        if pathname == "/api/room/preview":
            if not self._check_rate_limit("room_preview", self._client_ip(), 180, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            raw_code = (qs.get("code", [""])[0] or "").strip().upper()
            clean_code = "".join(ch for ch in raw_code if ch.isalnum())[:6]
            if not clean_code:
                self._send_json(400, {"exists": False, "error": "Missing room code."})
                return
            with state_lock:
                room = rooms.get(clean_code)
                if not room:
                    self._send_json(200, {"exists": False, "code": clean_code})
                    return
                raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or 20
                preview = {
                    "exists": True,
                    "code": room["code"],
                    "gameTitle": room.get("gameTitle") or "Party Game",
                    "gameIcon": room.get("gameIcon") or "🎮",
                    "gameTagline": room.get("gameTagline") or "",
                    "template": room.get("template") or "",
                    "phase": room.get("phase") or Phases.LOBBY,
                    "playerCount": len(room.get("players") or []),
                    "maxPlayers": max(2, min(24, int(raw_max))),
                }
            self._send_json(200, preview)
            return

        if pathname == "/api/auth/config":
            self._send_json(200, get_auth_config())
            return

        if pathname == "/api/auth/me":
            user = self._current_user()
            if not user:
                self._send_json(200, {"user": None})
                return
            self._send_json(200, {"user": user})
            return

        if pathname == "/api/arcade/games":
            if not self._check_rate_limit("arcade_read", self._client_ip(), 300, 60, strike=False):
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
            if not self._check_rate_limit("arcade_read", self._client_ip(), 300, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            gid = (qs.get("id", [""])[0] or "").strip()
            game = store.get_game(gid)
            if not game:
                self._send_json(404, {"error": "Game not found."})
                return
            if not game.get("published") and not store.can_edit_game(self._current_user(), game):
                self._send_json(404, {"error": "Game not found."})
                return
            self._send_json(200, {"game": game["live"], "version": game.get("version", 1)})
            return

        if pathname == "/api/arcade/custom-html":
            if not self._check_rate_limit("custom_html", self._client_ip(), 180, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            gid = (qs.get("id", [""])[0] or "").strip()
            mode = (qs.get("mode", ["live"])[0] or "live").strip().lower()
            game = store.get_game(gid)
            if not game:
                self.send_error(404, "Game not found")
                return
            if mode == "draft":
                preview_tok = (qs.get("preview", [""])[0] or "").strip()
                user = self._current_user() or verify_draft_preview_token(preview_tok, gid, store)
                if not user or not store.can_edit_game(user, game):
                    self._send_json(403, {"error": "Not authorized to preview this draft game."})
                    return
            elif not game.get("published") and not store.can_edit_game(self._current_user(), game):
                self.send_error(404, "Game not found")
                return
            cfg = game["draft"] if mode == "draft" else game["live"]
            html = (cfg.get("content") or {}).get("gameHtml") or ""
            if not html:
                self.send_error(404, "No built HTML bundle yet — click Build Game from Description in Studio.")
                return
            if mode == "draft":
                reporter = (
                    "<script>(function(){"
                    "function r(m,l,c){try{window.parent.postMessage({type:'chai-runtime-error',message:String(m||'Unknown error').slice(0,300),line:l||0,col:c||0},window.location.origin==='null'?'*':window.location.origin);}catch(_){}}"
                    "window.addEventListener('error',function(e){r(e.message||(e.error&&e.error.message)||'Script error',e.lineno,e.colno);});"
                    "window.addEventListener('unhandledrejection',function(e){var x=e.reason;r('Unhandled Promise: '+((x&&x.message)||x),0,0);});"
                    "})();</script>"
                )
                low_html = html.lower()
                head_idx = low_html.find("<head>")
                if head_idx != -1:
                    ins = head_idx + len("<head>")
                    html = html[:ins] + reporter + html[ins:]
                else:
                    html = reporter + html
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

        if pathname == "/api/studio/agent-status":
            self._send_json(200, get_agent_status())
            return

        if pathname == "/api/studio/games":
            user = self._current_user()
            if not user:
                self._send_json(401, {"error": "Sign in as an invited creator to open the Studio."})
                return
            games = store.list_studio_games(user)
            for g in games:
                g["description"] = build_finalized_description(g["draft"])
                g["draftPreviewToken"] = create_draft_preview_token(user["email"], g["id"])
            self._send_json(200, {"games": games, "themes": THEMES})
            return

        if pathname == "/api/studio/feature-requests":
            user = self._current_user()
            if not user:
                self._send_json(401, {"error": "Sign in as an invited creator to view feature requests."})
                return
            include_all = user.get("role") in ("admin", "editor")
            self._send_json(200, {"requests": store.list_feature_requests(user["email"], include_all=include_all)})
            return

        if pathname == "/api/studio/itunes-search":
            user = self._current_user()
            if not user:
                self._send_json(401, {"error": "Sign in as an invited creator to search song clips."})
                return
            if not self._check_rate_limit("itunes_search", user["email"], 30, 60):
                return
            qs = parse_qs(parsed.query)
            q = (qs.get("q") or [""])[0].strip()
            results = search_itunes_song_previews(q, limit=6) if q else []
            self._send_json(200, {"results": results})
            return

        if pathname == "/api/admin/invites":
            user = self._current_user()
            if not user or user.get("role") != "admin":
                self._send_json(403, {"error": "Admin access required."})
                return
            self._send_json(
                200, {"invites": store.list_invites(), "users": store.list_users()}
            )
            return

        if pathname == "/api/events":
            client_ip = self._client_ip()
            if not self._check_rate_limit("sse_connect", client_ip, 120, 60, strike=False):
                return
            qs = parse_qs(parsed.query)
            code = (qs.get("room", [""])[0] or "").upper().strip()
            client_id = (qs.get("clientId", [""])[0] or "").strip()
            with state_lock:
                room = rooms.get(code)
                if not room or not client_id:
                    self._send_json(404, {"type": "session_expired"})
                    return
                total_sse = sum(sse_ip_counts.values())
                ip_sse = sse_ip_counts.get(client_ip, 0)
                room_sse = len(subscribers.get(code, []))
                if total_sse >= MAX_SSE_GLOBAL or ip_sse >= MAX_SSE_PER_IP or room_sse >= MAX_SSE_PER_ROOM:
                    self._send_json(429, {"error": "Too many live connections. Please try again shortly."})
                    return
                q = queue.Queue(maxsize=40)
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

        if pathname in ("/", "/tv", "/play", "/host", "/studio", "/invites") or pathname.startswith(("/studio/", "/game/", "/room/", "/play/")):
            self._serve_file(PUBLIC_DIR / "index.html")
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

        # --- Track solo / standalone game play for daily popularity ranking ---
        if pathname == "/api/arcade/track-play":
            if not self._check_rate_limit("track_play", self._client_ip(), 120, 60, strike=False):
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
            if not self._check_rate_limit("action", client_ip, 600, 60, strike=False):
                return
            action_type = str(body.get("type") or "").strip()
            if action_type == "create_room" and not self._check_rate_limit("create_room", client_ip, 40, 60, strike=False):
                return
            if action_type == "join_room" and not self._check_rate_limit("join_room", client_ip, 120, 60, strike=False):
                return
            if action_type == "dd_revalidate" and not self._check_rate_limit("dd_revalidate", client_ip, 30, 60, strike=False):
                return
            status, resp = handle_action(body, user=self._current_user())
            self._send_json(status, resp)
            return

        # --- Auth ---
        if pathname == "/api/auth/google":
            if not self._check_rate_limit("auth_google", self._client_ip(), 60, 60):
                return
            status, resp = sign_in_with_google(
                store, str(body.get("idToken") or ""), str(body.get("inviteCode") or "")
            )
            self._send_json(status, resp)
            return

        if pathname == "/api/auth/claim-invite":
            if not self._check_rate_limit("auth_invite", self._client_ip(), 30, 60):
                return
            status, resp = claim_invite_with_code(
                store,
                str(body.get("code") or ""),
                str(body.get("name") or ""),
                str(body.get("email") or ""),
            )
            self._send_json(status, resp)
            return

        # --- Public Feature Request (available to everyone: guests, players, creators) ---
        if pathname in ("/api/feature-request", "/api/studio/feature-request"):
            user = self._current_user()
            rate_key = user["email"] if user else (self.client_address[0] if self.client_address else "guest")
            if not self._check_rate_limit("feature_request", rate_key, 10, 60):
                return
            title, blk1 = sanitize_creator_input(str(body.get("title") or "").strip(), max_len=120)
            details, blk2 = sanitize_creator_input(str(body.get("details") or "").strip(), max_len=1200)
            contact, blk3 = sanitize_creator_input(str(body.get("contact") or "").strip(), max_len=100)
            if blk1 or blk2 or blk3:
                self._send_json(400, {"error": "Input blocked by security filters."})
                return
            if not title or len(title) < 3:
                self._send_json(400, {"error": "Please enter a short feature title (at least 3 characters)."})
                return
            if not details or len(details) < 5:
                self._send_json(400, {"error": "Please describe the game logic or capability you need."})
                return
            kid_ok, kid_reason = check_kids_friendly(f"{title} {details}")
            if not kid_ok:
                self._send_json(400, {"error": f"Please keep feature requests kid-friendly. {kid_reason}"})
                return
            requester = user["email"] if user else (contact or "guest")
            item = store.add_feature_request(
                email=requester,
                title=title,
                details=details,
                category=str(body.get("category") or "game-logic").strip(),
                game_id=str(body.get("gameId") or "").strip(),
                game_title=str(body.get("gameTitle") or "").strip(),
            )
            self._send_json(201, {"request": item})
            return

        # --- Studio (invite-only creator/editor) ---
        if pathname.startswith("/api/studio/"):
            user = self._current_user()
            if not user:
                self._send_json(401, {"error": "Sign in as an invited creator first."})
                return

            if pathname == "/api/studio/feature-request/status":
                if user.get("role") not in ("admin", "editor"):
                    self._send_json(403, {"error": "Only editors or admins can update feature request status."})
                    return
                req_id = str(body.get("id") or "").strip()
                status = str(body.get("status") or "").strip()
                updated = store.update_feature_request_status(req_id, status, user["email"])
                if not updated:
                    self._send_json(404, {"error": "Feature request not found or invalid status."})
                    return
                self._send_json(200, {"request": updated})
                return

            if pathname == "/api/studio/chat":
                if not self._check_rate_limit("ai_chat", user["email"], 20, 60):
                    return
                messages = body.get("messages") or []
                requested_template = str(body.get("template") or "").strip()
                current_draft = body.get("currentDraft") if isinstance(body.get("currentDraft"), dict) else None
                result = studio_converse_new_game(messages, requested_template, current_draft=current_draft)
                self._send_json(200, result)
                return

            if pathname == "/api/studio/save-draft":
                draft_cfg = body.get("config")
                if not isinstance(draft_cfg, dict):
                    self._send_json(400, {"error": "Missing game draft config."})
                    return
                kid_ok, kid_reason = check_kids_friendly(json.dumps(draft_cfg))
                if not kid_ok:
                    self._send_json(400, {"error": f"Cannot save: all games must be strictly kid-friendly. {kid_reason}"})
                    return
                normalized = normalize_game_config(draft_cfg)
                created = store.create_game(user["email"], normalized, publish_now=bool(body.get("publishNow")))
                created["description"] = build_finalized_description(created["draft"])
                self._send_json(200, {"game": created, "summary": f'Saved "{created["title"]}"!'})
                return

            if pathname == "/api/studio/create":
                if body.get("importGame") and isinstance(body["importGame"], dict):
                    imported = body["importGame"]
                    kid_ok, kid_reason = check_kids_friendly(json.dumps(imported))
                    if not kid_ok:
                        self._send_json(400, {"error": f"Cannot import: all games must be strictly kid-friendly. {kid_reason}"})
                        return
                    if imported.get("template") not in TEMPLATES:
                        imported["template"] = "blank-slate"
                    if imported.get("theme") not in THEMES:
                        imported["theme"] = "midnight"
                    normalized = normalize_game_config(imported)
                    created = store.create_game(user["email"], normalized, publish_now=bool(body.get("publishNow")))
                    created["description"] = build_finalized_description(created["draft"])
                    self._send_json(200, {"game": created, "summary": f'Imported "{created["title"]}"!'})
                    return

                instruction, blocked = sanitize_creator_input(str(body.get("instruction") or ""))
                if blocked:
                    self._send_json(400, {"error": "That message was blocked by security filters. Describe only game ideas!"})
                    return
                kid_ok, kid_reason = check_kids_friendly(instruction)
                if not kid_ok:
                    self._send_json(400, {"error": f"All games must be strictly kid-friendly (ages 6–12). {kid_reason}"})
                    return
                requested_template = str(body.get("template") or "").strip()
                if not instruction:
                    self._send_json(400, {"error": "Describe the game you want to create."})
                    return
                config, summary = generate_new_game_from_instruction(instruction, requested_template)
                normalized = normalize_game_config(config)
                created = store.create_game(user["email"], normalized, publish_now=False)
                created["description"] = build_finalized_description(created["draft"])
                self._send_json(200, {"game": created, "summary": summary})
                return

            game_id = str(body.get("gameId") or "").strip()
            game = store.get_game(game_id)
            if not game:
                self._send_json(404, {"error": "Game not found."})
                return
            if not store.can_edit_game(user, game):
                self._send_json(403, {"error": "You are not an editor on this game."})
                return

            if pathname == "/api/studio/update-draft":
                draft_cfg = body.get("config")
                if not isinstance(draft_cfg, dict):
                    self._send_json(400, {"error": "Missing updated draft config."})
                    return
                kid_ok, kid_reason = check_kids_friendly(json.dumps(draft_cfg))
                if not kid_ok:
                    self._send_json(400, {"error": f"Cannot save: all games must be strictly kid-friendly. {kid_reason}"})
                    return
                normalized = normalize_game_config(draft_cfg, fallback=game["draft"])
                note = str(body.get("note") or f'Updated "{normalized["title"]}" details & content').strip()[:140]
                saved = store.update_game_draft(game_id, normalized, user["email"], note)
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": f'Saved draft updates to "{saved["title"]}"!'})
                return

            if pathname == "/api/studio/edit":
                if not self._check_rate_limit("ai_chat", user["email"], 20, 60):
                    return
                instruction, blocked = sanitize_creator_input(str(body.get("instruction") or ""))
                if blocked:
                    self._send_json(400, {"error": "That message was blocked by security filters. Describe only game changes!"})
                    return
                kid_ok, kid_reason = check_kids_friendly(instruction)
                if not kid_ok:
                    self._send_json(400, {"error": f"All games must be strictly kid-friendly (ages 6–12). {kid_reason}"})
                    return
                if not instruction:
                    self._send_json(400, {"error": "Type an edit instruction first."})
                    return
                updated_draft, summary = apply_editor_instruction(game["draft"], instruction)
                updated_draft = normalize_game_config(updated_draft, fallback=game["draft"])
                if updated_draft.get("template") == "custom-code" and (updated_draft.get("content") or {}).get("gameHtml"):
                    summary += " Click Rebuild with AI Agent to apply updates to the custom HTML bundle."
                saved = store.update_game_draft(game_id, updated_draft, user["email"], summary)
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": summary})
                return

            if pathname == "/api/studio/propose-edit":
                if not self._check_rate_limit("ai_chat", user["email"], 25, 60):
                    return
                instruction, blocked = sanitize_creator_input(str(body.get("instruction") or ""))
                if blocked:
                    self._send_json(400, {"error": "That message was blocked by security filters. Describe only game changes!"})
                    return
                kid_ok, kid_reason = check_kids_friendly(instruction)
                if not kid_ok:
                    self._send_json(400, {"error": f"All games must be strictly kid-friendly (ages 6–12). {kid_reason}"})
                    return
                if not instruction:
                    self._send_json(400, {"error": "Type a change idea first."})
                    return
                base_proposal = body.get("proposedConfig") if isinstance(body.get("proposedConfig"), dict) else game["draft"]
                proposed_cfg, reply = apply_editor_instruction(base_proposal, instruction)
                proposed_cfg = normalize_game_config(proposed_cfg, fallback=base_proposal)
                diff = compute_description_diff(game["draft"], proposed_cfg)
                self._send_json(
                    200,
                    {
                        "reply": reply,
                        "proposedConfig": proposed_cfg,
                        "proposedDescription": build_finalized_description(proposed_cfg),
                        "diff": diff,
                        "hasChanges": len(diff) > 0,
                    },
                )
                return

            if pathname == "/api/studio/generate-questions":
                if not self._check_rate_limit("ai_chat", user["email"], 25, 60):
                    return
                draft = game["draft"]
                tmpl = draft.get("template", "trivia")
                if tmpl == "custom-code":
                    self._send_json(400, {"error": "Question repository is for Trivia, Prompt & Vote, Word Match, and Bubble Typing games."})
                    return
                content = draft.get("content") or {}
                existing_items = content.get("questions") or content.get("prompts") or content.get("words") or []
                existing_texts = [
                    it if isinstance(it, str) else str((it or {}).get("text") or "")
                    for it in existing_items
                ]
                res = generate_question_repository(
                    template=tmpl,
                    theme=str(body.get("theme") or draft.get("title") or "General Kids Knowledge"),
                    question_type=str(body.get("questionType") or "Fun Facts"),
                    count=int(body.get("count") or 5),
                    feedback=str(body.get("feedback") or ""),
                    existing_texts=existing_texts,
                )
                if not res.get("ok"):
                    self._send_json(400 if not res.get("usedAi") else 502, {"error": res.get("error") or "Could not generate samples."})
                    return
                self._send_json(200, res)
                return

            if pathname == "/api/studio/save-repository-plan":
                draft = dict(game["draft"])
                tmpl = draft.get("template", "trivia")
                if tmpl == "custom-code":
                    self._send_json(400, {"error": "Repository plans apply to Trivia, Prompt & Vote, Word Match, and Bubble Typing games."})
                    return
                repo_desc, blk0 = sanitize_creator_input(str(body.get("description") or "").strip(), max_len=500)
                if blk0:
                    self._send_json(400, {"error": "Input blocked by security filters."})
                    return
                if repo_desc:
                    kid_ok, kid_reason = check_kids_friendly(repo_desc)
                    if not kid_ok:
                        self._send_json(400, {"error": f"All content must be strictly kid-friendly (ages 6–12). {kid_reason}"})
                        return
                raw_themes = body.get("themes")
                if isinstance(raw_themes, str):
                    themes = [t.strip()[:60] for t in raw_themes.split(",") if t.strip()][:6]
                elif isinstance(raw_themes, list):
                    themes = [str(t or "").strip()[:60] for t in raw_themes if str(t or "").strip()][:6]
                else:
                    themes = []
                if not themes:
                    themes = [repo_desc[:60] if repo_desc else draft.get("title", "General Kids Knowledge")]
                q_type, blk1 = sanitize_creator_input(str(body.get("questionType") or "Fun Facts").strip(), max_len=80)
                feedback, blk2 = sanitize_creator_input(str(body.get("feedback") or "").strip(), max_len=300)
                if blk1 or blk2:
                    self._send_json(400, {"error": "Input blocked by security filters."})
                    return
                for txt in themes + [q_type, feedback]:
                    if txt:
                        kid_ok, kid_reason = check_kids_friendly(txt)
                        if not kid_ok:
                            self._send_json(400, {"error": f"All content must be strictly kid-friendly (ages 6–12). {kid_reason}"})
                            return
                approved = body.get("approvedSamples") if isinstance(body.get("approvedSamples"), list) else []
                if approved and not check_kids_friendly(json.dumps(approved))[0]:
                    self._send_json(400, {"error": "Approved samples must be strictly kid-friendly (ages 6–12)."})
                    return
                target_count = max(5, min(60, int(body.get("targetCount") or 15)))
                draft["repositoryPlan"] = {
                    "status": "pending",
                    "description": repo_desc,
                    "themes": themes,
                    "questionType": q_type or "Custom",
                    "targetCount": target_count,
                    "feedback": feedback,
                    "approvedSamples": approved[:10],
                }
                label = repo_desc[:60] if repo_desc else ", ".join(themes)
                saved = store.update_game_draft(
                    game_id,
                    draft,
                    user["email"],
                    f"Saved repository plan ({target_count} items: {label})",
                    bump_desc=True,
                )
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(
                    200,
                    {
                        "game": saved,
                        "summary": f"Repository plan saved ({target_count} items). Press Build Game to generate into Staging!",
                    },
                )
                return

            if pathname == "/api/studio/add-questions":
                items = body.get("items")
                if not isinstance(items, list) or not items:
                    self._send_json(400, {"error": "No approved items to add."})
                    return
                kid_ok, kid_reason = check_kids_friendly(json.dumps(items))
                if not kid_ok:
                    self._send_json(400, {"error": f"Cannot add: all items must be strictly kid-friendly (ages 6–12). {kid_reason}"})
                    return
                draft = dict(game["draft"])
                content = dict(draft.get("content") or {})
                tmpl = draft.get("template", "trivia")
                added = 0
                if tmpl == "trivia":
                    qs = list(content.get("questions") or [])
                    seen = {str(q.get("text") or "").strip().lower() for q in qs if isinstance(q, dict)}
                    for it in items:
                        if isinstance(it, dict) and str(it.get("text") or "").strip().lower() not in seen:
                            qs.append(it)
                            seen.add(str(it.get("text") or "").strip().lower())
                            added += 1
                    content["questions"] = qs
                elif tmpl == "bubble-pop":
                    ws = list(content.get("words") or [])
                    seen = {str(w).upper() for w in ws}
                    for it in items:
                        w = str(it or "").strip().upper()
                        if w and w not in seen:
                            ws.append(w)
                            seen.add(w)
                            added += 1
                    content["words"] = ws
                elif tmpl in ("blank-slate", "prompt-vote"):
                    ps = list(content.get("prompts") or [])
                    seen = {str(p.get("text") or "").strip().lower() for p in ps if isinstance(p, dict)}
                    for it in items:
                        if isinstance(it, dict) and str(it.get("text") or "").strip().lower() not in seen:
                            ps.append(it)
                            seen.add(str(it.get("text") or "").strip().lower())
                            added += 1
                    content["prompts"] = ps
                else:
                    self._send_json(400, {"error": "This game type does not use a question repository."})
                    return
                draft["content"] = content
                normalized = normalize_game_config(draft, fallback=game["draft"])
                theme_label = str(body.get("theme") or "Bank").strip()[:40]
                saved = store.update_game_draft(
                    game_id, normalized, user["email"], f"Added {added} kid-safe item(s) ({theme_label})", bump_desc=True
                )
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(
                    200,
                    {
                        "game": saved,
                        "added": added,
                        "summary": f"Added {added} kid-safe item(s) to {saved['title']} (Spec v{saved['descVersion']}). Press Build Game when ready!",
                    },
                )
                return

            if pathname == "/api/studio/confirm-spec":
                proposed_cfg = body.get("config")
                if not isinstance(proposed_cfg, dict):
                    self._send_json(400, {"error": "Missing proposed description config."})
                    return
                kid_ok, kid_reason = check_kids_friendly(json.dumps(proposed_cfg))
                if not kid_ok:
                    self._send_json(400, {"error": f"Cannot confirm: all games must be strictly kid-friendly. {kid_reason}"})
                    return
                normalized = normalize_game_config(proposed_cfg, fallback=game["draft"])
                diff = compute_description_diff(game["draft"], normalized)
                if not diff:
                    self._send_json(400, {"error": "No description changes to confirm."})
                    return
                note = str(body.get("note") or f"Confirmed description update ({len(diff)} change(s))").strip()[:140]
                saved = store.update_game_draft(game_id, normalized, user["email"], note, bump_desc=True)
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(
                    200,
                    {
                        "game": saved,
                        "diff": diff,
                        "summary": f'Confirmed Spec v{saved["descVersion"]} ({len(diff)} change(s)). Ready to press Build Game!',
                    },
                )
                return

            if pathname == "/api/studio/build":
                if not self._check_rate_limit("ai_build", user["email"], 10, 60):
                    return
                mode = str(body.get("mode") or "auto").strip().lower()
                if mode not in ("auto", "template", "custom-code"):
                    mode = "auto"
                force = bool(body.get("force"))
                # Gate: no reason to build if the description hasn't changed!
                if not force and int(game.get("descVersion", 1)) <= int(game.get("builtDescVersion", 1 if game.get("published") else 0)):
                    self._send_json(
                        400,
                        {"error": "Description has not changed since the last build. Confirm a description update first!"},
                    )
                    return

                now_ms = int(time.time() * 1000)
                if game.get("buildStatus") == "building" and (now_ms - int(game.get("buildStartedAt") or 0) <= 240_000):
                    cur = store.get_game(game_id)
                    summarized = next((x for x in store.list_studio_games(user) if x["id"] == game_id), None)
                    if summarized:
                        summarized["description"] = build_finalized_description(summarized["draft"])
                    self._send_json(202, {"game": summarized, "building": True, "summary": "Build is already in progress…"})
                    return

                run_async = bool(body.get("async"))
                if run_async:
                    started = store.start_build(game_id, user["email"])
                    started["description"] = build_finalized_description(started["draft"])
                    draft_snapshot = dict(game["draft"])
                    editor_email = user["email"]

                    def _bg_build() -> None:
                        try:
                            res = agent_build_and_verify_game(draft_snapshot, mode=mode)
                            if not res["ok"] and res["mode"] in ("ai-code", "blocked"):
                                store.finish_build_failed(
                                    game_id, res["summary"], editor_email, verification=res.get("verification")
                                )
                                return
                            store.mark_build_complete(
                                game_id,
                                res["config"],
                                editor_email,
                                f'Built into Staging! {res["summary"]}',
                                verification=res.get("verification"),
                            )
                        except Exception as exc:
                            store.finish_build_failed(game_id, f"Build crashed: {type(exc).__name__}: {exc}", editor_email)

                    threading.Thread(target=_bg_build, daemon=True).start()
                    self._send_json(
                        202,
                        {
                            "game": started,
                            "building": True,
                            "summary": "Build started in background — you can navigate away and come back anytime.",
                        },
                    )
                    return

                result = agent_build_and_verify_game(game["draft"], mode=mode)
                if not result["ok"] and result["mode"] in ("ai-code", "blocked"):
                    store.finish_build_failed(
                        game_id, result["summary"], user["email"], verification=result.get("verification")
                    )
                    self._send_json(
                        400 if not result["usedAi"] else 502,
                        {
                            "error": result["summary"],
                            "aiEnabled": result["usedAi"],
                            "designSpec": result["designSpec"],
                            "verification": result["verification"],
                        },
                    )
                    return
                saved = store.mark_build_complete(
                    game_id, result["config"], user["email"], result["summary"], verification=result["verification"]
                )
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(
                    200,
                    {
                        "game": saved,
                        "summary": f'Built into Staging! {result["summary"]} Test it in Staging, then Publish Live when ready.',
                        "mode": result["mode"],
                        "usedAi": result["usedAi"],
                        "designSpec": result["designSpec"],
                        "verification": result["verification"],
                        "hasBuild": bool((saved["draft"].get("content") or {}).get("gameHtml")),
                    },
                )
                return

            if pathname == "/api/studio/fix-build":
                if not self._check_rate_limit("ai_build", user["email"], 10, 60):
                    return
                err_msg, blocked1 = sanitize_creator_input(str(body.get("errorMessage") or "").strip(), max_len=600)
                note, blocked2 = sanitize_creator_input(str(body.get("note") or "").strip(), max_len=600)
                if blocked1 or blocked2:
                    self._send_json(400, {"error": "That message was blocked by security filters."})
                    return
                if note:
                    kid_ok, kid_reason = check_kids_friendly(note)
                    if not kid_ok:
                        self._send_json(400, {"error": f"All updates must be strictly kid-friendly. {kid_reason}"})
                        return
                existing_html = (game["draft"].get("content") or {}).get("gameHtml") or ""
                if not existing_html:
                    self._send_json(400, {"error": "No built HTML bundle found yet — click Build Game first."})
                    return
                now_ms = int(time.time() * 1000)
                if game.get("buildStatus") == "building" and (now_ms - int(game.get("buildStartedAt") or 0) <= 240_000):
                    self._send_json(202, {"building": True, "summary": "Fix build is already in progress…"})
                    return

                started = store.start_build(game_id, user["email"])
                started["description"] = build_finalized_description(started["draft"])
                draft_snapshot = dict(game["draft"])
                editor_email = user["email"]
                fix_parts = []
                if err_msg:
                    fix_parts.append(f"Runtime JS error captured in Staging: {err_msg}")
                if note:
                    fix_parts.append(f"Creator bug report: {note}")
                if not fix_parts:
                    fix_parts.append("Fix any broken start button, event handler, or JavaScript runtime errors so the game starts and plays cleanly.")
                fix_instruction = "BUG FIX REQUIRED — " + " | ".join(fix_parts)

                def _bg_fix() -> None:
                    try:
                        from server.builder import agent_build_game_from_description, verify_game_end_to_end

                        desc = build_finalized_description(draft_snapshot)
                        desc = dict(desc)
                        feats = list(desc.get("customFeatures") or [])
                        feats.append(fix_instruction)
                        desc["customFeatures"] = feats
                        html_out, summary, _used_ai = agent_build_game_from_description(
                            desc, existing_html=existing_html
                        )
                        if not html_out:
                            store.finish_build_failed(game_id, summary, editor_email)
                            return
                        updated = dict(draft_snapshot)
                        content = dict(updated.get("content") or {})
                        content["gameHtml"] = html_out
                        updated["content"] = content
                        updated["template"] = "custom-code"
                        verification = verify_game_end_to_end(updated)
                        store.mark_build_complete(
                            game_id,
                            updated,
                            editor_email,
                            f'Bug fix built into Staging! {summary}',
                            verification=verification,
                        )
                    except Exception as exc:
                        store.finish_build_failed(game_id, f"Fix build crashed: {type(exc).__name__}: {exc}", editor_email)

                threading.Thread(target=_bg_fix, daemon=True).start()
                self._send_json(
                    202,
                    {
                        "game": started,
                        "building": True,
                        "summary": "Coding Agent is patching the bug in Staging — you can stay or come back when it shows 🧪 Ready to Test.",
                    },
                )
                return

            if pathname == "/api/studio/cancel-build":
                saved = store.cancel_build(game_id, user["email"])
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": "Build canceled — ready to rebuild or edit."})
                return

            if pathname == "/api/studio/mark-tested":
                saved = store.mark_staging_tested(game_id, user["email"])
                saved["description"] = build_finalized_description(saved["draft"])
                msg = (
                    "Staging build validated — ready to Publish Live!"
                    if store.can_publish_game(user)
                    else "Staging build validated — click Submit for Review so an Editor can publish it!"
                )
                self._send_json(200, {"game": saved, "summary": msg})
                return

            if pathname == "/api/studio/submit-review":
                if int(game.get("descVersion", 1)) > int(game.get("builtDescVersion", 1 if game.get("published") else 0)):
                    self._send_json(400, {"error": "Press Build Game first before submitting for review."})
                    return
                if not game.get("stagingTested"):
                    self._send_json(400, {"error": "Test the game in Staging first before submitting for review."})
                    return
                saved = store.submit_for_review(game_id, user["email"])
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": "Submitted for Editor review! An Editor will test and publish it live."})
                return

            if pathname == "/api/studio/request-changes":
                if not store.can_publish_game(user):
                    self._send_json(403, {"error": "Only Editors or Admins can request changes on a submission."})
                    return
                note, blocked = sanitize_creator_input(str(body.get("note") or "").strip(), max_len=300)
                if blocked:
                    self._send_json(400, {"error": "That note was blocked by security filters."})
                    return
                saved = store.request_changes(game_id, user["email"], note)
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": f'Sent back to Author with feedback: "{saved["reviewNote"]}"'})
                return

            if pathname == "/api/studio/verify":
                verification = verify_game_end_to_end(game["draft"])
                desc = build_finalized_description(game["draft"])
                self._send_json(
                    200,
                    {
                        "gameId": game_id,
                        "designSpec": desc,
                        "verification": verification,
                        "summary": f'Verified "{desc["title"]}": {verification["passed"]}/{verification["total"]} end-to-end checks passed.',
                    },
                )
                return

            if pathname == "/api/studio/publish":
                if not store.can_publish_game(user):
                    self._send_json(403, {"error": "Authors cannot publish live. Click Submit for Review so an Editor can test and publish."})
                    return
                if int(game.get("descVersion", 1)) > int(game.get("builtDescVersion", 1 if game.get("published") else 0)):
                    self._send_json(400, {"error": "Press Build Game first so your new description is built into Staging before publishing."})
                    return
                if not game.get("stagingTested"):
                    self._send_json(400, {"error": "Test the Staging build first before publishing live."})
                    return
                saved = store.publish_game(game_id, user["email"])
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": f'Published v{saved["version"]} live to the arcade!'})
                return

            if pathname == "/api/studio/discard-draft":
                saved = store.discard_draft(game_id, user["email"])
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": f'Discarded unpublished changes and reverted to v{saved["version"]}.'})
                return

            if pathname == "/api/studio/rollback":
                if not store.can_publish_game(user):
                    self._send_json(403, {"error": "Only Editors or Admins can roll back a live game."})
                    return
                saved = store.rollback_game(game_id, user["email"])
                if not saved:
                    self._send_json(400, {"error": "No previous version available to roll back to."})
                    return
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(200, {"game": saved, "summary": "Rolled back to the previous published version."})
                return

            if pathname == "/api/studio/add-editor":
                email = str(body.get("email") or "").strip().lower()
                saved = store.add_editor(game_id, email)
                if not saved:
                    self._send_json(400, {"error": "Enter a valid email address."})
                    return
                saved["description"] = build_finalized_description(saved["draft"])
                # Also create an invite automatically if they aren't a user yet (default: Author)
                invite = None
                if not store.get_user(email):
                    inv_role = body.get("role") if body.get("role") in ("editor", "author") else "author"
                    invite = store.create_invite(email, user["email"], inv_role)
                self._send_json(200, {"game": saved, "invite": invite})
                return

            if pathname == "/api/studio/set-published":
                if not store.can_publish_game(user):
                    self._send_json(403, {"error": "Only Editors or Admins can publish or unpublish games."})
                    return
                saved = store.set_published(game_id, bool(body.get("published")))
                saved["description"] = build_finalized_description(saved["draft"])
                status_word = "Published" if saved["published"] else "Unpublished"
                self._send_json(200, {"game": saved, "summary": f'{status_word} "{saved["title"]}".'})
                return

            if pathname == "/api/studio/reset-builtin":
                is_owner = game.get("ownerEmail", "").lower() == user["email"].lower()
                is_admin = user.get("role") == "admin"
                if not (is_owner or is_admin):
                    self._send_json(403, {"error": "Only the game owner or an admin can reset this game."})
                    return
                saved = store.reset_game_to_builtin(game_id, user["email"])
                if not saved:
                    self._send_json(400, {"error": "This game does not have a built-in template to restore."})
                    return
                saved["description"] = build_finalized_description(saved["draft"])
                self._send_json(
                    200,
                    {
                        "game": saved,
                        "summary": f'Reset "{saved["title"]}" back to its built-in multiplayer template (v{saved["version"]}).',
                    },
                )
                return

            if pathname == "/api/studio/delete":
                is_owner = game.get("ownerEmail", "").lower() == user["email"].lower()
                is_admin = user.get("role") == "admin"
                if not (is_owner or is_admin):
                    self._send_json(403, {"error": "Only the game owner or an admin can delete this game."})
                    return
                if not store.delete_game(game_id):
                    self._send_json(404, {"error": "Game not found."})
                    return
                self._send_json(200, {"deleted": True, "gameId": game_id, "summary": f'Deleted "{game["draft"].get("title", game_id)}".'})
                return

            self._send_json(404, {"error": "Unknown studio endpoint."})
            return

        # --- Admin invites ---
        if pathname.startswith("/api/admin/"):
            user = self._current_user()
            if not user or user.get("role") != "admin":
                self._send_json(403, {"error": "Admin access required."})
                return

            if pathname == "/api/admin/invites":
                raw_emails = body.get("emails") or []
                if isinstance(raw_emails, str):
                    raw_emails = [e.strip() for e in raw_emails.replace("\n", ",").split(",") if e.strip()]
                req_role = str(body.get("role") or "author").strip().lower()
                role = req_role if req_role in ("admin", "editor", "author") else "author"
                base_url = get_base_url(
                    self.headers.get("Host"),
                    self.headers.get("X-Forwarded-Proto"),
                )
                created = []
                if not raw_emails:
                    inv = store.create_invite("", user["email"], role)
                    inv["link"] = f"{base_url}/?invite={inv['code']}"
                    created.append(inv)
                else:
                    for em in raw_emails[:30]:
                        clean = str(em or "").strip().lower()
                        if "@" not in clean:
                            continue
                        inv = store.create_invite(clean, user["email"], role)
                        inv["link"] = f"{base_url}/?invite={inv['code']}"
                        created.append(inv)
                self._send_json(200, {"created": created, "invites": store.list_invites()})
                return

            if pathname == "/api/admin/invites/revoke":
                ok = store.revoke_invite(str(body.get("code") or ""))
                self._send_json(200, {"ok": ok, "invites": store.list_invites()})
                return

        self._send_json(404, {"error": "Not found."})


def run_server():
    ticker = threading.Thread(target=background_ticker, daemon=True)
    ticker.start()

    server = ThreadingHTTPServer(("0.0.0.0", PORT), GreatMindsHandler)
    lan_ip = get_lan_ip()
    print("")
    print("  Chilling with Chai is running!")
    print(f"  Local:   http://localhost:{PORT}")
    print(f"  Network: http://{lan_ip}:{PORT}  (open on TV, iPad, or phones!)")
    print("")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Arcade...")
        server.server_close()


if __name__ == "__main__":
    run_server()
