"""Privacy-safe audience, device, retention, peak-hour, and connection insights.

All raw User-Agent strings, IANA timezones, landing URLs, and device IDs are
normalized or hashed in memory before anything is persisted as daily counters.
"""

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Set
from urllib.parse import urlparse

MIN_COHORT_UNIQUE_DEVICES = 5
MAX_DEVICES_PER_DAY = 5000
MAX_LANG_KEYS_PER_DAY = 100
MAX_TZ_KEYS_PER_DAY = 50
MAX_LANDING_PATHS_PER_DAY = 100
TOP_LANDING_PATHS_LIMIT = 8

DEVICE_BUCKETS = ("ios", "android", "desktop", "tv")
DEVICE_LABELS: Dict[str, str] = {
    "ios": "iOS",
    "android": "Android",
    "desktop": "Desktop",
    "tv": "TV / Host Display",
}
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

KNOWN_GAME_SLUGS: Set[str] = {
    "great-minds",
    "think-alike",
    "starshot",
    "shooting-stars",
    "melody-movie-maestro",
    "melody-maestro",
    "trivia-showdown",
    "flag-quest",
    "quick-bluff",
    "english-codenames",
    "code-rush",
    "telugu-codenames",
    "telugu-code-rush",
    "imposter-word",
    "most-likely-to",
    "keep-one",
    "mind-dial",
    "hidden-artist",
    "bubble-hop",
}

KNOWN_OCCASION_PATHS = frozenset({
    "/holiday-party-games",
    "/family-game-night",
    "/indian-family-party-games",
    "/sankranti-games",
})

KNOWN_SITE_PATHS: Dict[str, str] = {
    "/feedback": "/feedback",
    "/report": "/feedback",
    "/bugs": "/feedback",
    "/ideas": "/feedback",
    "/privacy": "/privacy",
    "/about": "/about",
    "/how-to-play": "/how-to-play",
}

# Single robot / automation User-Agent test shared across the whole app.
# Specifically avoids matching Cubot Android phones (e.g. "CUBOT P80") via (?<!cu)bot\b.
AUTOMATED_AGENT_PATTERN = (
    r"^$|(?<!cu)bot\b|crawl|spider|headless|lighthouse|playwright|puppeteer|selenium|webdriver|phantomjs|cypress"
    r"|chillingwithchai-gameplayvalidator/|chillingwithchai-live/"
    r"|python-|curl/|wget/|httpx/|aiohttp/|go-http-client|node-fetch|undici|postmanruntime|insomnia/"
    r"|googlehc|kube-probe|cloud-scheduler|healthcheck|pingdom|statuscake|datadog|pagespeed|gtmetrix"
    r"|^whatsapp/|facebookexternalhit|bingpreview|slurp|yandexbot|yandeximages|yandexmetrika|yandex\.com/bots|chatgpt-user|anthropic-ai"
)
AUTOMATED_AGENT_RE = re.compile(AUTOMATED_AGENT_PATTERN, re.I)

_TV_VIEW_MODES = frozenset({
    "tv",
    "display",
    "host_tv",
    "host-tv",
    "host_display",
    "host-display",
    "tv_display",
    "tv-display",
    "shared_tv",
})

_TV_UA_TOKENS = (
    "smart-tv",
    "smarttv",
    "googletv",
    "android tv",
    "appletv",
    "apple tv",
    "firetv",
    "crkey",
    "tizen",
    "web0s",
    "webos",
    "roku",
    "bravia",
    "viera",
    "netcast",
    "hbbtv",
    "xbox",
    "playstation",
    "nintendo",
    "aftt",
    "aftb",
    "aftm",
    "afts",
    "aftk",
    "aftn",
    "aftmm",
    "aftss",
)

_IOS_UA_TOKENS = ("iphone", "ipad", "ipod", "crios/", "fxios/", "iphone os", "cpu os ")

_LANG_SUBTAG_RE = re.compile(r"^[a-z]{2,3}$")
_REGION_SUBTAG_RE = re.compile(r"^[a-z]{2}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")

