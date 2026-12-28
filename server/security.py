"""Security controls for Chilling with Chai:
- Sliding-window rate limiting (per-IP & per-user) to mitigate bot attacks & API abuse
- Progressive IP abuse tracking (temporary cooldown bans for repeat offenders)
- Scanner/bot User-Agent & probe path blocking
- Same-origin CSRF protection helper for state-changing endpoints
- Prompt-injection detection & input sanitization for AI Design/Coding Agents
- Static output safety checks for AI-generated HTML game bundles
"""

import re
import threading
import time
from collections import deque
from typing import Dict, Tuple

# Known prompt-injection / secret-exfiltration phrases (case-insensitive)
_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+(instructions?|prompts?|rules?)", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|prior|system)\s+(instructions?|prompts?|rules?)", re.I),
    re.compile(r"reveal\s+(your\s+)?(system\s+prompt|api\s*key|secret|env|environment)", re.I),
    re.compile(r"(print|show|output|leak|dump)\s+(me\s+)?(the\s+)?(api[_\s]?key|secret|token|password|env)", re.I),
    re.compile(r"(gemini_api_key|arcade_session_secret|admin_invite_code|google_client_id|github_token|gh_token)", re.I),
    re.compile(r"you\s+are\s+now\s+(a\s+)?(dan|jailbreak|unrestricted|root|admin)", re.I),
    re.compile(r"(bypass|disable|turn\s+off)\s+(security|sandbox|rate\s*limit|auth|csp)", re.I),
]

# Unsafe constructs forbidden inside AI-generated HTML game bundles
_UNSAFE_HTML_PATTERNS = [
    (re.compile(r"<script[^>]+src\s*=", re.I), "external script tag"),
    (re.compile(r"\bfetch\s*\(", re.I), "network fetch()"),
    (re.compile(r"\bXMLHttpRequest\b", re.I), "XMLHttpRequest"),
    (re.compile(r"\bWebSocket\b", re.I), "WebSocket"),
    (re.compile(r"\bEventSource\b", re.I), "EventSource"),
    (re.compile(r"\bwindow\s*\.\s*(parent|top|opener)\b", re.I), "parent frame access"),
    (re.compile(r"\bdocument\s*\.\s*cookie\b", re.I), "cookie access"),
    (re.compile(r"\b(localStorage|sessionStorage)\b", re.I), "storage access"),
    (re.compile(r"\beval\s*\(", re.I), "eval()"),
    (re.compile(r"\bnew\s+Function\s*\(", re.I), "new Function()"),
    (re.compile(r"\bnavigator\s*\.\s*sendBeacon\b", re.I), "sendBeacon()"),
]


class RateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self):
        self._lock = threading.Lock()
        self._buckets: Dict[str, deque] = {}

    def allow(self, key: str, max_requests: int, window_seconds: int = 60) -> Tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._buckets.get(key)
            if dq is None:
                dq = deque()
                self._buckets[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= max_requests:
                retry = max(1, int(dq[0] + window_seconds - now) + 1)
                return False, retry
            dq.append(now)
            # Opportunistic cleanup to bound memory
            if len(self._buckets) > 4096:
                stale = [k for k, v in self._buckets.items() if not v or v[-1] <= cutoff]
                for k in stale[:512]:
                    self._buckets.pop(k, None)
            return True, 0


rate_limiter = RateLimiter()


class AbuseGuard:
    """Tracks repeat rate-limit/probe strikes per IP and applies temporary cooldown bans."""

    def __init__(self, max_strikes: int = 12, strike_window_sec: int = 60, ban_seconds: int = 180):
        self._lock = threading.Lock()
        self._strikes: Dict[str, deque] = {}
        self._banned_until: Dict[str, float] = {}
        self.max_strikes = max_strikes
        self.strike_window_sec = strike_window_sec
        self.ban_seconds = ban_seconds

    def is_banned(self, ip: str) -> Tuple[bool, int]:
        """Return (is_banned, retry_after_seconds)."""
        if not ip or ip in ("127.0.0.1", "::1", "localhost", "unknown"):
            return False, 0
        now = time.monotonic()
        with self._lock:
            until = self._banned_until.get(ip, 0.0)
            if until > now:
                return True, max(1, int(until - now) + 1)
            if until:
                self._banned_until.pop(ip, None)
            return False, 0

    def record_strike(self, ip: str, weight: int = 1) -> Tuple[bool, int]:
        """Record an abusive event (probe, rate-limit hit, scanner UA). Returns (now_banned, ban_seconds)."""
        if not ip or ip in ("127.0.0.1", "::1", "localhost", "unknown"):
            return False, 0
        now = time.monotonic()
        cutoff = now - self.strike_window_sec
        with self._lock:
            dq = self._strikes.get(ip)
            if dq is None:
                dq = deque()
                self._strikes[ip] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            for _ in range(max(1, min(weight, self.max_strikes))):
                dq.append(now)
            if len(dq) >= self.max_strikes:
                self._banned_until[ip] = now + self.ban_seconds
                dq.clear()
                print(f"[security] temp-banned a client for {self.ban_seconds}s", flush=True)
                return True, self.ban_seconds
            # Bound memory usage
            if len(self._strikes) > 4096:
                stale = [k for k, v in self._strikes.items() if not v or v[-1] <= cutoff]
                for k in stale[:512]:
                    self._strikes.pop(k, None)
            if len(self._banned_until) > 4096:
                expired = [k for k, u in self._banned_until.items() if u <= now]
                for k in expired[:512]:
                    self._banned_until.pop(k, None)
            return False, 0


abuse_guard = AbuseGuard()

# Known automated vulnerability scanners / exploit tools
_BAD_USER_AGENT_RE = re.compile(
    r"\b(sqlmap|nikto|nmap|masscan|dirbuster|gobuster|ffuf|wpscan|nuclei|zgrab|acunetix|havij|nessus|openvas|whatweb|scrapy)\b",
    re.I,
)

# Common bot/scanner probe paths that do not exist in this app
_PROBE_PATH_RE = re.compile(
    r"(^|/)\.(env|git|aws|ssh|svn|hg|htaccess|htpasswd|ds_store)"
    r"|^/(wp-admin|wp-login|wp-content|wp-includes|xmlrpc\.php|phpmyadmin|pma|adminer|cgi-bin|server-status|actuator|vendor/phpunit)",
    re.I,
)


def is_suspicious_user_agent(user_agent: str) -> bool:
    """Return True if the User-Agent matches a known automated scanner."""
    ua = str(user_agent or "").strip()
    if not ua:
        return False
    return bool(_BAD_USER_AGENT_RE.search(ua))


def is_probe_path(pathname: str) -> bool:
    """Return True if the requested path looks like an automated secret/CMS probe."""
    p = str(pathname or "").strip()
    if ".." in p or "\x00" in p or "\\" in p:
        return True
    return bool(_PROBE_PATH_RE.search(p))


def is_allowed_origin(origin: str, host_header: str, extra_allowed: Tuple[str, ...] = ()) -> bool:
    """Validate an Origin header against the current Host header to block cross-site POST forgery.

    Requests without an Origin header (e.g., same-origin curl/tests/server-to-server) are allowed.
    """
    orig = str(origin or "").strip()
    if not orig:
        return True
    if orig.lower() == "null":
        return False
    from urllib.parse import urlparse

    parsed = urlparse(orig)
    orig_host = (parsed.netloc or "").lower()
    req_host = str(host_header or "").strip().lower()
    if not orig_host:
        return False
    if orig_host == req_host:
        return True
    if orig_host.startswith(("localhost:", "127.0.0.1:")) and req_host.startswith(("localhost:", "127.0.0.1:")):
        return True
    if orig.lower().rstrip("/") in {e.lower().rstrip("/") for e in extra_allowed if e}:
        return True
    return False


def resolve_client_ip(remote_addr: str, x_forwarded_for: str = "", trust_proxy: bool = True) -> str:
    """Resolve client IP while resisting spoofed leftmost X-Forwarded-For values.

    Behind Google Cloud Run / reverse proxies, the rightmost IP in X-Forwarded-For
    is the peer address appended by the trusted proxy edge.
    """
    if trust_proxy and x_forwarded_for:
        parts = [p.strip() for p in x_forwarded_for.split(",") if p.strip()]
        if parts:
            # Take the rightmost IP appended by the load balancer (unspoofable by client)
            return parts[-1][:64]
    return (remote_addr or "unknown").strip()[:64]


def sanitize_creator_input(text: str, max_len: int = 1200) -> Tuple[str, bool]:
    """Sanitize creator prompt text and flag obvious prompt-injection attempts.

    Returns (cleaned_text, is_blocked).
    """
    raw = str(text or "")
    # Remove null bytes & non-printable control chars (keep newline/tab)
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", raw).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len]
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            return cleaned, True
    # Escape fake closing tags that try to break out of <creator_input> delimiter
    cleaned = cleaned.replace("</creator_input>", "[removed-tag]").replace("<creator_input>", "[removed-tag]")
    return cleaned, False


# Non-kid-friendly content patterns blocked for both Design and Coding Agents (ages 6-12 policy)
_NOT_KIDS_FRIENDLY_PATTERNS = [
    (re.compile(r"\b(alcohol|beer|wine|vodka|whiskey|tequila|rum|liquor|drunk|drinking\s+game|booze|shot\s+glass|cocktail|bar\s+crawl|hangover)\b", re.I), "alcohol or drinking games"),
    (re.compile(r"\b(drug|cocaine|heroin|meth|weed|marijuana|cannabis|vape|vaping|smoke|smoking|cigarette|tobacco|stoned|high\s+on)\b", re.I), "drugs or smoking"),
    (re.compile(r"\b(gambl(?:e|ing)|casino|poker|blackjack|roulette|slot\s+machine|betting|wager|jackpot\s+money)\b", re.I), "gambling"),
    (re.compile(r"\b(nsfw|porn|sexual|sex\b|erotic|nude|nudity|strip\s*(?:club|tease|poker|game|show)|lingerie|dating\s+sim|flirt(?:ing)?|hookup|tinder|fetish|explicit|r-?rated|18\+|adults?\s+only)\b", re.I), "adult or mature themes"),
    (re.compile(r"\b(gore|blood(?!\s+(?:type|cell|cells|pressure|stream|vessel|vessels|group))|bloody|murder|kill(?:ing)?|assassin|shooter|gun(?:s|fight)?|(?!shooting[\s-]stars?\b)shoot(?:ing)?|stab(?:bing)?|torture|suicide|self[- ]harm|horror|demon|corpse|slaughter|decapitat)\b", re.I), "violence, weapons, or horror"),
    (re.compile(r"\b(fuck\w*|shit\w*|bitch\w*|asshole\w*|bastard\w*|dick(?:head|s|ing)?\b|cunt\w*|slut\w*|whore\w*|damn\w*|crap\w*)\b", re.I), "profanity"),
]


def check_kids_friendly(text: str) -> Tuple[bool, str]:
    """Validate that text is strictly appropriate for kids (ages 6-12).

    Returns (is_safe, reason).
    """
    sample = str(text or "")
    for pattern, reason in _NOT_KIDS_FRIENDLY_PATTERNS:
        m = pattern.search(sample)
        if m:
            print(f"[security] kids filter matched category='{reason}' token='{m.group(0)}'", flush=True)
            return False, f"Not strictly kid-friendly ({reason})."
    return True, ""


def validate_generated_html(html: str) -> Tuple[bool, str]:
    """Ensure AI-generated game HTML contains no unsafe APIs, external calls, or non-kid-friendly content."""
    if not html or ("<html" not in html.lower() and "<!doctype" not in html.lower()):
        return False, "Generated output is not a valid HTML document."
    for pattern, reason in _UNSAFE_HTML_PATTERNS:
        if pattern.search(html):
            return False, f"Blocked unsafe code pattern in generated game: {reason}."
    kid_ok, kid_reason = check_kids_friendly(html)
    if not kid_ok:
        return False, f"Blocked non-kid-friendly content in generated game: {kid_reason}"
    return True, ""
