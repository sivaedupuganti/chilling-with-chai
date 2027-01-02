# 05 — Security, Auth, Deployment & Verification

## 1. Authentication & Session Security (`server/auth.py`)

### 1.1 Session Tokens
- **Format**: `<base64url(json_payload)>.<base64url(hmac_sha256)>`
- **Payload**: `{ email, name, role, exp }` with a 14-day TTL (`1,209,600` seconds).
- **Signing Key**: `ARCADE_SESSION_SECRET` env var (falls back to `secrets.token_hex(32)` per process).
- **Verification**: Constant-time signature comparison (`hmac.compare_digest`), expiration check, and live lookup in `store.get_user(email)` so role updates or removals take effect immediately.

### 1.2 Sign-In Methods (Invite-Only)
1. **Google Sign-In (`POST /api/auth/google`)**:
   - Enabled when `GOOGLE_CLIENT_ID` is configured.
   - Verifies Google Identity Services `id_token` via `https://oauth2.googleapis.com/tokeninfo`, checking `aud == GOOGLE_CLIENT_ID` and `email_verified == true`.
   - Grants access if the user already exists, matches `ADMIN_EMAIL` (auto-assigned `admin`), or presents/matches an active invite.
2. **Single-Use Invite Codes (`POST /api/auth/claim-invite`)**:
   - Admin generates 8-character single-use invite codes (`/?invite=<CODE>`), optionally bound to an email address and role (`author`, `editor`, `admin`).
   - Once claimed, `usedBy` and `usedAt` are recorded; revoked or already-claimed codes return `404`.
3. **Admin Bootstrap Code**:
   - When `ADMIN_INVITE_CODE` is set, the user with `ADMIN_EMAIL` can claim admin access on any device even before Google OAuth is configured.

---

## 2. Security Controls (`server/security.py`)

### 2.1 Sliding-Window Rate Limiting (Shared Wi-Fi Friendly)
Thread-safe in-memory per-key sliding-window rate limiter (`RateLimiter`) returning `429 Too Many Requests` + `Retry-After` header. Because party games are typically played with 10–30+ devices behind a single NAT/Wi-Fi IP, per-IP gameplay limits are sized generously and **rate-limit hits never trigger `AbuseGuard` IP bans** (`strike=False` by default). `AbuseGuard` temp-bans are reserved strictly for automated exploit scanner User-Agents and secret/CMS probe paths (e.g., `/.env`, `/.git`, `/wp-login.php`):
- `/api/action`: `600 / 60s` per client IP (`create_room`: `40`, `join_room`: `120`, `dd_revalidate`: `30`)
- `/api/events` (SSE): `120 / 60s` per client IP (`MAX_SSE_PER_IP=100`, `MAX_SSE_PER_ROOM=60`, `MAX_SSE_GLOBAL=1200`)
- `/api/arcade/games`, `/api/arcade/game`: `300 / 60s` per client IP
- `/api/server-info`: `240 / 60s` per client IP
- `/api/room/preview`, `/api/arcade/custom-html`: `180 / 60s` per client IP
- `/api/arcade/track-play`: `120 / 60s` per client IP
- `/api/auth/google`: `60 / 60s` per client IP
- `/api/auth/claim-invite`: `30 / 60s` per client IP
- `/api/feature-request`: `10 / 60s` per user email or guest IP
- `/api/studio/chat`, `/api/studio/edit`: `20 / 60s` per user
- `/api/studio/propose-edit`, `/api/studio/generate-questions`: `25 / 60s` per user
- `/api/studio/itunes-search`: `30 / 60s` per user
- `/api/studio/build`, `/api/studio/fix-build`: `10 / 60s` per user

### 2.2 Prompt-Injection Sanitization
`sanitize_creator_input(text, max_len)`:
- Strips null bytes and non-printable control characters; enforces `max_len`.
- Blocks known jailbreak / instruction-override / secret-exfiltration patterns (e.g., `"ignore previous instructions"`, `"reveal system prompt"`, env var names like `GEMINI_API_KEY`, `ARCADE_SESSION_SECRET`, `"bypass sandbox"`).
- Neutralizes `<creator_input>` / `</creator_input>` delimiter escape attempts before wrapping untrusted creator data inside `<creator_input>...</creator_input>` blocks in LLM prompts.

