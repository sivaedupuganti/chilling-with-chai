"""A browser's clientId is the key to its player, so no other browser may ever receive it.

Rooms still know players by their keys. This module is the border: room state that goes out shows
every other player under a public id made from their key, and a public id that comes back in (the host
removing a player, say) is turned into the key again. A browser sees its own player under its key.
"""

import hashlib
import re
from typing import Any, Dict, List

from server import most_likely

# What a browser makes up for itself. Shorter or spaced strings could collide with words in a game.
_KEY_SHAPE = re.compile(r"[A-Za-z0-9_-]{16,128}\Z")
_ID_FIELDS = ("playerId", "targetId", "entryId")


def public_id(key: str) -> str:
    return "p-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _known_keys(room: Dict) -> List[str]:
    """Every key the room has seen, also of players who left and may still show up in results."""
    known = room.setdefault("knownKeys", [])
    for key in [room.get("hostId")] + [p.get("id") for p in room.get("players") or []]:
        if key and key not in known and _KEY_SHAPE.match(key):
            known.append(key)
    return known


def _replace(value: Any, ids: Dict[str, str]) -> Any:
    if isinstance(value, str):
        return ids.get(value, value)
    if isinstance(value, dict):
        return {_replace(k, ids): _replace(v, ids) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_replace(v, ids) for v in value]
    return value


def hide_keys(room: Dict, view: Dict, viewer_key: str) -> Dict:
    """`view` of the room, with no key in it except the viewer's own."""
    return _replace(view, {key: public_id(key) for key in _known_keys(room) if key != viewer_key})


def keys_from_ids(room: Dict, data: Dict) -> Dict:
    """An action with the public ids it names turned back into keys."""
    keys = {public_id(key): key for key in _known_keys(room)}
    # In Most Likely To the answer is the player picked. In other games it is what somebody typed.
    fields = _ID_FIELDS + (("answer",) if most_likely.is_most_likely(room) else ())
    named = {field: keys[data[field]] for field in fields if isinstance(data.get(field), str) and data[field] in keys}
    return {**data, **named} if named else data