_NORTH_AMERICA_EXACT = frozenset({
    "america/new_york",
    "america/detroit",
    "america/chicago",
    "america/menominee",
    "america/denver",
    "america/boise",
    "america/phoenix",
    "america/los_angeles",
    "america/anchorage",
    "america/juneau",
    "america/sitka",
    "america/metlakatla",
    "america/yakutat",
    "america/nome",
    "america/adak",
    "america/toronto",
    "america/nipigon",
    "america/thunder_bay",
    "america/iqaluit",
    "america/pangnirtung",
    "america/atikokan",
    "america/winnipeg",
    "america/rainy_river",
    "america/resolute",
    "america/rankin_inlet",
    "america/regina",
    "america/swift_current",
    "america/edmonton",
    "america/cambridge_bay",
    "america/yellowknife",
    "america/inuvik",
    "america/creston",
    "america/dawson_creek",
    "america/fort_nelson",
    "america/whitehorse",
    "america/dawson",
    "america/vancouver",
    "america/halifax",
    "america/glace_bay",
    "america/moncton",
    "america/goose_bay",
    "america/st_johns",
    "america/mexico_city",
    "america/cancun",
    "america/merida",
    "america/monterrey",
    "america/matamoros",
    "america/mazatlan",
    "america/chihuahua",
    "america/ojinaga",
    "america/hermosillo",
    "america/tijuana",
    "america/bahia_banderas",
    "america/ciudad_juarez",
    "pacific/honolulu",
    "est",
    "cst",
    "mst",
    "pst",
    "est5edt",
    "cst6cdt",
    "mst7mdt",
    "pst8pdt",
})

_NORTH_AMERICA_PREFIXES = (
    "america/indiana/",
    "america/kentucky/",
    "america/north_dakota/",
    "us/",
    "canada/",
    "mexico/",
)

_SOUTH_ASIA_EXACT = frozenset({
    "asia/kolkata",
    "asia/calcutta",
    "asia/colombo",
    "asia/kathmandu",
    "asia/katmandu",
    "asia/dhaka",
    "asia/dacca",
    "asia/karachi",
    "asia/thimphu",
    "asia/thimbu",
    "indian/maldives",
})

_MIDDLE_EAST_ASIA_EXACT = frozenset({
    "asia/dubai",
    "asia/riyadh",
    "asia/qatar",
    "asia/bahrain",
    "asia/kuwait",
    "asia/muscat",
    "asia/jerusalem",
    "asia/tel_aviv",
    "asia/amman",
    "asia/beirut",
    "asia/baghdad",
    "asia/tehran",
    "asia/aden",
    "asia/damascus",
    "asia/gaza",
    "asia/hebron",
    "asia/nicosia",
    "asia/baku",
    "asia/tbilisi",
    "asia/yerevan",
})

_EUROPE_EXACT = frozenset({
    "atlantic/reykjavik",
    "atlantic/canary",
    "atlantic/azores",
    "atlantic/madeira",
    "atlantic/faroe",
    "gb",
    "gb-eire",
    "eire",
    "wet",
    "cet",
    "met",
    "eet",
    "portugal",
    "poland",
    "turkey",
})

_UTC_EXACT = frozenset({
    "utc",
    "gmt",
    "etc/utc",
    "etc/gmt",
    "etc/gmt+0",
    "etc/gmt-0",
    "etc/gmt0",
    "etc/uct",
    "uct",
    "universal",
    "zulu",
})


def _pct(num: int, den: int, cap_100: bool = False) -> Optional[float]:
    if den <= 0:
        return None
    val = round((float(num) / float(den)) * 100.0, 1)
    if cap_100 and val > 100.0:
        return 100.0
    return val


def _header_get(headers: Optional[Dict], name: str) -> str:
    if not headers:
        return ""
    if hasattr(headers, "get"):
        val = headers.get(name)
        if val is not None:
            return str(val).strip()
        target = name.lower()
        for k, v in headers.items():
            if str(k).lower() == target:
                return str(v).strip()
    return ""


