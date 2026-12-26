---
name: arcade-game-architecture
description: >-
  Technical reference for Chilling with Chai's multi-template game engine, HTTP/SSE
  server, frontend views, and strict multiplayer privacy/scoring contracts. Use when
  implementing fixes, reviewing PR diffs, or diagnosing gameplay bugs in server/ or public/.
---

# Arcade Game Architecture & Invariants

Read this skill before modifying `server/game_logic.py`, `server/app.py`, `server/*_bank*.py`,
`server/spell_fix.py`, `public/app.js`, `public/starshot.js`, or `public/styles.css`.

## Core Modules
- **`server/app.py`**: `ArcadeHTTPServer`, REST endpoints (`/api/health`, `/api/arcade/games`,
  `/api/room/preview`, `/api/action`, `/api/events` SSE, `/api/analytics/*`), rate limiting,
  and graceful `SIGTERM` room snapshot handoff.
- **`server/game_logic.py`**: Pure multi-template state machine (`Phases`: `lobby`, `writing`,
  `voting`, `reveal`, `scored`, `finished`) and viewer-scoped `serialize_room_for_client(room, viewer_id)`.
- **`server/store.py`**: Atomic JSON store (`arcade.json`), daily Arcade Hub popularity ranking,
  `promotion_approval.json`, and `staging_validation.json`.
- **`server/room_persistence.py`**: Atomic per-room JSON snapshots (`/data/rooms/<CODE>.json`)
  enabling zero-downtime Blue/Green cutover.
- **`public/app.js` & `public/styles.css`**: Single-page Arcade Hub, TV/Host & Phone views,
  silent SSE auto-reconnect, light + dark theme (`html[data-theme="dark"]`).

## Template-Specific Contracts

| Template | Games | Key Server Actions | Critical Invariants |
| :--- | :--- | :--- | :--- |
| `blank-slate` | `great-minds` | `submit_answer`, `merge_groups`, `split_player`, `lock_scores` | Auto spell-fix (`server/spell_fix.py`) pairs typos without merging distinct valid words (`HOUSE` vs `MOUSE`); pair = `+3`, crowd 3+ = `+1`, unique = `0`. |
| `starshot` | `starshot` | `submit_answer`, `starshot_override_tier`, `starshot_revalidate`, `lock_scores` | `tiers` NEVER sent in `writing`; 6 altitude tiers (`10..100 pts`) + `scrubbed` (`0`); Host Judge override is host-only (`403` for non-host). |
| `trivia` | `trivia-showdown`, `melody-movie-maestro`, `flag-quest` | `update_settings`, `skip_prompt`, `submit_answer`, `trivia_set_team`, `trivia_set_scribe`, `trivia_randomize_teams`, `reveal_now`, `lock_scores` | `answerIndex` & `songTitle` hidden in `writing`; `audioHostOnly` strips `audioUrl` for non-hosts; Team Blitz (`lightningMode` + `scribeMode`) enforces 1 Scribe/team and immediate rapid-fire question rotation. |
| `prompt-vote` | `quick-bluff` | `submit_answer`, `submit_vote` | `voting` hides `playerId` (`""`) and `votes` (`0`); self-votes ignored; `+2` per vote received; auto-finalizes when all voters finish. |
| `codenames` | `english-codenames`, `telugu-codenames` | `cn_set_role`, `cn_randomize_teams`, `cn_give_clue`, `cn_guess`, `cn_end_turn`, `cn_request_hint` | 25 unique cards (9/8/7/1), 0/25 overlap on `next_round`; single Spymaster/team demotion; Operatives & TV never see unrevealed card roles or hints; hints (max 2/game, no double-charge) never target the assassin; `telugu-codenames` cards include non-empty `telugu` script. |

## New Game Blueprint (Required Patterns)
Whenever you create or publish a new game, mirror the existing architecture end-to-end:
1. **Catalog Entry (`server/store.py`):** Define in `_default_games()` with unique `id`/`slug`, `template`, `minPlayers`, `maxPlayers: 40`, default `settings`, and `content` bank (`server/<game>_bank.py` if large).
2. **Room State Machine (`server/game_logic.py` + `server/app.py`):** Use `Phases`, route actions through `/api/action`, enforce `403` on host-only actions, and broadcast via SSE (`broadcast_room`).
3. **Viewer-Scoped Privacy (`serialize_room_for_client`):** Strip hidden answers, secret roles, scoring tiers, or host-only media per `viewer_id` before any payload leaves the server.
4. **Zero-Downtime Persistence (`server/room_persistence.py`):** Keep all room fields JSON-serializable (or add explicit roundtrip serialization like Starshot) so active rooms survive Blue/Green cutover, and ensure `leave_room` cleanly removes players.
5. **Frontend Views (`public/`):** Pure vanilla HTML/CSS/JS (no bundler), supporting TV/Host + Phone layouts and full light + dark theme contrast (`html[data-theme="dark"]`). **Never build 1-phone Pass-and-Play modes** — every game uses separate phones/devices per player.
6. **Validation & Release Wiring (Mandatory — Enforced by Unit Tests & Gate 2):**
   - Register an end-to-end multiplayer validator in `scripts/validate_gameplay.py` (`GAME_VALIDATORS`, plus `PUBLISHED_EXPECTED_GAMES` if published and `CORE_STATIC_ASSETS` if adding a new `public/*.js` script).
   - Add the new game's file weights to `GAME_FILE_SIGNATURES` in `scripts/release_pipeline.py` for automated Staging failure blame attribution.
   - Add focused unit tests in `tests/`.

## Verification Gate (Required Before Opening Any PR)
```bash
python3 -m unittest discover -s tests -q
python3 scripts/validate_gameplay.py --in-process
```
