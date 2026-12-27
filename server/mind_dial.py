"""Rules for Mind Dial (template `mind-dial`).

One player, the clue giver, sees a secret spot between two opposites and gives a clue. The others
turn their dial to where they think the clue belongs. The spot and everyone's dial stay secret
until the reveal: only the clue giver receives the spot.

A round has two steps inside the WRITING phase: "clue", without a timer, and then "dial".
"""

import random
import re
from typing import Dict, List, Optional

TEMPLATE = "mind-dial"
TEAMS = ("red", "blue")
ROUND_CHOICES = (4, 8, 12, 16)  # Even, so that both teams get the same number of turns.
DEFAULT_ROUNDS = 8
MAX_CLUE_LENGTH = 60
STEP_CLUE = "clue"
STEP_DIAL = "dial"
# (largest distance from the spot, points, name)
ZONES = ((4, 4, "bullseye"), (10, 3, "close"), (17, 2, "near"))
STEAL_POINTS = 1


def is_mind_dial(room: Dict) -> bool:
    return room.get("template") == TEMPLATE


def is_team_mode(room: Dict) -> bool:
    return is_mind_dial(room) and bool((room.get("settings") or {}).get("teamMode"))


def new_state() -> Dict:
    return {
        "step": STEP_CLUE,
        "target": None,
        "clue": "",
        "clueGiverId": "",
        "team": "",
        "turnsGiven": {},
        "teamScores": {t: 0 for t in TEAMS},
        "result": None,
    }


def total_rounds(room: Dict) -> int:
    return int((room.get("settings") or {}).get("roundCount") or DEFAULT_ROUNDS)


def is_last_round(room: Dict) -> bool:
    return int(room.get("round") or 0) >= total_rounds(room)


def points_for_distance(distance: float) -> int:
    return next((points for limit, points, _name in ZONES if distance <= limit), 0)


def parse_position(raw: object) -> Optional[int]:
    """A dial position from 0 (left end) to 100 (right end)."""
    try:
        value = int(str(raw).strip())
    except ValueError:
        return None
    return value if 0 <= value <= 100 else None


def start_problem(room: Dict) -> str:
    """Why the teams cannot play yet, or an empty string."""
    if is_team_mode(room) and any(sum(p.get("team") == t for p in room["players"]) < 2 for t in TEAMS):
        return "Each team needs at least 2 players: one gives the clue and one turns the dial."
    return ""


# ---------------------------------------------------------------------------
# Turns
# ---------------------------------------------------------------------------


def _choose_clue_giver(room: Dict, state: Dict, skip_id: str = "") -> str:
    """Whoever gave the fewest clues so far. Someone who is not connected goes last."""
    candidates = [p for p in room["players"] if p["id"] != skip_id] or list(room["players"])
    if state["team"]:
        candidates = [p for p in candidates if p.get("team") == state["team"]] or candidates
    if not candidates:
        return ""
    best = min(candidates, key=lambda p: (not p.get("connected", True), state["turnsGiven"].get(p["id"], 0)))
    return best["id"]


def _begin_clue_step(room: Dict, state: Dict) -> None:
    state.update(step=STEP_CLUE, target=random.randint(3, 97), clue="", result=None)
    room["roundEndsAt"] = None
    for p in room["players"]:
        p["answer"] = ""
        p["locked"] = False
        p["lastDelta"] = 0


def begin_round(room: Dict) -> None:
    state = room.get("mindDial") or new_state()
    room["mindDial"] = state
    state["team"] = TEAMS[(int(room["round"]) - 1) % len(TEAMS)] if is_team_mode(room) else ""
    room["activeTurnTeam"] = state["team"]
    state["clueGiverId"] = _choose_clue_giver(room, state)
    _count_turn(state, 1)
    _begin_clue_step(room, state)


def _count_turn(state: Dict, change: int) -> None:
    giver = state["clueGiverId"]
    state["turnsGiven"][giver] = max(0, state["turnsGiven"].get(giver, 0) + change)


def restart_with_new_card(room: Dict) -> None:
    """The card changed: same clue giver, new secret spot."""
    _begin_clue_step(room, room["mindDial"])


def pass_clue(room: Dict) -> bool:
    """Someone else gives the clue. The old clue giver knows the spot, so there is a new one."""
    state = room["mindDial"]
    if state["step"] != STEP_CLUE or len(room["players"]) < 2:
        return False
    old = state["clueGiverId"]
    _count_turn(state, -1)
    state["clueGiverId"] = _choose_clue_giver(room, state, skip_id=old)
    _count_turn(state, 1)
    _begin_clue_step(room, state)
    return True


def forget_player(room: Dict, player_id: str, writing: bool) -> None:
    state = room.get("mindDial")
    if not state:
        return
    if state.get("result"):
        state["result"]["pins"] = [pin for pin in state["result"]["pins"] if pin["playerId"] != player_id]
    if writing and state["clueGiverId"] == player_id and state["step"] == STEP_CLUE:
        state["clueGiverId"] = _choose_clue_giver(room, state)
        _count_turn(state, 1)
        _begin_clue_step(room, state)


def is_clue_giver(room: Dict, player_id: str) -> bool:
    return bool(player_id) and (room.get("mindDial") or {}).get("clueGiverId") == player_id


