"""Rough place of an address, looked up on this server. The address is used and dropped, never kept.

The data is DB-IP Lite (https://db-ip.com, CC BY 4.0), two MaxMind DB files that server/geo_fetch.py
downloads when the image is built. Without the files every place is unknown.
"""

from __future__ import annotations

import ipaddress
import mmap
import os
import re
import struct
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

DATA_DIR = Path(__file__).resolve().parent / "geo_data"
FILES = {4: "dbip-city-ipv4.mmdb", 6: "dbip-city-ipv6.mmdb"}
_METADATA_MARK = b"\xab\xcd\xefMaxMind.com"
UNKNOWN = ("", "", "")


class Database:
    """A reader of the MaxMind DB file format: a tree over the bits of an address, then the records."""

    def __init__(self, path: Path) -> None:
        with open(path, "rb") as handle:
            self.data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        mark = self.data.rfind(_METADATA_MARK)
        if mark < 0:
            raise ValueError("not a MaxMind DB file")
        start = mark + len(_METADATA_MARK)
        meta, _ = self._decode(start, start)
        self.node_count = int(meta["node_count"])
        self.record_size = int(meta["record_size"])
        self.ip_version = int(meta["ip_version"])
        if self.record_size not in (24, 28, 32):
            raise ValueError("unsupported record size")
        self.node_bytes = self.record_size // 4
        self.records_at = self.node_count * self.node_bytes + 16

    def _child(self, node: int, side: int) -> int:
        at = node * self.node_bytes
        raw = self.data[at:at + self.node_bytes]
        if self.record_size == 28:
            high = raw[3] >> 4 if side == 0 else raw[3] & 0x0F
            return high << 24 | int.from_bytes(raw[:3] if side == 0 else raw[4:], "big")
        half = self.node_bytes // 2
        return int.from_bytes(raw[side * half:(side + 1) * half], "big")

    def get(self, packed: bytes) -> Any:
        """The record of a packed address, or None."""
        node = 0
        if self.ip_version == 6 and len(packed) == 4:
            packed = bytes(12) + packed
        for index in range(len(packed) * 8):
            if node >= self.node_count:
                break
            node = self._child(node, packed[index // 8] >> (7 - index % 8) & 1)
        if node <= self.node_count:
            return None
        value, _ = self._decode(self.records_at + node - self.node_count - 16, self.records_at)
        return value

    def _decode(self, at: int, base: int) -> Tuple[Any, int]:
        """The value at `at`, and where the next one starts. Pointers count from `base`."""
        control = self.data[at]
        at += 1
        kind = control >> 5
        if kind == 1:  # pointer
            size = (control >> 3) & 0x3
            raw = int.from_bytes(self.data[at:at + size + 1], "big")
            if size < 3:
                raw += ((control & 0x7) << (8 * (size + 1))) + (0, 2048, 526336)[size]
            value, _ = self._decode(base + raw, base)
            return value, at + size + 1
        if kind == 0:
            kind = 7 + self.data[at]
            at += 1
        size = control & 0x1F
        if size >= 29:
            extra = size - 28
            size = (29, 285, 65821)[extra - 1] + int.from_bytes(self.data[at:at + extra], "big")
            at += extra
        if kind == 7:  # map
            found = {}
            for _ in range(size):
                key, at = self._decode(at, base)
                found[key], at = self._decode(at, base)
            return found, at
        if kind == 11:  # array
            items = []
            for _ in range(size):
                item, at = self._decode(at, base)
                items.append(item)
            return items, at
        if kind == 14:  # boolean: the size is the value
            return bool(size), at
        raw = self.data[at:at + size]
        at += size
        if kind == 2:
            return raw.decode("utf-8"), at
        if kind == 3:
            return struct.unpack(">d", raw)[0], at
        if kind == 15:
            return struct.unpack(">f", raw)[0], at
        if kind == 8:
            return int.from_bytes(raw, "big", signed=size == 4), at
        if kind in (5, 6, 9, 10):
            return int.from_bytes(raw, "big"), at
        return raw, at


_databases: Dict[Tuple[str, int], Optional[Database]] = {}


def _database(version: int) -> Optional[Database]:
    folder = os.environ.get("GEO_DATA_DIR") or str(DATA_DIR)
    if (folder, version) not in _databases:
        try:
            _databases[(folder, version)] = Database(Path(folder) / FILES[version])
        except (OSError, ValueError, KeyError, IndexError):
            _databases[(folder, version)] = None
    return _databases[(folder, version)]


def lookup(ip: str) -> Tuple[str, str, str]:
    """(country code, region, city) of a public address; empty strings for what is not known."""
    try:
        address = ipaddress.ip_address((ip or "").strip())
        address = getattr(address, "ipv4_mapped", None) or address
        if not address.is_global:
            return UNKNOWN
        database = _database(address.version)
        record = database.get(address.packed) if database else None
        if not isinstance(record, dict):
            return UNKNOWN
        country, region, city = (str(record.get(key) or "").replace("|", " ").strip() for key in ("country_code", "state1", "city"))
        city = re.sub(r"\s*\(.*$", "", city)  # "London (Shadwell)" names a neighbourhood: keep the city only
        return country[:60], region[:60], city[:60]
    except Exception:  # a lookup must never get in the way of a visit or a game
        return UNKNOWN