### 2.3 Strictly Kid-Friendly Policy (Ages 6–12)
`check_kids_friendly(text)` runs on **every** creator chat message, edit instruction, saved draft, imported JSON pack, repository plan, generated question item, feature request, iTunes track metadata, and generated HTML5 bundle. Blocks:
- Alcohol / drinking games
- Drugs / smoking / vaping
- Gambling / casinos / betting
- Adult / NSFW / dating / mature themes
- Violence / weapons / horror / gore (while safely allowing educational terms like `"blood cell"`, `"blood pressure"`, `"blood type"`)
- Profanity

### 2.4 Custom HTML5 Sandbox & Static Validation
Every AI-generated `custom-code` bundle passes two layers of defense:
1. **Static Validation (`validate_generated_html`)**: Requires a valid HTML document (`<!doctype` or `<html`), enforces `check_kids_friendly`, and rejects any external `<script src=...>`, `fetch(`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `window.parent` / `top` / `opener`, `document.cookie`, `localStorage`, `sessionStorage`, `eval(`, `new Function(`, or `navigator.sendBeacon`.
2. **Runtime Sandbox & CSP**: Served at `/api/arcade/custom-html` with:
   ```http
   Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data: https:; connect-src 'none';
   Cache-Control: no-store
   ```

### 2.5 Audio URL Whitelisting
Trivia song preview clips (`audioUrl`) are strictly restricted to `https://audio-ssl.itunes.apple.com/` (max 500 chars), and explicit tracks are filtered out during iTunes search.

### 2.6 Growth report for scheduled checks
`GET /api/growth-report` returns growth totals of the last 30 days without an admin sign-in: the funnel per day, the sources, and rooms, players and rounds per published game.

```bash
curl -H "X-Growth-Key: $GROWTH_REPORT_KEY" https://chillinwithchai.fun/api/growth-report
```

- **Key**: `GROWTH_REPORT_KEY` on the server, at least 32 characters, compared in constant time. Without it the address answers `404`. A wrong or missing key gets `401`.
- **Unique users**: `uniqueDevices` counts browsers, once each, in the totals, per day and per source. A browser counts under the first source it came from in the period. It covers visitors, hosts and players; marked test rooms are left out. The server keeps a hash of the random id that the browser stores, for 30 days. `uniqueDevicesSince` is the day the count started.
- **Totals only**: no names, room codes, client ids, IP addresses, feedback or release data.
- **Nothing else**: the key does not sign in, change anything or open `/admin` or `/api/analytics/*`.
- **Limit**: 10 requests a minute for each IP address, right or wrong.

### 2.7 Staging Evidence Ingestion & Admin Viewer (`server/staging_evidence.py`)
Per-release Staging evidence bundles (JSON report + validated PNG screenshots) are stored on Production under `<ARCADE_DATA_DIR>/staging-evidence/<sha>/` using atomic writes and automatic pruning past the newest 10 releases.

- **Ingestion (Production only)**:
  - `POST /api/staging-evidence/<sha>` — stores `report.json` (JSON object, max 512 KB).
  - `POST /api/staging-evidence/<sha>/screen/<filename>` — stores a validated `.png` image (PNG signature + IHDR check, max 4 MB per screen, max 60 screens per SHA).
  - **Key**: `STAGING_EVIDENCE_KEY` on the Production server, at least 32 characters, compared in constant time against header `X-Evidence-Key`. Without it (unset or under 32 characters), or on Staging (`APP_ENV=staging`), the endpoints answer `404`. A wrong or missing key answers `401` (rate-limited after 10 bad tries/min).
  - **Isolation**: `X-Evidence-Key` only authorizes uploading evidence bundles; it never signs into `/admin`, `/admin/evidence/*`, `/api/analytics/*`, or `/api/growth-report`.
- **Viewer (Admin-only on Production)**:
  - `GET /admin/evidence/<sha>` renders a self-contained light/dark HTML viewer with the end-to-end summary and before/after screens, served with `Cache-Control: no-store, private` and a restrictive CSP (`default-src 'none'; img-src 'self'`).
  - `GET /admin/evidence/<sha>/<filename>` serves the stored PNG image.
  - Both routes require an active admin session (`_current_admin()`) on Production (`401` otherwise) and issue a `302` redirect to Production when accessed on Staging.
  - When evidence exists for `stagingGitSha`, `build_admin_analytics_payload()` exposes `deployment.stagingEvidenceUrl` (`/admin/evidence/<sha>`) alongside legacy `deployment.stagingReportUrl`, and `/admin#releases` links **Screens ↗** to `stagingEvidenceUrl || stagingReportUrl`.

