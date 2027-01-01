"""Persistent JSON store for the Community Game Arcade.

Stores games (with draft/live/history versions), creator accounts, and invites.
Uses atomic temp-file writes so zero external database packages are needed.
"""

import copy
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

from server.english_words import ENGLISH_CODENAMES_WORDS
from server.flag_bank import FLAG_QUESTIONS
from server.imposter_bank import get_all_imposter_words
from server import places
from server.melody_bank import MELODY_QUESTIONS
from server.hidden_artist_bank import HIDDEN_ARTIST_WORDS
from server.mind_dial_bank import MIND_DIAL_CARDS
from server.prompts import RAW_PROMPTS
from server.starshot_bank import STARSHOT_QUESTIONS
from server.telugu_words import TELUGU_CODENAMES_WORDS
from server.most_likely_bank import MOST_LIKELY_PROMPTS
from server.quick_bluff_bank import QUICK_BLUFF_PROMPTS
from server.trivia_bank import TRIVIA_QUESTIONS
from server import insights as insights_mod

DATA_DIR = Path(os.environ.get("ARCADE_DATA_DIR") or (Path(__file__).resolve().parent.parent / "data"))
STORE_PATH = DATA_DIR / "arcade.json"

THEMES: Dict[str, Dict[str, str]] = {
    "midnight": {"name": "Chai Indigo", "accent": "#4f46e5", "secondary": "#0d9488", "cardBg": "#ffffff"},
    "coral": {"name": "Modern Rose", "accent": "#e11d48", "secondary": "#d97706", "cardBg": "#fff1f2"},
    "purple": {"name": "Studio Violet", "accent": "#7c3aed", "secondary": "#0284c7", "cardBg": "#f5f3ff"},
    "forest": {"name": "Emerald Mint", "accent": "#059669", "secondary": "#d97706", "cardBg": "#ecfdf5"},
    "ocean": {"name": "Sky Teal", "accent": "#0284c7", "secondary": "#4f46e5", "cardBg": "#f0f9ff"},
}

TEMPLATES = ("blank-slate", "prompt-vote", "trivia", "bubble-pop", "codenames", "starshot", "imposter", "most-likely", "keep-one", "mind-dial", "hidden-artist", "custom-code")

SAME_ANSWER_TITLE = "Think Alike"
SAME_ANSWER_TAGLINE = "Fill in the blank. Earn 1 point for each other player who matches your answer."

CODE_RUSH_TITLES = {"english-codenames": "Code Rush", "telugu-codenames": "తెలుగు Code Rush"}

CODE_RUSH_TAGLINE = "One-word clues. Race to find your team’s words."

# The owner's address is a setting of the service. The default is for local runs and matches no real account.
# How long a host may be silent before somebody else hosts. The host's page reports every 15 seconds
# (public/connection.js), so a shorter wait than two reports would replace hosts who are there.
HOST_SILENT_DEFAULT_SECONDS = 60
HOST_SILENT_MIN_SECONDS, HOST_SILENT_MAX_SECONDS = 30, 600

ADMIN_EMAIL = (os.environ.get("ADMIN_EMAIL", "").strip() or "admin@localhost").lower()
ADMIN_INVITE_TTL_MS = 7 * 24 * 60 * 60 * 1000  # 7 days
_ADMIN_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

# Curated starting order for daily popularity ranking.
# Matches by game id, slug, or normalized title.
INITIAL_GAME_RANK_ORDER: List[Tuple[str, ...]] = [
    ("english-codenames", "code-rush", "code rush"),
    ("telugu-codenames", "telugu-code-rush", "తెలుగు code rush"),
    ("great-minds", "think alike", "same answer", "great minds", "greatminds"),
    ("starshot", "shooting stars", "shooting-stars"),
    ("melody-movie-maestro", "melody-maestro", "melody maestro", "melody movie maestro"),
    ("flag-quest", "flag quest", "flagquest"),
    ("trivia-showdown", "trivia showdown"),
    ("quick-bluff", "quick bluff"),
    ("most-likely-to", "most likely to"),
    ("keep-one", "keep one"),
    ("mind-dial", "mind dial"),
    ("hidden-artist", "hidden artist"),
]

RANKING_WINDOW_DAYS = 14
STATS_RETENTION_DAYS = 30
DAILY_DECAY_FACTOR = 0.85

FUNNEL_EVENT_FIELDS: Dict[str, str] = {
    "visit": "visits",
    "room_created": "roomsCreated",
    "room_activated": "activatedRooms",
    "game_completed": "completedGames",
    "replay": "replays",
    "share_click": "shareClicks",
}
MAX_ATTRIBUTION_KEYS_PER_DAY = 200
MAX_GAME_SWITCH_KEYS_PER_DAY = 200
MAX_HOST_HISTORY_ENTRIES = 10000
MAX_DEVICES_PER_DAY = 5000  # keeps the data file small if somebody sends made-up ids
HOST_HISTORY_RETENTION_DAYS = 90

PARTY_SIZE_BUCKETS: Tuple[str, ...] = ("2", "3-4", "5-8", "9+")
PARTY_SIZE_LABELS: Dict[str, str] = {
    "2": "2 players",
    "3-4": "3–4 players",
    "5-8": "5–8 players",
    "9+": "9+ players",
}
DROP_OFF_FIELDS: Dict[str, str] = {
    "lobby": "dropOffLobby",
    "round1": "dropOffRound1",
    "midGame": "dropOffMidGame",
    "finished": "dropOffFinished",
}


def party_size_bucket(player_count: int) -> str:
    n = int(player_count or 0)
    if n < 2:
        return ""
    if n == 2:
        return "2"
    if n <= 4:
        return "3-4"
    if n <= 8:
        return "5-8"
    return "9+"


def _empty_game_funnel_bucket() -> Dict[str, int]:
    return {
        "roomsCreated": 0,
        "activatedRooms": 0,
        "completedGames": 0,
        "replays": 0,
        "roundsPlayed": 0,
        "activatedPlayers": 0,
        "dropOffLobby": 0,
        "dropOffRound1": 0,
        "dropOffMidGame": 0,
        "dropOffFinished": 0,
    }


def _empty_party_size_bucket() -> Dict[str, int]:
    return {key: 0 for key in PARTY_SIZE_BUCKETS}


def _sanitize_game_id(val: object) -> str:
    text = str(val or "").strip().lower()
    return "".join(ch for ch in text if ch.isalnum() or ch in ("-", "_"))[:64]


def _empty_funnel_bucket() -> Dict[str, int]:
    return {
        "visits": 0,
        "roomsCreated": 0,
        "activatedRooms": 0,
        "completedGames": 0,
        "replays": 0,
        "shareClicks": 0,
        "repeatHosts": 0,
    }


def _sanitize_utm_token(val: object, max_len: int = 64) -> str:
    text = str(val or "").strip().lower()
    if not text:
        return ""
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"[^a-z0-9._:/-]", "", text)
    return text[:max_len]


