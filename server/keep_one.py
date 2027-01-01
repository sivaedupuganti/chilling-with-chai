"""Rules for Keep One (template `keep-one`).

Each round has two steps. In WRITING every player secretly picks two cards, which are then shown to
the room. In VOTING every player secretly keeps one of those two. The lowest kept card that nobody
else kept scores a point.

A player's two cards are held in `answer` and the kept one in `vote`, so the room's usual privacy
rules and timers apply.
"""

import random
from typing import Dict, List, Optional

TEMPLATE = "keep-one"
ROUND_CHOICES = (5, 7, 10)
DEFAULT_ROUNDS = 7
KEEP_SECONDS = 20


def is_keep_one(room: Dict) -> bool:
    return room.get("template") == TEMPLATE


def total_rounds(room: Dict) -> int:
    return int((room.get("settings") or {}).get("roundCount") or DEFAULT_ROUNDS)


def is_last_round(room: Dict) -> bool:
    return int(room.get("round") or 0) >= total_rounds(room)


def hand_size(player_count: int) -> int:
    if player_count <= 8:
        return 8
    return 12 if player_count <= 16 else 20


def new_state(player_count: int) -> Dict:
    return {"handSize": hand_size(player_count), "result": None}


def _size(room: Dict) -> int:
    return int((room.get("keepOne") or {}).get("handSize") or hand_size(len(room["players"])))


def cards_of(player: Dict) -> List[int]:
    """The two cards this player showed, or picked and has not shown yet."""
    try:
        cards = [int(part) for part in str(player.get("answer") or "").split(",")]
    except ValueError:
        return []
    return cards if len(cards) == 2 else []


def kept_card(player: Dict) -> int:
    vote = str(player.get("vote") or "")
    return int(vote) if vote.isdigit() else 0


def pick_two(room: Dict, player: Dict, raw: str) -> bool:
    parts = [p.strip() for p in str(raw or "").split(",")]
    if len(parts) != 2 or not all(p.isascii() and p.isdigit() and len(p) <= 2 for p in parts):
        return False
    cards = sorted(int(p) for p in parts)
    if cards[0] == cards[1] or cards[0] < 1 or cards[1] > _size(room):
        return False
    player["answer"] = f"{cards[0]},{cards[1]}"
    player["locked"] = True
    return True


def keep(room: Dict, player: Dict, raw: str) -> bool:
    card = str(raw or "").strip()
    if card not in [str(c) for c in cards_of(player)]:
        return False
    player["vote"] = card
    return True


def start_keeping(room: Dict) -> bool:
    """Show the cards. False when nobody showed any, so there is nothing to keep."""
    for p in room["players"]:
        if not p.get("locked"):
            p["answer"] = ""
        p["vote"] = ""
    return any(cards_of(p) for p in room["players"])


def all_kept(room: Dict) -> bool:
    """Everybody who is here and showed cards has kept one."""
    holders = [p for p in room["players"] if p.get("connected", True) and cards_of(p)]
    return bool(holders) and all(kept_card(p) for p in holders)


def score_round(room: Dict) -> None:
    counts: Dict[int, int] = {}
    for p in room["players"]:
        card = kept_card(p)
        if card:
            counts[card] = counts.get(card, 0) + 1
    winning = min((card for card, n in counts.items() if n == 1), default=0)
    picks = []
    winner_id = ""
    for p in room["players"]:
        card = kept_card(p)
        won = bool(winning) and card == winning
        p["lastDelta"] = 1 if won else 0
        p["score"] += p["lastDelta"]
        if won:
            winner_id = p["id"]
        if card:
            picks.append({"playerId": p["id"], "card": card, "count": counts[card]})
    room["keepOne"]["result"] = {"winningCard": winning, "winnerId": winner_id, "picks": picks}


def pick_winners(room: Dict) -> List[Dict]:
    highest = max((p["score"] for p in room["players"]), default=0)
    return [
        {"id": p["id"], "name": p["name"], "color": p["color"], "score": p["score"]}
        for p in room["players"]
        if highest and p["score"] == highest
    ]


def bot_pick(room: Dict) -> str:
    return ",".join(str(c) for c in random.sample(range(1, _size(room) + 1), 2))


def serialize_for_client(room: Dict, viewer_id: str, picking: bool, keeping: bool) -> Dict:
    state = room.get("keepOne") or new_state(len(room["players"]))
    players = []
    for p in room["players"]:
        mine = p["id"] == viewer_id
        cards = cards_of(p)
        kept = kept_card(p)
        players.append(
            {
                "id": p["id"],
                "submitted": bool(p.get("locked")) if picking else bool(cards),
                "shownCards": cards if (mine or not picking) and (p.get("locked") or not picking) else [],
                "keptCard": kept if not picking and (mine or not keeping) and kept else None,
                "keptSubmitted": bool(kept) and not picking,
            }
        )
    viewer: Optional[Dict] = next((p for p in room["players"] if p["id"] == viewer_id), None)
    return {
        "handSize": int(state.get("handSize") or hand_size(len(room["players"]))),
        "totalRounds": total_rounds(room),
        "isLastRound": is_last_round(room),
        "players": players,
        "myCards": cards_of(viewer) if viewer else [],
        "result": None if picking or keeping else state.get("result"),
    }
