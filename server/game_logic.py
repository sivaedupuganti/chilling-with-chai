"""Multi-template room state machine for the Community Game Arcade.

Supports three real-time party-game templates on one shared room/QR/SSE engine:
  - 'blank-slate': Fill-in-the-blank word matching (1 point per other matching answer)
  - 'prompt-vote': Write a funny answer, then vote anonymously (+2 per vote)
  - 'mind-dial':   Turn a dial to a secret spot from one clue (rules in server/mind_dial.py)
  - 'hidden-artist': Draw a secret word live while everyone guesses (rules in server/hidden_artist.py)
  - 'trivia':      4-choice quick-fire trivia (+2 per correct answer)
  - 'keep-one': Show two cards, keep one, lowest unique card wins (rules in server/keep_one.py)
  - 'two-thirds':  Guess two thirds of the room average (rules in server/two_thirds.py)
  - 'most-likely': Secretly pick a player for a prompt (rules in server/most_likely.py)
  - 'hold-the-clock': Secret time-bank bidding (rules in server/hold_the_clock.py)
  - 'tipping-point': Secretly drop weights onto 3 shared platforms (rules in server/tipping_point.py)
"""

import random
import secrets
import re
import time
from typing import Dict, List, Optional, Set, Tuple

from server.identity import public_id
from server import cube_count
from server import hidden_artist
from server import hold_the_clock
from server import mind_dial
from server import keep_one, most_likely, two_thirds, tipping_point
from server.live_validator import verified_cache
from server.prompts import create_shuffled_deck
from server.seo_pages import resolve_seo_game_slug
from server.spell_fix import US_UK_VARIANTS, are_oov_spelling_matches, fix_answer_spelling
from server.starshot_bank import (
    STARSHOT_QUESTIONS,
    STARSHOT_TIERS,
    TIER_ORDER,
    match_starshot_answer,
    normalize_starshot_text,
)
from server.english_words import ENGLISH_CLUE_THEMES, ENGLISH_CODENAMES_WORDS
from server.imposter_bank import get_imposter_packs, get_words_for_pack
from server.telugu_clues import CLUE_THEMES
from server.telugu_words import TELUGU_CODENAMES_WORDS
from server.store import SAME_ANSWER_TAGLINE, SAME_ANSWER_TITLE
from server.theme_packs import DEFAULT_THEME_PACK, is_theme_pack, split_by_pack, theme_packs_for_game

ROOM_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
AVATAR_COLORS = [
    "#E63946",
    "#2A9D8F",
    "#E9C46A",
    "#F4A261",
    "#457B9D",
    "#7B2CBF",
    "#D62828",
    "#06A77D",
    "#3A86FF",
    "#FF006E",
    "#8338EC",
    "#FB8500",
]


class Phases:
    LOBBY = "lobby"
    WRITING = "writing"
    VOTING = "voting"
    REVEAL = "reveal"
    SCORED = "scored"
    FINISHED = "finished"


def _now_ms() -> int:
    return int(time.time() * 1000)


def generate_room_code(existing_codes: Optional[Set[str]] = None) -> str:
    existing = existing_codes or set()
    for _ in range(50):
        code = "".join(random.choice(ROOM_ALPHABET) for _ in range(4))
        if code not in existing:
            return code
    return str(random.randint(1000, 9999))