def _sanitize_referrer_host(val: object) -> str:
    raw = str(val or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        try:
            raw = (urlparse(raw).hostname or "").strip().lower()
        except Exception:
            raw = ""
    else:
        raw = raw.split("/")[0].split(":")[0].strip().lower()
    if raw.startswith("www."):
        raw = raw[4:]
    raw = re.sub(r"[^a-z0-9.-]", "", raw)
    return raw[:80]


def _attribution_key(attr: Dict[str, str]) -> str:
    src = attr.get("utmSource") or ""
    med = attr.get("utmMedium") or ""
    cmpg = attr.get("utmCampaign") or ""
    ref = attr.get("referrerHost") or ""
    if not (src or med or cmpg or ref):
        return "direct|||"
    return f"{src}|{med}|{cmpg}|{ref}"


def _pct(num: int, den: int) -> Optional[float]:
    if den <= 0:
        return None
    return round((float(num) / float(den)) * 100.0, 1)


def _avg(num: int, den: int) -> Optional[float]:
    if den <= 0:
        return None
    return round(float(num) / float(den), 1)


def _compute_funnel_rates(counts: Dict[str, int]) -> Dict[str, Optional[float]]:
    visits = int(counts.get("visits", 0) or 0)
    rooms = int(counts.get("roomsCreated", 0) or 0)
    activated = int(counts.get("activatedRooms", 0) or 0)
    completed = int(counts.get("completedGames", 0) or 0)
    replays = int(counts.get("replays", 0) or 0)
    shares = int(counts.get("shareClicks", 0) or 0)
    repeats = int(counts.get("repeatHosts", 0) or 0)
    return {
        "visitToRoomPct": _pct(rooms, visits),
        "roomToActivatedPct": _pct(activated, rooms),
        "activatedToCompletedPct": _pct(completed, activated),
        "completedToReplayPct": _pct(replays, completed),
        "visitToActivatedPct": _pct(activated, visits),
        "sharePerRoomPct": _pct(shares, rooms),
        "repeatHostPct": _pct(repeats, rooms),
    }


def _compute_health_badges(counts: Dict[str, int], rates: Dict[str, Optional[float]]) -> List[Dict]:
    specs = [
        (
            "activation",
            "Room Activation",
            rates.get("roomToActivatedPct"),
            int(counts.get("activatedRooms", 0) or 0),
            int(counts.get("roomsCreated", 0) or 0),
            50.0,
            30.0,
            ">= 50%",
        ),
        (
            "completion",
            "Game Completion",
            rates.get("activatedToCompletedPct"),
            int(counts.get("completedGames", 0) or 0),
            int(counts.get("activatedRooms", 0) or 0),
            60.0,
            35.0,
            ">= 60%",
        ),
        (
            "replay",
            "Replay Rate",
            rates.get("completedToReplayPct"),
            int(counts.get("replays", 0) or 0),
            int(counts.get("completedGames", 0) or 0),
            25.0,
            10.0,
            ">= 25%",
        ),
        (
            "share",
            "Share Pull",
            rates.get("sharePerRoomPct"),
            int(counts.get("shareClicks", 0) or 0),
            int(counts.get("roomsCreated", 0) or 0),
            40.0,
            15.0,
            ">= 40%",
        ),
        (
            "repeatHost",
            "Repeat Hosts",
            rates.get("repeatHostPct"),
            int(counts.get("repeatHosts", 0) or 0),
            int(counts.get("roomsCreated", 0) or 0),
            15.0,
            5.0,
            ">= 15%",
        ),
    ]
    badges: List[Dict] = []
    for bid, label, val, num, den, go_min, watch_min, target_label in specs:
        if val is None or den <= 0:
            status = "insufficient"
        elif val >= go_min:
            status = "go"
        elif val >= watch_min:
            status = "watch"
        else:
            status = "no-go"
        badges.append(
            {
                "id": bid,
                "label": label,
                "valuePct": val,
                "numerator": num,
                "denominator": den,
                "targetLabel": target_label,
                "status": status,
            }
        )
    return badges


def _utc_today(today: Optional[date] = None) -> date:
    if isinstance(today, date):
        return today
    return datetime.now(timezone.utc).date()


def _seed_rank_index(game: Dict) -> Optional[int]:
    live = game.get("live") or game.get("draft") or {}
    candidates = {
        str(game.get("id") or "").strip().lower(),
        str(game.get("slug") or "").strip().lower(),
        str(live.get("title") or "").strip().lower(),
    }
    candidates.discard("")
    for idx, aliases in enumerate(INITIAL_GAME_RANK_ORDER):
        if any(a in candidates for a in aliases):
            return idx
    return None


def _now_ms() -> int:
    return int(time.time() * 1000)


def _format_default_prompts() -> List[Dict]:
    return [
        {
            "id": f"p-{i + 1}",
            "blank": blank,
            "word": word,
            "text": f"____ {word}" if blank == "before" else f"{word} ____",
        }
        for i, (blank, word) in enumerate(RAW_PROMPTS)
    ]


def _default_games() -> List[Dict]:
    now = _now_ms()
    great_minds_live = {
        "id": "great-minds",
        "slug": "great-minds",
        "title": SAME_ANSWER_TITLE,
        "tagline": SAME_ANSWER_TAGLINE,
        "icon": "🧠",
        "template": "blank-slate",
        "theme": "midnight",
        "minPlayers": 2,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 25,
            "timerSeconds": 45,
        },
        "content": {
            "prompts": _format_default_prompts(),
        },
    }

    word_blitz_live = {
        "id": "word-blitz",
        "slug": "word-blitz",
        "title": "Word Blitz",
        "tagline": "Fast 20-second fill-in-the-blank rounds with snappy everyday phrases.",
        "icon": "⚡",
        "template": "blank-slate",
        "theme": "coral",
        "minPlayers": 2,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 15,
            "timerSeconds": 20,
        },
        "content": {
            "prompts": [
                {"id": "wb-1", "blank": "before", "word": "PIZZA", "text": "____ PIZZA"},
                {"id": "wb-2", "blank": "after", "word": "SUPER", "text": "SUPER ____"},
                {"id": "wb-3", "blank": "before", "word": "COFFEE", "text": "____ COFFEE"},
                {"id": "wb-4", "blank": "after", "word": "SUMMER", "text": "SUMMER ____"},
                {"id": "wb-5", "blank": "before", "word": "MOVIE", "text": "____ MOVIE"},
                {"id": "wb-6", "blank": "after", "word": "ROAD", "text": "ROAD ____"},
                {"id": "wb-7", "blank": "before", "word": "GAME", "text": "____ GAME"},
                {"id": "wb-8", "blank": "after", "word": "LATE", "text": "LATE ____"},
                {"id": "wb-9", "blank": "before", "word": "DAY", "text": "____ DAY"},
                {"id": "wb-10", "blank": "after", "word": "FAST", "text": "FAST ____"},
                {"id": "wb-11", "blank": "before", "word": "NIGHT", "text": "____ NIGHT"},
                {"id": "wb-12", "blank": "after", "word": "HAPPY", "text": "HAPPY ____"},
                {"id": "wb-13", "blank": "before", "word": "CAKE", "text": "____ CAKE"},
                {"id": "wb-14", "blank": "after", "word": "SECRET", "text": "SECRET ____"},
                {"id": "wb-15", "blank": "before", "word": "SONG", "text": "____ SONG"},
                {"id": "wb-16", "blank": "after", "word": "HOT", "text": "HOT ____"},
            ]
        },
    }

    quick_bluff_live = {
        "id": "quick-bluff",
        "slug": "quick-bluff",
        "title": "Quick Bluff",
        "tagline": "Write the funniest answer to a party prompt, then vote anonymously for the winner!",
        "icon": "🎭",
        "template": "prompt-vote",
        "theme": "purple",
        "minPlayers": 3,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 10,
            "timerSeconds": 50,
        },
        "content": {
            "prompts": copy.deepcopy(QUICK_BLUFF_PROMPTS),
        },
    }

    trivia_showdown_live = {
        "id": "trivia-showdown",
        "slug": "trivia-showdown",
        "title": "Trivia Showdown",
        "tagline": "Play Solo Sprint (speed bonus, first to target wins) or Team Blitz (rapid-fire timed rounds, most points wins) across 555 questions!",
        "icon": "🎯",
        "template": "trivia",
        "theme": "forest",
        "minPlayers": 2,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 15,
            "timerSeconds": 20,
            "pointsCorrect": 2,
            "allowModeSwitch": True,
            "teamMode": False,
            "teamCount": 2,
            "roundsPerTeam": 2,
            "lightningMode": False,
            "scribeMode": False,
            "alternatingTurns": False,
            "speedBonus": True,
            "streakBonus": False,
        },
        "content": {
            "questions": copy.deepcopy(TRIVIA_QUESTIONS),
        },
    }

    melody_maestro_live = {
        "id": "melody-movie-maestro",
        "slug": "melody-maestro",
        "title": "Melody Maestro",
        "tagline": "Listen to the movie song clip on the host screen and guess the film fast! 74 Hollywood, Bollywood & Telugu hits with speed & streak bonuses.",
        "icon": "🎵",
        "template": "trivia",
        "theme": "purple",
        "minPlayers": 1,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 25,
            "timerSeconds": 30,
            "teamMode": False,
            "teamCount": 2,
            "lightningMode": False,
            "scribeMode": False,
            "alternatingTurns": False,
            "speedBonus": True,
            "streakBonus": True,
            "audioMode": True,
            "audioHostOnly": True,
            "pointsCorrect": 2,
        },
        "content": {
            "questions": copy.deepcopy(MELODY_QUESTIONS),
        },
    }

    bubble_hop_live = {
        "id": "bubble-hop",
        "slug": "bubble-hop",
        "title": "Bubble Hop",
        "tagline": "Keep your stick figure standing! Type the word inside each bubble before it pops.",
        "icon": "🫧",
        "template": "bubble-pop",
        "theme": "ocean",
        "minPlayers": 1,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 25,
            "timerSeconds": 8,
        },
        "content": {
            "words": [
                # Easy
                "JUMP", "STAR", "CLOUD", "WAVE", "MINT", "GLOW", "DASH", "WIND",
                "FROG", "CAKE", "LEAF", "SPARK", "ZOOM", "PLAY", "BLUE", "RING",
                "MOON", "FAST", "SNOW", "BIRD", "GOLD", "PEAR", "KITE", "SHIP",
                # Medium
                "BANANA", "ROCKET", "COMET", "PILLOW", "JUNGLE", "PLANET", "BUBBLE",
                "WIZARD", "LANTERN", "SILVER", "COFFEE", "DRAGON", "PICKLE", "PUZZLE",
                "TURTLE", "PIRATE", "GUITAR", "CASTLE", "SPRING", "MAGNET", "BOTTLE",
                # Hard
                "LIGHTNING", "TELESCOPE", "AVALANCHE", "BUTTERFLY", "ADVENTURE",
                "CHOCOLATE", "TRAMPOLINE", "CHAMELEON", "FIREWORKS", "SUNFLOWER",
                "WATERFALL", "PINEAPPLE", "ASTRONAUT", "LABYRINTH", "CAROUSEL",
            ]
        },
    }

    def wrap(cfg: Dict, featured: bool = False, published: bool = True, stage: str = "live") -> Dict:
        return {
            "id": cfg["id"],
            "slug": cfg["slug"],
            "ownerEmail": ADMIN_EMAIL,
            "editors": [ADMIN_EMAIL],
            "published": published,
            "featured": featured,
            "stage": stage,
            "version": 1,
            "plays": 0,
            "createdAt": now,
            "updatedAt": now,
            "live": copy.deepcopy(cfg),
            "draft": copy.deepcopy(cfg),
            "history": [],
            "changelog": [
                {"at": now, "by": ADMIN_EMAIL, "note": "Initial launch version", "version": 1}
            ],
        }

    flag_quest_live = {
        "id": "flag-quest",
        "slug": "flag-quest",
        "title": "Flag Quest",
        "tagline": "Guess from 155 world flags! Right answer scores +3 points; wrong answer earns 0 — lose nothing!",
        "icon": "🏁",
        "template": "trivia",
        "theme": "ocean",
        "minPlayers": 1,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 15,
            "timerSeconds": 20,
            "pointsCorrect": 3,
        },
        "content": {
            "questions": copy.deepcopy(FLAG_QUESTIONS),
        },
    }

    english_codenames_live = {
        "id": "english-codenames",
        "slug": "code-rush",
        "title": CODE_RUSH_TITLES["english-codenames"],
        "tagline": CODE_RUSH_TAGLINE,
        "icon": "🕵️",
        "template": "codenames",
        "theme": "ocean",
        "minPlayers": 4,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 25,
            "timerSeconds": 0,
        },
        "content": {
            "words": [{"en": w, "te": ""} for w in ENGLISH_CODENAMES_WORDS],
        },
    }

    telugu_codenames_live = {
        "id": "telugu-codenames",
        "slug": "telugu-code-rush",
        "title": CODE_RUSH_TITLES["telugu-codenames"],
        "tagline": CODE_RUSH_TAGLINE,
        "icon": "🕵️",
        "template": "codenames",
        "theme": "coral",
        "minPlayers": 4,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 25,
            "timerSeconds": 0,
        },
        "content": {
            "words": copy.deepcopy(TELUGU_CODENAMES_WORDS),
        },
    }

    starshot_live = {
        "id": "starshot",
        "slug": "shooting-stars",
        "title": "Shooting Stars",
        "tagline": "Think obscure, launch farthest! Niche answers blast your rocket into deep space for max points (with auto spell-check).",
        "icon": "🌠",
        "template": "starshot",
        "theme": "midnight",
        "minPlayers": 2,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 350,
            "timerSeconds": 30,
            "liveValidation": True,
        },
        "content": {
            "questions": copy.deepcopy(STARSHOT_QUESTIONS),
        },
    }

    imposter_word_live = {
        "id": "imposter-word",
        "slug": "imposter-word",
        "title": "Imposter Word",
        "tagline": "Everyone gets the secret word except the Imposter! Give 1-word clues, vote out the faker, and watch out for the last-chance steal.",
        "icon": "🤫",
        "template": "imposter",
        "theme": "coral",
        "minPlayers": 3,
        "maxPlayers": 40,
        "settings": {
            "targetScore": 10,
            "timerSeconds": 120,
            "votingTimerSeconds": 45,
            "imposterPack": "mix",
            "imposterCount": 1,
            "imposterHint": True,
        },
        "content": {
            "words": get_all_imposter_words(),
        },
    }

    most_likely_live = {
        "id": "most-likely-to",
        "slug": "most-likely-to",
        "title": "Most Likely To",
        "tagline": "Who would survive on a desert island? Everyone secretly picks a friend, and the TV shows who the room chose!",
        "icon": "🏆",
        "template": "most-likely",
        "theme": "coral",
        "minPlayers": 3,
        "maxPlayers": 40,
        "settings": {
            "roundCount": 10,
            "timerSeconds": 30,
        },
        "content": {
            "prompts": copy.deepcopy(MOST_LIKELY_PROMPTS),
        },
    }

    keep_one_live = {
        "id": "keep-one",
        "slug": "keep-one",
        "title": "Keep One",
        "tagline": "Show two numbers, keep one in secret. The lowest number nobody else kept wins!",
        "icon": "🃏",
        "template": "keep-one",
        "theme": "coral",
        "minPlayers": 3,
        "maxPlayers": 40,
        "settings": {
            "roundCount": 7,
            "timerSeconds": 25,
        },
        "content": {},
    }

    mind_dial_live = {
        "id": "mind-dial",
        "slug": "mind-dial",
        "title": "Mind Dial",
        "tagline": "Is a hot dog a sandwich? Get one clue and turn your dial to the secret spot between two opposites!",
        "icon": "🎯",
        "template": "mind-dial",
        "theme": "midnight",
        "minPlayers": 2,
        "maxPlayers": 40,
        "settings": {
            "roundCount": 8,
            "timerSeconds": 45,
        },
        "content": {
            "prompts": copy.deepcopy(MIND_DIAL_CARDS),
        },
    }

    hidden_artist_live = {
        "id": "hidden-artist",
        "slug": "hidden-artist",
        "title": "Hidden Artist",
        "tagline": "Brings the artist out in everyone.",
        "icon": "🎨",
        "template": "hidden-artist",
        "theme": "midnight",
        "minPlayers": 3,
        "maxPlayers": 40,
        "settings": {
            "roundCount": 0,
            "turnsPerPlayer": 1,
            "difficulty": "all",
            "timerSeconds": 60,
        },
        "content": {
            "words": copy.deepcopy(HIDDEN_ARTIST_WORDS),
        },
    }

    return [
        wrap(imposter_word_live, featured=True),
        wrap(starshot_live, featured=True),
        wrap(english_codenames_live, featured=True),
        wrap(telugu_codenames_live, featured=True),
        wrap(melody_maestro_live, featured=True),
        wrap(flag_quest_live, featured=True),
        wrap(bubble_hop_live, featured=False, published=False, stage="staging"),
        wrap(great_minds_live, featured=True),
        wrap(trivia_showdown_live, featured=True),
        wrap(quick_bluff_live, featured=True),
        wrap(most_likely_live, featured=True),
        wrap(keep_one_live, featured=True),
        wrap(mind_dial_live, featured=True),
        wrap(hidden_artist_live, featured=True),
    ]





