# Chilling with Chai — Workspace Agent Rules & Context

Shared always-on context for all agents working on **Chilling with Chai** (`sivaedupuganti/chilling-with-chai`).

## Architecture Constraints (Non-Negotiable)
- **Zero backend dependencies:** Pure Python 3 standard library only (`ThreadingHTTPServer` + SSE + atomic JSON persistence). Never add `pip` / third-party packages.
- **Zero frontend build step:** Vanilla HTML (`public/index.html`), CSS (`public/styles.css`), and JS (`public/*.js`). Never introduce npm/webpack/bundlers.
- **8 published multiplayer games** (up to 40 players/room, hard cap 50):
  - `great-minds` (`blank-slate`) — `server/game_logic.py`, `server/spell_fix.py`, `server/prompts.py`
  - `starshot` (`starshot`) — `server/starshot_bank*.py`, `server/live_validator.py`, `public/starshot.js`
  - `melody-movie-maestro` (`trivia` + audio) — `server/melody_bank.py`, `public/audio.js`
  - `trivia-showdown` (`trivia`: Solo Sprint + Team Blitz) — `server/trivia_bank.py`, `server/game_logic.py`
  - `flag-quest` (`trivia` + flags) — `server/flag_bank.py`
  - `quick-bluff` (`prompt-vote`) — `server/game_logic.py`
  - `english-codenames` (`codenames`) — `server/english_words.py`, `server/game_logic.py`
  - `telugu-codenames` (`codenames`) — `server/telugu_words.py`, `server/telugu_clues.py`, `server/game_logic.py`
  - *(Unpublished Staging game: `bubble-hop` / `bubble-pop` — `public/bubble-hop.js`)*

## Hard Gameplay & Security Invariants
1. **Viewer-scoped SSE privacy (`serialize_room_for_client` in `server/game_logic.py`):**
   - Never leak other players' answers during `writing` phase.
   - Never leak `answerIndex`, `songTitle`, or Starshot `tiers` during `writing`.
   - `melody-movie-maestro`: `audioUrl` is sent **ONLY** to the Host (`viewer_id == room["hostId"]`); non-hosts must receive `""`.
   - `quick-bluff`: during `voting`, `playerId` must be `""` and `votes` must be `0`; self-votes must be rejected.
   - `codenames`: Operatives & TV Displays must receive `viewerCanSeeKey: false`, `hints: []`, `hintsLeft: 0`, and `role: "hidden"` for every unrevealed card; hints must never target the unrevealed assassin.
2. **Theme & Accessibility:** Any UI/CSS change must remain readable with high contrast in **both** light mode and dark mode (`html[data-theme="dark"]`).
3. **Auth & Admin Separation:** `/admin` and `/api/analytics/*` are owner-only on Production (`https://chillinwithchai.fun`); Staging (`APP_ENV=staging`) redirects `/admin` to Production.
4. **Forbidden Commits:** Never commit runtime files (`data/arcade.json`, `data/starshot_verified.json`, `data/promotion_approval.json`, `data/staging_validation.json`, `data/rooms/`, `.env`, `.env.local`, `.worktrees/`).

## Adding or Publishing a New Game (Mandatory Contract)
Every new game must follow the same zero-dependency room/SSE/theme patterns as existing games **and** update the automated validation suite in the same PR (enforced by Gate 1 unit tests and Gate 2 live validation):
1. **Standard Engine & UI Pattern:** Seed in `server/store.py` (`_default_games()`, `maxPlayers >= 40`), reuse or extend `server/game_logic.py` (`Phases`, host-only `403` guards, `serialize_room_for_client` viewer-scoped privacy), preserve JSON-serializable room snapshots in `server/room_persistence.py` for Blue/Green handoff, and support TV/Host + Phone views with light & dark contrast (`html[data-theme="dark"]`). **Never add 1-phone Pass-and-Play modes** — all games require separate phones/devices per player (plus optional shared TV/Host screen).
2. **Mandatory Validation Updates:**
   - Add an end-to-end multiplayer HTTP+SSE validator in `scripts/validate_gameplay.py` (`GAME_VALIDATORS`) covering setup, SSE sync, viewer-scoped privacy, host guards (`403`), scoring, win condition, `reset_game`, and clean `leave_room` teardown.
   - If the game is published, add its ID to `PUBLISHED_EXPECTED_GAMES` (and any new `public/<game>.js` to `CORE_STATIC_ASSETS`) in `scripts/validate_gameplay.py`.
   - Register its source files in `GAME_FILE_SIGNATURES` inside `scripts/release_pipeline.py` so `failure-triager` blame attribution works on Staging.
   - Add focused unit tests in `tests/` (and confirm `test_all_builtin_games_have_multiplayer_validator_and_blame_signatures` passes).

## Release Process & Manual Human Gates
There are **exactly 2 manual human steps** in the release lifecycle (both at `https://chillinwithchai.fun/admin#releases`):
1. **Manual Step 1 — Issue Prioritization:** The owner selects issues from reported player issues by adding `P0`, `P1`, `urgent`, `priority:high`, or `prioritized`. Agents MUST NEVER work on unprioritized issues or issues labeled `needs-human`.
2. **Manual Step 2 — Staging Validation & Per-PR Approval/Rejection:** After automated Gate 2 (`scripts/validate_gameplay.py` across all 8 games) passes on Staging, the owner playtests Staging and per-PR clicks **Mark Publish** (approve for Prod) or **Reject** (roll back ONLY selected PRs; unselected PRs stay in the next Staging rollout).

## Available Workspace Skills & Specialist Agents
- **Skills (`.agents/skills/`):** `arcade-game-architecture`, `multiplayer-qa`, `release-pipeline`, `github-pr-hygiene`
- **Specialist Agents (`.agents/agents/`):** `issue-triager`, `issue-fixer`, `pr-reviewer`, `staging-qa-validator`, `failure-triager`, `prod-release-captain`
- **Workflows (`scripts/workflows/`):** `fix_and_stage_workflow.py` (hourly `:00`), `promote_prod_workflow.py` (hourly `:30`)