---

## 3. Configuration & Environment Variables

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `PORT` | No | `3000` (`8080` in Docker) | HTTP server port |
| `ARCADE_DATA_DIR` | No | `<repo>/data` | Directory where `arcade.json` is stored |
| `ADMIN_EMAIL` | Recommended | Configured admin email | Primary administrator email |
| `ADMIN_INVITE_CODE` | Optional | *(empty)* | Bootstrap invite code for `ADMIN_EMAIL` |
| `ARCADE_SESSION_SECRET` | Recommended in prod | Random per boot | HMAC-SHA256 signing key for persistent sessions across restarts |
| `GOOGLE_CLIENT_ID` | Optional | *(empty)* | Enables Google Identity Services sign-in button |
| `GROWTH_REPORT_KEY` | Optional | *(empty)* | Key for the growth report (2.6); empty or under 32 characters keeps it off |
| `STAGING_EVIDENCE_KEY` | Optional | *(empty)* | Key for Staging evidence uploads (2.7, `X-Evidence-Key`, Production only); empty or under 32 characters keeps ingestion off |
| `GEMINI_API_KEY` | Optional | *(empty)* | Enables Gemini Design Agent, Repository Generator, and HTML5 Coding Agent |
| `GEMINI_DESIGN_MODEL` | No | `gemini-3.5-flash-lite` | Fast, low-cost model for blueprint chat, JSON patches, and content banks |
| `GEMINI_CODE_MODEL` / `GEMINI_MODEL` | No | `gemini-4-hydrogen` | High-capability model for HTML5 game generation and bug-fix patches |

---

## 4. Deployment

### 4.1 Local Development
```bash
python3 server/app.py
```
Prints both local (`http://localhost:3000`) and LAN (`http://<lan-ip>:3000`) URLs for immediate TV/iPad/phone play.

### 4.2 Container / Cloud Run (`Dockerfile`)
- Base image: `python:3.12-slim`
- Copies `server/` and `public/`, exposes `PORT=8080`, runs `python3 server/app.py`.
- For production persistence (e.g., Google Cloud Run), mount a persistent volume (such as a GCS FUSE bucket or Filestore) at `ARCADE_DATA_DIR` and set `ARCADE_SESSION_SECRET`, `ADMIN_EMAIL`, `GOOGLE_CLIENT_ID`, and `GEMINI_API_KEY`.
- Set `X-Accel-Buffering: no` (already emitted by the server) and ensure reverse proxies allow long-lived SSE connections on `/api/events`.

---

## 5. Verification & Test Matrix

Run the complete zero-dependency test suite with:
```bash
python3 -m unittest discover -s tests -v
```

Any re-implementation MUST verify:
1. **`tests/test_game_logic.py`**: Answer normalization, Blank Slate scoring (`+3` pair, `+1` 3+, `0` unique), host merge/split, answer privacy during `writing`, mid-game player rename.
2. **`tests/test_codenames.py`**: 808+ word bank format, 9/8/7/1 card distribution, Operative vs Spymaster key privacy, clue/guess/turn switching, assassin immediate loss & full board reveal, single Spymaster per team, non-repeating words across consecutive boards, and safe 2-per-game Spymaster hints excluding assassin overlaps.
3. **`tests/test_arcade.py`**: Seeded built-in games, invite claim & session verification, Trivia & Prompt-Vote full rounds, Flag Quest `+3`/`0` scoring, Bubble Hop multiplayer + 25-word win, Trivia multi-team/scribe/alternating/lightning/speed/streak modes, Host-only iTunes audio privacy & URL whitelist, Design Agent conversation + spec diff + E2E builder verification, Staging playtesting with bots, Author→Editor publish/rollback/discard/unpublish/reset-builtin/delete lifecycle, and public Feature Requests.
4. **`tests/test_security.py`**: Sliding-window rate limiting, prompt-injection blocking, kid-friendly content blocking across all categories, and static HTML5 sandbox validation.
