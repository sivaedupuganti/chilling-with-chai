"""Rules for Most Likely To (template `most-likely`).

Votes are secret for good. Whoever picked the most-voted player scores, so a score that changes
after a round would show who that person voted for. Each player therefore sees only their own
score until the game is over.
"""

from typing import Dict, List, Optional

TEMPLATE = "most-likely"
ROUND_CHOICES = (5, 10, 15, 20)
DEFAULT_ROUNDS = 10
# The screens show who has voted, so the result of a single vote would give it away.
MIN_VOTES = 2


def is_most_likely(room: Dict) -> bool:
    return room.get("template") == TEMPLATE


def new_state() -> Dict:
    return {"result": None, "titles": []}


def total_rounds(room: Dict) -> int:
    return int((room.get("settings") or {}).get("roundCount") or DEFAULT_ROUNDS)


def is_last_round(room: Dict) -> bool:
    return int(room.get("round") or 0) >= total_rounds(room)


def cast_vote(room: Dict, player: Dict, target_id: str) -> bool:
    """Secretly pick a player. A second pick replaces the first."""
    target = str(target_id or "").strip()
    if not any(p["id"] == target for p in room["players"]):
        return False
    player["vote"] = target
    player["locked"] = True
    return True


def count_votes(room: Dict) -> None:
    """Count the round once: keep the totals, give the points and titles, forget the votes."""
    state = room.get("mostLikely") or new_state()
    votes = {p["id"]: 0 for p in room["players"]}
    for p in room["players"]:
        if p.get("vote") in votes:
            votes[p["vote"]] += 1
    cast = sum(votes.values())
    top = max(votes.values(), default=0) if cast >= MIN_VOTES else 0
    top_ids = [pid for pid, count in votes.items() if top and count == top]
    card = room.get("currentPrompt") or {}
    totals = []
    for p in room["players"]:
        scored = bool(top_ids) and p.get("vote") in top_ids
        p["lastDelta"] = 1 if scored else 0
        p["score"] += p["lastDelta"]
        p["vote"] = ""
        if top and votes[p["id"]]:
            totals.append({"playerId": p["id"], "name": p["name"], "color": p["color"], "votes": votes[p["id"]]})
        if p["id"] in top_ids:
            state["titles"].append(
                {"playerId": p["id"], "title": str(card.get("title") or "Room Favorite"), "text": str(card.get("text") or "")}
            )
    totals.sort(key=lambda t: (-t["votes"], t["name"].lower()))
    state["result"] = {"votesCast": cast, "topIds": top_ids, "totals": totals}
    room["mostLikely"] = state


def pick_winners(room: Dict) -> List[Dict]:
    highest = max((p["score"] for p in room["players"]), default=0)
    return [
        {"id": p["id"], "name": p["name"], "color": p["color"], "score": p["score"]}
        for p in room["players"]
        if highest and p["score"] == highest
    ]


def forget_player(room: Dict, player_id: str) -> None:
    """Someone left: whoever picked them can pick again."""
    for p in room["players"]:
        if p.get("vote") == player_id:
            p["vote"] = ""
            p["locked"] = False
    state = room.get("mostLikely")
    if state:
        state["titles"] = [t for t in state["titles"] if t["playerId"] != player_id]


def rename_in_result(room: Dict, player: Dict) -> None:
    for t in (((room.get("mostLikely") or {}).get("result") or {}).get("totals")) or []:
        if t["playerId"] == player["id"]:
            t["name"] = player["name"]


def hide_scores(players_out: List[Dict], viewer_id: str, finished: bool) -> List[Dict]:
    """Everyone's score is shown at the end. Before that, and for the last point, only your own."""
    for p in players_out:
        if p["id"] != viewer_id:
            p["lastDelta"] = 0
            if not finished:
                p["score"] = 0
    if not finished:
        # A list sorted by score would give the scores away.
        players_out.sort(key=lambda p: (p["name"].lower(), p["id"]))
    return players_out


def serialize_for_client(room: Dict, viewer_id: str, phase_is_voting: bool, finished: bool) -> Dict:
    state = room.get("mostLikely") or new_state()
    viewer: Optional[Dict] = next((p for p in room["players"] if p["id"] == viewer_id), None)
    titles: List[Dict] = []
    if finished:
        for p in room["players"]:
            won = [{"title": t["title"], "text": t["text"]} for t in state["titles"] if t["playerId"] == p["id"]]
            titles.append({"playerId": p["id"], "name": p["name"], "color": p["color"], "titles": won})
        titles.sort(key=lambda t: (-len(t["titles"]), t["name"].lower()))
    return {
        "totalRounds": total_rounds(room),
        "isLastRound": is_last_round(room),
        "myVote": str(viewer.get("vote") or "") if viewer and phase_is_voting else "",
        "result": None if phase_is_voting else state.get("result"),
        "titles": titles,
    }