def hash_device_id(raw_id: object) -> str:
    """One-way 16-hex-char hash of the existing anonymous localStorage clientId."""
    clean = raw_id.strip() if isinstance(raw_id, str) else ""
    if not 8 <= len(clean) <= 120:
        return ""
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]


def is_bot_user_agent(user_agent: object) -> bool:
    """Return True if a User-Agent is missing or belongs to a crawler, monitor, or automation client."""
    return bool(AUTOMATED_AGENT_RE.search(str(user_agent or "").strip()))


def is_bot_or_automated(
    user_agent: object = "",
    headers: Optional[Dict] = None,
    body: Optional[Dict] = None,
) -> bool:
    """Identify bots, automated test runners, and preview/test payloads using one shared robot check."""
    auto_hdr = _header_get(headers, "X-Chai-Automation").lower()
    if auto_hdr in ("1", "true", "yes"):
        return True
    if isinstance(body, dict):
        if (
            body.get("testRoom") is True
            or body.get("isPreview") is True
            or body.get("isBot") is True
            or body.get("automated") is True
        ):
            return True
    ua = str(user_agent or "") or _header_get(headers, "User-Agent")
    return is_bot_user_agent(ua)


def classify_device_bucket(user_agent: object = "", view_mode: object = "") -> str:
    """Parse User-Agent and view mode in memory into one of 4 coarse buckets; discard raw UA."""
    vm = str(view_mode or "").strip().lower()
    if vm in _TV_VIEW_MODES:
        return "tv"
    ua = str(user_agent or "").lower()
    if any(tok in ua for tok in _TV_UA_TOKENS):
        return "tv"
    if any(tok in ua for tok in _IOS_UA_TOKENS):
        return "ios"
    if "android" in ua:
        return "android"
    return "desktop"


def normalize_language(raw_lang: object = "", accept_language: object = "") -> str:
    """Extract coarse BCP-47 primary tag (e.g. en-US, en-IN, te, hi); discard extras."""
    candidate = str(raw_lang or "").strip()
    if not candidate:
        candidate = str(accept_language or "").strip()
    if not candidate:
        return ""
    primary = candidate.split(",")[0].split(";")[0].strip().replace("_", "-")
    if not primary:
        return ""
    parts = [p for p in primary.split("-") if p]
    if not parts:
        return ""
    lang = parts[0].lower()
    if not _LANG_SUBTAG_RE.match(lang):
        return ""
    region = ""
    for sub in parts[1:]:
        sub_l = sub.lower()
        if len(sub_l) == 2 and _REGION_SUBTAG_RE.match(sub_l):
            region = sub_l.upper()
            break
    return f"{lang}-{region}" if region else lang


def normalize_timezone_region(raw_tz: object = "") -> str:
    """Map an IANA timezone string to a broad geographic region; discard raw city/zone."""
    tz = str(raw_tz or "").strip()
    if not tz:
        return ""
    low = tz.lower()
    if low in _UTC_EXACT:
        return "UTC"
    if low in _NORTH_AMERICA_EXACT or low.startswith(_NORTH_AMERICA_PREFIXES):
        return "North America"
    if low.startswith(("america/", "brazil/", "chile/")) or low in ("cuba", "jamaica"):
        return "Latin America"
    if low in _SOUTH_ASIA_EXACT:
        return "India / South Asia"
    if low.startswith("africa/") or low in _MIDDLE_EAST_ASIA_EXACT:
        return "Middle East & Africa"
    if low.startswith("asia/"):
        return "East & SE Asia"
    if low.startswith("europe/") or low in _EUROPE_EXACT:
        return "Europe"
    if low.startswith(("australia/", "pacific/")) or low in ("nz", "nz-chat"):
        return "Oceania"
    return "Other"


