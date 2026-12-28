"""Daily totals of where players are: country, region and city, never anything about one person.

The data is {day: {"CC|region|city": {"visits": n, "devices": n, "rooms": n}}}.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Tuple

COUNTS = ("visits", "devices", "rooms")
MIN_DEVICES = 5  # a region or city below this is shown as "Other"
MAX_PLACES_PER_DAY = 1000
LEVELS = (("countries", 1), ("regions", 2), ("cities", 3))


def add(days: Dict, day: str, place: Tuple[str, str, str], cutoff: str, **counts: int) -> None:
    today = days.setdefault(day, {})
    key = "|".join(place)
    if key not in today and len(today) >= MAX_PLACES_PER_DAY:
        key = "||"
    row = today.setdefault(key, dict.fromkeys(COUNTS, 0))
    for name in COUNTS:
        row[name] += int(counts.get(name, 0))
    for old in [d for d in days if d < cutoff]:
        del days[old]


def _table(days: Dict, wanted: Iterable[str], depth: int) -> List[Dict]:
    """Rows of one level. A device that returns on another day is counted again, so a region or city is named
    only when at least MIN_DEVICES different devices were there on one day."""
    totals: Dict[Tuple[str, ...], Dict[str, int]] = {}
    busiest: Dict[Tuple[str, ...], int] = {}
    for day in wanted:
        devices_today: Dict[Tuple[str, ...], int] = {}
        for key, row in (days.get(day) or {}).items():
            place = tuple(key.split("|")[:depth])
            total = totals.setdefault(place, dict.fromkeys(COUNTS, 0))
            for name in COUNTS:
                total[name] += row.get(name, 0)
            devices_today[place] = devices_today.get(place, 0) + row.get("devices", 0)
        for place, count in devices_today.items():
            busiest[place] = max(busiest.get(place, 0), count)

    shown: Dict[Tuple[str, ...], Dict[str, int]] = {}
    for place, total in totals.items():
        if depth > 1 and any(place[1:]) and busiest[place] < MIN_DEVICES:
            place = (place[0],) + ("Other",) * (depth - 1)
        row = shown.setdefault(place, dict.fromkeys(COUNTS, 0))
        for name in COUNTS:
            row[name] += total[name]

    names = ("country", "region", "city")[:depth]
    rows = [{**{n: v or "Unknown" for n, v in zip(names, place)}, **row} for place, row in shown.items()]
    return sorted(rows, key=lambda r: (-r["devices"], -r["visits"], [r[n] for n in names]))


def report(days: Dict, day_keys: List[str]) -> Dict:
    """Tables for the last 30 days, the last 7 and each day that has something. `day_keys` ends with today."""
    periods = {"30d": day_keys[-30:], "7d": day_keys[-7:]}
    periods.update({day: [day] for day in day_keys[-30:] if days.get(day)})
    return {
        "minDevices": MIN_DEVICES,
        "periods": {
            name: {level: _table(days, wanted, depth) for level, depth in LEVELS}
            for name, wanted in periods.items()
        },
    }
