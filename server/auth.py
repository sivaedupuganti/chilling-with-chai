"""Invite-only authentication for Arcade creators & admins.

Supports:
1. Real Google Sign-In (Google Identity Services ID token) when GOOGLE_CLIENT_ID is set.
2. Single-use Invite Codes (created by the admin) so invited editors can claim access easily.
3. HMAC-SHA256 signed session tokens (zero external dependencies).
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, Optional, Tuple

from server.store import ADMIN_EMAIL, ArcadeStore

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
ADMIN_INVITE_CODE = os.environ.get("ADMIN_INVITE_CODE", "").strip().upper()
_SESSION_SECRET = os.environ.get("ARCADE_SESSION_SECRET", "") or secrets.token_hex(32)
SESSION_TTL_SEC = 60 * 60 * 24 * 14  # 14 days


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode((text + pad).encode("ascii"))


def create_session_token(user: Dict) -> str:
    payload = {
        "email": user["email"].lower(),
        "name": user["name"],
        "role": user["role"],
        "exp": int(time.time()) + SESSION_TTL_SEC,
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64encode(hmac.new(_SESSION_SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_session_token(token: str, store: ArcadeStore) -> Optional[Dict]:
    if not token or "." not in token:
        return None
    try:
        body, sig = token.split(".", 1)
        expected = _b64encode(
            hmac.new(_SESSION_SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64decode(body).decode("utf-8"))
        if payload.get("scope"):
            return None  # a token made for something narrower is not a session
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        email = str(payload.get("email") or "").lower()
        user = store.get_user(email)
        return user
    except Exception:
        return None


def verify_google_id_token(id_token: str) -> Optional[Dict]:
    """Verify a Google Identity Services ID token against Google's tokeninfo endpoint."""
    if not id_token or not GOOGLE_CLIENT_ID:
        return None
    try:
        url = f"https://oauth2.googleapis.com/tokeninfo?id_token={urllib.parse.quote(id_token)}"
        with urllib.request.urlopen(url, timeout=8) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        if info.get("aud") != GOOGLE_CLIENT_ID:
            return None
        if info.get("email_verified") not in ("true", True):
            return None
        if info.get("exp") and int(info.get("exp", 0)) < int(time.time()):
            return None
        return {
            "email": str(info.get("email") or "").lower(),
            "name": str(info.get("name") or "").strip(),
            "picture": str(info.get("picture") or "").strip(),
        }
    except (urllib.error.URLError, ValueError, TimeoutError):
        return None


def sign_in_with_google(
    store: ArcadeStore, id_token: str, invite_code: str = ""
) -> Tuple[int, Dict]:
    info = verify_google_id_token(id_token)
    if not info or not info.get("email"):
        return 401, {"error": "Invalid Google sign-in token."}

    email = info["email"]
    existing = store.get_user(email)
    if existing:
        user = store.upsert_user(email, info["name"], existing["role"], info["picture"])
        return 200, {"token": create_session_token(user), "user": user}

    if email == ADMIN_EMAIL:
        user = store.upsert_user(email, info["name"], "admin", info["picture"])
        return 200, {"token": create_session_token(user), "user": user}

    invite = store.find_active_invite(code=invite_code, email=email)
    if not invite:
        return 403, {
            "error": f"{email} is not invited yet. Ask the arcade admin for an invite link or code."
        }
    if invite.get("email") and invite["email"] != email:
        return 403, {"error": "This invite code was issued for a different email address."}

    store.mark_invite_used(invite["code"], email)
    user = store.upsert_user(email, info["name"], invite["role"], info["picture"])
    return 200, {"token": create_session_token(user), "user": user}


def claim_invite_with_code(
    store: ArcadeStore, invite_code: str, name: str = "", email: str = ""
) -> Tuple[int, Dict]:
    """Claim a single-use invite code (or the admin bootstrap code)."""
    clean_code = (invite_code or "").strip().upper()
    if not clean_code:
        return 400, {"error": "Please enter your invite code."}

    # Admin bootstrap access: lets ADMIN_EMAIL sign in on any device before Google OAuth is configured
    if ADMIN_INVITE_CODE and hmac.compare_digest(clean_code, ADMIN_INVITE_CODE):
        clean_email = (email or ADMIN_EMAIL).strip().lower()
        if clean_email != ADMIN_EMAIL:
            return 403, {"error": "This admin invite code is reserved for the arcade admin email."}
        user = store.upsert_user(clean_email, (name or "Arcade Admin").strip(), "admin")
        return 200, {"token": create_session_token(user), "user": user}

    invite = store.find_active_invite(code=clean_code)
    if not invite:
        return 404, {"error": "That invite code is invalid, already used, or revoked."}

    clean_email = (email or invite.get("email") or "").strip().lower()
    if not clean_email or "@" not in clean_email:
        return 400, {"error": "Please enter your email address."}
    if invite.get("email") and invite["email"] != clean_email:
        return 403, {"error": "This invite code is reserved for a different email address."}

    store.mark_invite_used(invite["code"], clean_email)
    user = store.upsert_user(clean_email, (name or clean_email.split("@")[0]).strip(), invite["role"])
    return 200, {"token": create_session_token(user), "user": user}


def get_auth_config() -> Dict:
    return {
        "googleEnabled": bool(GOOGLE_CLIENT_ID),
        "googleClientId": GOOGLE_CLIENT_ID,
        "inviteOnly": True,
    }


PREVIEW_TOKEN_TTL_SEC = 60 * 60 * 2  # 2 hours, scoped to one game's draft preview


def create_draft_preview_token(email: str, game_id: str) -> str:
    """Create a short-lived HMAC-signed token strictly scoped to previewing one game's draft HTML."""
    payload = {
        "scope": "draft_preview",
        "email": str(email or "").lower(),
        "gameId": str(game_id or ""),
        "exp": int(time.time()) + PREVIEW_TOKEN_TTL_SEC,
    }
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64encode(hmac.new(_SESSION_SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_draft_preview_token(token: str, game_id: str, store: ArcadeStore) -> Optional[Dict]:
    """Verify a draft preview token for the exact target game_id and confirm user still exists."""
    if not token or "." not in token or not game_id:
        return None
    try:
        body, sig = token.split(".", 1)
        expected = _b64encode(
            hmac.new(_SESSION_SECRET.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64decode(body).decode("utf-8"))
        if payload.get("scope") != "draft_preview":
            return None
        if payload.get("gameId") != game_id:
            return None
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return store.get_user(str(payload.get("email") or "").lower())
    except Exception:
        return None