def normalize_landing_path(raw_path: object = "", known_slugs: Optional[Iterable[str]] = None) -> str:
    """Coarse landing path normalizer: /, /game/<slug>, /daily, /play, occasion/info pages, or Other.

    Never preserves query strings, fragments, room codes, or arbitrary segments.
    """
    text = str(raw_path or "").strip()
    if not text:
        return "/"
    if "://" in text:
        try:
            text = urlparse(text).path or "/"
        except Exception:
            text = "/"
    text = text.split("?", 1)[0].split("#", 1)[0].strip().lower()
    if not text:
        return "/"
    if not text.startswith("/"):
        text = "/" + text
    text = re.sub(r"/+", "/", text)
    if len(text) > 1 and text.endswith("/"):
        text = text.rstrip("/")

    if text == "/":
        return "/"
    if text == "/daily" or text.startswith("/daily/"):
        return "/daily"
    if (
        text == "/play"
        or text.startswith("/play/")
        or text == "/room"
        or text.startswith("/room/")
        or text == "/join"
        or text.startswith("/join/")
        or text in ("/tv", "/host")
    ):
        return "/play"
    if text.startswith(("/game/", "/games/")):
        rest = text.split("/", 3)
        slug = rest[2] if len(rest) >= 3 else ""
        allowed = set(KNOWN_GAME_SLUGS)
        if known_slugs:
            for s in known_slugs:
                clean_s = str(s or "").strip().lower()
                if clean_s:
                    allowed.add(clean_s)
        if _SLUG_RE.match(slug) and slug in allowed:
            return f"/game/{slug}"
        return "Other"
    if text in KNOWN_OCCASION_PATHS:
        return text
    if text in KNOWN_SITE_PATHS:
        return KNOWN_SITE_PATHS[text]
    return "Other"


def empty_daily_insights_bucket() -> Dict:
    """Fresh per-UTC-day insights bucket (pure daily aggregate counters for language/region)."""
    return {
        "deviceMix": {k: {"visits": 0, "joins": 0} for k in DEVICE_BUCKETS},
        "languages": {},
        "tzRegions": {},
        "roomStartHours": {},
        "hosts": [],
        "landingPaths": {},
        "dailyChallenge": {"started": 0, "completed": 0, "toMultiplayer": 0},
        "sse": {"rooms": 0, "reconnects": 0},
    }


def _aggregate_privacy_buckets(
    daily_insights: Dict,
    allowed_days: Set[str],
    counts_field: str,
    min_devices: int = MIN_COHORT_UNIQUE_DEVICES,
) -> Dict:
    """Apply the per-day min_devices floor before summing across allowed_days."""
    counts: Dict[str, int] = {}
    other_count = 0

    for day_str in allowed_days:
        bucket = daily_insights.get(day_str)
        if not isinstance(bucket, dict):
            continue
        raw_counts = bucket.get(counts_field)
        if isinstance(raw_counts, dict):
            for key, val in raw_counts.items():
                k = str(key or "").strip()
                if not k:
                    continue
                c = max(0, int(val or 0))
                if c <= 0:
                    continue
                if k == "Other" or c < min_devices:
                    other_count += c
                else:
                    counts[k] = counts.get(k, 0) + c

    kept: List[Dict] = [
        {
            "key": key,
            "label": key,
            "count": c,
        }
        for key, c in counts.items()
    ]

    kept.sort(key=lambda item: (-item["count"], item["label"]))
    if other_count > 0:
        kept.append(
            {
                "key": "Other",
                "label": "Other",
                "count": other_count,
            }
        )

    total_events = sum(item["count"] for item in kept)
    for item in kept:
        item["sharePct"] = _pct(item["count"], total_events)
    return {
        "totalEvents": total_events,
        "minCohortUniqueDevices": min_devices,
        "buckets": kept,
    }


