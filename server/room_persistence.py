"""Per-room atomic snapshot persistence for zero-downtime Blue/Green handoffs.

Each active room is stored as `<ARCADE_DATA_DIR>/rooms/<CODE>.json` on the
shared GCS FUSE volume (`/data` on Cloud Run). Because every room owns its own
file, Blue and Green revisions never race on a single monolithic file:
  - Active rooms flush lazily (debounced) and immediately on SIGTERM.
  - When traffic flips from Blue to Green, Green lazily hydrates any live room
    on its first SSE reconnect, preview, or action request — preserving scores,
    players, decks, answers, and timers without kicking anyone out.
"""

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Dict, Optional, Set

DATA_DIR = Path(os.environ.get("ARCADE_DATA_DIR") or (Path(__file__).resolve().parent.parent / "data"))
ROOMS_DIR = DATA_DIR / "rooms"
ROOM_TTL_MS = 4 * 60 * 60 * 1000  # Matches 4-hour room inactivity expiry in app.py
_VALID_CODE_RE = re.compile(r"^[A-Z0-9]{2,8}$")


class RoomSnapshotStore:
    """Thread-safe per-room JSON snapshot store with dirty tracking."""

    def __init__(self, rooms_dir: Optional[Path] = None):
        self.rooms_dir = Path(rooms_dir) if rooms_dir is not None else ROOMS_DIR
        self._lock = threading.RLock()
        self._dirty: Set[str] = set()
        self._deleted: Set[str] = set()

    @staticmethod
    def _clean_code(code: str) -> str:
        c = str(code or "").strip().upper()
        return c if _VALID_CODE_RE.match(c) else ""

    def _path_for(self, code: str) -> Path:
        return self.rooms_dir / f"{code}.json"

    def mark_dirty(self, code: str) -> None:
        c = self._clean_code(code)
        if not c:
            return
        with self._lock:
            self._deleted.discard(c)
            self._dirty.add(c)

    def mark_deleted(self, code: str) -> None:
        c = self._clean_code(code)
        if not c:
            return
        with self._lock:
            self._dirty.discard(c)
            self._deleted.add(c)

    @staticmethod
    def serialize_room(room: Dict) -> Dict:
        """Convert an in-memory room dict into a strictly JSON-serializable snapshot."""
        snap = {}
        for k, v in room.items():
            if k == "starshotInFlight":
                continue
            if k == "starshotLiveCache":
                entries = []
                if isinstance(v, dict):
                    for key_tuple, verdict in v.items():
                        if isinstance(key_tuple, (tuple, list)) and len(key_tuple) == 2:
                            entries.append([str(key_tuple[0]), str(key_tuple[1]), verdict])
                snap["starshotLiveCacheEntries"] = entries
                continue
            snap[k] = v
        snap["_snapshotAt"] = int(time.time() * 1000)
        return snap

    @staticmethod
    def deserialize_room(data: Dict) -> Optional[Dict]:
        """Restore a serialized room snapshot into the full in-memory room structure."""
        if not isinstance(data, dict) or not data.get("code"):
            return None
        room = {k: v for k, v in data.items() if k not in ("starshotLiveCacheEntries", "_snapshotAt")}
        live_cache = {}
        for item in data.get("starshotLiveCacheEntries") or []:
            if isinstance(item, list) and len(item) == 3:
                live_cache[(str(item[0]), str(item[1]))] = item[2]
        room["starshotLiveCache"] = live_cache
        room["starshotInFlight"] = set()
        return room

    def save_room(self, room: Dict) -> bool:
        """Atomically persist a single room snapshot to disk."""
        c = self._clean_code(room.get("code", ""))
        if not c or room.get("isPreview"):
            return False
        payload = self.serialize_room(room)
        target = self._path_for(c)
        try:
            self.rooms_dir.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            os.replace(str(tmp), str(target))
            with self._lock:
                self._dirty.discard(c)
                self._deleted.discard(c)
            return True
        except OSError:
            return False

    def delete_room(self, code: str) -> None:
        c = self._clean_code(code)
        if not c:
            return
        try:
            self._path_for(c).unlink(missing_ok=True)
        except OSError:
            pass
        with self._lock:
            self._dirty.discard(c)
            self._deleted.discard(c)

    def load_room(self, code: str, now_ms: Optional[int] = None, on_expired=None) -> Optional[Dict]:
        """Load a live room snapshot if present and not expired (> ROOM_TTL_MS)."""
        c = self._clean_code(code)
        if not c:
            return None
        path = self._path_for(c)
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        room = self.deserialize_room(raw)
        if not room:
            return None
        now = int(time.time() * 1000) if now_ms is None else now_ms
        updated_at = int(room.get("updatedAt") or room.get("createdAt") or 0)
        if updated_at and (now - updated_at) > ROOM_TTL_MS:
            if callable(on_expired):
                try:
                    on_expired(room)
                except Exception:
                    pass
            self.delete_room(c)
            return None
        return room

    def flush_dirty(self, rooms_map: Dict[str, Dict], force_all: bool = False) -> int:
        """Persist dirty (or all) rooms and delete expired snapshots. Returns count saved."""
        with self._lock:
            to_save = list(rooms_map.keys()) if force_all else list(self._dirty)
            to_delete = list(self._deleted)
            self._dirty.clear()
            self._deleted.clear()

        saved = 0
        for c in to_delete:
            if c not in rooms_map:
                self.delete_room(c)
        for c in to_save:
            room = rooms_map.get(c)
            if room and not room.get("isPreview"):
                if self.save_room(room):
                    saved += 1
        return saved

    def cleanup_expired_files(
        self,
        now_ms: Optional[int] = None,
        on_expired=None,
        skip_codes=None,
    ) -> int:
        """Delete stale snapshot files older than ROOM_TTL_MS."""
        if not self.rooms_dir.is_dir():
            return 0
        now = int(time.time() * 1000) if now_ms is None else now_ms
        skip = {self._clean_code(c) for c in (skip_codes or ()) if c}
        removed = 0
        try:
            for p in self.rooms_dir.glob("*.json"):
                if self._clean_code(p.stem) in skip:
                    continue
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    updated_at = int(raw.get("updatedAt") or raw.get("createdAt") or 0)
                    if updated_at and (now - updated_at) > ROOM_TTL_MS:
                        if callable(on_expired):
                            try:
                                on_expired(raw)
                            except Exception:
                                pass
                        p.unlink(missing_ok=True)
                        removed += 1
                except (OSError, ValueError):
                    pass
        except OSError:
            pass
        return removed


room_snapshots = RoomSnapshotStore()