def may_change_card(room: Dict, player_id: str) -> bool:
    """The clue giver may swap a card that they have no clue for."""
    return is_clue_giver(room, player_id) and room["mindDial"]["step"] == STEP_CLUE


def give_clue(room: Dict, clue: str) -> str:
    """Save the clue and open the dials. Returns what is wrong with the clue, or an empty string.

    An empty clue means that the clue giver says it out loud.
    """
    state = room["mindDial"]
    if state["step"] != STEP_CLUE:
        return "The clue is already out."
    clean = " ".join(str(clue or "").split())[:MAX_CLUE_LENGTH]
    if clean and not re.search(r"[^\W\d_]", clean):
        return "Use words for your clue, not a number."
    state["clue"] = clean
    state["step"] = STEP_DIAL
    for p in room["players"]:
        p["locked"] = p["id"] == state["clueGiverId"]
    return ""


def set_dial(room: Dict, player: Dict, raw: object, lock: bool) -> bool:
    """Keep a dial position. An unlocked one still counts when the time runs out."""
    position = parse_position(raw)
    if position is None or room["mindDial"]["step"] != STEP_DIAL or is_clue_giver(room, player["id"]):
        return False
    player["answer"] = str(position)
    player["locked"] = lock
    return True


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _half_up(value: float) -> int:
    return int(value + 0.5)


def _score_teams(room: Dict, state: Dict, pins: List[Dict]) -> List[Dict]:
    """Each team's needle is the middle of its dials. The other team steals a point if it is closer."""
    needles = {}
    for team in TEAMS:
        values = [pin["value"] for pin in pins if pin["team"] == team]
        if values:
            value = _half_up(sum(values) / len(values))
            needles[team] = {"team": team, "value": value, "distance": abs(value - state["target"]), "points": 0}
    mine = needles.get(state["team"])
    if mine:
        mine["points"] = points_for_distance(mine["distance"])
    for team, needle in needles.items():
        if team != state["team"] and (needle["distance"] < mine["distance"] if mine else points_for_distance(needle["distance"])):
            needle["points"] = STEAL_POINTS
        state["teamScores"][team] += needle["points"]
    for p in room["players"]:
        p["lastDelta"] = needles.get(p.get("team"), {}).get("points", 0)
        p["score"] = state["teamScores"].get(p.get("team"), 0)
    return list(needles.values())


def score_round(room: Dict) -> None:
    state = room["mindDial"]
    target = state["target"]
    pins = []
    for p in room["players"]:
        p["lastDelta"] = 0
        value = parse_position(p.get("answer"))
        if value is None or is_clue_giver(room, p["id"]):
            continue
        pins.append(
            {
                "playerId": p["id"],
                "team": p.get("team", ""),
                "value": value,
                "points": points_for_distance(abs(value - target)),
            }
        )
    needles: List[Dict] = []
    bonus = 0
    if is_team_mode(room):
        needles = _score_teams(room, state, pins)
    else:
        by_id = {pin["playerId"]: pin["points"] for pin in pins}
        if pins:
            bonus = _half_up(sum(by_id.values()) / len(pins))
        for p in room["players"]:
            p["lastDelta"] = bonus if is_clue_giver(room, p["id"]) else by_id.get(p["id"], 0)
            p["score"] += p["lastDelta"]
    pins.sort(key=lambda pin: abs(pin["value"] - target))
    state["result"] = {"target": target, "pins": pins, "needles": needles, "clueGiverBonus": bonus}


def pick_winners(room: Dict) -> List[Dict]:
    highest = max((p["score"] for p in room["players"]), default=0)
    return [
        {"id": p["id"], "name": p["name"], "color": p["color"], "team": p.get("team", ""), "score": p["score"]}
        for p in room["players"]
        if highest and p["score"] == highest
    ]


def winning_teams(room: Dict) -> List[str]:
    scores = room["mindDial"]["teamScores"]
    highest = max(scores.values())
    return [t for t in TEAMS if highest and scores[t] == highest] if is_team_mode(room) else []


# ---------------------------------------------------------------------------
# What each viewer may see
# ---------------------------------------------------------------------------


def serialize_for_client(room: Dict, viewer_id: str, writing: bool) -> Dict:
    state = room.get("mindDial") or new_state()
    giver = next((p for p in room["players"] if p["id"] == state["clueGiverId"]), None)
    names = {p["id"]: p for p in room["players"]}
    result = None
    if state["result"] and not writing:
        result = {
            **state["result"],
            "pins": [
                {**pin, "name": names[pin["playerId"]]["name"], "color": names[pin["playerId"]]["color"]}
                for pin in state["result"]["pins"]
                if pin["playerId"] in names
            ],
        }
    return {
        "totalRounds": total_rounds(room),
        "isLastRound": is_last_round(room),
        "step": state["step"],
        "team": state["team"],
        "clueGiverId": giver["id"] if giver else "",
        "clueGiverName": giver["name"] if giver else "",
        "clue": state["clue"],
        "zones": [{"limit": limit, "points": points, "name": name} for limit, points, name in ZONES],
        # Only the clue giver may know the secret spot before the reveal.
        "secretTarget": state["target"] if writing and giver and giver["id"] == viewer_id else None,
        "result": result,
    }