def _aggregate_window(
    daily_insights: Dict,
    daily_devices: Dict,
    allowed_days: Set[str],
) -> Dict:
    # Multi-day device & host counts strictly within allowed_days (7d for 7d view, 30d for 30d view)
    device_days: Dict[str, int] = {}
    for day_str in allowed_days:
        devs = daily_devices.get(day_str)
        if isinstance(devs, dict):
            for dh in devs.keys():
                device_days[dh] = device_days.get(dh, 0) + 1

    unique_devices = len(device_days)
    returning_devices = sum(1 for cnt in device_days.values() if cnt >= 2)
    new_devices = unique_devices - returning_devices

    host_days: Dict[str, int] = {}
    for day_str in allowed_days:
        bucket = daily_insights.get(day_str)
        hosts = bucket.get("hosts") if isinstance(bucket, dict) else None
        if isinstance(hosts, list):
            for hh in set(str(x) for x in hosts if x):
                host_days[hh] = host_days.get(hh, 0) + 1

    unique_hosts = len(host_days)
    repeat_hosts = sum(1 for cnt in host_days.values() if cnt >= 2)

    # Device & screen mix
    dev_totals = {k: {"visits": 0, "joins": 0} for k in DEVICE_BUCKETS}
    # Landing paths
    path_counts: Dict[str, int] = {}
    # Daily Challenge funnel
    daily_ch = {"started": 0, "completed": 0, "toMultiplayer": 0}
    # SSE reconnect rate
    sse_rooms = 0
    sse_reconnects = 0
    # Peak play hours (Mon=0 .. Sun=6, hour 0..23 UTC)
    hour_matrix = [[0] * 24 for _ in range(7)]

    for day_str in allowed_days:
        bucket = daily_insights.get(day_str)
        if not isinstance(bucket, dict):
            continue

        dm = bucket.get("deviceMix")
        if isinstance(dm, dict):
            for k in DEVICE_BUCKETS:
                slot = dm.get(k)
                if isinstance(slot, dict):
                    dev_totals[k]["visits"] += max(0, int(slot.get("visits", 0) or 0))
                    dev_totals[k]["joins"] += max(0, int(slot.get("joins", 0) or 0))

        lp = bucket.get("landingPaths")
        if isinstance(lp, dict):
            for path_key, cnt in lp.items():
                pk = str(path_key or "").strip()
                if pk:
                    path_counts[pk] = path_counts.get(pk, 0) + max(0, int(cnt or 0))

        dc = bucket.get("dailyChallenge")
        if isinstance(dc, dict):
            daily_ch["started"] += max(0, int(dc.get("started", 0) or 0))
            daily_ch["completed"] += max(0, int(dc.get("completed", 0) or 0))
            daily_ch["toMultiplayer"] += max(0, int(dc.get("toMultiplayer", 0) or 0))

        sse = bucket.get("sse")
        if isinstance(sse, dict):
            sse_rooms += max(0, int(sse.get("rooms", 0) or 0))
            sse_reconnects += max(0, int(sse.get("reconnects", 0) or 0))

        rsh = bucket.get("roomStartHours")
        if isinstance(rsh, dict):
            try:
                dow = date.fromisoformat(day_str).weekday()
            except ValueError:
                dow = -1
            if 0 <= dow < 7:
                for h_str, cnt in rsh.items():
                    try:
                        h_int = int(h_str)
                    except (TypeError, ValueError):
                        continue
                    if 0 <= h_int < 24:
                        hour_matrix[dow][h_int] += max(0, int(cnt or 0))

    # Build device mix rows
    device_grand_total = sum(v["visits"] + v["joins"] for v in dev_totals.values())
    device_rows = []
    for k in DEVICE_BUCKETS:
        vis = dev_totals[k]["visits"]
        jns = dev_totals[k]["joins"]
        tot = vis + jns
        device_rows.append(
            {
                "key": k,
                "label": DEVICE_LABELS[k],
                "visits": vis,
                "joins": jns,
                "total": tot,
                "sharePct": _pct(tot, device_grand_total),
            }
        )

    # Build top landing paths (top 8 named + Other)
    other_path_visits = path_counts.pop("Other", 0)
    named_paths = sorted(path_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    top_named = named_paths[:TOP_LANDING_PATHS_LIMIT]
    for _p, extra_cnt in named_paths[TOP_LANDING_PATHS_LIMIT:]:
        other_path_visits += extra_cnt
    total_landing_visits = sum(cnt for _, cnt in top_named) + other_path_visits
    landing_rows = [
        {"path": p, "visits": cnt, "sharePct": _pct(cnt, total_landing_visits)}
        for p, cnt in top_named
        if cnt > 0
    ]
    if other_path_visits > 0:
        landing_rows.append(
            {
                "path": "Other",
                "visits": other_path_visits,
                "sharePct": _pct(other_path_visits, total_landing_visits),
            }
        )

    # Build peak play hours
    max_hour_count = 0
    total_hour_rooms = 0
    peak_slot = None
    peak_days = []
    for dow in range(7):
        row_hours = hour_matrix[dow]
        row_total = sum(row_hours)
        total_hour_rooms += row_total
        for h_int, cnt in enumerate(row_hours):
            if cnt > max_hour_count:
                max_hour_count = cnt
                peak_slot = {
                    "day": DAY_NAMES[dow],
                    "dayIndex": dow,
                    "hour": h_int,
                    "count": cnt,
                }
        peak_days.append(
            {
                "day": DAY_NAMES[dow],
                "dayIndex": dow,
                "hours": row_hours,
                "total": row_total,
            }
        )

    sse_rate = round(float(sse_reconnects) / float(sse_rooms), 2) if sse_rooms > 0 else None

    return {
        "retention": {
            "uniqueDevices": unique_devices,
            "returningDevices": returning_devices,
            "newDevices": new_devices,
            "returningDevicePct": _pct(returning_devices, unique_devices),
            "uniqueHosts": unique_hosts,
            "repeatHosts": repeat_hosts,
            "repeatHostPct": _pct(repeat_hosts, unique_hosts),
        },
        "sse": {
            "rooms": sse_rooms,
            "reconnects": sse_reconnects,
            "reconnectRatePerRoom": sse_rate,
        },
        "dailyChallenge": {
            "started": daily_ch["started"],
            "completed": daily_ch["completed"],
            "toMultiplayer": daily_ch["toMultiplayer"],
            "completionRatePct": _pct(daily_ch["completed"], daily_ch["started"], cap_100=True),
            "toMultiplayerFromStartedPct": _pct(daily_ch["toMultiplayer"], daily_ch["started"], cap_100=True),
            "toMultiplayerFromCompletedPct": _pct(daily_ch["toMultiplayer"], daily_ch["completed"], cap_100=True),
        },
        "deviceMix": {
            "totalEvents": device_grand_total,
            "buckets": device_rows,
        },
        "landingPaths": {
            "totalVisits": total_landing_visits,
            "rows": landing_rows,
        },
        "languages": _aggregate_privacy_buckets(
            daily_insights, allowed_days, "languages", MIN_COHORT_UNIQUE_DEVICES
        ),
        "timeZoneRegions": _aggregate_privacy_buckets(
            daily_insights, allowed_days, "tzRegions", MIN_COHORT_UNIQUE_DEVICES
        ),
        "peakPlayHours": {
            "timezone": "UTC",
            "totalRooms": total_hour_rooms,
            "maxCount": max_hour_count,
            "peak": peak_slot,
            "days": peak_days,
        },
    }


def aggregate_insights(
    growth: Optional[Dict],
    days: int = 30,
    retention_days: int = 30,
    today: Optional[date] = None,
) -> Dict:
    """Build 7d and 30d privacy-safe insights payload from growthAnalytics data."""
    days = max(7, min(retention_days, int(days or 30)))
    today_date = today or datetime.now(timezone.utc).date()
    all_day_keys = [(today_date - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
    last7_set = set(all_day_keys[-7:])
    last30_set = set(all_day_keys)

    g = growth if isinstance(growth, dict) else {}
    daily_insights = g.get("dailyInsights") if isinstance(g.get("dailyInsights"), dict) else {}
    daily_devices = g.get("dailyDevices") if isinstance(g.get("dailyDevices"), dict) else {}

    return {
        "minCohortUniqueDevices": MIN_COHORT_UNIQUE_DEVICES,
        "retentionDays": retention_days,
        "last7d": _aggregate_window(daily_insights, daily_devices, last7_set),
        "last30d": _aggregate_window(daily_insights, daily_devices, last30_set),
    }