def normalize_answer(answer: str) -> str:
    text = str(answer or "").strip().lower()
    text = re.sub(r"[\'\"`’‘.,!?;:()\-_/\\]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def sanitize_display_answer(answer: str, max_len: int = 80) -> str:
    text = re.sub(r"\s+", " ", str(answer or "").strip())
    return text[:max_len]


def sanitize_name(name: str) -> str:
    text = re.sub(r"\s+", " ", str(name or "").strip())
    return text[:18]


def score_for_group_size(size: int) -> int:
    if size == 2:
        return 3
    if size >= 3:
        return 1
    return 0


def _blank_slate_group_points(room: Dict) -> Dict[str, int]:
    groups = room["groups"]
    sizes = [len(group["playerIds"]) for group in groups]
    scoring = room["settings"].get("greatMindsScoring") if room.get("gameId") == "great-minds" else None
    if scoring == "matches":
        return {group["id"]: max(0, size - 1) for group, size in zip(groups, sizes)}
    if scoring == "herd":
        largest = max(sizes, default=0)
        has_winner = largest >= 2 and sizes.count(largest) == 1
        return {group["id"]: int(has_winner and size == largest) for group, size in zip(groups, sizes)}
    return {group["id"]: score_for_group_size(size) for group, size in zip(groups, sizes)}


def sort_groups(groups: List[Dict]) -> List[Dict]:
    return sorted(
        groups,
        key=lambda g: (
            -score_for_group_size(len(g["playerIds"])),
            -len(g["playerIds"]),
            g["label"],
        ),
    )


def _pick_group_label(entries: List[Dict]) -> str:
    """Choose the cleanest, most standard uppercase display label for a spell-grouped answer cluster."""
    counts: Dict[str, int] = {}
    meta: Dict[str, Dict] = {}
    for e in entries:
        lbl = e["fixed"]
        counts[lbl] = counts.get(lbl, 0) + 1
        if lbl not in meta:
            meta[lbl] = e
        else:
            # Prefer non-corrected / known metadata if any player typed this exact form cleanly
            prev = meta[lbl]
            if (not e["spellCorrected"] and prev["spellCorrected"]) or (e["isKnown"] and not prev["isKnown"]):
                meta[lbl] = e

    def _rank(lbl: str):
        e = meta[lbl]
        norm = e["normalized"]
        has_leading_article = norm.startswith(("the ", "a ", "an "))
        is_uk = any(tok in US_UK_VARIANTS for tok in norm.split())
        # Prefer spaced multi-word form ("ICE CREAM") when all tokens are known words over run-together ("ICECREAM")
        has_space = " " in norm
        return (
            0 if e["isKnown"] else 1,
            0 if not has_leading_article else 1,
            0 if not is_uk else 1,
            -counts[lbl],
            0 if (e["isKnown"] and has_space) else 1,
            len(lbl),
            lbl,
        )

    best = min(counts.keys(), key=_rank)
    return best


def build_initial_groups(players: List[Dict], prompt: Optional[Dict] = None) -> List[Dict]:
    extra_known: Set[str] = set()
    if isinstance(prompt, dict):
        for field in ("word", "text"):
            for tok in re.findall(r"[a-z]+", str(prompt.get(field) or "").lower()):
                if len(tok) >= 2:
                    extra_known.add(tok)

    # Pass 1: Spell-fix each answer and bucket by canonical matchKey
    buckets: List[Dict] = []
    by_key: Dict[str, Dict] = {}
    for p in players:
        answer = (p.get("answer") or "").strip()
        if not answer:
            continue
        info = fix_answer_spelling(answer, extra_known=extra_known or None)
        mkey = info["matchKey"]
        if not mkey:
            continue
        entry = {
            "playerId": p["id"],
            "raw": info["raw"],
            "fixed": info["fixed"],
            "normalized": info["normalized"],
            "matchKey": mkey,
            "spellCorrected": info["spellCorrected"],
            "isKnown": info["isKnown"],
        }
        bucket = by_key.get(mkey)
        if bucket is None:
            bucket = {
                "matchKey": mkey,
                "isKnown": info["isKnown"],
                "entries": [],
                "fuzzyMerged": False,
            }
            by_key[mkey] = bucket
            buckets.append(bucket)
        bucket["entries"].append(entry)
        if info["isKnown"]:
            bucket["isKnown"] = True

    # Pass 2: Guarded cross-player OOV fuzzy clustering (e.g., "Pikachu" + "Pikachuu")
    # Never merges two distinct known English words (e.g., HOUSE vs MOUSE).
    merged_buckets: List[Dict] = []
    for bucket in buckets:
        target = None
        for existing in merged_buckets:
            if are_oov_spelling_matches(
                existing["matchKey"],
                bucket["matchKey"],
                existing["isKnown"],
                bucket["isKnown"],
            ):
                target = existing
                break
        if target is not None:
            target["entries"].extend(bucket["entries"])
            target["isKnown"] = target["isKnown"] or bucket["isKnown"]
            target["fuzzyMerged"] = True
        else:
            merged_buckets.append(bucket)

    # Build final group payloads with clean labels & per-player correction notes
    groups: List[Dict] = []
    for idx, bucket in enumerate(merged_buckets, start=1):
        entries = bucket["entries"]
        label = _pick_group_label(entries)
        label_norm = normalize_answer(label)
        corrections: Dict[str, str] = {}
        any_spell_fixed = bool(bucket["fuzzyMerged"])
        for e in entries:
            if e["spellCorrected"]:
                any_spell_fixed = True
            if normalize_answer(e["raw"]) != label_norm:
                corrections[e["playerId"]] = e["raw"]
        groups.append(
            {
                "id": f"g-{idx}",
                "label": label,
                "key": bucket["matchKey"],
                "playerIds": [e["playerId"] for e in entries],
                "corrections": corrections,
                "spellFixed": any_spell_fixed,
            }
        )
    return sort_groups(groups)


def _build_deck_for_game(game_config: Optional[Dict], custom_prompts: Optional[List[str]] = None) -> List[Dict]:
    if not game_config:
        return create_shuffled_deck(custom_prompts)
    template = game_config.get("template", "blank-slate")
    content = game_config.get("content", {})
    if template == "starshot":
        items = list(content.get("questions") or [])
        if not items:
            items = list(STARSHOT_QUESTIONS)
        random.shuffle(items)
        return items
    if template == "trivia":
        items = list(content.get("questions") or [])
        random.shuffle(items)
        return items
    if template in (cube_count.TEMPLATE, tipping_point.TEMPLATE):
        return []
    if template == hidden_artist.TEMPLATE:
        items = [dict(c) for c in (content.get("words") or []) if isinstance(c, dict) and c.get("word")]
        random.shuffle(items)
        return items
    if template == hold_the_clock.TEMPLATE:
        return []
    if template in ("prompt-vote", most_likely.TEMPLATE, mind_dial.TEMPLATE, two_thirds.TEMPLATE):
        items = list(content.get("prompts") or [])
        random.shuffle(items)
        return items
    if template == keep_one.TEMPLATE:
        return []
    if template == "bubble-pop":
        words = list(content.get("words") or [])
        if not words:
            words = ["JUMP", "STAR", "CLOUD", "WAVE", "SPARK", "ROCKET", "PLANET", "BUBBLE", "COMET", "DRAGON"]
        items = [str(w).upper() for w in words]
        random.shuffle(items)
        return [{"word": w, "text": w} for w in items]
    if template == "codenames":
        raw_words = list(content.get("words") or [])
        if not raw_words:
            raw_words = list(TELUGU_CODENAMES_WORDS)
        items = []
        for entry in raw_words:
            if isinstance(entry, dict):
                en = str(entry.get("en") or entry.get("word") or "").strip().upper()
                te = str(entry.get("te") or entry.get("telugu") or "").strip()
                if en:
                    items.append({"en": en, "te": te})
            else:
                en = str(entry or "").strip().upper()
                if en:
                    items.append({"en": en, "te": ""})
        random.shuffle(items)
        return items
    # blank-slate
    base_prompts = list(content.get("prompts") or [])
    if custom_prompts:
        custom_deck = create_shuffled_deck(custom_prompts)
        custom_only = [p for p in custom_deck if p.get("custom")]
        random.shuffle(base_prompts)
        return custom_only + base_prompts
    if base_prompts:
        random.shuffle(base_prompts)
        return base_prompts
    return create_shuffled_deck(custom_prompts)


def _card_key(card: Dict) -> str:
    return str(card.get("id") or card.get("text") or card.get("word") or "")


def build_room_deck(room: Dict) -> List[Dict]:
    """Build a deck for the room: the chosen theme first, cards already played last."""
    settings = room["settings"]
    game_id = room.get("gameId", "")
    deck = _build_deck_for_game(room.get("gameConfig"), settings.get("customPrompts"))
    if game_id == "melody-movie-maestro" and (language := settings.get("melodyLanguage")):
        selected = [
            card for card in deck
            if card.get("movieLanguage") == language and card.get("audioUrl")
        ]
        deck = selected or deck
    custom = [card for card in deck if card.get("custom")]
    themed, rest = split_by_pack(
        game_id,
        settings.get("themePack") or DEFAULT_THEME_PACK,
        [card for card in deck if not card.get("custom")],
    )
    random.shuffle(themed)
    deck = custom + themed + rest
    seen_by_game = room.setdefault("seenCards", {})
    seen = set(seen_by_game.get(game_id) or [])
    fresh = [card for card in deck if _card_key(card) not in seen]
    if not fresh:
        seen_by_game[game_id] = []
        return deck
    return fresh + [card for card in deck if _card_key(card) in seen]


def melody_languages(room: Dict) -> List[str]:
    if room.get("gameId") != "melody-movie-maestro":
        return []
    questions = (room.get("gameConfig") or {}).get("content", {}).get("questions") or []
    return sorted({
        card["movieLanguage"] for card in questions
        if card.get("movieLanguage") and card.get("audioUrl")
    })


def set_melody_language(room: Dict, language: str) -> None:
    if room["phase"] != Phases.LOBBY:
        return
    languages = melody_languages(room)
    if not languages or (language and language not in languages):
        return
    if language == room["settings"].get("melodyLanguage", ""):
        return
    room["settings"]["melodyLanguage"] = language
    room["deck"] = build_room_deck(room)
    room["deckIndex"] = 0


def set_theme_pack(room: Dict, pack: str) -> bool:
    """Host picks a theme in the lobby. Returns False if it does not apply."""
    if room["phase"] != Phases.LOBBY or not is_theme_pack(room.get("gameId", ""), pack):
        return False
    room["settings"]["themePack"] = pack
    room["deck"] = build_room_deck(room)
    room["deckIndex"] = 0
    return True


TRIVIA_TEAM_ORDER = ("red", "blue", "green", "amber")


def get_trivia_teams(room: Dict) -> List[str]:
    """Return active team ids for a Trivia room (2..4 teams) or a Mind Dial room (2 teams)."""
    if mind_dial.is_team_mode(room):
        return list(mind_dial.TEAMS)
    if room.get("template") != "trivia" or not room.get("settings", {}).get("teamMode"):
        return []
    raw_count = int(room.get("settings", {}).get("teamCount", 2) or 2)
    count = max(2, min(4, raw_count))
    return list(TRIVIA_TEAM_ORDER[:count])


def create_room(code: str, host_id: str, game_config: Optional[Dict] = None) -> Dict:
    now = _now_ms()
    cfg = game_config or {}
    template = cfg.get("template", "blank-slate")
    cfg_settings = cfg.get("settings") or {}
    game_id = cfg.get("id", "great-minds")
    return {
        "code": code,
        "hostId": host_id,
        "gameId": game_id,
        "gameTitle": cfg.get("title", SAME_ANSWER_TITLE),
        "gameIcon": cfg.get("icon", "🧠"),
        "gameTagline": cfg.get("tagline", SAME_ANSWER_TAGLINE),
        "template": template,
        "theme": cfg.get("theme", "midnight"),
        "maxPlayers": int(cfg.get("maxPlayers") or 40),
        "gameConfig": cfg if cfg else None,
        "phase": Phases.LOBBY,
        "round": 0,
        "settings": {
            "targetScore": int(cfg_settings.get("targetScore", 25)),
            "timerSeconds": int(cfg_settings.get("timerSeconds", 45)),
            "pointsCorrect": int(cfg_settings.get("pointsCorrect", 2)),
            "greatMindsScoring": "matches" if game_id == "great-minds" and template == "blank-slate" else "pairs",
            "bubbleColorMode": cfg_settings.get("bubbleColorMode", "classic"),
            "teamMode": bool(cfg_settings.get("teamMode", False))
            or bool(cfg_settings.get("scribeMode", False))
            or bool(cfg_settings.get("alternatingTurns", False))
            or bool(cfg_settings.get("lightningMode", False)),
            "teamCount": max(2, min(4, int(cfg_settings.get("teamCount", 2) or 2))),
            "roundsPerTeam": max(1, min(5, int(cfg_settings.get("roundsPerTeam", 2) or 2))),
            "difficulty": str(cfg_settings.get("difficulty", "all") or "all"),
            "turnsPerPlayer": 2 if int(cfg_settings.get("turnsPerPlayer", 1) or 1) == 2 else 1,
            "roundCount": int(cfg_settings.get("roundCount") or 0),
            "timeBankSeconds": int(cfg_settings.get("timeBankSeconds") or hold_the_clock.DEFAULT_TIME_BANK_SECONDS),
            "allowModeSwitch": bool(cfg_settings.get("allowModeSwitch", False)),
            "lightningMode": bool(cfg_settings.get("lightningMode", False)),
            "scribeMode": bool(cfg_settings.get("scribeMode", False)),
            "alternatingTurns": bool(cfg_settings.get("alternatingTurns", False)),
            "speedBonus": bool(cfg_settings.get("speedBonus", False)),
            "streakBonus": bool(cfg_settings.get("streakBonus", False)),
            "audioMode": bool(cfg_settings.get("audioMode", False)),
            "audioHostOnly": bool(cfg_settings.get("audioHostOnly", True)),
            "liveValidation": bool(cfg_settings.get("liveValidation", True)),
            "imposterPack": str(cfg_settings.get("imposterPack", "mix") or "mix"),
            "imposterCount": max(1, min(2, int(cfg_settings.get("imposterCount", 1) or 1))),
            "imposterHint": bool(cfg_settings.get("imposterHint", True)),
            "votingTimerSeconds": max(30, min(180, int(cfg_settings.get("votingTimerSeconds", 45) or 45))),
            "themePack": DEFAULT_THEME_PACK,
            "customPrompts": [],
        },
        "deck": _build_deck_for_game(cfg if cfg else None),
        "deckIndex": 0,
        "currentPrompt": None,
        "roundEndsAt": None,
        "activeTurnTeam": "",
        "lightningActiveTeams": [],
        "lightningTurnStats": None,
        "lightningLog": [],
        "winningTeams": [],
        "players": [],
        "groups": [],
        "starshotResults": [],  # For starshot: per-player evaluated space altitude results
        "starshotLiveCache": {},  # Per-round cache of real-time validated verdicts
        "starshotInFlight": set(),  # In-flight background validation keys
        "voteEntries": [],  # For prompt-vote: [{ id, playerId, text, votes: [voterIds] }]
        "codenames": None,  # For codenames: { board, turn, turnPhase, clue, ... }
        "imposter": None,  # For imposter: { secretWord, imposterIds, subPhase, speakingOrder, ... }
        "imposterUsedWords": [],
        "mindDial": None,  # For mind-dial: { step, target, clue, clueGiverId, teamScores, result, ... }
        "hiddenArtist": None,  # For hidden-artist: { step, artistId, wordChoices, secretWord, strokes, ... }
        "holdTheClock": None,  # For hold-the-clock: { banks, holds, lastResult, roundHistory, ... }
        "imposterLastIds": [],
        "keepOne": None,  # For keep-one: { handSize, result }
        "mostLikely": None,  # For most-likely: { result, titles }, never who voted for whom
        "twoThirds": None,  # For two-thirds: { result, stats, wildcard }
        "tippingPoint": None,  # For tipping-point: { limit, loads, result }
        "history": [],
        "winners": [],
        "createdAt": now,
        "updatedAt": now,
    }


def add_or_reconnect_player(room: Dict, player_id: str, name: str) -> Dict:
    clean_name = sanitize_name(name) or f"Player {len(room['players']) + 1}"
    for p in room["players"]:
        if p["id"] == player_id:
            p["name"] = clean_name
            p["connected"] = True
            p.pop("left", None)
            room["updatedAt"] = _now_ms()
            return p
    (room.get("_leftAt") or {}).pop(player_id, None)

    used_colors = {p["color"] for p in room["players"]}
    color = next(
        (c for c in AVATAR_COLORS if c not in used_colors),
        AVATAR_COLORS[len(room["players"]) % len(AVATAR_COLORS)],
    )
    player = {
        "id": player_id,
        "name": clean_name,
        "color": color,
        "score": 0,
        "answer": "",
        "vote": "",
        "locked": False,
        "connected": True,
        "lastDelta": 0,
        "lastTier": "",
        # Bubble Hop multiplayer fields
        "lives": 3,
        "eliminated": False,
        "popped": 0,
        "streak": 0,
        "maxStreak": 0,
        "wordIdx": 0,
        # Codenames & Trivia team role fields
        "team": "",
        "teamRole": "member",
        "cnRole": "operative",
    }
    if room.get("template") == "codenames":
        red_count = sum(1 for p in room["players"] if p.get("team") == "red")
        blue_count = sum(1 for p in room["players"] if p.get("team") == "blue")
        player["team"] = "red" if red_count <= blue_count else "blue"
    elif get_trivia_teams(room):
        teams = get_trivia_teams(room)
        counts = {t: sum(1 for p in room["players"] if p.get("team") == t) for t in teams}
        player["team"] = min(teams, key=lambda t: counts[t])
        if mind_dial.is_team_mode(room) and room.get("mindDial"):
            player["score"] = room["mindDial"]["teamScores"][player["team"]]
    room["players"].append(player)
    if room.get("template") == "trivia" and room.get("settings", {}).get("scribeMode"):
        _ensure_trivia_scribes(room)
    if room.get("template") == "imposter" and room.get("imposter"):
        _imposter_handle_late_join(room, player_id)
    if room.get("template") == hold_the_clock.TEMPLATE and room.get("phase") != Phases.LOBBY:
        hold_the_clock.ensure_player_bank(room, player_id)
    room["updatedAt"] = _now_ms()
    return player


def _ensure_trivia_scribes(room: Dict) -> None:
    """Guarantee each non-empty team has exactly one Scribe when scribeMode is enabled."""
    if room.get("template") != "trivia" or not room.get("settings", {}).get("scribeMode"):
        return
    for team in get_trivia_teams(room):
        members = [p for p in room["players"] if p.get("team") == team]
        if not members:
            continue
        scribes = [p for p in members if p.get("teamRole") == "scribe"]
        if not scribes:
            members[0]["teamRole"] = "scribe"
        elif len(scribes) > 1:
            for extra in scribes[1:]:
                extra["teamRole"] = "member"


def trivia_can_answer(room: Dict, player: Dict) -> bool:
    """Return True if this player is allowed to submit an answer in the current round."""
    if room.get("template") != "trivia":
        return True
    s = room.get("settings", {})
    if (s.get("alternatingTurns") or s.get("lightningMode")) and room.get("activeTurnTeam") and player.get("team") != room["activeTurnTeam"]:
        return False
    if s.get("scribeMode") and player.get("teamRole") != "scribe":
        return False
    return True


LEFT_KEPT_MS = 60 * 60 * 1000


def leave_finished_game(room: Dict, player_id: str) -> bool:
    """Someone leaves the final screen: keep their result there until the room plays again."""
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if room["phase"] != Phases.FINISHED or not player:
        return False
    if all(p["id"] == player_id or p.get("left") for p in room["players"]):
        _drop_left_players(room)
        return False
    player["left"] = True
    player["connected"] = False
    room["updatedAt"] = _now_ms()
    return True


def _drop_left_players(room: Dict) -> None:
    for pid in [p["id"] for p in room["players"] if p.get("left")]:
        remove_player(room, pid)


def remove_player(room: Dict, player_id: str) -> None:
    _remember_spymasters(room)  # before they go, so that leaving and joining again changes nothing
    if any(p["id"] == player_id for p in room["players"]):
        # For the admin view, which also counts who played in the last hour and left.
        now = _now_ms()
        left = {pid: at for pid, at in (room.get("_leftAt") or {}).items() if now - at <= LEFT_KEPT_MS}
        room["_leftAt"] = {**left, player_id: now}
    room["players"] = [p for p in room["players"] if p["id"] != player_id]
    for g in room["groups"]:
        g["playerIds"] = [pid for pid in g["playerIds"] if pid != player_id]
    room["groups"] = [g for g in room["groups"] if g["playerIds"]]
    room["starshotResults"] = [r for r in room.get("starshotResults", []) if r["playerId"] != player_id]
    room["voteEntries"] = [e for e in room.get("voteEntries", []) if e["playerId"] != player_id]
    if most_likely.is_most_likely(room):
        most_likely.forget_player(room, player_id)
    if two_thirds.is_two_thirds(room):
        two_thirds.forget_player(room, player_id)
    if tipping_point.is_tipping_point(room):
        tipping_point.forget_player(room, player_id, writing=room["phase"] == Phases.WRITING)
    if room.get("template") == "trivia" and room.get("settings", {}).get("scribeMode"):
        _ensure_trivia_scribes(room)
    if mind_dial.is_mind_dial(room):
        mind_dial.forget_player(room, player_id, writing=room["phase"] == Phases.WRITING)
    if hidden_artist.is_hidden_artist(room):
        if hidden_artist.forget_player(room, player_id, writing=room["phase"] == Phases.WRITING):
            enter_reveal(room)
    if hold_the_clock.is_hold_the_clock(room):
        hold_the_clock.forget_player(room, player_id)
        if room["phase"] == Phases.WRITING and not _short_of_players(room) and hold_the_clock.should_auto_resolve(room):
            enter_reveal(room)
    room["updatedAt"] = _now_ms()


def rename_player(room: Dict, player_id: str, raw_name: str) -> Optional[Dict]:
    clean_name = sanitize_name(raw_name)
    if not clean_name:
        return None
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player:
        return None
    player["name"] = clean_name
    for w in room.get("winners", []):
        if w["id"] == player_id:
            w["name"] = clean_name
    for r in room.get("starshotResults", []):
        if r["playerId"] == player_id:
            r["playerName"] = clean_name
    most_likely.rename_in_result(room, player)
    two_thirds.rename_in_result(room, player)
    tipping_point.rename_in_result(room, player)
    room["updatedAt"] = _now_ms()
    return player


def required_players(room: Dict) -> int:
    """How many players the game needs to start: its own minimum, and two for team play."""
    needed = max(1, int((room.get("gameConfig") or {}).get("minPlayers") or 2))
    if room.get("template") == "trivia" and room.get("settings", {}).get("teamMode"):
        needed = max(2, needed)
    if mind_dial.is_team_mode(room):
        needed = max(4, needed)
    return needed


def _short_of_players(room: Dict) -> bool:
    if room["phase"] in (Phases.LOBBY, Phases.FINISHED) or room.get("isPreview") or room.get("template") == "bubble-pop":
        return False
    return len(room["players"]) < required_players(room)


def _fill_spymasters(room: Dict) -> None:
    """A newcomer is an operative, so a team whose spymaster left needs one of its own again."""
    for team in ("red", "blue"):
        members = [p for p in room["players"] if p.get("team") == team]
        if members and not any(p.get("cnRole") == "spymaster" for p in members):
            members[0]["cnRole"] = "spymaster"


def update_waiting(room: Dict) -> None:
    """Call after players come or go. A game with too few stops, and goes on when enough are back.

    It goes on with the round it stopped in, dealt again, so that nobody is left with a role or a
    card that belonged to somebody who is gone.
    """
    if _short_of_players(room):
        room["waitingForPlayers"] = True
        room["roundEndsAt"] = None
        if hold_the_clock.is_hold_the_clock(room) and room["phase"] == Phases.WRITING:
            hold_the_clock.abort_round(room)
    elif room.pop("waitingForPlayers", False) and room["phase"] not in (Phases.LOBBY, Phases.FINISHED):
        if (
            hold_the_clock.is_hold_the_clock(room)
            and room["phase"] in (Phases.SCORED, Phases.REVEAL)
            and hold_the_clock.is_round_scored(room)
        ):
            return
        room["round"] -= 1
        if room.get("template") == "codenames":
            _fill_spymasters(room)
        start_round(room)


def draw_next_prompt(room: Dict) -> Dict:
    if not room["deck"] or room["deckIndex"] >= len(room["deck"]):
        room["deck"] = build_room_deck(room)
        room["deckIndex"] = 0
    prompt = room["deck"][room["deckIndex"]]
    room["deckIndex"] += 1
    seen = room.setdefault("seenCards", {}).setdefault(room.get("gameId", ""), [])
    if _card_key(prompt) not in seen:
        seen.append(_card_key(prompt))
    room["currentPrompt"] = prompt
    return prompt


BOT_NAMES = ["Bot Maya", "Bot Leo", "Bot Sam", "Bot Zoe"]
BOT_BLANK_WORDS = ["PARTY", "STAR", "SUN", "FIRE", "ICE", "GOLD", "NIGHT", "LOVE"]
BOT_BLUFF_LINES = [
    "My Wi-Fi router at 3am",
    "Leftover pizza for breakfast",
    "A penguin wearing sunglasses",
    "Forgetting why I opened the fridge",
]
BOT_IMPOSTER_CLUES = [
    "CLASSIC",
    "FAMILIAR",
    "POPULAR",
    "EVERYDAY",
    "VIBRANT",
    "COZY",
    "BRIGHT",
    "BOLD",
]


def add_bot_players(room: Dict, count: int = 2, max_players: Optional[int] = None) -> List[Dict]:
    if max_players is None:
        raw_max = room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or 40
        cap = max(2, min(50, int(raw_max)))
    else:
        cap = max(2, int(max_players))
    slots = max(0, cap - len(room["players"]))
    target = min(max(0, int(count or 0)), slots)
    if target <= 0:
        return []

    added = []
    existing_names = {p["name"] for p in room["players"]}
    existing_ids = {p["id"] for p in room["players"]}

    def _next_bot_name() -> str:
        for preset in BOT_NAMES:
            if preset not in existing_names:
                return preset
        num = len(BOT_NAMES) + 1
        while f"Bot {num}" in existing_names:
            num += 1
        return f"Bot {num}"

    while len(added) < target:
        name = _next_bot_name()
        slug = name.lower().replace(" ", "-")
        bot_id = f"bot-{slug}-{random.randint(100, 999)}"
        while bot_id in existing_ids:
            bot_id = f"bot-{slug}-{random.randint(100, 9999)}"
        bot = add_or_reconnect_player(room, bot_id, name)
        bot["isBot"] = True
        existing_names.add(bot["name"])
        existing_ids.add(bot["id"])
        added.append(bot)
    return added


def auto_play_bots_for_phase(room: Dict) -> None:
    """Have simulated bot players automatically submit answers or votes."""
    bots = [p for p in room["players"] if p.get("isBot") and not p.get("eliminated")]
    if not bots:
        return
    template = room.get("template", "blank-slate")
    if room["phase"] == Phases.WRITING:
        if template == "trivia":
            opts = (room.get("currentPrompt") or {}).get("options") or ["A", "B", "C", "D"]
            for bot in bots:
                if not bot.get("locked") and trivia_can_answer(room, bot):
                    submit_answer(room, bot["id"], str(random.randrange(len(opts))))
        elif template == "prompt-vote":
            for i, bot in enumerate(bots):
                if not bot.get("locked"):
                    submit_answer(room, bot["id"], BOT_BLUFF_LINES[i % len(BOT_BLUFF_LINES)])
        elif template == keep_one.TEMPLATE:
            for bot in bots:
                if not bot.get("locked"):
                    submit_answer(room, bot["id"], keep_one.bot_pick(room))
        elif template == two_thirds.TEMPLATE:
            for bot in bots:
                if not bot.get("locked"):
                    submit_answer(room, bot["id"], str(random.randint(10, 70)))
        elif template == most_likely.TEMPLATE:
            for bot in bots:
                if not bot.get("locked"):
                    submit_answer(room, bot["id"], random.choice(room["players"])["id"])
        elif template == "blank-slate":
            for i, bot in enumerate(bots):
                if not bot.get("locked"):
                    word = BOT_BLANK_WORDS[0] if i == 0 else random.choice(BOT_BLANK_WORDS)
                    submit_answer(room, bot["id"], word)
        elif template == "starshot":
            tiers = (room.get("currentPrompt") or {}).get("tiers") or {}
            tier_pool = list(TIER_ORDER)
            weights = [22, 20, 24, 18, 11, 5]
            for i, bot in enumerate(bots):
                if bot.get("locked"):
                    continue
                chosen_tier = random.choices(tier_pool, weights=weights, k=1)[0]
                entries = tiers.get(chosen_tier) or []
                if not entries:
                    for fallback_tier in tier_pool:
                        if tiers.get(fallback_tier):
                            entries = tiers[fallback_tier]
                            break
                if entries:
                    pick = random.choice(entries)
                    ans = pick["name"] if isinstance(pick, dict) else str(pick)
                    submit_answer(room, bot["id"], ans)
        elif template == mind_dial.TEMPLATE:
            for bot in bots:
                if mind_dial.is_clue_giver(room, bot["id"]):
                    mind_dial_give_clue(room, bot["id"], "")
            for bot in bots:
                if not bot.get("locked"):
                    submit_answer(room, bot["id"], str(random.randint(0, 100)))
        elif template == cube_count.TEMPLATE:
            for bot in bots:
                if not bot["locked"]:
                    total = room["currentPrompt"]["exactTotal"]
                    guess = max(1, min(cube_count.MAX_COUNT, total + random.randint(-2, 2)))
                    submit_answer(room, bot["id"], str(guess))
        elif template == hidden_artist.TEMPLATE:
            hidden_artist.bot_step(room)
        elif template == hold_the_clock.TEMPLATE:
            now_ms = _now_ms()
            for bot in bots:
                bid_ms = random.randint(800, 3500)
                ok, _err = hold_the_clock.start_hold(room, bot["id"], now_ms=now_ms - bid_ms)
                if ok:
                    hold_the_clock.end_hold(room, bot["id"], now_ms=now_ms)
        elif template == tipping_point.TEMPLATE:
            for bot in bots:
                if not bot.get("locked"):
                    submit_answer(
                        room,
                        bot["id"],
                        {
                            "platform": random.choice(tipping_point.PLATFORM_IDS),
                            "weight": random.choice(tipping_point.WEIGHTS),
                        },
                    )
        elif template == "imposter":
            imp = room.get("imposter") or {}
            waiting_ids = _imposter_waiting_ids(imp)
            if imp.get("subPhase") == "clues":
                clues = imp.get("clues") or {}
                secret_norm = str(imp.get("secretWord") or "").strip().lower()
                for i, bot in enumerate(bots):
                    if bot["id"] in waiting_ids or bot["id"] in clues:
                        continue
                    word = BOT_IMPOSTER_CLUES[i % len(BOT_IMPOSTER_CLUES)]
                    if word.lower() == secret_norm:
                        word = BOT_IMPOSTER_CLUES[(i + 1) % len(BOT_IMPOSTER_CLUES)]
                    imposter_submit_clue(room, bot["id"], word)
    elif room["phase"] == Phases.VOTING and template == "prompt-vote":
        entries = room.get("voteEntries") or []
        for bot in bots:
            if bot.get("vote"):
                continue
            choices = [e for e in entries if e["playerId"] != bot["id"]]
            if choices:
                submit_vote(room, bot["id"], random.choice(choices)["id"])
    elif room["phase"] == Phases.VOTING and template == keep_one.TEMPLATE:
        for bot in bots:
            cards = keep_one.cards_of(bot)
            if cards and not bot.get("vote"):
                submit_vote(room, bot["id"], str(random.choice(cards)))
    elif room["phase"] == Phases.VOTING and template == "imposter":
        imp = room.get("imposter") or {}
        if imp.get("subPhase") == "voting":
            waiting_ids = _imposter_waiting_ids(imp)
            all_ids = [p["id"] for p in room["players"] if p["id"] not in waiting_ids]
            for bot in bots:
                if room["phase"] != Phases.VOTING or imp.get("subPhase") != "voting":
                    break
                if bot["id"] in waiting_ids or bot["id"] in (imp.get("votes") or {}):
                    continue
                targets = [pid for pid in all_ids if pid != bot["id"]]
                if targets:
                    imposter_cast_vote(room, bot["id"], random.choice(targets))


def _start_round_timer(room: Dict) -> None:
    timer = room["settings"]["timerSeconds"]
    room["roundEndsAt"] = (_now_ms() + timer * 1000) if timer > 0 else None


def start_round(room: Dict) -> None:
    _drop_left_players(room)
    room["round"] += 1
    room["phase"] = Phases.WRITING
    room["groups"] = []
    room["starshotResults"] = []
    room["starshotLiveCache"] = {}
    room["starshotInFlight"] = set()
    room["voteEntries"] = []
    template = room.get("template", "blank-slate")
    if template == "bubble-pop":
        room["deck"] = _build_deck_for_game(room.get("gameConfig"))
        room["deckIndex"] = 0
        for p in room["players"]:
            p["score"] = 0
            p["answer"] = ""
            p["vote"] = ""
            p["locked"] = False
            p["lastDelta"] = 0
            p["lives"] = 3
            p["eliminated"] = False
            p["popped"] = 0
            p["streak"] = 0
            p["maxStreak"] = 0
            p["wordIdx"] = 0
        room["currentPrompt"] = room["deck"][0] if room["deck"] else {"word": "JUMP", "text": "JUMP"}
        room["roundEndsAt"] = None
        room["updatedAt"] = _now_ms()
        return

    if template == "codenames":
        init_codenames_board(room)
        room["roundEndsAt"] = None
        room["winners"] = []
        room["updatedAt"] = _now_ms()
        return

    if template == "imposter":
        init_imposter_round(room)
        return

    if template == tipping_point.TEMPLATE:
        tipping_point.begin_round(room)
        _start_round_timer(room)
        room["lastRoundEndsAt"] = None
        room["updatedAt"] = _now_ms()
        return

    if template == keep_one.TEMPLATE:
        room["keepOne"] = keep_one.new_state(len(room["players"]))
        for p in room["players"]:
            p["answer"] = ""
            p["vote"] = ""
            p["locked"] = False
            p["lastDelta"] = 0
        room["currentPrompt"] = None
        _start_round_timer(room)
        room["updatedAt"] = _now_ms()
        return

    if template == most_likely.TEMPLATE:
        room["mostLikely"] = {**(room.get("mostLikely") or most_likely.new_state()), "result": None}
    if template == hold_the_clock.TEMPLATE:
        for p in room["players"]:
            p["answer"] = ""
            p["vote"] = ""
            p["locked"] = False
            p["lastDelta"] = 0
            p["lastSpeedBonus"] = False
            p["lastStreakBonus"] = False
            p["answeredAtMs"] = 0
        room["currentPrompt"] = None
        room["activeTurnTeam"] = ""
        room["lightningActiveTeams"] = []
        room["lightningTurnStats"] = None
        room["lightningLog"] = []
        _start_round_timer(room)
        room["lastRoundEndsAt"] = None
        hold_the_clock.begin_round(room)
        room["updatedAt"] = _now_ms()
        return
    if template == two_thirds.TEMPLATE:
        room["twoThirds"] = {**(room.get("twoThirds") or two_thirds.new_state()), "result": None}
    for p in room["players"]:
        p["answer"] = ""
        p["vote"] = ""
        p["locked"] = False
        p["lastDelta"] = 0
        p["lastSpeedBonus"] = False
        p["lastStreakBonus"] = False
        p["answeredAtMs"] = 0
    if template == cube_count.TEMPLATE:
        room["currentPrompt"] = cube_count.make_puzzle(room["round"])
    else:
        draw_next_prompt(room)
    if template == "trivia" and (
        room.get("settings", {}).get("alternatingTurns") or room.get("settings", {}).get("lightningMode")
    ):
        teams = get_trivia_teams(room)
        if room.get("settings", {}).get("lightningMode"):
            if room["round"] == 1 or not room.get("lightningActiveTeams"):
                room["lightningActiveTeams"] = [
                    t for t in teams if any(p.get("team") == t for p in room["players"])
                ] or teams
            active_teams = room["lightningActiveTeams"]
        else:
            room["lightningActiveTeams"] = []
            active_teams = [t for t in teams if any(p.get("team") == t for p in room["players"])] or teams
        room["activeTurnTeam"] = active_teams[(room["round"] - 1) % len(active_teams)]
        if room.get("settings", {}).get("lightningMode"):
            room["lightningTurnStats"] = {
                "team": room["activeTurnTeam"],
                "answered": 0,
                "correct": 0,
                "points": 0,
                "streak": 0,
            }
            room["lightningLog"] = []
        else:
            room["lightningTurnStats"] = None
            room["lightningLog"] = []
    else:
        room["activeTurnTeam"] = ""
        room["lightningActiveTeams"] = []
        room["lightningTurnStats"] = None
        room["lightningLog"] = []
    if template == "trivia" and room.get("settings", {}).get("scribeMode"):
        _ensure_trivia_scribes(room)
    _start_round_timer(room)
    room["lastRoundEndsAt"] = None
    if template == mind_dial.TEMPLATE:
        mind_dial.begin_round(room)
    if template == hidden_artist.TEMPLATE:
        hidden_artist.begin_round(room)
    room["updatedAt"] = _now_ms()


def _bubble_word_for_idx(room: Dict, idx: int) -> str:
    deck = room.get("deck") or []
    if not deck:
        return "BUBBLE"
    item = deck[idx % len(deck)]
    return str(item.get("word") or item.get("text") or "BUBBLE").upper()


def bubble_duration_for_popped(room: Dict, popped: int, word: str) -> float:
    base = float(room["settings"].get("timerSeconds") or 8)
    speedup = min(4.2, (popped // 3) * 0.55)
    return max(3.4, base - speedup) + len(word) * 0.22


def _check_bubble_game_over(room: Dict) -> bool:
    alive = [p for p in room["players"] if not p.get("eliminated")]
    total = len(room["players"])
    if (total >= 2 and len(alive) <= 1) or (total == 1 and len(alive) == 0):
        # Winner is the last stick standing (or highest score if tied/all eliminated)
        if len(alive) == 1:
            w = alive[0]
            room["winners"] = [{"id": w["id"], "name": w["name"], "color": w["color"], "score": w["score"]}]
        else:
            top = max((p["score"] for p in room["players"]), default=0)
            room["winners"] = [
                {"id": p["id"], "name": p["name"], "color": p["color"], "score": p["score"]}
                for p in room["players"]
                if p["score"] == top
            ]
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    return False


def bubble_pop(room: Dict, player_id: str, bonus: int = 0) -> bool:
    if room.get("template") != "bubble-pop" or room["phase"] != Phases.WRITING:
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player or player.get("eliminated"):
        return False
    player["popped"] = player.get("popped", 0) + 1
    player["streak"] = player.get("streak", 0) + 1
    player["maxStreak"] = max(player.get("maxStreak", 0), player["streak"])
    mult = 2 if player["streak"] >= 5 else 1
    pts = (10 + max(0, min(5, int(bonus)))) * mult
    player["score"] += pts
    player["lastDelta"] = pts
    player["wordIdx"] = player.get("wordIdx", 0) + 1
    word_limit = int(room["settings"].get("targetScore") or 25)
    if player["popped"] >= word_limit:
        room["winners"] = [
            {"id": player["id"], "name": player["name"], "color": player["color"], "score": player["score"]}
        ]
        room["phase"] = Phases.FINISHED
    room["updatedAt"] = _now_ms()
    return True


def bubble_burst(room: Dict, player_id: str) -> bool:
    if room.get("template") != "bubble-pop" or room["phase"] != Phases.WRITING:
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player or player.get("eliminated"):
        return False
    player["lives"] = max(0, player.get("lives", 3) - 1)
    player["streak"] = 0
    player["lastDelta"] = 0
    player["wordIdx"] = player.get("wordIdx", 0) + 1
    if player["lives"] <= 0:
        player["eliminated"] = True
    room["updatedAt"] = _now_ms()
    _check_bubble_game_over(room)
    return True


def skip_prompt(room: Dict) -> bool:
    if room["phase"] != Phases.WRITING:
        return False
    if hidden_artist.is_hidden_artist(room):
        return hidden_artist.skip_word(room)
    if hold_the_clock.is_hold_the_clock(room) or tipping_point.is_tipping_point(room):
        return False
    draw_next_prompt(room)
    for p in room["players"]:
        p["answer"] = ""
        p["vote"] = ""
        p["locked"] = False
    _start_round_timer(room)
    if mind_dial.is_mind_dial(room):
        mind_dial.restart_with_new_card(room)
    room["updatedAt"] = _now_ms()
    return True


def submit_answer(room: Dict, player_id: str, raw_answer: str) -> bool:
    if room["phase"] != Phases.WRITING:
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player:
        return False
    if not trivia_can_answer(room, player):
        return False
    if two_thirds.is_two_thirds(room):
        if not two_thirds.submit_guess(player, raw_answer):
            return False
        room["updatedAt"] = _now_ms()
        return True
    if keep_one.is_keep_one(room):
        if not keep_one.pick_two(room, player, raw_answer):
            return False
        room["updatedAt"] = _now_ms()
        return True
    if most_likely.is_most_likely(room):
        if not most_likely.cast_vote(room, player, raw_answer):
            return False
        room["updatedAt"] = _now_ms()
        return True
    if mind_dial.is_mind_dial(room):
        if not mind_dial.set_dial(room, player, raw_answer, lock=True):
            return False
        room["updatedAt"] = _now_ms()
        return True
    if cube_count.TEMPLATE == room.get("template"):
        guess = cube_count.parse_guess(raw_answer)
        if guess is None or player["locked"]:
            return False
        player["answer"] = str(guess)
        player["locked"] = True
        now = _now_ms()
        previous = max((p.get("answeredAtMs", 0) for p in room["players"]), default=0)
        player["answeredAtMs"] = max(now, previous + 1)
        room["updatedAt"] = now
        return True
    if hidden_artist.is_hidden_artist(room):
        ok, _outcome, _pub = hidden_artist.submit_guess(room, player, raw_answer)
        return ok
    if hold_the_clock.is_hold_the_clock(room):
        return False
    if tipping_point.is_tipping_point(room):
        if not tipping_point.submit_load(room, player, raw_answer):
            return False
        room["updatedAt"] = _now_ms()
        return True
    max_len = 90 if room.get("template") == "prompt-vote" else (48 if room.get("template") == "starshot" else 32)
    cleaned = sanitize_display_answer(raw_answer, max_len=max_len)
    if not cleaned:
        return False

    # Lightning rapid-fire mode: immediately score, keep timer running, advance to next question!
    if room.get("template") == "trivia" and room.get("settings", {}).get("lightningMode"):
        ends_at = room.get("roundEndsAt")
        if ends_at and _now_ms() > ends_at:
            return False
        prompt = room.get("currentPrompt") or {}
        correct_idx = int(prompt.get("answerIndex", 0))
        is_correct = str(cleaned) == str(correct_idx)
        settings = room.get("settings", {})
        pts_correct = int(settings.get("pointsCorrect", 2))
        use_streak = bool(settings.get("streakBonus"))
        stats = room.get("lightningTurnStats") or {
            "team": room.get("activeTurnTeam") or player.get("team", "red"),
            "answered": 0,
            "correct": 0,
            "points": 0,
            "streak": 0,
        }
        stats["answered"] += 1
        earned = 0
        got_streak = False
        if is_correct:
            stats["correct"] += 1
            stats["streak"] += 1
            player["streak"] = int(player.get("streak", 0)) + 1
            player["maxStreak"] = max(int(player.get("maxStreak", 0)), player["streak"])
            earned = pts_correct
            if use_streak and player["streak"] >= 3:
                earned += 1
                got_streak = True
            player["score"] += earned
            player["lastDelta"] = earned
            player["lastStreakBonus"] = got_streak
            stats["points"] += earned
        else:
            stats["streak"] = 0
            player["streak"] = 0
            player["lastDelta"] = 0
            player["lastStreakBonus"] = False
        room["lightningTurnStats"] = stats
        options = prompt.get("options") or []
        right_label = options[correct_idx] if 0 <= correct_idx < len(options) else ""
        log = list(room.get("lightningLog") or [])
        log.insert(0, {
            "text": str(prompt.get("text") or ""),
            "correct": is_correct,
            "rightAnswer": right_label,
            "points": earned,
            "by": player["name"],
            "streakBonus": got_streak,
        })
        room["lightningLog"] = log[:6]
        player["answer"] = ""
        player["locked"] = False
        player["answeredAtMs"] = _now_ms()
        draw_next_prompt(room)
        room["updatedAt"] = _now_ms()
        return True
    player["answer"] = cleaned
    player["locked"] = True
    player["answeredAtMs"] = _now_ms()
    room["updatedAt"] = _now_ms()
    return True


def unlock_answer(room: Dict, player_id: str) -> bool:
    if room["phase"] != Phases.WRITING:
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if (not player or room.get("template") == cube_count.TEMPLATE
            or mind_dial.is_mind_dial(room) or hidden_artist.is_hidden_artist(room)
            or hold_the_clock.is_hold_the_clock(room)):
        return False
    if tipping_point.is_tipping_point(room):
        tipping_point.forget_player(room, player_id, writing=True)
    player["locked"] = False
    room["updatedAt"] = _now_ms()
    return True


def all_active_players_locked(room: Dict) -> bool:
    if room.get("template") == hidden_artist.TEMPLATE:
        return hidden_artist.all_guessers_solved(room)
    if room.get("template") == hold_the_clock.TEMPLATE:
        return False
    if room.get("template") == "trivia" and room.get("settings", {}).get("lightningMode"):
        # Lightning turns end when the countdown timer expires (or host clicks End Turn).
        return False
    connected = [p for p in room["players"] if p.get("connected", True)]
    if room.get("template") == "trivia" and (
        room.get("settings", {}).get("scribeMode") or room.get("settings", {}).get("alternatingTurns")
    ):
        eligible = [p for p in connected if trivia_can_answer(room, p)]
        return bool(eligible) and all(p["locked"] for p in eligible)
    # One player finishes the round alone only in a game made for one.
    if len(connected) < min(2, required_players(room)):
        return False
    return all(p["locked"] for p in connected)


def enter_voting(room: Dict) -> None:
    entries = []
    for p in room["players"]:
        ans = (p.get("answer") or "").strip()
        if not ans:
            continue
        entries.append({"id": f"v-{secrets.token_hex(4)}", "playerId": p["id"], "text": ans, "votes": []})
    random.shuffle(entries)
    room["voteEntries"] = entries
    for p in room["players"]:
        p["vote"] = ""
    room["phase"] = Phases.VOTING if len(entries) >= 2 else Phases.REVEAL
    timer = min(30, room["settings"]["timerSeconds"]) if room["settings"]["timerSeconds"] > 0 else 0
    room["roundEndsAt"] = (_now_ms() + timer * 1000) if timer > 0 else None
    room["updatedAt"] = _now_ms()


def submit_vote(room: Dict, voter_id: str, entry_id: str) -> bool:
    if room["phase"] != Phases.VOTING:
        return False
    voter = next((p for p in room["players"] if p["id"] == voter_id), None)
    if keep_one.is_keep_one(room):
        if not voter or not keep_one.keep(room, voter, entry_id):
            return False
        room["updatedAt"] = _now_ms()
        return True
    entry = next((e for e in room.get("voteEntries", []) if e["id"] == entry_id), None)
    if not voter or not entry or entry["playerId"] == voter_id:
        return False
    for e in room["voteEntries"]:
        e["votes"] = [v for v in e["votes"] if v != voter_id]
    entry["votes"].append(voter_id)
    voter["vote"] = entry_id
    room["updatedAt"] = _now_ms()
    return True


def all_voters_done(room: Dict) -> bool:
    if keep_one.is_keep_one(room):
        return keep_one.all_kept(room)
    connected = [p for p in room["players"] if p.get("connected", True)]
    if len(connected) < 2:
        return False
    return all(bool(p.get("vote")) for p in connected)


def enter_reveal(room: Dict) -> None:
    template = room.get("template", "blank-slate")
    if template == cube_count.TEMPLATE:
        cube_count.score_round(room)
        room["roundEndsAt"] = None
        room["phase"] = Phases.REVEAL if room["round"] >= cube_count.ROUNDS else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    if template == mind_dial.TEMPLATE:
        if room["mindDial"]["step"] != mind_dial.STEP_DIAL:
            return  # No clue yet, so there is nothing to show.
        mind_dial.score_round(room)
        room["roundEndsAt"] = None
        # The points are already on this screen. Only the last round waits in REVEAL, so that
        # everybody sees it before the final scores.
        room["phase"] = Phases.REVEAL if mind_dial.is_last_round(room) else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    if template == hidden_artist.TEMPLATE:
        if not hidden_artist.finish_round(room):
            return
        room["phase"] = Phases.REVEAL if hidden_artist.is_last_round(room) else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    if template == hold_the_clock.TEMPLATE:
        if room["phase"] != Phases.WRITING:
            return
        hold_the_clock.score_round(room)
        room["lastRoundEndsAt"] = room.get("roundEndsAt")
        room["roundEndsAt"] = None
        room["phase"] = Phases.REVEAL if hold_the_clock.is_last_round(room) else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    if template == tipping_point.TEMPLATE:
        tipping_point.score_round(room)
        room["roundEndsAt"] = None
        room["phase"] = Phases.REVEAL if tipping_point.is_last_round(room) else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    room["lastRoundEndsAt"] = room.get("roundEndsAt")
    room["roundEndsAt"] = None
    if template == "imposter":
        imp = room.get("imposter")
        if imp and imp.get("subPhase") == "clues":
            imposter_start_voting(room, room["hostId"])
        return
    if template == "trivia" and room.get("settings", {}).get("lightningMode"):
        # Lightning turns are already scored question-by-question.
        # Every active team gets an equal number of turns (roundsPerTeam, 1..5); highest team score wins!
        teams = room.get("lightningActiveTeams") or [
            t for t in get_trivia_teams(room) if any(p.get("team") == t for p in room["players"])
        ] or get_trivia_teams(room)
        rounds_per_team = max(1, min(5, int(room.get("settings", {}).get("roundsPerTeam", 2) or 2)))
        total_turns = max(1, len(teams) * rounds_per_team)
        if room["round"] >= total_turns:
            team_totals = {t: sum(p["score"] for p in room["players"] if p.get("team") == t) for t in teams}
            highest = max(team_totals.values(), default=0)
            winning_teams = [t for t, sc in team_totals.items() if sc == highest]
            room["winningTeams"] = winning_teams
            room["winners"] = [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "color": p["color"],
                    "team": p.get("team", ""),
                    "score": team_totals[p["team"]],
                }
                for p in room["players"]
                if p.get("team") in winning_teams
            ]
            room["phase"] = Phases.FINISHED
        else:
            room["phase"] = Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    if template == keep_one.TEMPLATE:
        if room["phase"] != Phases.WRITING:
            return
        if keep_one.start_keeping(room):
            room["phase"] = Phases.VOTING
            timer = room["settings"]["timerSeconds"]
            room["roundEndsAt"] = (_now_ms() + min(keep_one.KEEP_SECONDS, timer) * 1000) if timer > 0 else None
        else:
            keep_one.score_round(room)
            room["phase"] = Phases.REVEAL if keep_one.is_last_round(room) else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    if template == "prompt-vote" and room["phase"] == Phases.WRITING:
        enter_voting(room)
        return
    if template == two_thirds.TEMPLATE:
        two_thirds.score_round(room)
        # The result screen shows the standings. Only the last round waits in REVEAL.
        room["phase"] = Phases.REVEAL if two_thirds.is_last_round(room) else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return
    if template == most_likely.TEMPLATE:
        # The points are private, so there is no scoreboard to show between rounds. Only the last
        # round waits in REVEAL, so that everybody sees its votes before the titles.
        most_likely.count_votes(room)
        room["phase"] = Phases.REVEAL if most_likely.is_last_round(room) else Phases.SCORED
        room["updatedAt"] = _now_ms()
        return

    room["phase"] = Phases.REVEAL
    if template == "blank-slate":
        room["groups"] = build_initial_groups(room["players"], prompt=room.get("currentPrompt"))
    elif template == "starshot":
        prompt = room.get("currentPrompt") or {}
        prompt_id = str(prompt.get("id") or "")
        live_cache = room.get("starshotLiveCache") or {}
        raw_results = []
        for p in room["players"]:
            raw_ans = str(p.get("answer") or "").strip()
            ev = match_starshot_answer(prompt, raw_ans)
            validating = False
            live_verified = False
            val_reason = ""
            val_source = "bank" if ev["matched"] else ""

            if not ev["matched"] and raw_ans and room.get("settings", {}).get("liveValidation", True):
                norm_key = normalize_starshot_text(raw_ans)
                verdict = live_cache.get((p["id"], norm_key))
                if verdict is None:
                    cached = verified_cache.get(prompt_id, raw_ans)
                    if cached is not None:
                        tid = cached["tier"] if cached.get("valid") and cached["tier"] in STARSHOT_TIERS else "scrubbed"
                        meta = STARSHOT_TIERS[tid]
                        verdict = {
                            "status": "verified" if cached.get("valid") else "rejected",
                            "valid": bool(cached.get("valid")),
                            "canonical": cached.get("canonical", "") if cached.get("valid") else "",
                            "rawAnswer": raw_ans,
                            "spellCorrected": bool(cached.get("spellCorrected")) if cached.get("valid") else False,
                            "tier": tid,
                            "tierLabel": meta["label"],
                            "points": meta["points"],
                            "altitude": meta["altitude"],
                            "zone": meta["zone"],
                            "reason": cached.get("reason", ""),
                            "source": "cache",
                        }
                if verdict is not None:
                    ev = {
                        "matched": bool(verdict.get("valid")),
                        "canonical": verdict.get("canonical", ""),
                        "rawAnswer": raw_ans,
                        "spellCorrected": bool(verdict.get("spellCorrected")),
                        "tier": verdict.get("tier", "scrubbed"),
                        "tierLabel": verdict.get("tierLabel", STARSHOT_TIERS["scrubbed"]["label"]),
                        "points": int(verdict.get("points", 0)),
                        "altitude": int(verdict.get("altitude", 0)),
                        "zone": verdict.get("zone", STARSHOT_TIERS["scrubbed"]["zone"]),
                    }
                    live_verified = verdict.get("status") == "verified"
                    val_reason = str(verdict.get("reason") or "")
                    val_source = str(verdict.get("source") or "live")
                elif len(norm_key) >= 2:
                    validating = True
                    val_reason = "Verifying accuracy in real time…"
                    val_source = "pending"

            raw_results.append(
                {
                    "playerId": p["id"],
                    "playerName": p["name"],
                    "playerColor": p["color"],
                    "rawAnswer": ev["rawAnswer"],
                    "canonical": ev["canonical"],
                    "matched": ev["matched"],
                    "spellCorrected": ev["spellCorrected"],
                    "tier": ev["tier"],
                    "tierLabel": ev["tierLabel"],
                    "points": ev["points"],
                    "altitude": ev["altitude"],
                    "zone": ev["zone"],
                    "sharedCount": 1,
                    "overridden": False,
                    "validating": validating,
                    "liveVerified": live_verified,
                    "validationReason": val_reason,
                    "validationSource": val_source,
                }
            )
        _recompute_starshot_rankings(room, raw_results)
        room["groups"] = []
    elif template == "trivia":
        prompt = room.get("currentPrompt") or {}
        correct_idx = int(prompt.get("answerIndex", 0))
        pts_correct = int(room.get("settings", {}).get("pointsCorrect", 2))
        options = prompt.get("options") or []
        grouped: List[Dict] = []
        for idx, opt in enumerate(options):
            pids = [p["id"] for p in room["players"] if str(p.get("answer")) == str(idx)]
            grouped.append(
                {
                    "id": f"opt-{idx}",
                    "label": opt,
                    "isCorrect": idx == correct_idx,
                    "points": pts_correct if idx == correct_idx else 0,
                    "playerIds": pids,
                }
            )
        room["groups"] = grouped
    room["updatedAt"] = _now_ms()


def merge_groups(room: Dict, source_id: str, target_id: str) -> bool:
    if room["phase"] != Phases.REVEAL or room.get("template") != "blank-slate" or source_id == target_id:
        return False
    source = next((g for g in room["groups"] if g["id"] == source_id), None)
    target = next((g for g in room["groups"] if g["id"] == target_id), None)
    if not source or not target:
        return False
    target_corr = target.setdefault("corrections", {})
    source_corr = source.get("corrections") or {}
    target_norm = normalize_answer(target.get("label", ""))
    for pid in source["playerIds"]:
        if pid not in target["playerIds"]:
            target["playerIds"].append(pid)
        if pid in source_corr:
            target_corr[pid] = source_corr[pid]
        else:
            p = next((pl for pl in room["players"] if pl["id"] == pid), None)
            raw = (p.get("answer") or "").strip() if p else ""
            if raw and normalize_answer(raw) != target_norm:
                target_corr[pid] = raw
    if source.get("spellFixed"):
        target["spellFixed"] = True
    room["groups"] = sort_groups([g for g in room["groups"] if g["id"] != source_id])
    room["updatedAt"] = _now_ms()
    return True


def split_player_from_group(room: Dict, group_id: str, player_id: str) -> bool:
    if room["phase"] != Phases.REVEAL or room.get("template") != "blank-slate":
        return False
    group = next((g for g in room["groups"] if g["id"] == group_id), None)
    if not group or len(group["playerIds"]) <= 1 or player_id not in group["playerIds"]:
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    group["playerIds"] = [pid for pid in group["playerIds"] if pid != player_id]
    if isinstance(group.get("corrections"), dict):
        group["corrections"].pop(player_id, None)
        if not group["corrections"]:
            group["spellFixed"] = False
    new_id = f"g-{_now_ms()}-{random.randint(100, 999)}"
    label = (player.get("answer") if player else "ANSWER") or "ANSWER"
    room["groups"].append(
        {
            "id": new_id,
            "label": label.strip().upper(),
            "key": normalize_answer(label),
            "playerIds": [player_id],
            "corrections": {},
            "spellFixed": False,
        }
    )
    room["groups"] = sort_groups(room["groups"])
    room["updatedAt"] = _now_ms()
    return True


def _recompute_starshot_rankings(room: Dict, results: List[Dict]) -> None:
    """Recompute shared-answer counts and sort farthest-first."""
    canon_counts: Dict[str, int] = {}
    for item in results:
        if item.get("matched") and item.get("canonical"):
            ck = normalize_starshot_text(item["canonical"])
            canon_counts[ck] = canon_counts.get(ck, 0) + 1
    for item in results:
        if item.get("matched") and item.get("canonical"):
            ck = normalize_starshot_text(item["canonical"])
            item["sharedCount"] = canon_counts.get(ck, 1)
        else:
            item["sharedCount"] = 1
    results.sort(key=lambda r: (bool(r.get("validating")), -int(r.get("points", 0)), -int(r.get("altitude", 0)), r["playerName"].lower()))
    room["starshotResults"] = results


def starshot_needs_live_validation(room: Dict, player_id: str, force: bool = False) -> Optional[Dict]:
    """Return {round, prompt, playerId, rawAnswer, key} if player's answer needs real-time validation."""
    if room.get("template") != "starshot":
        return None
    if not force and not room.get("settings", {}).get("liveValidation", True):
        return None
    prompt = room.get("currentPrompt")
    if not prompt:
        return None
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player:
        return None
    raw_ans = str(player.get("answer") or "").strip()
    norm = normalize_starshot_text(raw_ans)
    if len(norm) < 2:
        return None
    if match_starshot_answer(prompt, raw_ans)["matched"]:
        return None
    live_cache = room.setdefault("starshotLiveCache", {})
    if (player_id, norm) in live_cache:
        return None
    if verified_cache.get(str(prompt.get("id") or ""), raw_ans) is not None:
        return None
    key = (room["round"], player_id, norm)
    in_flight = room.setdefault("starshotInFlight", set())
    if key in in_flight:
        return None
    in_flight.add(key)
    return {
        "round": room["round"],
        "prompt": prompt,
        "playerId": player_id,
        "rawAnswer": raw_ans,
        "norm": norm,
        "key": key,
    }


def apply_starshot_live_verdict(
    room: Dict, round_num: int, prompt_id: str, player_id: str, raw_answer: str, verdict: Dict
) -> bool:
    """Apply a completed real-time validation verdict to the room; returns True if an active REVEAL updated."""
    norm = normalize_starshot_text(raw_answer)
    in_flight = room.get("starshotInFlight")
    if isinstance(in_flight, set):
        in_flight.discard((round_num, player_id, norm))

    if room.get("template") != "starshot" or room.get("round") != round_num:
        return False
    cur_pid = str((room.get("currentPrompt") or {}).get("id") or "")
    if cur_pid != str(prompt_id or ""):
        return False

    room.setdefault("starshotLiveCache", {})[(player_id, norm)] = verdict

    if room.get("phase") != Phases.REVEAL:
        return False

    results = room.get("starshotResults") or []
    entry = next((r for r in results if r["playerId"] == player_id), None)
    if not entry or entry.get("overridden"):
        return False

    if normalize_starshot_text(entry.get("rawAnswer") or "") != norm:
        return False

    entry["validating"] = False
    entry["matched"] = bool(verdict.get("valid"))
    entry["canonical"] = verdict.get("canonical", "") if entry["matched"] else ""
    entry["spellCorrected"] = bool(verdict.get("spellCorrected")) if entry["matched"] else False
    entry["tier"] = verdict.get("tier", "scrubbed") if entry["matched"] else "scrubbed"
    entry["tierLabel"] = verdict.get("tierLabel", STARSHOT_TIERS["scrubbed"]["label"])
    entry["points"] = int(verdict.get("points", 0)) if entry["matched"] else 0
    entry["altitude"] = int(verdict.get("altitude", 0)) if entry["matched"] else 0
    entry["zone"] = verdict.get("zone", STARSHOT_TIERS["scrubbed"]["zone"])
    entry["liveVerified"] = verdict.get("status") == "verified"
    entry["validationReason"] = str(verdict.get("reason") or "")
    entry["validationSource"] = str(verdict.get("source") or "live")

    _recompute_starshot_rankings(room, results)
    room["updatedAt"] = _now_ms()
    return True


def starshot_override_tier(room: Dict, player_id: str, tier_id: str) -> bool:
    """Allow the Host during Reveal to accept an unlisted niche answer or adjust a player's altitude tier."""
    if room["phase"] != Phases.REVEAL or room.get("template") != "starshot":
        return False
    clean_tier = str(tier_id or "").strip().lower()
    if clean_tier not in STARSHOT_TIERS:
        return False
    results = room.get("starshotResults") or []
    entry = next((r for r in results if r["playerId"] == player_id), None)
    if not entry:
        return False
    meta = STARSHOT_TIERS[clean_tier]
    entry["tier"] = clean_tier
    entry["tierLabel"] = meta["label"]
    entry["points"] = meta["points"]
    entry["altitude"] = meta["altitude"]
    entry["zone"] = meta["zone"]
    entry["matched"] = clean_tier != "scrubbed"
    entry["overridden"] = True
    entry["validating"] = False
    entry["validationReason"] = "Approved by Host Judge" if entry["matched"] else "Marked scrubbed by Host Judge"
    if entry["matched"] and not entry["canonical"]:
        entry["canonical"] = entry["rawAnswer"] or "Accepted"
    elif not entry["matched"]:
        entry["canonical"] = ""
    _recompute_starshot_rankings(room, results)
    room["updatedAt"] = _now_ms()
    return True


def finalize_round_scores(room: Dict) -> bool:
    if room["phase"] not in (Phases.REVEAL, Phases.VOTING):
        return False
    template = room.get("template", "blank-slate")
    if template == "imposter":
        imp = room.get("imposter")
        if imp and imp.get("subPhase") == "voting":
            _imposter_tally_votes(room)
            return True
        return False
    if template == two_thirds.TEMPLATE:
        room["winners"] = two_thirds.pick_winners(room)
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    if template == keep_one.TEMPLATE:
        if room["phase"] == Phases.VOTING:
            keep_one.score_round(room)
            room["roundEndsAt"] = None
            room["phase"] = Phases.REVEAL if keep_one.is_last_round(room) else Phases.SCORED
        else:
            room["winners"] = keep_one.pick_winners(room)
            room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    if template == most_likely.TEMPLATE:
        room["winners"] = most_likely.pick_winners(room)
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    if template == mind_dial.TEMPLATE:
        room["winners"] = mind_dial.pick_winners(room)
        room["winningTeams"] = mind_dial.winning_teams(room)
        room["activeTurnTeam"] = ""
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    if template == cube_count.TEMPLATE:
        if room["round"] != cube_count.ROUNDS:
            return False
        highest = max((p["score"] for p in room["players"]), default=0)
        room["winners"] = [
            {key: p[key] for key in ("id", "name", "color", "score")}
            for p in room["players"] if p["score"] == highest
        ]
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    if template == hidden_artist.TEMPLATE:
        room["winners"] = hidden_artist.pick_winners(room)
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    if template == hold_the_clock.TEMPLATE:
        room["winners"] = hold_the_clock.pick_winners(room)
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    if template == tipping_point.TEMPLATE:
        room["winners"] = tipping_point.pick_winners(room)
        room["phase"] = Phases.FINISHED
        room["updatedAt"] = _now_ms()
        return True
    for p in room["players"]:
        p["lastDelta"] = 0
        p["lastSpeedBonus"] = False
        p["lastStreakBonus"] = False

    if template == "blank-slate":
        points = _blank_slate_group_points(room)
        for g in room["groups"]:
            pts = points[g["id"]]
            for pid in g["playerIds"]:
                player = next((p for p in room["players"] if p["id"] == pid), None)
                if player:
                    player["score"] += pts
                    player["lastDelta"] = pts
    elif template == "trivia":
        settings = room.get("settings", {})
        pts_correct = int(settings.get("pointsCorrect", 2))
        use_speed = bool(settings.get("speedBonus"))
        use_streak = bool(settings.get("streakBonus"))
        alt_turns = bool(settings.get("alternatingTurns"))
        active_team = room.get("activeTurnTeam", "")
        round_ends_at = room.get("roundEndsAt") or room.get("lastRoundEndsAt")
        timer_ms = int(settings.get("timerSeconds", 0)) * 1000
        correct_ids = set()
        for g in room["groups"]:
            if g.get("isCorrect"):
                correct_ids.update(g["playerIds"])
        for player in room["players"]:
            if alt_turns and active_team and player.get("team") != active_team:
                continue
            if settings.get("scribeMode") and player.get("teamRole") != "scribe":
                continue
            if player["id"] in correct_ids:
                player["streak"] = int(player.get("streak", 0)) + 1
                player["maxStreak"] = max(int(player.get("maxStreak", 0)), player["streak"])
                bonus = 0
                got_speed = False
                got_streak = False
                if use_speed and round_ends_at and timer_ms > 0:
                    ans_ms = int(player.get("answeredAtMs") or round_ends_at)
                    if (round_ends_at - ans_ms) >= (timer_ms * 0.5):
                        bonus += 1
                        got_speed = True
                if use_streak and player["streak"] >= 3:
                    bonus += 1
                    got_streak = True
                total = pts_correct + bonus
                player["score"] += total
                player["lastDelta"] = total
                player["lastSpeedBonus"] = got_speed
                player["lastStreakBonus"] = got_streak
            else:
                player["streak"] = 0
    elif template == "prompt-vote":
        for e in room.get("voteEntries", []):
            pts = len(e.get("votes", [])) * 2
            player = next((p for p in room["players"] if p["id"] == e["playerId"]), None)
            if player:
                player["score"] += pts
                player["lastDelta"] = pts
    elif template == "starshot":
        for r in room.get("starshotResults", []):
            pts = int(r.get("points", 0))
            player = next((p for p in room["players"] if p["id"] == r["playerId"]), None)
            if player:
                player["score"] += pts
                player["lastDelta"] = pts
                player["lastTier"] = r.get("tier", "scrubbed")

    highest = max((p["score"] for p in room["players"]), default=0)
    if highest >= room["settings"]["targetScore"]:
        room["winners"] = [
            {"id": p["id"], "name": p["name"], "color": p["color"], "score": p["score"]}
            for p in room["players"]
            if p["score"] == highest
        ]
        room["phase"] = Phases.FINISHED
    else:
        room["phase"] = Phases.SCORED
    room["updatedAt"] = _now_ms()
    return True


def reset_game(room: Dict) -> None:
    _drop_left_players(room)
    room.pop("waitingForPlayers", None)
    room["phase"] = Phases.LOBBY
    room["round"] = 0
    if room.get("gameId") == "great-minds" and room.get("template") == "blank-slate":
        room["settings"]["greatMindsScoring"] = "matches"
        room["gameTagline"] = SAME_ANSWER_TAGLINE
    room["currentPrompt"] = None
    room["roundEndsAt"] = None
    room["lastRoundEndsAt"] = None
    room["activeTurnTeam"] = ""
    room["lightningActiveTeams"] = []
    room["lightningTurnStats"] = None
    room["lightningLog"] = []
    room["winningTeams"] = []
    room["groups"] = []
    room["starshotResults"] = []
    room["starshotLiveCache"] = {}
    room["starshotInFlight"] = set()
    room["voteEntries"] = []
    room["codenames"] = None
    room["imposter"] = None
    room["keepOne"] = None
    room["mostLikely"] = None
    room["mindDial"] = None
    room["hiddenArtist"] = None
    room["holdTheClock"] = None
    room["twoThirds"] = None
    room["tippingPoint"] = None
    room["winners"] = []
    room["history"] = []
    # Only reshuffle when near the end of the deck so Play Again won't repeat questions!
    min_remaining = 25 if room.get("template") == "codenames" else 10
    if not room.get("deck") or room.get("deckIndex", 0) >= max(1, len(room["deck"]) - min_remaining):
        room["deck"] = build_room_deck(room)
        room["deckIndex"] = 0
    for p in room["players"]:
        p["score"] = 0
        p["answer"] = ""
        p["vote"] = ""
        p["locked"] = False
        p["lastDelta"] = 0
        p["lastTier"] = ""
        p["streak"] = 0
        p["answeredAtMs"] = 0
    room["updatedAt"] = _now_ms()


def switch_room_game(room: Dict, game_config: Dict) -> None:
    """Switch a room to another game while keeping host and seated players intact."""
    _drop_left_players(room)
    # What this room played lately, so the next suggestion is something else.
    previous = room.get("gameId")
    room["recentGames"] = ([g for g in room.get("recentGames", []) if g != previous] + [previous])[-3:]
    fresh = create_room(room["code"], room["hostId"], game_config=game_config)
    game_keys = (
        "gameId",
        "gameTitle",
        "gameIcon",
        "gameTagline",
        "template",
        "theme",
        "maxPlayers",
        "gameConfig",
        "phase",
        "round",
        "settings",
        "deck",
        "deckIndex",
        "currentPrompt",
        "roundEndsAt",
        "activeTurnTeam",
        "lightningActiveTeams",
        "lightningTurnStats",
        "lightningLog",
        "winningTeams",
        "groups",
        "starshotResults",
        "starshotLiveCache",
        "starshotInFlight",
        "voteEntries",
        "codenames",
        "keepOne",
        "mostLikely",
        "mindDial",
        "hiddenArtist",
        "holdTheClock",
        "twoThirds",
        "tippingPoint",
        "history",
        "winners",
        "updatedAt",
    )
    for key in game_keys:
        room[key] = fresh[key]
    room.pop("waitingForPlayers", None)
    if (room.get("seenCards") or {}).get(room["gameId"]):
        room["deck"] = build_room_deck(room)
    room["lastRoundEndsAt"] = None

    for p in room["players"]:
        p["score"] = 0
        p["answer"] = ""
        p["vote"] = ""
        p["locked"] = False
        p["lastDelta"] = 0
        p["lastTier"] = ""
        p["lives"] = 3
        p["eliminated"] = False
        p["popped"] = 0
        p["streak"] = 0
        p["maxStreak"] = 0
        p["wordIdx"] = 0
        p["answeredAtMs"] = 0
        p["team"] = ""
        p["teamRole"] = "member"
        p["cnRole"] = "operative"

    template = room.get("template")
    if template == "codenames":
        for idx, p in enumerate(room["players"]):
            p["team"] = "red" if idx % 2 == 0 else "blue"
            p["cnRole"] = "operative"
    elif get_trivia_teams(room):
        teams = get_trivia_teams(room)
        if teams:
            for idx, p in enumerate(room["players"]):
                p["team"] = teams[idx % len(teams)]
        if room.get("settings", {}).get("scribeMode"):
            _ensure_trivia_scribes(room)


def serialize_room_for_client(room: Dict, viewer_id: str) -> Dict:
    is_writing = room["phase"] == Phases.WRITING
    is_voting = room["phase"] == Phases.VOTING
    template = room.get("template", "blank-slate")

    prompt_out = room["currentPrompt"]
    is_host_viewer = viewer_id == room["hostId"]
    if template == "trivia" and prompt_out and is_writing:
        # Never leak the correct answer index or song title while players are answering!
        # Audio clip URL is sent ONLY to the Host screen (audioHostOnly).
        has_audio = bool(prompt_out.get("audioUrl"))
        prompt_out = {
            "id": prompt_out.get("id"),
            "text": prompt_out.get("text"),
            "flagCode": prompt_out.get("flagCode", ""),
            "flagEmoji": prompt_out.get("flagEmoji", ""),
            "options": prompt_out.get("options", []),
            "hasAudio": has_audio,
            "audioUrl": prompt_out.get("audioUrl", "") if (has_audio and is_host_viewer) else "",
            "clipSeconds": int(prompt_out.get("clipSeconds", 15) or 15) if has_audio else 0,
        }
    elif template == "trivia" and prompt_out and not is_writing:
        has_audio = bool(prompt_out.get("audioUrl"))
        prompt_out = {
            **prompt_out,
            "hasAudio": has_audio,
            "audioUrl": prompt_out.get("audioUrl", "") if (has_audio and is_host_viewer) else "",
            "clipSeconds": int(prompt_out.get("clipSeconds", 15) or 15) if has_audio else 0,
        }
    elif template == "starshot" and prompt_out:
        # Never leak the answer tiers while players are answering!
        prompt_out = {
            "id": prompt_out.get("id"),
            "category": prompt_out.get("category", "General"),
            "text": prompt_out.get("text", ""),
            "hint": prompt_out.get("hint", ""),
        }
    elif template == cube_count.TEMPLATE:
        prompt_out = cube_count.public_puzzle(prompt_out, is_writing)
    elif template == hidden_artist.TEMPLATE:
        # All Hidden Artist clues/words are strictly scoped inside `hiddenArtist`.
        prompt_out = None
    elif template == hold_the_clock.TEMPLATE:
        prompt_out = None

    players_out = [
        {
            "id": p["id"],
            "name": p["name"],
            "color": p["color"],
            "score": p["score"],
            "locked": p["locked"],
            "voted": bool(p.get("vote")),
            "connected": p["connected"],
            "lastDelta": p["lastDelta"],
            "lastTier": p.get("lastTier", ""),
            "lastSpeedBonus": bool(p.get("lastSpeedBonus", False)),
            "lastStreakBonus": bool(p.get("lastStreakBonus", False)),
            # Bubble Hop fields
            "lives": p.get("lives", 3),
            "eliminated": bool(p.get("eliminated")),
            "popped": p.get("popped", 0),
            "streak": p.get("streak", 0),
            "maxStreak": p.get("maxStreak", 0),
            # Codenames & Trivia team role fields
            "team": p.get("team", ""),
            "teamRole": p.get("teamRole", "member"),
            "cnRole": p.get("cnRole", "operative"),
            "currentWord": _bubble_word_for_idx(room, p.get("wordIdx", 0)) if template == "bubble-pop" else "",
            "bubbleDuration": bubble_duration_for_popped(
                room, p.get("popped", 0), _bubble_word_for_idx(room, p.get("wordIdx", 0))
            )
            if template == "bubble-pop"
            else 0,
            # Never leak other players' answers while writing, or who wrote what while voting.
            "answer": p["answer"]
            if p["id"] == viewer_id or not (is_writing or (is_voting and template == "prompt-vote"))
            else "",
        }
        for p in room["players"]
    ]
    if template == "bubble-pop":
        players_out.sort(key=lambda p: (bool(p["eliminated"]), -p["lives"], -p["score"], p["name"].lower()))
    else:
        players_out.sort(key=lambda p: (-p["score"], p["name"].lower()))
    if template == most_likely.TEMPLATE:
        most_likely.hide_scores(players_out, viewer_id, finished=room["phase"] == Phases.FINISHED)

    vote_entries_out = []
    if template == "prompt-vote" and not is_writing:
        for e in room.get("voteEntries", []):
            vote_entries_out.append(
                {
                    "id": e["id"],
                    "text": e["text"],
                    "isMine": e["playerId"] == viewer_id,
                    "votedByMe": bool(viewer_id) and (viewer_id in e.get("votes", [])),
                    # Reveal author only after voting finishes
                    "playerId": "" if is_voting else e["playerId"],
                    "votes": len(e["votes"]) if not is_voting else 0,
                }
            )

    groups_out = []
    if not is_writing and not is_voting:
        blank_slate_points = _blank_slate_group_points(room) if template == "blank-slate" else {}
        for g in room["groups"]:
            if template == "trivia":
                groups_out.append(
                    {
                        "id": g["id"],
                        "label": g["label"],
                        "isCorrect": bool(g.get("isCorrect")),
                        "points": int(g.get("points", 0)),
                        "playerIds": list(g["playerIds"]),
                    }
                )
            else:
                groups_out.append(
                    {
                        "id": g["id"],
                        "label": g["label"],
                        "points": blank_slate_points[g["id"]] if template == "blank-slate" else score_for_group_size(len(g["playerIds"])),
                        "playerIds": list(g["playerIds"]),
                        "corrections": dict(g.get("corrections") or {}),
                        "spellFixed": bool(g.get("spellFixed")),
                    }
                )

    codenames_out = None
    if template == "codenames" and room.get("codenames"):
        cn = room["codenames"]
        viewer_player = next((p for p in room["players"] if p["id"] == viewer_id), None)
        is_finished = room["phase"] == Phases.FINISHED
        viewer_is_spymaster = bool(viewer_player and viewer_player.get("cnRole") == "spymaster")
        can_see_key = is_finished or viewer_is_spymaster
        board_out = []
        for card in cn.get("board", []):
            board_out.append(
                {
                    "index": card["index"],
                    "word": card["word"],
                    "telugu": card.get("telugu", ""),
                    "revealed": bool(card.get("revealed")),
                    "revealedBy": card.get("revealedBy", ""),
                    # Strictly hide unrevealed card roles from operatives!
                    "role": card["role"] if (card.get("revealed") or can_see_key) else "hidden",
                }
            )
        viewer_team = (viewer_player or {}).get("team", "")
        hints = []
        hints_limit = int(cn.get("hintsLimit", 2))
        hints_used = int((cn.get("hintsUsed") or {}).get(viewer_team, 0)) if viewer_team in ("red", "blue") else 0
        hints_left = max(0, hints_limit - hints_used)
        if viewer_is_spymaster and not is_finished and viewer_team in ("red", "blue"):
            hints = list((cn.get("activeHints") or {}).get(viewer_team, []))
        codenames_out = {
            "board": board_out,
            "startingTeam": cn["startingTeam"],
            "turn": cn["turn"],
            "turnPhase": cn["turnPhase"],
            "clue": cn.get("clue"),
            "guessesLeft": cn.get("guessesLeft", 0),
            "redRemaining": cn.get("redRemaining", 0),
            "blueRemaining": cn.get("blueRemaining", 0),
            "winner": cn.get("winner"),
            "winReason": cn.get("winReason", ""),
            "log": list(cn.get("log", []))[-12:],
            "viewerCanSeeKey": can_see_key,
            "viewerIsSpymaster": viewer_is_spymaster,
            "viewerTeam": viewer_team,
            "hints": hints,
            "hintsLeft": hints_left if (viewer_is_spymaster and not is_finished) else 0,
            "hintsLimit": hints_limit if (viewer_is_spymaster and not is_finished) else 0,
        }

    # The previous host's key stays here; the viewer only learns whether it was them.
    change = room.get("_hostChange")
    host_change = (
        {
            "name": change["name"],
            "reason": change["reason"],
            "seconds": change["seconds"],
            "wasYou": change["from"] == viewer_id,
        }
        if change
        else None
    )

    return {
        "code": room["code"],
        "gameId": room.get("gameId", "great-minds"),
        "gameTitle": room.get("gameTitle", SAME_ANSWER_TITLE),
        "gameIcon": room.get("gameIcon", "🧠"),
        "gameTagline": room.get("gameTagline", ""),
        "gamePage": f"/games/{slug}" if (slug := resolve_seo_game_slug(room.get("gameId", ""))) else "/",
        "minPlayers": required_players(room),
        "maxPlayers": max(
            2,
            min(50, int(room.get("maxPlayers") or (room.get("gameConfig") or {}).get("maxPlayers") or 40)),
        ),
        "template": template,
        "theme": room.get("theme", "midnight"),
        "phase": room["phase"],
        "round": room["round"],
        "settings": room["settings"],
        "melodyLanguages": (
            melody_languages(room)
            if room["phase"] == Phases.LOBBY and viewer_id == room["hostId"]
            else []
        ),
        "themePacks": (
            theme_packs_for_game(room.get("gameId", ""))
            if room["phase"] == Phases.LOBBY and viewer_id == room["hostId"]
            else []
        ),
        "currentPrompt": prompt_out,
        "roundEndsAt": room["roundEndsAt"],
        "waitingForPlayers": bool(room.get("waitingForPlayers")),
        "winners": room["winners"],
        "history": room["history"],
        "isHost": viewer_id == room["hostId"],
        "hostRef": public_id(room["hostId"]) if room.get("hostId") else "",
        "hostChange": host_change,
        "isPreview": bool(room.get("isPreview", False)),
        "serverTime": _now_ms(),
        "players": players_out,
        "activeTurnTeam": room.get("activeTurnTeam", ""),
        "lightningActiveTeams": list(room.get("lightningActiveTeams") or []),
        "lightningTurnStats": room.get("lightningTurnStats"),
        "lightningLog": list(room.get("lightningLog") or []),
        "winningTeams": list(room.get("winningTeams") or []),
        "teamScores": (
            {
                t: sum(p["score"] for p in room["players"] if p.get("team") == t)
                for t in get_trivia_teams(room)
            }
            if template == "trivia" and room.get("settings", {}).get("teamMode")
            else (room.get("mindDial") or mind_dial.new_state())["teamScores"]
            if mind_dial.is_team_mode(room)
            else None
        ),
        "groups": groups_out,
        "starshotResults": list(room.get("starshotResults") or []) if (template == "starshot" and not is_writing) else [],
        "starshotTiers": STARSHOT_TIERS if template == "starshot" else None,
        "voteEntries": vote_entries_out,
        "codenames": codenames_out,
        "imposter": _serialize_imposter_for_client(room, viewer_id) if template == "imposter" else None,
        "twoThirds": (
            two_thirds.serialize_for_client(room, writing=is_writing, finished=room["phase"] == Phases.FINISHED)
            if template == two_thirds.TEMPLATE
            else None
        ),
        "keepOne": (
            keep_one.serialize_for_client(room, viewer_id, picking=is_writing, keeping=is_voting)
            if template == keep_one.TEMPLATE
            else None
        ),
        "mostLikely": (
            most_likely.serialize_for_client(
                room, viewer_id, phase_is_voting=is_writing, finished=room["phase"] == Phases.FINISHED
            )
            if template == most_likely.TEMPLATE
            else None
        ),
        "mindDial": (
            mind_dial.serialize_for_client(room, viewer_id, writing=is_writing)
            if template == mind_dial.TEMPLATE
            else None
        ),
        "hiddenArtist": (
            hidden_artist.serialize_for_client(room, viewer_id, writing=is_writing)
            if template == hidden_artist.TEMPLATE
            else None
        ),
        "holdTheClock": (
            hold_the_clock.serialize_for_client(
                room, viewer_id, writing=is_writing, finished=room["phase"] == Phases.FINISHED
            )
            if template == hold_the_clock.TEMPLATE and room["phase"] != Phases.LOBBY
            else None
        ),
        "tippingPoint": (
            tipping_point.serialize_for_client(room, viewer_id, writing=is_writing)
            if template == tipping_point.TEMPLATE
            else None
        ),
    }


# ---------------------------------------------------------------------------
# Codenames (తెలుగు Codenames) state helpers
# ---------------------------------------------------------------------------

def codenames_spymaster_hints(room: Dict, team: str, limit: int = 6) -> List[Dict]:
    """Return safe one-word clue suggestions connecting unrevealed `team` words.

    Strictly skips any theme that matches the unrevealed assassin card, and
    ranks zero-conflict clues ahead of clues that overlap neutral/opponent words.
    """
    cn = room.get("codenames")
    if not cn or team not in ("red", "blue"):
        return []
    other = "blue" if team == "red" else "red"
    unrevealed = [c for c in cn.get("board", []) if not c.get("revealed")]
    own_words = [c["word"].upper() for c in unrevealed if c["role"] == team]
    opp_words = {c["word"].upper() for c in unrevealed if c["role"] == other}
    neutral_words = {c["word"].upper() for c in unrevealed if c["role"] == "neutral"}
    assassin_words = {c["word"].upper() for c in unrevealed if c["role"] == "assassin"}
    used_clues = {
        str(e.get("text") or "").split("·", 1)[0].strip().upper()
        for e in cn.get("log", [])
        if e.get("type") == "clue"
    }

    is_telugu = any(c.get("telugu") for c in cn.get("board", []))
    themes = CLUE_THEMES if is_telugu else ENGLISH_CLUE_THEMES
    own_set = set(own_words)
    suggestions: List[tuple] = []
    for clue, theme_words in themes.items():
        if clue in used_clues:
            continue
        # Never suggest a clue word that matches an unrevealed assassin card!
        if theme_words & assassin_words:
            continue
        matched_own = [w for w in own_words if w in theme_words]
        if len(matched_own) < 2:
            continue
        matched_opp = sorted(theme_words & opp_words)
        matched_neutral = sorted(theme_words & neutral_words)
        # Skip overly noisy clues that hit more opponent words than our own
        if len(matched_opp) >= len(matched_own):
            continue
        avoids = matched_opp + matched_neutral
        risk = "safe" if not avoids else "careful"
        # Rank: fewest opponent hits, fewest neutral hits, most own words
        score = (
            -len(matched_opp),
            -len(matched_neutral),
            len(matched_own),
            -len(clue),
        )
        suggestions.append(
            (
                score,
                {
                    "clue": clue,
                    "count": len(matched_own),
                    "words": matched_own,
                    "avoids": avoids,
                    "risk": risk,
                },
            )
        )

    suggestions.sort(key=lambda x: x[0], reverse=True)
    if suggestions:
        return [item for _, item in suggestions[:limit]]

    # Fallback: if no safe 2+ word theme exists (e.g. scattered hand or endgame),
    # suggest safe single-word clues avoiding the assassin and opponent words.
    single_suggestions: List[tuple] = []
    for clue, theme_words in themes.items():
        if clue in used_clues:
            continue
        if theme_words & assassin_words:
            continue
        matched_own = [w for w in own_words if w in theme_words]
        if len(matched_own) != 1:
            continue
        matched_opp = sorted(theme_words & opp_words)
        if matched_opp:
            continue
        matched_neutral = sorted(theme_words & neutral_words)
        avoids = matched_neutral
        risk = "safe" if not avoids else "careful"
        # Prefer zero neutral hits and more specific (smaller) themes
        score = (
            -len(matched_neutral),
            -len(theme_words),
            -len(clue),
        )
        single_suggestions.append(
            (
                score,
                {
                    "clue": clue,
                    "count": 1,
                    "words": matched_own,
                    "avoids": avoids,
                    "risk": risk,
                },
            )
        )

    single_suggestions.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in single_suggestions[:limit]]


def codenames_request_hint(room: Dict, player_id: str) -> Optional[List[Dict]]:
    """Spend one of the team's 2 per-game Spymaster hints on their clue turn."""
    if room.get("template") != "codenames" or room["phase"] != Phases.WRITING:
        return None
    cn = room.get("codenames")
    if not cn or cn["turnPhase"] != "clue":
        return None
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player:
        return None
    team = cn["turn"]
    is_allowed = (
        (player.get("team") == team and player.get("cnRole") == "spymaster")
        or (room.get("isPreview") and player_id == room["hostId"] and player.get("cnRole") == "spymaster")
    )
    if not is_allowed:
        return None
    cn.setdefault("hintsUsed", {"red": 0, "blue": 0})
    cn.setdefault("activeHints", {"red": [], "blue": []})
    limit = int(cn.get("hintsLimit", 2))
    # Don't double-charge if hints are already open for this turn
    if cn["activeHints"].get(team):
        return cn["activeHints"][team]
    if cn["hintsUsed"].get(team, 0) >= limit:
        return None
    hints = codenames_spymaster_hints(room, team)
    if hints:
        cn["hintsUsed"][team] = cn["hintsUsed"].get(team, 0) + 1
        cn["activeHints"][team] = hints
        room["updatedAt"] = _now_ms()
    return hints


def _ensure_codenames_teams(room: Dict) -> None:
    """Make sure every player has a team ('red' or 'blue') and balanced assignment."""
    players = room["players"]
    for p in players:
        if p.get("team") not in ("red", "blue"):
            red_c = sum(1 for x in players if x.get("team") == "red")
            blue_c = sum(1 for x in players if x.get("team") == "blue")
            p["team"] = "red" if red_c <= blue_c else "blue"
        if p.get("cnRole") not in ("operative", "spymaster"):
            p["cnRole"] = "operative"


def init_codenames_board(room: Dict) -> Dict:
    _ensure_codenames_teams(room)
    prev_words = {
        c["word"]
        for c in (room.get("codenames") or {}).get("board", [])
        if c.get("word")
    }
    if not room.get("deck") or room.get("deckIndex", 0) + 25 > len(room["deck"]):
        new_deck = _build_deck_for_game(room.get("gameConfig"))
        # Move any words from the immediately preceding board to the back so consecutive games never repeat
        if prev_words and len(new_deck) >= 50:
            fresh = [w for w in new_deck if w["en"] not in prev_words]
            recent = [w for w in new_deck if w["en"] in prev_words]
            new_deck = fresh + recent
        room["deck"] = new_deck
        room["deckIndex"] = 0
    selected = room["deck"][room["deckIndex"] : room["deckIndex"] + 25]
    room["deckIndex"] += 25
    # Fallback if custom word bank has fewer than 25 words
    if len(selected) < 25:
        if room.get("gameId") == "english-codenames":
            fallback = [{"en": w, "te": ""} for w in ENGLISH_CODENAMES_WORDS]
        else:
            fallback = list(TELUGU_CODENAMES_WORDS)
        random.shuffle(fallback)
        used = {w["en"] for w in selected}
        for fb in fallback:
            if len(selected) >= 25:
                break
            if fb["en"] not in used:
                selected.append(dict(fb))
                used.add(fb["en"])

    starting_team = random.choice(["red", "blue"])
    other_team = "blue" if starting_team == "red" else "red"
    roles = [starting_team] * 9 + [other_team] * 8 + ["neutral"] * 7 + ["assassin"]
    random.shuffle(roles)

    board = [
        {
            "index": idx,
            "word": selected[idx]["en"],
            "telugu": selected[idx].get("te", ""),
            "role": roles[idx],
            "revealed": False,
            "revealedBy": "",
        }
        for idx in range(25)
    ]
    cn = {
        "board": board,
        "startingTeam": starting_team,
        "turn": starting_team,
        "turnPhase": "clue",
        "clue": None,
        "guessesLeft": 0,
        "redRemaining": 9 if starting_team == "red" else 8,
        "blueRemaining": 9 if starting_team == "blue" else 8,
        "winner": None,
        "winReason": "",
        "log": [],
        "hintsLimit": 2,
        "hintsUsed": {"red": 0, "blue": 0},
        "activeHints": {"red": [], "blue": []},
    }
    room["codenames"] = cn
    return cn


def _mind_dial_teams_are_fixed(room: Dict) -> bool:
    """Mind Dial keeps one score per team, so nobody changes teams during a game."""
    return mind_dial.is_mind_dial(room) and room["phase"] != Phases.LOBBY


def trivia_set_team(room: Dict, player_id: str, team: str) -> bool:
    clean_team = str(team or "").strip().lower()
    if clean_team not in get_trivia_teams(room) or _mind_dial_teams_are_fixed(room):
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player:
        return False
    player["team"] = clean_team
    if room.get("settings", {}).get("scribeMode"):
        player["teamRole"] = "member"
        _ensure_trivia_scribes(room)
    room["updatedAt"] = _now_ms()
    return True


def trivia_set_scribe(room: Dict, player_id: str) -> bool:
    if room.get("template") != "trivia" or not room.get("settings", {}).get("scribeMode"):
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player or player.get("team") not in get_trivia_teams(room):
        return False
    team = player["team"]
    for other in room["players"]:
        if other.get("team") == team:
            other["teamRole"] = "scribe" if other["id"] == player_id else "member"
    room["updatedAt"] = _now_ms()
    return True


def trivia_randomize_teams(room: Dict) -> bool:
    teams = get_trivia_teams(room)
    if not teams or not room["players"] or _mind_dial_teams_are_fixed(room):
        return False
    _remember_spymasters(room)
    shuffled = list(room["players"])
    random.shuffle(shuffled)
    for i, p in enumerate(shuffled):
        p["team"] = teams[i % len(teams)]
        p["teamRole"] = "member"
    if room.get("settings", {}).get("scribeMode"):
        _ensure_trivia_scribes(room)
    room["updatedAt"] = _now_ms()
    return True


def mind_dial_set_mode(room: Dict, play_mode: str) -> bool:
    """Switch a Mind Dial room between everyone for themselves ("solo") and two teams ("team")."""
    if not mind_dial.is_mind_dial(room) or room["phase"] != Phases.LOBBY or play_mode not in ("solo", "team"):
        return False
    room["settings"]["teamMode"] = play_mode == "team"
    for idx, p in enumerate(room["players"]):
        p["team"] = mind_dial.TEAMS[idx % len(mind_dial.TEAMS)] if play_mode == "team" else ""
    return True


def mind_dial_give_clue(room: Dict, player_id: str, clue: str) -> str:
    """Open the dials with this clue. Returns what is wrong, or an empty string."""
    if room["phase"] != Phases.WRITING or not mind_dial.is_clue_giver(room, player_id):
        return "Only the clue giver can give the clue."
    problem = mind_dial.give_clue(room, clue)
    if not problem:
        _start_round_timer(room)
        room["updatedAt"] = _now_ms()
    return problem


def trivia_update_mode(
    room: Dict,
    play_mode: Optional[str] = None,
    team_count: Optional[int] = None,
    rounds_per_team: Optional[int] = None,
    timer_provided: bool = False,
) -> bool:
    """Switch a trivia room in Lobby between Solo Sprint and Team Blitz (or update team/round settings)."""
    if room.get("template") != "trivia" or room.get("phase") != Phases.LOBBY:
        return False
    s = room.setdefault("settings", {})
    changed = False
    rebalance_needed = False

    if isinstance(rounds_per_team, int) and 1 <= rounds_per_team <= 5:
        if s.get("roundsPerTeam") != rounds_per_team:
            s["roundsPerTeam"] = rounds_per_team
            changed = True

    if isinstance(team_count, int) and 2 <= team_count <= 4:
        if s.get("teamCount") != team_count:
            s["teamCount"] = team_count
            changed = True
            rebalance_needed = True

    mode = str(play_mode or "").strip().lower()
    if mode == "team":
        s["teamMode"] = True
        s["lightningMode"] = True
        s["scribeMode"] = True
        s["alternatingTurns"] = False
        s["speedBonus"] = False
        if not timer_provided and s.get("timerSeconds") not in (30, 45, 60):
            s["timerSeconds"] = 30
        changed = True
        rebalance_needed = True
    elif mode == "solo":
        s["teamMode"] = False
        s["lightningMode"] = False
        s["scribeMode"] = False
        s["alternatingTurns"] = False
        s["speedBonus"] = True
        if not timer_provided and s.get("timerSeconds") not in (0, 15, 20, 25, 30):
            s["timerSeconds"] = 20
        for p in room["players"]:
            p["team"] = ""
            p["teamRole"] = ""
        changed = True

    if s.get("teamMode") and rebalance_needed:
        teams = get_trivia_teams(room)
        if any(p.get("team") not in teams for p in room["players"]) or isinstance(team_count, int):
            for idx, p in enumerate(room["players"]):
                p["team"] = teams[idx % len(teams)]
                p["teamRole"] = "member"
        if s.get("scribeMode"):
            _ensure_trivia_scribes(room)

    if changed:
        room["updatedAt"] = _now_ms()
    return changed


def codenames_validate_start(room: Dict) -> Tuple[bool, str]:
    """Validate Codenames start requirements: min 4 players and >=1 Spymaster + >=1 Operative per team."""
    if room.get("template") != "codenames" or room.get("isPreview"):
        return True, ""
    players = room.get("players") or []
    if len(players) < 4:
        return (
            False,
            f"{room.get('gameTitle') or 'Code Rush'} requires at least 4 players (1 Spymaster and 1 Operative on each team). Currently {len(players)}/4.",
        )
    red_players = [p for p in players if p.get("team") == "red"]
    blue_players = [p for p in players if p.get("team") == "blue"]
    missing: List[str] = []
    if not any(p.get("cnRole") == "spymaster" for p in red_players):
        missing.append("Red Spymaster")
    if not any(p.get("cnRole") != "spymaster" for p in red_players):
        missing.append("Red Operative")
    if not any(p.get("cnRole") == "spymaster" for p in blue_players):
        missing.append("Blue Spymaster")
    if not any(p.get("cnRole") != "spymaster" for p in blue_players):
        missing.append("Blue Operative")
    if missing:
        return (
            False,
            f"Can't start yet — each team needs at least 1 Spymaster and 1 Operative (missing: {', '.join(missing)}).",
        )
    return True, ""


def _remember_spymasters(room: Dict) -> None:
    """Before roles change in a game: whoever has seen the key may not guess in that game."""
    cn = room.get("codenames")
    if not cn or room.get("isPreview") or room.get("phase") in (Phases.LOBBY, Phases.FINISHED):
        return
    seen = set(cn.get("sawKey") or [])
    seen.update(p["id"] for p in room["players"] if p.get("cnRole") == "spymaster")
    cn["sawKey"] = sorted(seen)


def _saw_key(room: Dict, player_id: str) -> bool:
    return player_id in ((room.get("codenames") or {}).get("sawKey") or [])


def codenames_assign_role(room: Dict, player_id: str, team: str, cn_role: str) -> bool:
    if room.get("template") != "codenames":
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player:
        return False
    clean_team = str(team or "").strip().lower()
    clean_role = str(cn_role or "operative").strip().lower()
    if clean_team not in ("red", "blue"):
        return False
    if clean_role not in ("operative", "spymaster"):
        clean_role = "operative"
    _remember_spymasters(room)
    # Keep at most one active spymaster per team (in non-preview mode)
    if clean_role == "spymaster" and not room.get("isPreview"):
        for other in room["players"]:
            if other["id"] != player_id and other.get("team") == clean_team and other.get("cnRole") == "spymaster":
                other["cnRole"] = "operative"
    player["team"] = clean_team
    player["cnRole"] = clean_role
    room["updatedAt"] = _now_ms()
    return True


def codenames_randomize_teams(room: Dict) -> bool:
    if room.get("template") != "codenames" or not room["players"]:
        return False
    _remember_spymasters(room)
    shuffled = list(room["players"])
    random.shuffle(shuffled)
    for i, p in enumerate(shuffled):
        p["team"] = "red" if i % 2 == 0 else "blue"
        p["cnRole"] = "operative"
    # Assign 1 spymaster per team
    for team in ("red", "blue"):
        members = [p for p in shuffled if p["team"] == team]
        if members:
            members[0]["cnRole"] = "spymaster"
    room["updatedAt"] = _now_ms()
    return True


def codenames_give_clue(room: Dict, player_id: str, raw_word: str, raw_count) -> bool:
    if room.get("template") != "codenames" or room["phase"] != Phases.WRITING:
        return False
    cn = room.get("codenames")
    if not cn or cn["turnPhase"] != "clue":
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    if not player:
        return False
    # Must be spymaster of the current turn team (or host in preview mode)
    is_allowed = (
        (player.get("team") == cn["turn"] and player.get("cnRole") == "spymaster")
        or (room.get("isPreview") and player_id == room["hostId"])
    )
    if not is_allowed:
        return False
    clean_word = re.sub(r"\s+", " ", str(raw_word or "").strip()).upper()[:24]
    if not clean_word:
        return False
    try:
        count = max(0, min(9, int(raw_count)))
    except (TypeError, ValueError):
        count = 1
    cn["clue"] = {"word": clean_word, "count": count, "team": cn["turn"]}
    # Classic rule: team gets count + 1 guesses; 0 means unlimited (represented by 99)
    cn["guessesLeft"] = 99 if count == 0 else count + 1
    cn["turnPhase"] = "guess"
    if "activeHints" in cn:
        cn["activeHints"][cn["turn"]] = []
    cn["log"].append(
        {
            "team": cn["turn"],
            "type": "clue",
            "text": f'{clean_word} · {"∞" if count == 0 else count}',
            "by": player["name"],
        }
    )
    room["updatedAt"] = _now_ms()
    return True


def _codenames_finish(room: Dict, winning_team: str, reason: str) -> None:
    cn = room["codenames"]
    cn["winner"] = winning_team
    cn["winReason"] = reason
    room["phase"] = Phases.FINISHED
    for card in cn["board"]:
        card["revealed"] = True
    room["winners"] = [
        {
            "id": p["id"],
            "name": p["name"],
            "color": "#e11d48" if winning_team == "red" else "#2563eb",
            "score": 1 if p.get("team") == winning_team else 0,
        }
        for p in room["players"]
        if p.get("team") == winning_team
    ]
    if not room["winners"]:
        room["winners"] = [
            {
                "id": winning_team,
                "name": "Red Team" if winning_team == "red" else "Blue Team",
                "color": "#e11d48" if winning_team == "red" else "#2563eb",
                "score": 1,
            }
        ]
    room["updatedAt"] = _now_ms()


def _codenames_switch_turn(cn: Dict) -> None:
    if "activeHints" in cn:
        cn["activeHints"][cn["turn"]] = []
    cn["turn"] = "blue" if cn["turn"] == "red" else "red"
    cn["turnPhase"] = "clue"
    cn["clue"] = None
    cn["guessesLeft"] = 0


def codenames_guess_card(room: Dict, player_id: str, card_index: int) -> Optional[str]:
    """Guess a card on the 5x5 grid. Returns outcome role or None if invalid."""
    if room.get("template") != "codenames" or room["phase"] != Phases.WRITING:
        return None
    cn = room.get("codenames")
    if not cn or cn["turnPhase"] != "guess":
        return None
    if not isinstance(card_index, int) or card_index < 0 or card_index >= len(cn["board"]):
        return None
    card = cn["board"][card_index]
    if card.get("revealed"):
        return None

    player = next((p for p in room["players"] if p["id"] == player_id), None)
    is_host = player_id == room["hostId"]
    # Operatives on the active team can guess; host can also tap on behalf of a living-room team
    is_allowed = (
        (player and player.get("team") == cn["turn"] and player.get("cnRole") == "operative")
        or (is_host and (not player or player.get("cnRole") != "spymaster" or room.get("isPreview")))
    )
    if not is_allowed or _saw_key(room, player_id):
        return None

    team = cn["turn"]
    other = "blue" if team == "red" else "red"
    role = card["role"]
    card["revealed"] = True
    card["revealedBy"] = team

    if role == "red":
        cn["redRemaining"] = max(0, cn["redRemaining"] - 1)
    elif role == "blue":
        cn["blueRemaining"] = max(0, cn["blueRemaining"] - 1)

    cn["log"].append(
        {
            "team": team,
            "type": "guess",
            "text": card["word"],
            "role": role,
            "by": player["name"] if player else "Host",
        }
    )

    if role == "assassin":
        _codenames_finish(room, other, "assassin")
        return "assassin"

    if cn["redRemaining"] == 0:
        _codenames_finish(room, "red", "all_found")
        return role
    if cn["blueRemaining"] == 0:
        _codenames_finish(room, "blue", "all_found")
        return role

    if role == team:
        if cn["guessesLeft"] != 99:
            cn["guessesLeft"] = max(0, cn["guessesLeft"] - 1)
            if cn["guessesLeft"] == 0:
                _codenames_switch_turn(cn)
    else:
        _codenames_switch_turn(cn)

    room["updatedAt"] = _now_ms()
    return role


def codenames_end_turn(room: Dict, player_id: str) -> bool:
    if room.get("template") != "codenames" or room["phase"] != Phases.WRITING:
        return False
    cn = room.get("codenames")
    if not cn or cn["turnPhase"] != "guess":
        return False
    player = next((p for p in room["players"] if p["id"] == player_id), None)
    is_host = player_id == room["hostId"]
    is_allowed = (
        (player and player.get("team") == cn["turn"] and player.get("cnRole") == "operative")
        or is_host
    )
    if not is_allowed:
        return False
    cn["log"].append(
        {
            "team": cn["turn"],
            "type": "pass",
            "text": "Ended turn",
            "by": player["name"] if player else "Host",
        }
    )
    _codenames_switch_turn(cn)
    room["updatedAt"] = _now_ms()
    return True


# ---------------------------------------------------------------------------
# Imposter Word (Secret Word Social Deduction — Multi-Device + TV) helpers
# ---------------------------------------------------------------------------

IMPOSTER_VOTING_TIMER_MIN = 30
IMPOSTER_VOTING_TIMER_MAX = 180
IMPOSTER_VOTING_TIMER_OPTIONS = (30, 45, 60, 90, 120)


def _normalize_imposter_guess(text: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()
    return re.sub(r"\s+", " ", clean)


def _imposter_guess_matches(guess: str, secret_word: str) -> bool:
    g = _normalize_imposter_guess(guess)
    s = _normalize_imposter_guess(secret_word)
    if not g or not s:
        return False
    if g == s:
        return True
    # Allow simple singular/plural variance (e.g. "pizzas" vs "pizza", "mangoes" vs "mango")
    if g.rstrip("s") == s.rstrip("s") and len(s) >= 4:
        return True
    if g.endswith("es") and g[:-2] == s:
        return True
    if s.endswith("es") and s[:-2] == g:
        return True
    # Allow compact form without spaces (e.g. "icecream" vs "ice cream", "spiderman" vs "spider-man")
    if g.replace(" ", "") == s.replace(" ", ""):
        return True
    return False


def imposter_validate_start(room: Dict) -> Tuple[bool, str]:
    if room.get("template") != "imposter":
        return True, ""
    if room.get("isPreview"):
        if len(room["players"]) < 3:
            add_bot_players(room, count=3 - len(room["players"]))
        return True, ""
    if len(room["players"]) < 3:
        return False, f"Need at least 3 players to start Imposter Word ({len(room['players'])}/3)."
    return True, ""


def imposter_update_settings(
    room: Dict,
    pack: Optional[str] = None,
    imposter_count: Optional[int] = None,
    imposter_hint: Optional[bool] = None,
    timer_seconds: Optional[int] = None,
    voting_timer_seconds: Optional[int] = None,
) -> bool:
    if room.get("template") != "imposter":
        return False
    settings = room.setdefault("settings", {})
    valid_pack_ids = {p["id"] for p in get_imposter_packs()}
    if isinstance(pack, str) and pack.strip().lower() in valid_pack_ids:
        settings["imposterPack"] = pack.strip().lower()
    if isinstance(imposter_count, int) and imposter_count in (1, 2):
        settings["imposterCount"] = imposter_count
    if isinstance(imposter_hint, bool):
        settings["imposterHint"] = imposter_hint
    if isinstance(timer_seconds, int) and timer_seconds in (0, 60, 90, 120, 180, 240):
        settings["timerSeconds"] = timer_seconds
    if isinstance(voting_timer_seconds, int) and not isinstance(voting_timer_seconds, bool):
        if IMPOSTER_VOTING_TIMER_MIN <= voting_timer_seconds <= IMPOSTER_VOTING_TIMER_MAX:
            settings["votingTimerSeconds"] = voting_timer_seconds
        else:
            return False
    room["updatedAt"] = _now_ms()
    return True


def init_imposter_round(room: Dict) -> Dict:
    settings = room.get("settings") or {}
    pack_id = str(settings.get("imposterPack", "mix") or "mix")
    pool = get_words_for_pack(pack_id)
    used = set(room.get("imposterUsedWords") or [])
    available = [w for w in pool if w["word"].lower() not in used]
    if not available:
        room["imposterUsedWords"] = []
        available = list(pool)
    chosen = random.choice(available)
    room.setdefault("imposterUsedWords", []).append(chosen["word"].lower())

    players = list(room["players"])
    for p in players:
        p["answer"] = ""
        p["vote"] = ""
        p["locked"] = False
        p["lastDelta"] = 0

    requested_count = int(settings.get("imposterCount", 1) or 1)
    # Keep at least 2 crewmates whenever possible (3 players -> 1 imposter, 4+ -> up to 2)
    max_imposters = 2 if len(players) >= 4 else 1
    imp_count = max(1, min(requested_count, max_imposters))

    last_ids = set(room.get("imposterLastIds") or [])
    candidates = [p["id"] for p in players]
    if len(candidates) >= imp_count + 2 and last_ids:
        fresh_candidates = [pid for pid in candidates if pid not in last_ids]
        if len(fresh_candidates) >= imp_count:
            imposter_ids = random.sample(fresh_candidates, imp_count)
        else:
            imposter_ids = random.sample(candidates, imp_count)
    else:
        imposter_ids = random.sample(candidates, min(imp_count, len(candidates)))
    room["imposterLastIds"] = list(imposter_ids)

    speaking_order = [p["id"] for p in players]
    random.shuffle(speaking_order)

    timer = int(settings.get("timerSeconds", 120) or 0)
    voting_timer = max(
        IMPOSTER_VOTING_TIMER_MIN,
        min(IMPOSTER_VOTING_TIMER_MAX, int(settings.get("votingTimerSeconds", 45) or 45)),
    )
    settings["votingTimerSeconds"] = voting_timer

    imp_state = {
        "secretWord": chosen["word"],
        "categoryId": chosen["packId"],
        "categoryName": chosen["packName"],
        "categoryIcon": chosen["packIcon"],
        "packId": pack_id,
        "imposterIds": imposter_ids,
        "imposterCount": len(imposter_ids),
        "imposterHint": bool(settings.get("imposterHint", True)),
        "subPhase": "clues",
        "speakingOrder": speaking_order,
        "startPlayerId": speaking_order[0] if speaking_order else "",
        "speakerIndex": 0,
        "clues": {},
        "votes": {},
        "accusedId": "",
        "voteCounts": {},
        "imposterCaught": False,
        "caughtImposterId": "",
        "lastChanceGuess": "",
        "lastChanceCorrect": False,
        "winnerSide": "",
        "winReason": "",
    }
    room["imposter"] = imp_state
    room["phase"] = Phases.WRITING
    room["currentPrompt"] = None
    room["winners"] = []
    room["roundEndsAt"] = (_now_ms() + timer * 1000) if timer > 0 else None
    room["updatedAt"] = _now_ms()
    return imp_state


def _imposter_waiting_ids(imp: Dict) -> set:
    return set(imp.get("waitingPlayerIds") or [])


def _imposter_handle_late_join(room: Dict, player_id: str) -> None:
    """Somebody who joins mid-round waits for the next one, without the word."""
    imp = room.get("imposter")
    if not imp:
        return
    # Players already in this round who left and rejoined stay active instead of waiting.
    if player_id in (imp.get("speakingOrder") or []):
        clues = imp.get("clues") or {}
        votes = imp.get("votes") or {}
        for p in room["players"]:
            if p["id"] == player_id:
                if player_id in clues:
                    p["locked"] = True
                if player_id in votes:
                    p["vote"] = votes[player_id]
                break
        return
    waiting = imp.setdefault("waitingPlayerIds", [])
    if player_id not in waiting:
        waiting.append(player_id)


def imposter_submit_clue(room: Dict, player_id: str, raw_clue: str) -> bool:
    if room.get("template") != "imposter" or room["phase"] != Phases.WRITING:
        return False
    imp = room.get("imposter")
    if not imp or imp.get("subPhase") != "clues":
        return False
    if player_id in _imposter_waiting_ids(imp):
        return False
    if not any(p["id"] == player_id for p in room["players"]):
        return False
    clean = sanitize_display_answer(raw_clue, max_len=28)
    # Keep to first word (1-word clue)
    first_word = clean.split()[0] if clean.split() else ""
    if not first_word:
        return False
    clues = imp.setdefault("clues", {})
    clues[player_id] = first_word
    for p in room["players"]:
        if p["id"] == player_id:
            p["locked"] = True
            break

    # Automatically advance turn to the next speaker once the active speaker posts a clue.
    order = imp.get("speakingOrder") or []
    if order:
        cur_idx = int(imp.get("speakerIndex", 0)) % len(order)
        if order[cur_idx] == player_id:
            next_idx = (cur_idx + 1) % len(order)
            for offset in range(1, len(order) + 1):
                candidate_idx = (cur_idx + offset) % len(order)
                if order[candidate_idx] not in clues:
                    next_idx = candidate_idx
                    break
            imp["speakerIndex"] = next_idx

    room["updatedAt"] = _now_ms()
    return True


def imposter_advance_speaker(room: Dict, viewer_id: str) -> bool:
    if room.get("template") != "imposter" or room["phase"] != Phases.WRITING:
        return False
    imp = room.get("imposter")
    if not imp or imp.get("subPhase") != "clues":
        return False
    if viewer_id != room["hostId"]:
        return False
    order = imp.get("speakingOrder") or []
    if not order:
        return False
    imp["speakerIndex"] = (int(imp.get("speakerIndex", 0)) + 1) % len(order)
    room["updatedAt"] = _now_ms()
    return True


def imposter_start_voting(room: Dict, viewer_id: str) -> bool:
    if room.get("template") != "imposter" or room["phase"] != Phases.WRITING:
        return False
    if viewer_id != room["hostId"]:
        return False
    imp = room.get("imposter")
    if not imp:
        return False
    settings = room.setdefault("settings", {})
    voting_timer = max(
        IMPOSTER_VOTING_TIMER_MIN,
        min(IMPOSTER_VOTING_TIMER_MAX, int(settings.get("votingTimerSeconds", 45) or 45)),
    )
    settings["votingTimerSeconds"] = voting_timer
    imp["subPhase"] = "voting"
    imp["votes"] = {}
    for p in room["players"]:
        p["vote"] = ""
    room["phase"] = Phases.VOTING
    room["roundEndsAt"] = _now_ms() + voting_timer * 1000
    room["updatedAt"] = _now_ms()
    return True


def imposter_cast_vote(room: Dict, voter_id: str, target_id: str) -> bool:
    if room.get("template") != "imposter" or room["phase"] != Phases.VOTING:
        return False
    imp = room.get("imposter")
    if not imp or imp.get("subPhase") != "voting":
        return False
    waiting_ids = _imposter_waiting_ids(imp)
    if voter_id in waiting_ids or target_id in waiting_ids:
        return False
    voter = next((p for p in room["players"] if p["id"] == voter_id), None)
    target = next((p for p in room["players"] if p["id"] == target_id), None)
    if not voter or not target or voter_id == target_id:
        return False
    imp.setdefault("votes", {})[voter_id] = target_id
    voter["vote"] = target_id
    room["updatedAt"] = _now_ms()
    # Auto-tally once every active round player has voted
    active_ids = {p["id"] for p in room["players"] if p["id"] not in waiting_ids}
    if active_ids and sum(1 for pid in imp["votes"] if pid in active_ids) >= len(active_ids):
        _imposter_tally_votes(room)
    return True


def imposter_finish_voting(room: Dict, viewer_id: str) -> bool:
    if room.get("template") != "imposter" or room["phase"] != Phases.VOTING:
        return False
    if viewer_id != room["hostId"]:
        return False
    imp = room.get("imposter")
    if not imp or imp.get("subPhase") != "voting":
        return False
    _imposter_tally_votes(room)
    return True


def _imposter_tally_votes(room: Dict) -> None:
    imp = room.get("imposter")
    if not imp:
        return
    counts: Dict[str, int] = {}
    for target_id in (imp.get("votes") or {}).values():
        counts[target_id] = counts.get(target_id, 0) + 1
    imp["voteCounts"] = counts
    room["roundEndsAt"] = None

    if not counts:
        imp["accusedId"] = ""
        imp["imposterCaught"] = False
        _imposter_finalize_round(room, "imposter", "vote_tie")
        return

    max_votes = max(counts.values())
    top_targets = [pid for pid, c in counts.items() if c == max_votes]
    if len(top_targets) != 1:
        imp["accusedId"] = ""
        imp["imposterCaught"] = False
        _imposter_finalize_round(room, "imposter", "vote_tie")
        return

    accused_id = top_targets[0]
    imp["accusedId"] = accused_id
    if accused_id in (imp.get("imposterIds") or []):
        imp["imposterCaught"] = True
        imp["caughtImposterId"] = accused_id
        imp["subPhase"] = "last_chance"
        room["phase"] = Phases.VOTING
        room["updatedAt"] = _now_ms()
    else:
        imp["imposterCaught"] = False
        _imposter_finalize_round(room, "imposter", "imposter_escaped")


def imposter_last_chance_guess(room: Dict, viewer_id: str, raw_guess: str) -> bool:
    if room.get("template") != "imposter" or room["phase"] != Phases.VOTING:
        return False
    imp = room.get("imposter")
    if not imp or imp.get("subPhase") != "last_chance":
        return False
    caught_id = imp.get("caughtImposterId", "")
    if viewer_id != caught_id:
        return False
    clean_guess = sanitize_display_answer(raw_guess, max_len=60)
    if not clean_guess:
        return False
    imp["lastChanceGuess"] = clean_guess
    correct = _imposter_guess_matches(clean_guess, imp.get("secretWord", ""))
    imp["lastChanceCorrect"] = correct
    if correct:
        _imposter_finalize_round(room, "imposter", "imposter_stole_win")
    else:
        _imposter_finalize_round(room, "crew", "imposter_caught")
    return True


def imposter_skip_guess(room: Dict, viewer_id: str) -> bool:
    if room.get("template") != "imposter" or room["phase"] != Phases.VOTING:
        return False
    imp = room.get("imposter")
    if not imp or imp.get("subPhase") != "last_chance":
        return False
    caught_id = imp.get("caughtImposterId", "")
    is_allowed = (viewer_id == caught_id) or (viewer_id == room["hostId"])
    if not is_allowed:
        return False
    imp["lastChanceGuess"] = ""
    imp["lastChanceCorrect"] = False
    _imposter_finalize_round(room, "crew", "imposter_caught")
    return True


def _imposter_finalize_round(room: Dict, winner_side: str, win_reason: str) -> None:
    imp = room.get("imposter")
    if not imp:
        return
    imp["subPhase"] = "result"
    imp["winnerSide"] = winner_side
    imp["winReason"] = win_reason
    imposter_ids = set(imp.get("imposterIds") or [])
    waiting_ids = _imposter_waiting_ids(imp)
    votes = imp.get("votes") or {}

    for p in room["players"]:
        pid = p["id"]
        if pid in waiting_ids:
            p["lastDelta"] = 0
            continue
        is_imp = pid in imposter_ids
        delta = 0
        if winner_side == "crew":
            if not is_imp:
                delta = 3 if votes.get(pid) in imposter_ids else 1
        else:
            if is_imp:
                delta = 4 if win_reason == "imposter_stole_win" else 3
        p["lastDelta"] = delta
        p["score"] += delta

    room["history"].append(
        {
            "round": room["round"],
            "prompt": f"{imp.get('categoryIcon', '')} {imp.get('secretWord', '')}".strip(),
            "winnerSide": winner_side,
            "winReason": win_reason,
        }
    )

    target = int(room.get("settings", {}).get("targetScore", 10) or 10)
    top_score = max((p["score"] for p in room["players"]), default=0)
    if top_score >= target and target > 0:
        room["winners"] = [
            {"id": p["id"], "name": p["name"], "score": p["score"], "color": p["color"]}
            for p in room["players"]
            if p["score"] == top_score
        ]
        room["phase"] = Phases.FINISHED
    else:
        room["phase"] = Phases.REVEAL
    room["roundEndsAt"] = None
    room["updatedAt"] = _now_ms()


def _serialize_imposter_for_client(room: Dict, viewer_id: str) -> Dict:
    """Strictly viewer-scoped Imposter Word state.

    Privacy invariants:
    - TV / non-playing Host NEVER receives secretWord, categoryName, or imposterIds before round result.
    - Imposter NEVER receives secretWord or other players' roles before round result.
    - Crewmate receives secretWord + category, NEVER imposterIds before round result.
    - Other players' votes are NEVER revealed before voting ends.
    """
    imp = room.get("imposter")
    packs = get_imposter_packs()
    if not imp:
        return {
            "packs": packs,
            "subPhase": "lobby",
        }

    viewer_player = next((p for p in room["players"] if p["id"] == viewer_id), None)
    sub_phase = imp.get("subPhase", "clues")
    is_round_over = (
        room["phase"] in (Phases.REVEAL, Phases.SCORED, Phases.FINISHED) and sub_phase == "result"
    )
    imposter_ids = list(imp.get("imposterIds") or [])
    waiting_ids = list(imp.get("waitingPlayerIds") or [])
    waiting_set = set(waiting_ids)
    is_waiting_viewer = viewer_id in waiting_set

    viewer_role = "spectator"
    viewer_word = ""
    viewer_category = ""
    viewer_category_icon = ""

    if viewer_player is not None:
        if is_waiting_viewer:
            viewer_role = "waiting"
            if is_round_over:
                viewer_word = imp.get("secretWord", "")
                viewer_category = imp.get("categoryName", "")
                viewer_category_icon = imp.get("categoryIcon", "")
        elif viewer_id in imposter_ids:
            viewer_role = "imposter"
            # Imposter NEVER sees secretWord until round is over!
            viewer_word = imp["secretWord"] if is_round_over else ""
            if imp.get("imposterHint") or is_round_over:
                viewer_category = imp.get("categoryName", "")
                viewer_category_icon = imp.get("categoryIcon", "")
        else:
            viewer_role = "crew"
            viewer_word = imp.get("secretWord", "")
            viewer_category = imp.get("categoryName", "")
            viewer_category_icon = imp.get("categoryIcon", "")
    elif is_round_over:
        viewer_word = imp.get("secretWord", "")
        viewer_category = imp.get("categoryName", "")
        viewer_category_icon = imp.get("categoryIcon", "")

    speaking_order = list(imp.get("speakingOrder") or [])
    votes_raw = imp.get("votes") or {}
    my_vote = votes_raw.get(viewer_id, "")
    active_ids = {p["id"] for p in room["players"] if p["id"] not in waiting_set}
    voted_count = sum(1 for pid in votes_raw if pid in active_ids)
    total_voters = len(active_ids)

    return {
        "packs": packs,
        "packId": imp.get("packId", "mix"),
        "subPhase": sub_phase,
        "imposterCount": int(imp.get("imposterCount", 1)),
        "imposterHint": bool(imp.get("imposterHint", True)),
        "speakingOrder": speaking_order,
        "startPlayerId": imp.get("startPlayerId", ""),
        "speakerIndex": int(imp.get("speakerIndex", 0)),
        "clues": dict(imp.get("clues") or {}),
        "votedCount": voted_count,
        "totalVoters": total_voters,
        "myVote": my_vote,
        "waitingPlayerIds": waiting_ids,
        "viewerWaiting": is_waiting_viewer,
        # Strictly scoped private viewer fields
        "viewerRole": viewer_role,
        "secretWord": imp.get("secretWord", "") if is_round_over else viewer_word,
        "categoryName": imp.get("categoryName", "") if is_round_over else viewer_category,
        "categoryIcon": imp.get("categoryIcon", "") if is_round_over else viewer_category_icon,
        # Revealed only after voting / round end
        "caughtImposterId": imp.get("caughtImposterId", "") if sub_phase in ("last_chance", "result") else "",
        "imposterCaught": bool(imp.get("imposterCaught", False)) if sub_phase in ("last_chance", "result") else False,
        "accusedId": imp.get("accusedId", "") if sub_phase in ("last_chance", "result") else "",
        "imposterIds": imposter_ids if is_round_over else [],
        "votes": dict(votes_raw) if is_round_over else {},
        "voteCounts": dict(imp.get("voteCounts") or {}) if sub_phase in ("last_chance", "result") else {},
        "lastChanceGuess": imp.get("lastChanceGuess", "") if is_round_over else "",
        "lastChanceCorrect": bool(imp.get("lastChanceCorrect", False)) if is_round_over else False,
        "winnerSide": imp.get("winnerSide", "") if is_round_over else "",
        "winReason": imp.get("winReason", "") if is_round_over else "",
    }