class ArcadeStore:
    def __init__(self, path: Path = STORE_PATH):
        self.path = path
        self.lock = threading.RLock()
        self._batch_depth = 0
        self._batch_dirty = False
        self.data: Dict = {}
        self._load()

    def _default_data(self) -> Dict:
        now = _now_ms()
        return {
            "version": 1,
            "users": [
                {
                    "email": ADMIN_EMAIL,
                    "name": "Arcade Admin",
                    "role": "admin",
                    "picture": "",
                    "createdAt": now,
                }
            ],
            "invites": [],  # { code, email, role, createdBy, createdAt, usedBy, usedAt }
            "games": _default_games(),
            "dailyRanking": None,
            "testRoomsExcludedFrom": _utc_today().isoformat(),
        }

    def _load(self) -> None:
        with self.lock:
            if self.path.is_file():
                try:
                    self.data = json.loads(self.path.read_text(encoding="utf-8"))
                    if "games" in self.data and "users" in self.data and "invites" in self.data:
                        existing_ids = {g["id"] for g in self.data["games"]}
                        added = False
                        if not self.data.get("testRoomsExcludedFrom"):
                            # The day this store is upgraded may already contain test plays.
                            self.data["testRoomsExcludedFrom"] = (_utc_today() + timedelta(days=1)).isoformat()
                            added = True
                        defaults_by_id = {g["id"]: g for g in _default_games()}
                        for default_game in defaults_by_id.values():
                            if default_game["id"] not in existing_ids:
                                self.data["games"].insert(0, default_game)
                                added = True
                        for g in self.data["games"]:
                            gid = g["id"]
                            default_game = defaults_by_id.get(gid)
                            if default_game:
                                for version in ("live", "draft"):
                                    cfg = g.setdefault(version, {})
                                    if cfg.get("maxPlayers", 1) < 40:
                                        cfg["maxPlayers"] = 40
                                        added = True
                                    defaults = default_game[version]
                                    if default_game["published"] and cfg.get("template") == defaults["template"]:
                                        # Refresh card banks from code while preserving saved settings.
                                        bank = defaults["content"]
                                        content = cfg.setdefault("content", {})
                                        if any(content.get(key) != cards for key, cards in bank.items()):
                                            content.update(copy.deepcopy(bank))
                                            added = True
                            if gid in CODE_RUSH_TITLES:
                                slug = defaults_by_id[gid]["slug"]
                                if g.get("slug") != slug:
                                    g["slug"] = slug
                                    added = True
                                # Apply the new branding to stored versions as well.
                                configs = [g["live"], g["draft"]]
                                configs.extend(version["config"] for version in g.get("history", []))
                                branding = dict(slug=slug, title=CODE_RUSH_TITLES[gid], tagline=CODE_RUSH_TAGLINE)
                                for cfg in configs:
                                    if any(cfg.get(key) != value for key, value in branding.items()):
                                        cfg.update(branding)
                                        added = True
                                if g.get("live", {}).get("minPlayers", 0) < 4:
                                    g.setdefault("live", {})["minPlayers"] = 4
                                    added = True
                                if g.get("draft", {}).get("minPlayers", 0) < 4:
                                    g.setdefault("draft", {})["minPlayers"] = 4
                                    added = True
                            if gid == "great-minds":
                                branding = dict(title=SAME_ANSWER_TITLE, tagline=SAME_ANSWER_TAGLINE)
                                configs = [g["live"], g["draft"]]
                                configs.extend(version["config"] for version in g.get("history", []))
                                for cfg in configs:
                                    if cfg.get("template") != "blank-slate":
                                        continue
                                    if any(cfg.get(key) != value for key, value in branding.items()):
                                        cfg.update(branding)
                                        added = True
                            if gid == "imposter-word":
                                for branch in ("live", "draft"):
                                    s = g.get(branch, {}).setdefault("settings", {})
                                    if "passAndPlay" in s:
                                        s.pop("passAndPlay", None)
                                        added = True
                                    if int(s.get("votingTimerSeconds", 0) or 0) < 30:
                                        s["votingTimerSeconds"] = 45
                                        added = True
                            if gid == "starshot":
                                legacy_branding = {"slug": "starshot", "title": "Starshot", "icon": "🚀"}
                                for version in ("live", "draft"):
                                    cfg = g[version]
                                    if cfg.get("template") != "starshot":
                                        continue
                                    defaults = defaults_by_id[gid][version]
                                    for key, old_value in legacy_branding.items():
                                        if cfg.get(key) == old_value:
                                            cfg[key] = defaults[key]
                                            added = True
                            if gid == "melody-movie-maestro":
                                if str(g.get("live", {}).get("title") or "").strip().lower() == "melody movie maestro":
                                    g["live"]["title"] = "Melody Maestro"
                                    added = True
                                if str(g.get("draft", {}).get("title") or "").strip().lower() == "melody movie maestro":
                                    g["draft"]["title"] = "Melody Maestro"
                                    added = True
                            if gid == "bubble-hop":
                                if g.get("published") is not False or g.get("featured") is not False or g.get("stage") != "staging":
                                    g["published"] = False
                                    g["featured"] = False
                                    g["stage"] = "staging"
                                    added = True
                        # Remove deprecated / superseded built-in games so production never shows duplicates
                        before_len = len(self.data["games"])
                        self.data["games"] = [
                            g
                            for g in self.data["games"]
                            if g["id"] not in ("word-blitz", "deep-dive", "cosmic-creature-quiz", "trivia-pulse")
                        ]
                        if len(self.data["games"]) != before_len:
                            added = True
                        if self._refresh_daily_ranking_locked():
                            added = True
                        if added:
                            self._save_locked()
                        return
                except (OSError, ValueError):
                    pass
            self.data = self._default_data()
            self._refresh_daily_ranking_locked()
            self._save_locked()

    @contextmanager
    def batch_save(self):
        """Coalesce multiple store updates for one user action into a single atomic save."""
        with self.lock:
            self._batch_depth += 1
            try:
                yield
            finally:
                self._batch_depth -= 1
                if self._batch_depth == 0 and self._batch_dirty:
                    self._batch_dirty = False
                    self._save_locked()

    def _save_locked(self) -> None:
        if self._batch_depth > 0:
            self._batch_dirty = True
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(self.path))

    # --- Settings Admin can change ---
    def host_silent_seconds(self) -> int:
        value = (self.data.get("settings") or {}).get("hostSilentSeconds")
        if type(value) is int and HOST_SILENT_MIN_SECONDS <= value <= HOST_SILENT_MAX_SECONDS:
            return value
        return HOST_SILENT_DEFAULT_SECONDS

    def set_host_silent_seconds(self, seconds: object) -> bool:
        if type(seconds) is not int or not HOST_SILENT_MIN_SECONDS <= seconds <= HOST_SILENT_MAX_SECONDS:
            return False
        with self.lock:
            self.data.setdefault("settings", {})["hostSilentSeconds"] = seconds
            self._save_locked()
        return True

    def staging_report_url(self) -> str:
        return str((self.data.get("settings") or {}).get("stagingReportUrl") or "")

    def set_staging_report_url(self, url: object) -> bool:
        """Save the private link to the Staging tester's page. An empty one removes it."""
        if not isinstance(url, str) or len(url) > 300 or (url and not re.fullmatch(r"https://[\w.-]+(?::\d+)?/[^\s\"'<>]*", url)):
            return False
        with self.lock:
            self.data.setdefault("settings", {})["stagingReportUrl"] = url
            self._save_locked()
        return True

    # --- Users & Invites ---
    def get_user(self, email: str) -> Optional[Dict]:
        target = (email or "").strip().lower()
        with self.lock:
            return copy.deepcopy(
                next((u for u in self.data["users"] if u["email"] == target), None)
            )

    def upsert_user(
        self,
        email: str,
        name: str,
        role: str = "editor",
        picture: str = "",
        admin_granted_by: Optional[str] = None,
    ) -> Dict:
        target = (email or "").strip().lower()
        with self.lock:
            user = next((u for u in self.data["users"] if u["email"] == target), None)
            if user:
                if name:
                    user["name"] = name[:40]
                if picture:
                    user["picture"] = picture
                # Never downgrade an admin automatically
                if user["role"] != "admin" and role == "admin":
                    user["role"] = "admin"
                if admin_granted_by:
                    user["adminGrantedBy"] = admin_granted_by.strip().lower()
                    user["adminGrantedAt"] = _now_ms()
            else:
                user = {
                    "email": target,
                    "name": (name or target.split("@")[0])[:40],
                    "role": role,
                    "picture": picture,
                    "createdAt": _now_ms(),
                }
                if admin_granted_by:
                    user["adminGrantedBy"] = admin_granted_by.strip().lower()
                    user["adminGrantedAt"] = user["createdAt"]
                self.data["users"].append(user)
            self._save_locked()
            return copy.deepcopy(user)

    def grant_admin_access(self, email: str, name: str, granted_by: str, picture: str = "") -> Dict:
        clean_granter = (granted_by or ADMIN_EMAIL).strip().lower()
        return self.upsert_user(
            email=email,
            name=name,
            role="admin",
            picture=picture,
            admin_granted_by=clean_granter,
        )

    def set_release_approver(self, email: str, github_login: str) -> Optional[Dict]:
        """Record that the owner wants this admin to approve releases. GitHub decides whether they can."""
        target = (email or "").strip().lower()
        with self.lock:
            user = next((u for u in self.data["users"] if u["email"] == target), None)
            if not user or user.get("role") != "admin":
                return None
            user["githubLogin"] = github_login
            user["releaseApprover"] = True
            self._save_locked()
            return copy.deepcopy(user)

    def remove_admin(self, email: str) -> Optional[Dict]:
        target = (email or "").strip().lower()
        if not target or target == ADMIN_EMAIL:
            return None
        with self.lock:
            user = next((u for u in self.data["users"] if u["email"] == target), None)
            if (
                not user
                or user.get("role") != "admin"
                or not str(user.get("adminGrantedBy") or "").strip()
            ):
                return None
            user["role"] = "author"
            user["adminGrantedBy"] = ""
            # githubLogin stays, so the owner is reminded while GitHub still lets them approve.
            user.pop("releaseApprover", None)
            user.pop("adminGrantedAt", None)
            for inv in self.data["invites"]:
                inv_email = str(inv.get("email") or "").strip().lower()
                inv_creator = str(inv.get("createdBy") or "").strip().lower()
                if (
                    inv.get("role") == "admin"
                    and (inv_email == target or inv_creator == target)
                    and not inv.get("revoked")
                    and not inv.get("usedBy")
                ):
                    inv["revoked"] = True
            self._save_locked()
            return copy.deepcopy(user)

    def list_users(self) -> List[Dict]:
        with self.lock:
            return copy.deepcopy(self.data["users"])

    @staticmethod
    def _is_invite_expired(inv: Dict, now_ms: Optional[int] = None) -> bool:
        expires_at = inv.get("expiresAt")
        if expires_at is None:
            return False
        now_val = _now_ms() if now_ms is None else now_ms
        try:
            return now_val >= int(expires_at)
        except (TypeError, ValueError):
            return True

    @classmethod
    def _is_valid_admin_invite(cls, inv: Dict, now_ms: Optional[int] = None) -> bool:
        if inv.get("role") != "admin":
            return False
        clean_email = str(inv.get("email") or "").strip().lower()
        if not clean_email or "@" not in clean_email:
            return False
        expires_at = inv.get("expiresAt")
        if expires_at is None or isinstance(expires_at, bool):
            return False
        try:
            if int(expires_at) <= 0:
                return False
        except (TypeError, ValueError):
            return False
        return not cls._is_invite_expired(inv, now_ms)

    def list_invites(self) -> List[Dict]:
        with self.lock:
            return copy.deepcopy(sorted(self.data["invites"], key=lambda i: -i["createdAt"]))

    def list_pending_admin_invites(self) -> List[Dict]:
        now_ms = _now_ms()
        with self.lock:
            pending = [
                inv
                for inv in self.data["invites"]
                if inv.get("role") == "admin"
                and not inv.get("revoked")
                and not inv.get("usedBy")
                and self._is_valid_admin_invite(inv, now_ms)
            ]
            pending.sort(key=lambda i: -int(i.get("createdAt") or 0))
            return copy.deepcopy(pending)

    def create_invite(self, email: str, created_by: str, role: str = "author") -> Dict:
        clean_email = (email or "").strip().lower()
        clean_role = role if role in ("admin", "editor", "author") else "author"
        code = secrets.token_urlsafe(6).upper().replace("-", "A").replace("_", "B")[:8]
        invite = {
            "code": code,
            "email": clean_email,
            "role": clean_role,
            "createdBy": created_by,
            "createdAt": _now_ms(),
            "usedBy": None,
            "usedAt": None,
            "revoked": False,
        }
        with self.lock:
            self.data["invites"].append(invite)
            self._save_locked()
            return copy.deepcopy(invite)

    def create_admin_invite(
        self, email: str, created_by: str, ttl_ms: int = ADMIN_INVITE_TTL_MS, github_login: str = ""
    ) -> Dict:
        clean_email = (email or "").strip().lower()
        clean_creator = (created_by or ADMIN_EMAIL).strip().lower()
        now_ms = _now_ms()
        with self.lock:
            existing_codes = {str(i.get("code") or "").upper() for i in self.data["invites"]}
            for inv in self.data["invites"]:
                if (
                    inv.get("role") == "admin"
                    and inv.get("email") == clean_email
                    and not inv.get("revoked")
                    and not inv.get("usedBy")
                ):
                    inv["revoked"] = True
            code = ""
            while not code or code in existing_codes:
                code = "".join(secrets.choice(_ADMIN_INVITE_ALPHABET) for _ in range(12))
            invite = {
                "code": code,
                "email": clean_email,
                "role": "admin",
                "createdBy": clean_creator,
                "githubLogin": github_login,
                "createdAt": now_ms,
                "expiresAt": now_ms + max(1000, int(ttl_ms)),
                "usedBy": None,
                "usedAt": None,
                "revoked": False,
            }
            self.data["invites"].append(invite)
            self._save_locked()
            return copy.deepcopy(invite)

    def revoke_invite(self, code: str, role: str = "") -> bool:
        target = (code or "").strip().upper()
        if not target:
            return False
        with self.lock:
            inv = next(
                (
                    i
                    for i in self.data["invites"]
                    if hmac.compare_digest(
                        str(i.get("code") or "").upper().encode("utf-8"),
                        target.encode("utf-8"),
                    )
                ),
                None,
            )
            if not inv:
                return False
            if role and inv.get("role") != role:
                return False
            if role == "admin" and (inv.get("revoked") or inv.get("usedBy")):
                return False
            inv["revoked"] = True
            self._save_locked()
            return True

    def find_active_invite(self, code: str = "", email: str = "", role: str = "") -> Optional[Dict]:
        clean_code = (code or "").strip().upper()
        clean_email = (email or "").strip().lower()
        now_ms = _now_ms()
        with self.lock:
            for inv in self.data["invites"]:
                if inv.get("revoked") or inv.get("usedBy"):
                    continue
                if role and inv.get("role") != role:
                    continue
                if role == "admin" or inv.get("role") == "admin":
                    if not self._is_valid_admin_invite(inv, now_ms):
                        continue
                elif self._is_invite_expired(inv, now_ms):
                    continue
                if clean_code:
                    if hmac.compare_digest(
                        str(inv.get("code") or "").upper().encode("utf-8"),
                        clean_code.encode("utf-8"),
                    ):
                        return copy.deepcopy(inv)
                elif clean_email and str(inv.get("email") or "").strip().lower() == clean_email:
                    return copy.deepcopy(inv)
        return None

    def mark_invite_used(self, code: str, used_by_email: str, role: str = "") -> Optional[Dict]:
        clean_code = (code or "").strip().upper()
        now_ms = _now_ms()
        with self.lock:
            inv = next(
                (
                    i
                    for i in self.data["invites"]
                    if hmac.compare_digest(
                        str(i.get("code") or "").upper().encode("utf-8"),
                        clean_code.encode("utf-8"),
                    )
                ),
                None,
            )
            if not inv or inv.get("revoked") or inv.get("usedBy"):
                return None
            if role and inv.get("role") != role:
                return None
            if role == "admin" or inv.get("role") == "admin":
                if not self._is_valid_admin_invite(inv, now_ms):
                    return None
            elif self._is_invite_expired(inv, now_ms):
                return None
            inv["usedBy"] = (used_by_email or "").strip().lower()
            inv["usedAt"] = now_ms
            self._save_locked()
            return copy.deepcopy(inv)

    # --- Daily Popularity Ranking ---
    def _compute_popularity_score_locked(self, game: Dict, today_date: date) -> float:
        stats = game.get("dailyStats")
        recent_pop = 0.0
        if isinstance(stats, dict):
            for day_str, counts in stats.items():
                if not isinstance(counts, dict):
                    continue
                try:
                    d = date.fromisoformat(str(day_str))
                except ValueError:
                    continue
                age = (today_date - d).days
                if 0 <= age < RANKING_WINDOW_DAYS:
                    weight = DAILY_DECAY_FACTOR ** age
                    rooms = float(counts.get("rooms", 0) or 0)
                    players = float(counts.get("players", 0) or 0)
                    rounds = float(counts.get("rounds", 0) or 0)
                    recent_pop += weight * (rooms * 3.0 + players * 1.0 + rounds * 1.5)
        seed_idx = _seed_rank_index(game)
        seed_prior = (len(INITIAL_GAME_RANK_ORDER) - seed_idx) * 0.6 if seed_idx is not None else 0.0
        return round(recent_pop + seed_prior, 2)

    def _refresh_daily_ranking_locked(self, today: Optional[date] = None, force: bool = False) -> bool:
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        ranking = self.data.get("dailyRanking")
        published = [g for g in self.data.get("games", []) if g.get("published")]

        # First-time initialization: seed exact curated starting order for Day 0
        if not isinstance(ranking, dict) or not ranking.get("date") or not isinstance(ranking.get("order"), list):
            ordered = sorted(
                published,
                key=lambda g: (
                    _seed_rank_index(g) if _seed_rank_index(g) is not None else 999,
                    -int(g.get("plays", 0) or 0),
                    str((g.get("live") or {}).get("title") or "").lower(),
                ),
            )
            scores = {
                g["id"]: round(
                    (len(INITIAL_GAME_RANK_ORDER) - _seed_rank_index(g)) * 0.6
                    if _seed_rank_index(g) is not None
                    else 0.0,
                    2,
                )
                for g in ordered
            }
            self.data["dailyRanking"] = {
                "date": today_str,
                "initializedAt": today_str,
                "order": [g["id"] for g in ordered],
                "scores": scores,
            }
            return True

        # Same day: keep daily snapshot stable all day
        if ranking.get("date") == today_str and not force:
            return False

        # New day: recompute rankings from trailing 14-day popularity + gentle seed prior
        prev_order = ranking.get("order") or []
        prev_pos = {gid: i for i, gid in enumerate(prev_order)}
        scores: Dict[str, float] = {}
        for g in published:
            scores[g["id"]] = self._compute_popularity_score_locked(g, today_date)

        ordered = sorted(
            published,
            key=lambda g: (
                -scores.get(g["id"], 0.0),
                _seed_rank_index(g) if _seed_rank_index(g) is not None else 999,
                prev_pos.get(g["id"], 999),
                str((g.get("live") or {}).get("title") or "").lower(),
            ),
        )
        self.data["dailyRanking"] = {
            "date": today_str,
            "initializedAt": ranking.get("initializedAt") or today_str,
            "order": [g["id"] for g in ordered],
            "scores": scores,
        }
        return True

    def refresh_daily_ranking_if_needed(self, today: Optional[date] = None, force: bool = False) -> bool:
        with self.lock:
            changed = self._refresh_daily_ranking_locked(today=today, force=force)
            if changed:
                self._save_locked()
            return changed

    def get_ranking_date(self) -> str:
        with self.lock:
            ranking = self.data.get("dailyRanking")
            if isinstance(ranking, dict) and ranking.get("date"):
                return str(ranking["date"])
            return _utc_today().isoformat()

    # --- Games ---
    def list_public_games(self, today: Optional[date] = None) -> List[Dict]:
        with self.lock:
            if self._refresh_daily_ranking_locked(today=today):
                self._save_locked()
            ranking = self.data.get("dailyRanking") or {}
            rank_order = ranking.get("order") or []
            rank_pos = {gid: idx for idx, gid in enumerate(rank_order)}
            rank_scores = ranking.get("scores") or {}
            rank_date = str(ranking.get("date") or _utc_today(today).isoformat())

            out = []
            for g in self.data["games"]:
                if not g.get("published"):
                    continue
                live = g["live"]
                out.append(
                    {
                        "id": g["id"],
                        "slug": g["slug"],
                        "title": live["title"],
                        "tagline": live["tagline"],
                        "icon": live.get("icon", "🎮"),
                        "template": live["template"],
                        "theme": live.get("theme", "midnight"),
                        "themeColors": THEMES.get(live.get("theme", "midnight"), THEMES["midnight"]),
                        "minPlayers": live.get("minPlayers", 2),
                        "maxPlayers": live.get("maxPlayers", 40),
                        "settings": live.get("settings", {}),
                        "version": g.get("version", 1),
                        "plays": g.get("plays", 0),
                        "featured": g.get("featured", False),
                        "ownerEmail": g.get("ownerEmail", ""),
                        "editors": g.get("editors", []),
                        "popularityScore": float(rank_scores.get(g["id"], 0.0)),
                        "rankUpdatedDate": rank_date,
                        "itemCount": len(
                            live.get("content", {}).get("questions")
                            or live.get("content", {}).get("prompts")
                            or live.get("content", {}).get("words")
                            or []
                        ),
                    }
                )
            out.sort(
                key=lambda x: (
                    rank_pos.get(x["id"], 10000),
                    -x["plays"],
                    x["title"].lower(),
                )
            )
            for idx, item in enumerate(out, 1):
                item["rank"] = idx
            return out

    def list_studio_games(self, user: Dict) -> List[Dict]:
        email = user["email"].lower()
        is_admin = user.get("role") == "admin"
        with self.lock:
            out = []
            for g in self.data["games"]:
                if not is_admin and email not in [e.lower() for e in g.get("editors", [])]:
                    continue
                out.append(self._summarize_studio_game(g))
            out.sort(key=lambda x: -x["updatedAt"])
            return out

    def _summarize_studio_game(self, g: Dict) -> Dict:
        draft = g["draft"]
        live = g["live"]
        has_unpublished = draft != live
        desc_ver = int(g.get("descVersion", 1))
        built_ver = int(g.get("builtDescVersion", desc_ver if g.get("published") else 0))
        needs_build = desc_ver > built_ver
        staging_tested = bool(g.get("stagingTested", False))
        build_status = str(g.get("buildStatus") or "idle")
        build_started_at = int(g.get("buildStartedAt") or 0)
        build_finished_at = int(g.get("buildFinishedAt") or 0)
        build_message = str(g.get("buildMessage") or "")
        # Auto-recover stuck builds left behind by a container restart/deploy (>4 min old)
        if build_status == "building" and build_started_at and (_now_ms() - build_started_at > 240_000):
            build_status = "failed"
            build_message = "Build appears stalled or interrupted (e.g. by a deploy). Click Build Game to retry."
        review_status = str(g.get("reviewStatus") or "none")
        submitted_by = str(g.get("submittedBy") or "")
        submitted_at = int(g.get("submittedAt") or 0)
        review_note = str(g.get("reviewNote") or "")
        last_verif = copy.deepcopy(g.get("lastVerification"))
        if build_status == "building":
            stage = "building"
        elif needs_build:
            stage = "needs_build"
        elif (not g.get("published") or has_unpublished) and review_status == "pending_review":
            stage = "pending_review"
        elif not g.get("published") or has_unpublished:
            stage = "in_staging"
        else:
            stage = "live"
        builtin_defaults = {d["id"]: d for d in _default_games()}
        builtin_entry = builtin_defaults.get(g["id"])
        return {
            "id": g["id"],
            "slug": g["slug"],
            "ownerEmail": g["ownerEmail"],
            "editors": list(g.get("editors", [])),
            "published": bool(g.get("published")),
            "featured": bool(g.get("featured")),
            "version": g.get("version", 1),
            "plays": g.get("plays", 0),
            "updatedAt": g.get("updatedAt", 0),
            "hasUnpublishedChanges": has_unpublished,
            "isBuiltin": builtin_entry is not None,
            "builtinTemplate": builtin_entry["live"]["template"] if builtin_entry else None,
            "descVersion": desc_ver,
            "builtDescVersion": built_ver,
            "needsBuild": needs_build,
            "stagingTested": staging_tested,
            "buildStatus": build_status,
            "buildStartedAt": build_started_at,
            "buildFinishedAt": build_finished_at,
            "buildMessage": build_message,
            "reviewStatus": review_status,
            "submittedBy": submitted_by,
            "submittedAt": submitted_at,
            "reviewNote": review_note,
            "stage": stage,
            "lastVerification": last_verif,
            "title": draft["title"],
            "tagline": draft["tagline"],
            "icon": draft.get("icon", "🎮"),
            "template": draft["template"],
            "theme": draft.get("theme", "midnight"),
            "themeColors": THEMES.get(draft.get("theme", "midnight"), THEMES["midnight"]),
            "draft": copy.deepcopy(draft),
            "liveVersion": g.get("version", 1),
            "historyCount": len(g.get("history", [])),
            "changelog": copy.deepcopy(g.get("changelog", [])[:10]),
        }

    def get_game(self, game_id: str) -> Optional[Dict]:
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            return copy.deepcopy(g) if g else None

    def can_edit_game(self, user: Optional[Dict], game: Dict) -> bool:
        if not user:
            return False
        if user.get("role") == "admin":
            return True
        email = user["email"].lower()
        return email in [e.lower() for e in game.get("editors", [])]

    def can_publish_game(self, user: Optional[Dict]) -> bool:
        if not user:
            return False
        return user.get("role") in ("editor", "admin")

    def record_game_activity(
        self,
        game_id: str,
        rooms: int = 0,
        players: int = 0,
        rounds: int = 0,
        today: Optional[date] = None,
    ) -> None:
        if rooms <= 0 and players <= 0 and rounds <= 0:
            return
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        cutoff_str = (today_date - timedelta(days=STATS_RETENTION_DAYS)).isoformat()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return
            if rooms > 0:
                g["plays"] = int(g.get("plays", 0) or 0) + int(rooms)
            stats = g.setdefault("dailyStats", {})
            bucket = stats.setdefault(today_str, {"rooms": 0, "players": 0, "rounds": 0})
            if rooms > 0:
                bucket["rooms"] = int(bucket.get("rooms", 0) or 0) + int(rooms)
            if players > 0:
                bucket["players"] = int(bucket.get("players", 0) or 0) + int(players)
            if rounds > 0:
                bucket["rounds"] = int(bucket.get("rounds", 0) or 0) + int(rounds)
            # Prune stats older than retention window
            for old_day in list(stats.keys()):
                if str(old_day) < cutoff_str:
                    stats.pop(old_day, None)
            self._save_locked()

    def increment_plays(self, game_id: str, today: Optional[date] = None) -> None:
        self.record_game_activity(game_id, rooms=1, today=today)

    # --- GTM Attribution & Funnel Analytics ---
    def normalize_attribution(self, raw: Optional[Dict]) -> Dict[str, str]:
        if not isinstance(raw, dict):
            return {"utmSource": "", "utmMedium": "", "utmCampaign": "", "referrerHost": ""}
        return {
            "utmSource": _sanitize_utm_token(raw.get("utmSource") or raw.get("utm_source") or ""),
            "utmMedium": _sanitize_utm_token(raw.get("utmMedium") or raw.get("utm_medium") or ""),
            "utmCampaign": _sanitize_utm_token(raw.get("utmCampaign") or raw.get("utm_campaign") or ""),
            "referrerHost": _sanitize_referrer_host(
                raw.get("referrerHost") or raw.get("referrer_host") or raw.get("referrer") or ""
            ),
        }

    def record_funnel_event(
        self,
        event: str,
        attribution: Optional[Dict] = None,
        game_id: str = "",
        host_id: str = "",
        today: Optional[date] = None,
    ) -> bool:
        ev = str(event or "").strip().lower()
        field = FUNNEL_EVENT_FIELDS.get(ev)
        if not field:
            return False
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        cutoff_str = (today_date - timedelta(days=STATS_RETENTION_DAYS)).isoformat()
        host_cutoff_str = (today_date - timedelta(days=HOST_HISTORY_RETENTION_DAYS)).isoformat()
        attr = self.normalize_attribution(attribution)
        clean_host = str(host_id or "").strip()[:120]

        with self.lock:
            growth = self.data.setdefault("growthAnalytics", {})
            daily_funnel = growth.setdefault("dailyFunnel", {})
            bucket = daily_funnel.setdefault(today_str, _empty_funnel_bucket())
            bucket[field] = int(bucket.get(field, 0) or 0) + 1

            # Track anonymous repeat hosts across distinct UTC days
            if ev == "room_created" and clean_host:
                host_hash = hashlib.sha256(clean_host.encode("utf-8")).hexdigest()[:16]
                host_history = growth.setdefault("hostHistory", {})
                existing = host_history.get(host_hash)
                if isinstance(existing, dict):
                    last_day = str(existing.get("lastDay") or "")
                    if last_day and last_day < today_str:
                        bucket["repeatHosts"] = int(bucket.get("repeatHosts", 0) or 0) + 1
                        existing["lastDay"] = today_str
                else:
                    host_history[host_hash] = {"firstDay": today_str, "lastDay": today_str}
                # Prune stale host history entries
                for hk in list(host_history.keys()):
                    rec = host_history.get(hk)
                    if not isinstance(rec, dict) or str(rec.get("lastDay") or "") < host_cutoff_str:
                        host_history.pop(hk, None)
                if len(host_history) > MAX_HOST_HISTORY_ENTRIES:
                    oldest = sorted(
                        host_history.items(),
                        key=lambda kv: str((kv[1] or {}).get("lastDay") or ""),
                    )
                    for hk, _ in oldest[: len(host_history) - MAX_HOST_HISTORY_ENTRIES]:
                        host_history.pop(hk, None)

            # Attribution breakdown per UTC day
            daily_attr = growth.setdefault("dailyAttribution", {})
            day_sources = daily_attr.setdefault(today_str, {})
            src_key = _attribution_key(attr)
            if src_key not in day_sources and len(day_sources) >= MAX_ATTRIBUTION_KEYS_PER_DAY:
                src_key = "other|||"
                attr = {"utmSource": "other", "utmMedium": "", "utmCampaign": "", "referrerHost": ""}
            src_bucket = day_sources.setdefault(
                src_key,
                {
                    "utmSource": attr["utmSource"],
                    "utmMedium": attr["utmMedium"],
                    "utmCampaign": attr["utmCampaign"],
                    "referrerHost": attr["referrerHost"],
                    "visits": 0,
                    "roomsCreated": 0,
                    "activatedRooms": 0,
                    "completedGames": 0,
                    "replays": 0,
                    "shareClicks": 0,
                },
            )
            src_bucket[field] = int(src_bucket.get(field, 0) or 0) + 1

            # Prune expired days
            for old_day in list(daily_funnel.keys()):
                if str(old_day) < cutoff_str:
                    daily_funnel.pop(old_day, None)
            for old_day in list(daily_attr.keys()):
                if str(old_day) < cutoff_str:
                    daily_attr.pop(old_day, None)

            self._save_locked()
            return True

    def record_device(self, device_id: object, attribution: Optional[Dict] = None, today: Optional[date] = None) -> bool:
        """Remember that this browser was here today: only a hash of its random id, for 30 days.

        True when it had not been here yet today.
        """
        clean = str(device_id or "").strip() if isinstance(device_id, str) else ""
        if not 8 <= len(clean) <= 120:
            return False
        device = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        source = _attribution_key(self.normalize_attribution(attribution))
        with self.lock:
            growth = self.data.setdefault("growthAnalytics", {})
            daily = growth.setdefault("dailyDevices", {})
            growth.setdefault("uniqueDevicesSince", today_str)
            devices = daily.setdefault(today_str, {})
            if device in devices or len(devices) >= MAX_DEVICES_PER_DAY:
                return False
            known = set(devices.values())
            devices[device] = source if source in known or len(known) < MAX_ATTRIBUTION_KEYS_PER_DAY else "other|||"
            first_day = (today_date - timedelta(days=STATS_RETENTION_DAYS - 1)).isoformat()
            for old_day in [day for day in daily if day < first_day]:
                del daily[old_day]
            self._save_locked()
            return True

    def record_place(self, place: Tuple[str, str, str], today: Optional[date] = None, **counts: int) -> None:
        """Add to a day's totals of a rough place. Nothing about who it was goes in (see server/places.py)."""
        today_date = _utc_today(today)
        cutoff = (today_date - timedelta(days=STATS_RETENTION_DAYS - 1)).isoformat()
        with self.lock:
            days = self.data.setdefault("growthAnalytics", {}).setdefault("dailyPlaces", {})
            places.add(days, today_date.isoformat(), place, cutoff, **counts)
            self._save_locked()

    def _prune_daily_map_locked(self, daily_map: Dict, cutoff_str: str) -> None:
        for old_day in list(daily_map.keys()):
            if str(old_day) < cutoff_str:
                daily_map.pop(old_day, None)

    def record_game_funnel_delta(
        self,
        game_id: str,
        *,
        rooms_created: int = 0,
        activated_rooms: int = 0,
        completed_games: int = 0,
        replays: int = 0,
        rounds_played: int = 0,
        activated_players: int = 0,
        today: Optional[date] = None,
    ) -> bool:
        """Record aggregate per-game daily funnel counters (no PII or room codes)."""
        gid = _sanitize_game_id(game_id)
        deltas = (
            ("roomsCreated", int(rooms_created or 0)),
            ("activatedRooms", int(activated_rooms or 0)),
            ("completedGames", int(completed_games or 0)),
            ("replays", int(replays or 0)),
            ("roundsPlayed", int(rounds_played or 0)),
            ("activatedPlayers", int(activated_players or 0)),
        )
        if not gid or not any(val != 0 for _, val in deltas):
            return False
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        cutoff_str = (today_date - timedelta(days=STATS_RETENTION_DAYS)).isoformat()
        with self.lock:
            growth = self.data.setdefault("growthAnalytics", {})
            daily_games = growth.setdefault("dailyGameFunnel", {})
            day_games = daily_games.setdefault(today_str, {})
            bucket = day_games.setdefault(gid, _empty_game_funnel_bucket())
            for field, val in deltas:
                if val != 0:
                    bucket[field] = max(0, int(bucket.get(field, 0) or 0) + val)
            self._prune_daily_map_locked(daily_games, cutoff_str)
            self._save_locked()
            return True

    def record_party_size(
        self,
        player_count: int,
        *,
        prev_bucket: str = "",
        today: Optional[date] = None,
    ) -> str:
        """Bucket an activated room's party size into 2, 3-4, 5-8, or 9+ players."""
        bucket = party_size_bucket(player_count)
        if not bucket:
            return ""
        if prev_bucket == bucket:
            return bucket
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        cutoff_str = (today_date - timedelta(days=STATS_RETENTION_DAYS)).isoformat()
        with self.lock:
            growth = self.data.setdefault("growthAnalytics", {})
            daily_sizes = growth.setdefault("dailyPartySizes", {})
            day_bucket = daily_sizes.setdefault(today_str, _empty_party_size_bucket())
            if prev_bucket in PARTY_SIZE_BUCKETS:
                day_bucket[prev_bucket] = max(0, int(day_bucket.get(prev_bucket, 0) or 0) - 1)
            day_bucket[bucket] = int(day_bucket.get(bucket, 0) or 0) + 1
            self._prune_daily_map_locked(daily_sizes, cutoff_str)
            self._save_locked()
            return bucket

    def record_game_switch(
        self,
        from_game_id: str,
        to_game_id: str,
        *,
        today: Optional[date] = None,
    ) -> bool:
        """Count an aggregate fromGame -> toGame transition when a room switches games."""
        from_gid = _sanitize_game_id(from_game_id)
        to_gid = _sanitize_game_id(to_game_id)
        if not from_gid or not to_gid or from_gid == to_gid:
            return False
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        cutoff_str = (today_date - timedelta(days=STATS_RETENTION_DAYS)).isoformat()
        pair_key = f"{from_gid}->{to_gid}"
        with self.lock:
            growth = self.data.setdefault("growthAnalytics", {})
            daily_switches = growth.setdefault("dailyGameSwitches", {})
            day_pairs = daily_switches.setdefault(today_str, {})
            if pair_key not in day_pairs and len(day_pairs) >= MAX_GAME_SWITCH_KEYS_PER_DAY:
                return False
            day_pairs[pair_key] = int(day_pairs.get(pair_key, 0) or 0) + 1
            self._prune_daily_map_locked(daily_switches, cutoff_str)
            self._save_locked()
            return True

    def record_room_dropoff(
        self,
        game_id: str,
        phase: str,
        *,
        prev_phase: str = "",
        today: Optional[date] = None,
    ) -> bool:
        """Record aggregate drop-off phase (lobby, round1, midGame, finished) per game."""
        gid = _sanitize_game_id(game_id)
        field = DROP_OFF_FIELDS.get(str(phase or ""))
        prev_field = DROP_OFF_FIELDS.get(str(prev_phase or ""))
        if not gid or (not field and not prev_field):
            return False
        if field and prev_field == field:
            return True
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        cutoff_str = (today_date - timedelta(days=STATS_RETENTION_DAYS)).isoformat()
        with self.lock:
            growth = self.data.setdefault("growthAnalytics", {})
            daily_games = growth.setdefault("dailyGameFunnel", {})
            if field:
                day_games = daily_games.setdefault(today_str, {})
                bucket = day_games.setdefault(gid, _empty_game_funnel_bucket())
                if prev_field:
                    bucket[prev_field] = max(0, int(bucket.get(prev_field, 0) or 0) - 1)
                bucket[field] = int(bucket.get(field, 0) or 0) + 1
            elif prev_field:
                day_games = daily_games.get(today_str)
                bucket = day_games.get(gid) if isinstance(day_games, dict) else None
                if isinstance(bucket, dict):
                    bucket[prev_field] = max(0, int(bucket.get(prev_field, 0) or 0) - 1)
            self._prune_daily_map_locked(daily_games, cutoff_str)
            self._save_locked()
            return True

    def get_growth_analytics(self, days: int = 30, today: Optional[date] = None) -> Dict:
        days = max(7, min(STATS_RETENTION_DAYS, int(days or 30)))
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        day_keys = [(today_date - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
        last7_set = set(day_keys[-7:])
        last30_set = set(day_keys)

        with self.lock:
            growth = self.data.get("growthAnalytics")
            if not isinstance(growth, dict):
                growth = {}
            daily_funnel = growth.get("dailyFunnel") if isinstance(growth.get("dailyFunnel"), dict) else {}
            daily_attr = growth.get("dailyAttribution") if isinstance(growth.get("dailyAttribution"), dict) else {}

            totals_today = _empty_funnel_bucket()
            totals_7d = _empty_funnel_bucket()
            totals_30d = _empty_funnel_bucket()
            timeline: List[Dict] = []

            for d_str in day_keys:
                raw_b = daily_funnel.get(d_str) if isinstance(daily_funnel.get(d_str), dict) else {}
                row = {"date": d_str}
                for key in _empty_funnel_bucket().keys():
                    val = int(raw_b.get(key, 0) or 0)
                    row[key] = val
                    totals_30d[key] += val
                    if d_str in last7_set:
                        totals_7d[key] += val
                    if d_str == today_str:
                        totals_today[key] += val
                timeline.append(row)

            daily_devices = growth.get("dailyDevices") if isinstance(growth.get("dailyDevices"), dict) else {}

            def _devices(allowed_days: set) -> Dict[str, str]:
                """Each device once, with the first source it came from in these days."""
                found: Dict[str, str] = {}
                for day in sorted(allowed_days):
                    for device, source in (daily_devices.get(day) or {}).items():
                        found.setdefault(device, source)
                return found

            totals_today["uniqueDevices"] = len(_devices({today_str}))
            totals_7d["uniqueDevices"] = len(_devices(last7_set))
            totals_30d["uniqueDevices"] = len(_devices(last30_set))
            for row in timeline:
                row["uniqueDevices"] = len(daily_devices.get(row["date"]) or {})

            def _aggregate_attr(allowed_days: set) -> List[Dict]:
                merged: Dict[str, Dict] = {}
                for d_str, sources in daily_attr.items():
                    if d_str not in allowed_days or not isinstance(sources, dict):
                        continue
                    for skey, srow in sources.items():
                        if not isinstance(srow, dict):
                            continue
                        slot = merged.setdefault(
                            skey,
                            {
                                "utmSource": str(srow.get("utmSource") or ""),
                                "utmMedium": str(srow.get("utmMedium") or ""),
                                "utmCampaign": str(srow.get("utmCampaign") or ""),
                                "referrerHost": str(srow.get("referrerHost") or ""),
                                "visits": 0,
                                "roomsCreated": 0,
                                "activatedRooms": 0,
                                "completedGames": 0,
                                "replays": 0,
                                "shareClicks": 0,
                            },
                        )
                        for f in ("visits", "roomsCreated", "activatedRooms", "completedGames", "replays", "shareClicks"):
                            slot[f] += int(srow.get(f, 0) or 0)
                for slot in merged.values():
                    slot["uniqueDevices"] = 0
                for skey in _devices(allowed_days).values():
                    if skey not in merged:
                        labels = dict(zip(("utmSource", "utmMedium", "utmCampaign", "referrerHost"), skey.split("|")))
                        if skey == "direct|||":
                            labels["utmSource"] = ""
                        merged[skey] = {
                            **labels,
                            **{f: 0 for f in ("visits", "roomsCreated", "activatedRooms", "completedGames", "replays", "shareClicks", "uniqueDevices")},
                        }
                    merged[skey]["uniqueDevices"] += 1
                out: List[Dict] = []
                for slot in merged.values():
                    label = slot["utmSource"] or slot["referrerHost"] or "direct"
                    out.append(
                        {
                            **slot,
                            "source": label,
                            "activationRatePct": _pct(slot["activatedRooms"], slot["roomsCreated"]),
                            "completionRatePct": _pct(slot["completedGames"], slot["activatedRooms"]),
                        }
                    )
                out.sort(
                    key=lambda x: (
                        -x["activatedRooms"],
                        -x["roomsCreated"],
                        -x["visits"],
                        x["source"],
                    )
                )
                return out[:50]

            daily_game_funnel = (
                growth.get("dailyGameFunnel") if isinstance(growth.get("dailyGameFunnel"), dict) else {}
            )
            daily_party_sizes = (
                growth.get("dailyPartySizes") if isinstance(growth.get("dailyPartySizes"), dict) else {}
            )
            daily_game_switches = (
                growth.get("dailyGameSwitches") if isinstance(growth.get("dailyGameSwitches"), dict) else {}
            )

            game_meta: Dict[str, Dict] = {}
            for g in self.data.get("games", []):
                live = g.get("live") or g.get("draft") or {}
                game_meta[g["id"]] = {
                    "title": str(live.get("title") or g["id"]),
                    "icon": str(live.get("icon") or "🎮"),
                    "published": bool(g.get("published")),
                }

            def _game_info(gid: str) -> Dict:
                info = game_meta.get(gid)
                if info:
                    return info
                return {"title": gid, "icon": "🎮", "published": False}

            def _aggregate_game_funnel(allowed_days: set) -> List[Dict]:
                merged: Dict[str, Dict[str, int]] = {}
                for gid, info in game_meta.items():
                    if info["published"]:
                        merged[gid] = _empty_game_funnel_bucket()
                for d_str, per_game in daily_game_funnel.items():
                    if d_str not in allowed_days or not isinstance(per_game, dict):
                        continue
                    for gid, raw_row in per_game.items():
                        if not isinstance(raw_row, dict):
                            continue
                        slot = merged.setdefault(gid, _empty_game_funnel_bucket())
                        for field in _empty_game_funnel_bucket().keys():
                            slot[field] += int(raw_row.get(field, 0) or 0)
                out: List[Dict] = []
                for gid, counts in merged.items():
                    info = _game_info(gid)
                    rooms_created = counts["roomsCreated"]
                    activated = counts["activatedRooms"]
                    completed = counts["completedGames"]
                    replays = counts["replays"]
                    rounds_played = counts["roundsPlayed"]
                    activated_players = counts["activatedPlayers"]
                    d_lobby = counts["dropOffLobby"]
                    d_round1 = counts["dropOffRound1"]
                    d_mid = counts["dropOffMidGame"]
                    d_fin = counts["dropOffFinished"]
                    d_total = d_lobby + d_round1 + d_mid + d_fin
                    out.append(
                        {
                            "gameId": gid,
                            "title": info["title"],
                            "icon": info["icon"],
                            "published": info["published"],
                            "roomsCreated": rooms_created,
                            "activatedRooms": activated,
                            "completedGames": completed,
                            "replays": replays,
                            "roundsPlayed": rounds_played,
                            "activatedPlayers": activated_players,
                            "activationRatePct": _pct(activated, rooms_created),
                            "completionRatePct": _pct(completed, activated),
                            "replayRatePct": _pct(replays, completed),
                            "avgRounds": _avg(rounds_played, activated),
                            "avgPlayers": _avg(activated_players, activated),
                            "dropOff": {
                                "total": d_total,
                                "lobby": d_lobby,
                                "round1": d_round1,
                                "midGame": d_mid,
                                "finished": d_fin,
                                "lobbyPct": _pct(d_lobby, d_total),
                                "round1Pct": _pct(d_round1, d_total),
                                "midGamePct": _pct(d_mid, d_total),
                                "finishedPct": _pct(d_fin, d_total),
                            },
                        }
                    )
                out.sort(
                    key=lambda x: (
                        -x["roomsCreated"],
                        -x["activatedRooms"],
                        -x["dropOff"]["total"],
                        x["title"].lower(),
                    )
                )
                return out

            def _aggregate_party_sizes(allowed_days: set) -> Dict:
                counts = _empty_party_size_bucket()
                for d_str in allowed_days:
                    raw_ps = daily_party_sizes.get(d_str)
                    if not isinstance(raw_ps, dict):
                        continue
                    for key in PARTY_SIZE_BUCKETS:
                        counts[key] += int(raw_ps.get(key, 0) or 0)
                total = sum(counts.values())
                return {
                    "total": total,
                    "counts": counts,
                    "buckets": [
                        {
                            "key": key,
                            "label": PARTY_SIZE_LABELS[key],
                            "count": counts[key],
                            "sharePct": _pct(counts[key], total),
                        }
                        for key in PARTY_SIZE_BUCKETS
                    ],
                }

            party_sizes_daily: List[Dict] = []
            for d_str in day_keys:
                raw_ps = daily_party_sizes.get(d_str) if isinstance(daily_party_sizes.get(d_str), dict) else {}
                day_counts = {key: int(raw_ps.get(key, 0) or 0) for key in PARTY_SIZE_BUCKETS}
                party_sizes_daily.append(
                    {
                        "date": d_str,
                        **day_counts,
                        "total": sum(day_counts.values()),
                    }
                )

            def _aggregate_switches(allowed_days: set) -> Dict:
                pair_counts: Dict[str, int] = {}
                for d_str, pairs in daily_game_switches.items():
                    if d_str not in allowed_days or not isinstance(pairs, dict):
                        continue
                    for pkey, cnt in pairs.items():
                        val = int(cnt or 0)
                        if val > 0 and "->" in str(pkey):
                            pair_counts[str(pkey)] = pair_counts.get(str(pkey), 0) + val
                total = sum(pair_counts.values())
                rows: List[Dict] = []
                for pkey, cnt in pair_counts.items():
                    from_gid, to_gid = pkey.split("->", 1)
                    f_info = _game_info(from_gid)
                    t_info = _game_info(to_gid)
                    rows.append(
                        {
                            "fromGameId": from_gid,
                            "fromTitle": f_info["title"],
                            "fromIcon": f_info["icon"],
                            "toGameId": to_gid,
                            "toTitle": t_info["title"],
                            "toIcon": t_info["icon"],
                            "count": cnt,
                            "sharePct": _pct(cnt, total),
                        }
                    )
                rows.sort(key=lambda x: (-x["count"], x["fromTitle"].lower(), x["toTitle"].lower()))
                return {"total": total, "pairs": rows[:10]}

            rates_7d = _compute_funnel_rates(totals_7d)
            rates_30d = _compute_funnel_rates(totals_30d)
            return {
                "today": totals_today,
                "last7d": totals_7d,
                "last30d": totals_30d,
                "rates7d": rates_7d,
                "rates30d": rates_30d,
                "healthBadges7d": _compute_health_badges(totals_7d, rates_7d),
                "healthBadges30d": _compute_health_badges(totals_30d, rates_30d),
                "attribution7d": _aggregate_attr(last7_set),
                "attribution30d": _aggregate_attr(last30_set),
                "gameFunnel7d": _aggregate_game_funnel(last7_set),
                "gameFunnel30d": _aggregate_game_funnel(last30_set),
                "partySizes7d": _aggregate_party_sizes(last7_set),
                "partySizes30d": _aggregate_party_sizes(last30_set),
                "partySizesDaily": party_sizes_daily,
                "gameSwitches7d": _aggregate_switches(last7_set),
                "gameSwitches30d": _aggregate_switches(last30_set),
                "timeline": timeline,
                "uniqueDevicesSince": str(growth.get("uniqueDevicesSince") or ""),
            }

    def get_analytics_summary(self, days: int = 30, today: Optional[date] = None) -> Dict:
        """Aggregate all-time, daily, 7d, and 30d arcade analytics for the admin dashboard."""
        days = max(7, min(STATS_RETENTION_DAYS, int(days or 30)))
        today_date = _utc_today(today)
        today_str = today_date.isoformat()
        day_keys = [(today_date - timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1)]
        last7_set = set(day_keys[-7:])
        last30_set = set(day_keys)

        with self.lock:
            if self._refresh_daily_ranking_locked(today=today_date):
                self._save_locked()
            ranking = self.data.get("dailyRanking") or {}
            rank_order = ranking.get("order") or []
            rank_pos = {gid: idx + 1 for idx, gid in enumerate(rank_order)}
            rank_scores = ranking.get("scores") or {}

            timeline_map: Dict[str, Dict[str, int]] = {
                d: {"date": d, "rooms": 0, "players": 0, "rounds": 0} for d in day_keys
            }
            totals_today = {"rooms": 0, "players": 0, "rounds": 0}
            totals_7d = {"rooms": 0, "players": 0, "rounds": 0}
            totals_30d = {"rooms": 0, "players": 0, "rounds": 0}
            all_time_plays = 0
            published_count = 0
            games_out: List[Dict] = []

            for g in self.data.get("games", []):
                live = g.get("live") or g.get("draft") or {}
                is_pub = bool(g.get("published"))
                if is_pub:
                    published_count += 1
                plays = int(g.get("plays", 0) or 0)
                all_time_plays += plays

                g_today = {"rooms": 0, "players": 0, "rounds": 0}
                g_7d = {"rooms": 0, "players": 0, "rounds": 0}
                g_30d = {"rooms": 0, "players": 0, "rounds": 0}

                stats = g.get("dailyStats") if isinstance(g.get("dailyStats"), dict) else {}
                for d_str, counts in stats.items():
                    if not isinstance(counts, dict) or d_str not in last30_set:
                        continue
                    r_cnt = int(counts.get("rooms", 0) or 0)
                    p_cnt = int(counts.get("players", 0) or 0)
                    rd_cnt = int(counts.get("rounds", 0) or 0)

                    timeline_map[d_str]["rooms"] += r_cnt
                    timeline_map[d_str]["players"] += p_cnt
                    timeline_map[d_str]["rounds"] += rd_cnt

                    g_30d["rooms"] += r_cnt
                    g_30d["players"] += p_cnt
                    g_30d["rounds"] += rd_cnt
                    totals_30d["rooms"] += r_cnt
                    totals_30d["players"] += p_cnt
                    totals_30d["rounds"] += rd_cnt

                    if d_str in last7_set:
                        g_7d["rooms"] += r_cnt
                        g_7d["players"] += p_cnt
                        g_7d["rounds"] += rd_cnt
                        totals_7d["rooms"] += r_cnt
                        totals_7d["players"] += p_cnt
                        totals_7d["rounds"] += rd_cnt

                    if d_str == today_str:
                        g_today["rooms"] += r_cnt
                        g_today["players"] += p_cnt
                        g_today["rounds"] += rd_cnt
                        totals_today["rooms"] += r_cnt
                        totals_today["players"] += p_cnt
                        totals_today["rounds"] += rd_cnt

                games_out.append(
                    {
                        "id": g["id"],
                        "title": live.get("title") or g["id"],
                        "icon": live.get("icon") or "🎮",
                        "template": live.get("template") or "",
                        "published": is_pub,
                        "featured": bool(g.get("featured")),
                        "rank": rank_pos.get(g["id"]),
                        "popularityScore": float(rank_scores.get(g["id"], self._compute_popularity_score_locked(g, today_date))),
                        "maxPlayers": int(live.get("maxPlayers", 40) or 40),
                        "plays": plays,
                        "today": g_today,
                        "last7d": g_7d,
                        "last30d": g_30d,
                        "itemCount": len(
                            live.get("content", {}).get("questions")
                            or live.get("content", {}).get("prompts")
                            or live.get("content", {}).get("words")
                            or []
                        ),
                    }
                )

            games_out.sort(
                key=lambda x: (
                    0 if x["published"] else 1,
                    x["rank"] if x["rank"] is not None else 9999,
                    -x["plays"],
                    x["title"].lower(),
                )
            )
            timeline = [timeline_map[d] for d in day_keys]
            peak_day = max(timeline, key=lambda item: (item["players"], item["rooms"]), default={"date": today_str, "players": 0, "rooms": 0})

            return {
                "summary": {
                    "allTimePlays": all_time_plays,
                    "publishedGames": published_count,
                    "totalGames": len(games_out),
                    "today": totals_today,
                    "last7d": totals_7d,
                    "last30d": totals_30d,
                    "peakDailyPlayers": peak_day["players"],
                    "peakDailyDate": peak_day["date"] if peak_day["players"] > 0 else "",
                },
                "timeline": timeline,
                "games": games_out,
                "ranking": {
                    "date": str(ranking.get("date") or today_str),
                    "initializedAt": str(ranking.get("initializedAt") or today_str),
                    "windowDays": RANKING_WINDOW_DAYS,
                    "retentionDays": STATS_RETENTION_DAYS,
                },
                "growth": self.get_growth_analytics(days=days, today=today_date),
                "places": places.report(
                    (self.data.get("growthAnalytics") or {}).get("dailyPlaces") or {},
                    [(today_date - timedelta(days=i)).isoformat() for i in range(STATS_RETENTION_DAYS - 1, -1, -1)],
                ),
                "insights": self.get_insights_analytics(days=days, today=today_date),
                "testRoomsExcludedFrom": self.data["testRoomsExcludedFrom"],
            }

    # --- Privacy-Safe Device, Language, Time-Zone, Peak-Hour & Connection Insights ---
    def _known_game_slugs_locked(self) -> set:
        slugs = set(insights_mod.KNOWN_GAME_SLUGS)
        for g in self.data.get("games", []):
            gid = str(g.get("id") or "").strip().lower()
            slug = str(g.get("slug") or "").strip().lower()
            if gid:
                slugs.add(gid)
            if slug:
                slugs.add(slug)
        return slugs

    def _get_daily_insights_bucket_locked(self, today_date: date) -> Dict:
        today_str = today_date.isoformat()
        first_day = (today_date - timedelta(days=STATS_RETENTION_DAYS - 1)).isoformat()
        growth = self.data.setdefault("growthAnalytics", {})
        daily = growth.setdefault("dailyInsights", {})
        for old_day in [d for d in list(daily.keys()) if str(d) < first_day]:
            daily.pop(old_day, None)
        bucket = daily.get(today_str)
        if not isinstance(bucket, dict):
            bucket = insights_mod.empty_daily_insights_bucket()
            daily[today_str] = bucket
        return bucket

    def has_device_today(self, device_id: object, today: Optional[date] = None) -> bool:
        """Return True if this browser ID hash is already recorded in today's dailyDevices."""
        dev_hash = insights_mod.hash_device_id(device_id)
        if not dev_hash:
            return False
        today_str = _utc_today(today).isoformat()
        with self.lock:
            growth = self.data.get("growthAnalytics")
            if not isinstance(growth, dict):
                return False
            daily = growth.get("dailyDevices")
            if not isinstance(daily, dict):
                return False
            devices = daily.get(today_str)
            return isinstance(devices, dict) and dev_hash in devices

    def _ensure_device_today_locked(self, device_id: object, today_date: date) -> bool:
        """Record device_id in dailyDevices[today] if absent; return True only when newly seen today."""
        dev_hash = insights_mod.hash_device_id(device_id)
        if not dev_hash:
            return False
        today_str = today_date.isoformat()
        growth = self.data.setdefault("growthAnalytics", {})
        daily = growth.setdefault("dailyDevices", {})
        growth.setdefault("uniqueDevicesSince", today_str)
        devices = daily.setdefault(today_str, {})
        if dev_hash in devices or len(devices) >= MAX_DEVICES_PER_DAY:
            return False
        devices[dev_hash] = "direct|||"
        first_day = (today_date - timedelta(days=STATS_RETENTION_DAYS - 1)).isoformat()
        for old_day in [day for day in list(daily.keys()) if day < first_day]:
            del daily[old_day]
        return True

    def _record_lang_and_tz_locked(
        self,
        bucket: Dict,
        lang: str,
        tz_region: str,
        count_device_today: bool,
    ) -> None:
        """Increment pure daily aggregate counters once per browser per UTC day (no per-device map)."""
        if not count_device_today:
            return
        if lang:
            langs = bucket.setdefault("languages", {})
            if lang not in langs and len(langs) >= insights_mod.MAX_LANG_KEYS_PER_DAY:
                lang = "Other"
            langs[lang] = int(langs.get(lang, 0) or 0) + 1
        if tz_region:
            tzs = bucket.setdefault("tzRegions", {})
            if tz_region not in tzs and len(tzs) >= insights_mod.MAX_TZ_KEYS_PER_DAY:
                tz_region = "Other"
            tzs[tz_region] = int(tzs.get(tz_region, 0) or 0) + 1

    def record_insight_visit(
        self,
        *,
        user_agent: object = "",
        view_mode: object = "",
        language: object = "",
        accept_language: object = "",
        time_zone: object = "",
        landing_path: object = "/",
        device_id: object = "",
        new_device_today: Optional[bool] = None,
        today: Optional[date] = None,
    ) -> None:
        today_date = _utc_today(today)
        device_bucket = insights_mod.classify_device_bucket(user_agent, view_mode)
        lang = insights_mod.normalize_language(language, accept_language)
        tz_region = insights_mod.normalize_timezone_region(time_zone)
        with self.lock:
            coarse_path = insights_mod.normalize_landing_path(landing_path, self._known_game_slugs_locked())
            bucket = self._get_daily_insights_bucket_locked(today_date)
            dm = bucket.setdefault("deviceMix", {k: {"visits": 0, "joins": 0} for k in insights_mod.DEVICE_BUCKETS})
            slot = dm.setdefault(device_bucket, {"visits": 0, "joins": 0})
            slot["visits"] = int(slot.get("visits", 0) or 0) + 1

            lpaths = bucket.setdefault("landingPaths", {})
            if coarse_path not in lpaths and len(lpaths) >= insights_mod.MAX_LANDING_PATHS_PER_DAY:
                coarse_path = "Other"
            lpaths[coarse_path] = int(lpaths.get(coarse_path, 0) or 0) + 1

            is_new = (
                bool(new_device_today)
                if new_device_today is not None
                else self._ensure_device_today_locked(device_id, today_date)
            )
            self._record_lang_and_tz_locked(bucket, lang, tz_region, is_new)
            self._save_locked()

    def record_insight_room_start(
        self,
        *,
        user_agent: object = "",
        view_mode: object = "",
        language: object = "",
        accept_language: object = "",
        time_zone: object = "",
        host_id: object = "",
        from_daily: bool = False,
        new_device_today: Optional[bool] = None,
        now_utc: Optional[datetime] = None,
    ) -> None:
        dt = now_utc.astimezone(timezone.utc) if isinstance(now_utc, datetime) else datetime.now(timezone.utc)
        today_date = dt.date()
        hour_key = str(dt.hour)
        device_bucket = insights_mod.classify_device_bucket(user_agent, view_mode)
        lang = insights_mod.normalize_language(language, accept_language)
        tz_region = insights_mod.normalize_timezone_region(time_zone)
        host_hash = insights_mod.hash_device_id(host_id)
        with self.lock:
            bucket = self._get_daily_insights_bucket_locked(today_date)
            dm = bucket.setdefault("deviceMix", {k: {"visits": 0, "joins": 0} for k in insights_mod.DEVICE_BUCKETS})
            slot = dm.setdefault(device_bucket, {"visits": 0, "joins": 0})
            slot["joins"] = int(slot.get("joins", 0) or 0) + 1

            rsh = bucket.setdefault("roomStartHours", {})
            rsh[hour_key] = int(rsh.get(hour_key, 0) or 0) + 1

            if host_hash:
                hosts = bucket.setdefault("hosts", [])
                if host_hash not in hosts and len(hosts) < insights_mod.MAX_DEVICES_PER_DAY:
                    hosts.append(host_hash)

            if from_daily:
                daily_map = self.data.get("growthAnalytics", {}).get("dailyInsights", {})
                yesterday_str = (today_date - timedelta(days=1)).isoformat()
                recent_started = 0
                recent_to_mp = 0
                for d_key in (yesterday_str, today_date.isoformat()):
                    d_bucket = daily_map.get(d_key)
                    d_dc = d_bucket.get("dailyChallenge") if isinstance(d_bucket, dict) else None
                    if isinstance(d_dc, dict):
                        recent_started += max(0, int(d_dc.get("started", 0) or 0))
                        recent_to_mp += max(0, int(d_dc.get("toMultiplayer", 0) or 0))
                if recent_started > recent_to_mp:
                    dc = bucket.setdefault("dailyChallenge", {"started": 0, "completed": 0, "toMultiplayer": 0})
                    dc["toMultiplayer"] = int(dc.get("toMultiplayer", 0) or 0) + 1

            is_new = (
                bool(new_device_today)
                if new_device_today is not None
                else self._ensure_device_today_locked(host_id, today_date)
            )
            self._record_lang_and_tz_locked(bucket, lang, tz_region, is_new)
            self._save_locked()

    def record_insight_room_join(
        self,
        *,
        user_agent: object = "",
        view_mode: object = "",
        language: object = "",
        accept_language: object = "",
        time_zone: object = "",
        device_id: object = "",
        new_device_today: Optional[bool] = None,
        today: Optional[date] = None,
    ) -> None:
        today_date = _utc_today(today)
        device_bucket = insights_mod.classify_device_bucket(user_agent, view_mode)
        lang = insights_mod.normalize_language(language, accept_language)
        tz_region = insights_mod.normalize_timezone_region(time_zone)
        with self.lock:
            bucket = self._get_daily_insights_bucket_locked(today_date)
            dm = bucket.setdefault("deviceMix", {k: {"visits": 0, "joins": 0} for k in insights_mod.DEVICE_BUCKETS})
            slot = dm.setdefault(device_bucket, {"visits": 0, "joins": 0})
            slot["joins"] = int(slot.get("joins", 0) or 0) + 1
            is_new = (
                bool(new_device_today)
                if new_device_today is not None
                else self._ensure_device_today_locked(device_id, today_date)
            )
            self._record_lang_and_tz_locked(bucket, lang, tz_region, is_new)
            self._save_locked()

    def record_insight_lang_tz(
        self,
        *,
        lang: str = "",
        tz_region: str = "",
        today: Optional[date] = None,
    ) -> None:
        if not lang and not tz_region:
            return
        today_date = _utc_today(today)
        with self.lock:
            bucket = self._get_daily_insights_bucket_locked(today_date)
            self._record_lang_and_tz_locked(bucket, lang, tz_region, True)
            self._save_locked()

    def record_daily_challenge_event(self, event: str, today: Optional[date] = None) -> bool:
        ev = str(event or "").strip().lower()
        field_map = {
            "daily_start": "started",
            "daily_complete": "completed",
            "daily_to_multiplayer": "toMultiplayer",
        }
        field = field_map.get(ev)
        if not field:
            return False
        today_date = _utc_today(today)
        with self.lock:
            bucket = self._get_daily_insights_bucket_locked(today_date)
            dc = bucket.setdefault("dailyChallenge", {"started": 0, "completed": 0, "toMultiplayer": 0})
            dc[field] = int(dc.get(field, 0) or 0) + 1
            self._save_locked()
            return True

    def record_sse_activity(
        self,
        *,
        room_opened: bool = False,
        reconnect: bool = False,
        today: Optional[date] = None,
    ) -> None:
        if not room_opened and not reconnect:
            return
        today_date = _utc_today(today)
        with self.lock:
            bucket = self._get_daily_insights_bucket_locked(today_date)
            sse = bucket.setdefault("sse", {"rooms": 0, "reconnects": 0})
            if room_opened:
                sse["rooms"] = int(sse.get("rooms", 0) or 0) + 1
            if reconnect:
                sse["reconnects"] = int(sse.get("reconnects", 0) or 0) + 1
            self._save_locked()

    def get_insights_analytics(self, days: int = 30, today: Optional[date] = None) -> Dict:
        today_date = _utc_today(today)
        with self.lock:
            growth = self.data.get("growthAnalytics")
            return insights_mod.aggregate_insights(
                growth,
                days=days,
                retention_days=STATS_RETENTION_DAYS,
                today=today_date,
            )

    def create_game(self, owner_email: str, config: Dict, publish_now: bool = False) -> Dict:
        now = _now_ms()
        base_slug = "".join(ch if ch.isalnum() else "-" for ch in config.get("title", "game").lower())
        base_slug = "-".join(part for part in base_slug.split("-") if part)[:28] or "custom-game"
        with self.lock:
            existing_ids = {g["id"] for g in self.data["games"]}
            slug = base_slug
            suffix = 2
            while slug in existing_ids:
                slug = f"{base_slug}-{suffix}"
                suffix += 1
            cfg = copy.deepcopy(config)
            cfg["id"] = slug
            cfg["slug"] = slug
            game = {
                "id": slug,
                "slug": slug,
                "ownerEmail": owner_email.lower(),
                "editors": [owner_email.lower()],
                "published": bool(publish_now),
                "featured": False,
                "version": 1,
                "descVersion": 1,
                "builtDescVersion": 1 if publish_now else 0,
                "stagingTested": False,
                "lastVerification": None,
                "plays": 0,
                "createdAt": now,
                "updatedAt": now,
                "live": copy.deepcopy(cfg),
                "draft": copy.deepcopy(cfg),
                "history": [],
                "changelog": [
                    {"at": now, "by": owner_email.lower(), "note": "Created game draft", "version": 1}
                ],
            }
            self.data["games"].append(game)
            self._save_locked()
            return self._summarize_studio_game(game)

    def update_game_draft(self, game_id: str, new_draft: Dict, editor_email: str, note: str, bump_desc: bool = True) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            new_draft = copy.deepcopy(new_draft)
            new_draft["id"] = g["id"]
            new_draft["slug"] = g["slug"]
            g["draft"] = new_draft
            if bump_desc:
                if "builtDescVersion" not in g:
                    g["builtDescVersion"] = int(g.get("descVersion", 1)) if g.get("published") else 0
                g["descVersion"] = int(g.get("descVersion", 1)) + 1
                g["stagingTested"] = False
                g["reviewStatus"] = "none"
                g["reviewNote"] = ""
                g["lastVerification"] = None
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": editor_email.lower(), "note": note[:140], "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def cancel_build(self, game_id: str, editor_email: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            g["buildStatus"] = "idle"
            g["buildStartedAt"] = 0
            g["buildFinishedAt"] = now
            g["buildMessage"] = ""
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": editor_email.lower(), "note": "Canceled / reset stuck build", "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def start_build(self, game_id: str, editor_email: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            g["buildStatus"] = "building"
            g["buildStartedAt"] = now
            g["buildFinishedAt"] = 0
            g["buildMessage"] = "Coding Agent is building your game into Staging…"
            g["updatedAt"] = now
            self._save_locked()
            return self._summarize_studio_game(g)

    def finish_build_failed(
        self, game_id: str, message: str, editor_email: str, verification: Optional[Dict] = None
    ) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            g["buildStatus"] = "failed"
            g["buildFinishedAt"] = now
            g["buildMessage"] = str(message or "Build failed.")[:300]
            if isinstance(verification, dict):
                g["lastVerification"] = copy.deepcopy(verification)
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": editor_email.lower(), "note": f"Build failed: {g['buildMessage'][:100]}", "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def mark_build_complete(
        self, game_id: str, built_draft: Dict, editor_email: str, note: str, verification: Optional[Dict] = None
    ) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            built_draft = copy.deepcopy(built_draft)
            built_draft["id"] = g["id"]
            built_draft["slug"] = g["slug"]
            g["draft"] = built_draft
            g["builtDescVersion"] = int(g.get("descVersion", 1))
            g["lastVerification"] = copy.deepcopy(verification) if isinstance(verification, dict) else None
            g["stagingTested"] = False
            g["reviewStatus"] = "none"
            g["reviewNote"] = ""
            g["buildStatus"] = "ready"
            g["buildFinishedAt"] = now
            g["buildMessage"] = note[:300]
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": editor_email.lower(), "note": note[:140], "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def submit_for_review(self, game_id: str, author_email: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            g["reviewStatus"] = "pending_review"
            g["submittedBy"] = author_email.lower()
            g["submittedAt"] = now
            g["reviewNote"] = ""
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": author_email.lower(), "note": "Submitted Staging build for Editor review", "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def request_changes(self, game_id: str, editor_email: str, note: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            clean_note = str(note or "Please revise and test in Staging before resubmitting.").strip()[:300]
            g["reviewStatus"] = "changes_requested"
            g["reviewNote"] = clean_note
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": editor_email.lower(), "note": f"Requested changes: {clean_note[:100]}", "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def mark_staging_tested(self, game_id: str, editor_email: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            g["stagingTested"] = True
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": editor_email.lower(), "note": "Validated staging build", "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def publish_game(self, game_id: str, editor_email: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            if g.get("published"):
                g.setdefault("history", []).insert(
                    0,
                    {
                        "version": g["version"],
                        "publishedAt": g["updatedAt"],
                        "config": copy.deepcopy(g["live"]),
                    },
                )
                g["history"] = g["history"][:10]
            g["version"] = g.get("version", 1) + 1
            g["live"] = copy.deepcopy(g["draft"])
            g["builtDescVersion"] = int(g.get("descVersion", 1))
            g["stagingTested"] = False
            g["reviewStatus"] = "none"
            g["reviewNote"] = ""
            g["submittedBy"] = ""
            g["submittedAt"] = 0
            g["buildStatus"] = "idle"
            g["buildMessage"] = ""
            g["published"] = True
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0, {"at": now, "by": editor_email.lower(), "note": f"Published v{g['version']}", "version": g["version"]}
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def rollback_game(self, game_id: str, editor_email: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g or not g.get("history"):
                return None
            prev = g["history"].pop(0)
            g["live"] = copy.deepcopy(prev["config"])
            g["draft"] = copy.deepcopy(prev["config"])
            g["version"] = g.get("version", 1) + 1
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0,
                {
                    "at": now,
                    "by": editor_email.lower(),
                    "note": f"Rolled back to snapshot from v{prev['version']}",
                    "version": g["version"],
                },
            )
            self._save_locked()
            return self._summarize_studio_game(g)

    def add_editor(self, game_id: str, editor_email: str) -> Optional[Dict]:
        clean = (editor_email or "").strip().lower()
        if not clean or "@" not in clean:
            return None
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            if clean not in [e.lower() for e in g.get("editors", [])]:
                g.setdefault("editors", []).append(clean)
                g["updatedAt"] = _now_ms()
                self._save_locked()
            return self._summarize_studio_game(g)

    def set_published(self, game_id: str, published: bool) -> Optional[Dict]:
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            g["published"] = bool(published)
            g["updatedAt"] = _now_ms()
            self._save_locked()
            return self._summarize_studio_game(g)

    def discard_draft(self, game_id: str, editor_email: str) -> Optional[Dict]:
        now = _now_ms()
        with self.lock:
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            g["draft"] = copy.deepcopy(g["live"])
            g["builtDescVersion"] = int(g.get("descVersion", 1))
            g["stagingTested"] = False
            g["reviewStatus"] = "none"
            g["reviewNote"] = ""
            g["submittedBy"] = ""
            g["submittedAt"] = 0
            g["buildStatus"] = "idle"
            g["buildMessage"] = ""
            g["lastVerification"] = None
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0,
                {
                    "at": now,
                    "by": editor_email.lower(),
                    "note": f"Discarded draft changes (reverted to v{g['version']})",
                    "version": g["version"],
                },
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def reset_game_to_builtin(self, game_id: str, editor_email: str) -> Optional[Dict]:
        """Restore a default built-in game back to its native multiplayer template."""
        with self.lock:
            builtin = next((d for d in _default_games() if d["id"] == game_id), None)
            if not builtin:
                return None
            g = next((item for item in self.data["games"] if item["id"] == game_id), None)
            if not g:
                return None
            now = _now_ms()
            if g.get("live"):
                g.setdefault("history", []).insert(
                    0,
                    {
                        "version": g.get("version", 1),
                        "at": now,
                        "by": editor_email.lower(),
                        "config": copy.deepcopy(g["live"]),
                    },
                )
                g["history"] = g["history"][:10]
            g["live"] = copy.deepcopy(builtin["live"])
            g["draft"] = copy.deepcopy(builtin["draft"])
            g["published"] = True
            g["version"] = int(g.get("version", 1)) + 1
            g["descVersion"] = int(g.get("descVersion", 1)) + 1
            g["builtDescVersion"] = g["descVersion"]
            g["stagingTested"] = True
            g["buildStatus"] = "ready"
            g["buildMessage"] = f'Restored built-in "{builtin["live"]["title"]}" template.'
            g["updatedAt"] = now
            g.setdefault("changelog", []).insert(
                0,
                {
                    "at": now,
                    "by": editor_email.lower(),
                    "note": f'Reset to built-in "{builtin["live"]["template"]}" multiplayer template',
                    "version": g["version"],
                },
            )
            g["changelog"] = g["changelog"][:20]
            self._save_locked()
            return self._summarize_studio_game(g)

    def delete_game(self, game_id: str) -> bool:
        with self.lock:
            before = len(self.data["games"])
            self.data["games"] = [item for item in self.data["games"] if item["id"] != game_id]
            if len(self.data["games"]) == before:
                return False
            self._save_locked()
            return True

    def add_feature_request(
        self,
        email: str,
        title: str,
        details: str,
        category: str = "game-logic",
        game_id: str = "",
        game_title: str = "",
    ) -> Dict:
        with self.lock:
            now = _now_ms()
            reqs = self.data.setdefault("featureRequests", [])
            clean_cat = category if category in ("game-logic", "template", "ui", "other") else "game-logic"
            item = {
                "id": f"fr-{secrets.token_hex(4)}",
                "title": str(title or "").strip()[:120],
                "details": str(details or "").strip()[:1200],
                "category": clean_cat,
                "gameId": str(game_id or "").strip()[:80],
                "gameTitle": str(game_title or "").strip()[:80],
                "requestedBy": str(email or "").strip().lower(),
                "status": "open",
                "createdAt": now,
                "updatedAt": now,
            }
            reqs.insert(0, item)
            self.data["featureRequests"] = reqs[:200]
            self._save_locked()
            return copy.deepcopy(item)

    def list_feature_requests(self, email: str = "", include_all: bool = False) -> List[Dict]:
        with self.lock:
            reqs = self.data.get("featureRequests") or []
            if include_all:
                return [copy.deepcopy(r) for r in reqs]
            low = str(email or "").strip().lower()
            return [copy.deepcopy(r) for r in reqs if r.get("requestedBy") == low]

    def update_feature_request_status(self, request_id: str, status: str, updated_by: str) -> Optional[Dict]:
        if status not in ("open", "planned", "done", "dismissed"):
            return None
        with self.lock:
            reqs = self.data.get("featureRequests") or []
            item = next((r for r in reqs if r.get("id") == request_id), None)
            if not item:
                return None
            item["status"] = status
            item["updatedBy"] = str(updated_by or "").strip().lower()
            item["updatedAt"] = _now_ms()
            self._save_locked()
            return copy.deepcopy(item)

    # --- Feedback votes dedupe & local fallback storage ---

    def has_feedback_vote(self, issue_key: str, client_id: str) -> bool:
        key = str(issue_key or "").strip()
        cid = str(client_id or "").strip()
        if not key or not cid:
            return False
        with self.lock:
            votes_map = self.data.get("feedbackVotes") or {}
            voters = votes_map.get(key) or []
            return cid in voters

    def record_feedback_vote(self, issue_key: str, client_id: str) -> bool:
        """Record that client_id voted for issue_key. Returns True if newly recorded."""
        key = str(issue_key or "").strip()
        cid = str(client_id or "").strip()
        if not key or not cid:
            return True
        with self.lock:
            votes_map = self.data.setdefault("feedbackVotes", {})
            voters = votes_map.setdefault(key, [])
            if cid in voters:
                return False
            voters.append(cid)
            if len(voters) > 500:
                votes_map[key] = voters[-500:]
            self._save_locked()
            return True

    def list_local_feedback_issues(self) -> List[Dict]:
        with self.lock:
            items = self.data.get("feedbackIssues") or []
            return [copy.deepcopy(i) for i in items if i.get("state", "open") == "open"]

    def add_local_feedback_issue(self, issue: Dict) -> Dict:
        with self.lock:
            items = self.data.setdefault("feedbackIssues", [])
            copy_item = copy.deepcopy(issue)
            items.insert(0, copy_item)
            self.data["feedbackIssues"] = items[:200]
            self._save_locked()
            return copy.deepcopy(copy_item)

    def upvote_local_feedback_issue(
        self, issue_id: str, note: str = "", context: Optional[Dict] = None, add_vote: bool = True
    ) -> Optional[Dict]:
        with self.lock:
            items = self.data.get("feedbackIssues") or []
            target = next((i for i in items if str(i.get("id")) == str(issue_id)), None)
            if not target:
                return None
            if add_vote:
                target["votes"] = int(target.get("votes") or 1) + 1
            target["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            if note or context:
                notes = target.setdefault("notes", [])
                notes.append({"note": str(note or "")[:1600], "context": context or {}, "at": target["updatedAt"]})
                target["notes"] = notes[-25:]
                target["comments"] = int(target.get("comments") or 0) + 1
            self._save_locked()
            return copy.deepcopy(target)

    def remove_local_feedback_issue(self, issue_id: str) -> bool:
        with self.lock:
            items = self.data.get("feedbackIssues") or []
            before = len(items)
            self.data["feedbackIssues"] = [i for i in items if str(i.get("id")) != str(issue_id)]
            if len(self.data["feedbackIssues"]) != before:
                self._save_locked()
                return True
            return False

    def migrate_feedback_votes(self, old_key: str, new_key: str) -> None:
        old_k = str(old_key or "").strip()
        new_k = str(new_key or "").strip()
        if not old_k or not new_k or old_k == new_k:
            return
        with self.lock:
            votes_map = self.data.setdefault("feedbackVotes", {})
            old_voters = votes_map.pop(old_k, None)
            if not old_voters:
                return
            dest = votes_map.setdefault(new_k, [])
            for cid in old_voters:
                if cid not in dest:
                    dest.append(cid)
            if len(dest) > 500:
                votes_map[new_k] = dest[-500:]
            self._save_locked()


store = ArcadeStore()
