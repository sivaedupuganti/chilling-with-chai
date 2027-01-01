"""Today's Shooting Stars: three prompts a day that one person plays alone.

Nothing about the player is stored on the server. The browser keeps the result of the day, and an
answer is only looked up, never linked to anyone.
"""

import hashlib
import threading
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

from server.live_validator import validate_new_answer_realtime
from server.seo_pages import DEFAULT_OG_IMAGE_PATH, DEFAULT_ORIGIN, _esc, _render_shell
from server.starshot_bank import STARSHOT_QUESTIONS, STARSHOT_TIERS, TIER_ORDER, match_starshot_answer

DAILY_PATH = "/daily"
PROMPTS_PER_DAY = 3
MAX_ANSWER_LENGTH = 48
# Only a few unlisted answers are looked up at once, so that this page cannot use up the server.
_lookups = threading.BoundedSemaphore(4)


def parse_day(raw: object, now: Optional[datetime] = None) -> Optional[date]:
    """The player's own calendar day. It is today somewhere on Earth, so other days are refused."""
    try:
        day = date.fromisoformat(str(raw or ""))
    except ValueError:
        return None
    today = (now or datetime.now(timezone.utc)).date()
    return day if abs((day - today).days) <= 1 else None


def prompts_for_day(day: date) -> List[Dict]:
    """The same prompts for everyone. None comes back before all the others have had their day."""
    days_per_cycle = len(STARSHOT_QUESTIONS) // PROMPTS_PER_DAY
    cycle, position = divmod(day.toordinal(), days_per_cycle)
    shuffled = sorted(STARSHOT_QUESTIONS, key=lambda q: hashlib.sha256(f"{cycle}:{q['id']}".encode()).hexdigest())
    return shuffled[position * PROMPTS_PER_DAY:][:PROMPTS_PER_DAY]


def public_prompts(day: date) -> List[Dict]:
    """What the player may see: never the answers."""
    return [{"category": q["category"], "text": q["text"], "hint": q.get("hint", "")} for q in prompts_for_day(day)]


def _rarer_answer(prompt: Dict, day: date, order: int, given: str) -> str:
    """One of the rarest answers, to learn something from. Empty for a player who found one."""
    if order >= len(TIER_ORDER):
        return ""
    names = [a["name"] for a in prompt["tiers"].get(TIER_ORDER[-1]) or [] if a["name"] != given]
    return names[day.toordinal() % len(names)] if names else ""


def score_answer(day: date, index: int, raw_answer: str) -> Dict:
    """Score one answer like the game does. `checked` is False if nobody could look it up just now."""
    prompt = prompts_for_day(day)[index]
    answer = str(raw_answer or "").strip()[:MAX_ANSWER_LENGTH]
    found = match_starshot_answer(prompt, answer)
    checked = True
    if not found["matched"]:
        if _lookups.acquire(blocking=False):
            try:
                found = validate_new_answer_realtime(prompt, answer)
            finally:
                _lookups.release()
            checked = found["status"] != "offline"
        else:
            checked = False
    if not checked:
        return {"checked": False}
    tier = STARSHOT_TIERS[found["tier"]]
    return {
        "checked": True,
        "answer": found["canonical"] or answer,
        "stars": tier["order"],
        "tierLabel": tier["label"] if tier["order"] else "Not a match",
        "points": tier["points"],
        "rarer": _rarer_answer(prompt, day, tier["order"], found["canonical"]),
    }


def render_daily_page(base_url: Optional[str] = None) -> str:
    origin = (base_url or DEFAULT_ORIGIN).strip().rstrip("/")
    url = f"{origin}{DAILY_PATH}"
    title = "Today's Shooting Stars"
    description = (
        "Three quick prompts, the same for everyone today. Name a true answer: the rarer it is, the more "
        "stars you get. Play alone in a minute, free, and compare with your family."
    )
    body_html = (
        '<section class="seo-hero">'
        '<span class="seo-badge" id="daily-date">Daily challenge</span>'
        f"<h1>🚀 {_esc(title)}</h1>"
        '<p class="seo-tagline">Name a true answer to each prompt. The rarer it is, the more stars you get.</p>'
        f'<div id="daily-game" data-share-url="{_esc(url)}?utm_source=daily"><p>Loading today\'s prompts…</p></div>'
        "<noscript><p>Please turn on JavaScript to play.</p></noscript>"
        '<div id="daily-after" class="daily-after" hidden>'
        "<h2>More fun together</h2>"
        "<p>Everyone answers on their own phone, and the TV shows whose rocket flies highest.</p>"
        '<button type="button" class="seo-btn-primary" data-start-game="starshot">Play it with friends</button>'
        '<div id="seo-cta-status" class="seo-status" role="status" aria-live="polite"></div>'
        "</div>"
        "</section>"
        '<section class="seo-section">'
        "<h2>How it works</h2>"
        '<ul class="seo-list">'
        f"<li>Everyone gets the same {PROMPTS_PER_DAY} prompts, and new ones come every day.</li>"
        "<li>A common answer earns 1 star and 10 points. The rarest answers earn 6 stars and 100 points.</li>"
        "<li>The result you share shows your stars, never your answers.</li>"
        "<li>No account. Your result stays in this browser.</li>"
        "</ul>"
        '<p><a href="/games/shooting-stars">More about Shooting Stars, the party game →</a></p>'
        "</section>"
        '<script src="/daily.js" defer></script>'
    )
    return _render_shell(
        seo_title=f"{title} — Free Daily Trivia Challenge | Chilling with Chai",
        description=description,
        canonical_url=url,
        og_image_url=f"{origin}{DEFAULT_OG_IMAGE_PATH}",
        json_ld_graph=[
            {
                "@type": "VideoGame",
                "name": title,
                "url": url,
                "description": description,
                "genre": "Daily trivia challenge",
                "playMode": "SinglePlayer",
                "gamePlatform": "Web browser",
                "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            }
        ],
        accent="#4f46e5",
        dark_accent="#818cf8",
        head_links=(
            '    <link rel="preconnect" href="https://fonts.googleapis.com" />\n'
            '    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />\n'
            '    <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800'
            '&amp;family=Plus+Jakarta+Sans:wght@600;700;800&amp;display=swap" />\n'
            '    <link rel="stylesheet" href="/daily.css" />\n'
        ),
        body_html=body_html,
        game_id="starshot",
    )
