---
name: multiplayer-qa
description: >-
  Run and interpret live multiplayer gameplay QA across all 8 Chilling with Chai games
  (HTTP + concurrent SSE streams) plus optional browser visual/console verification on
  Staging, Green previews, Production, or locally. Use when validating a PR, Staging
  deployment, or Green preview, or when bisecting gameplay regressions.
---

# Multiplayer Gameplay & Visual QA

## 1. Automated All-Games Multiplayer Suite (`scripts/validate_gameplay.py`)

Zero-dependency multi-client HTTP + live SSE verifier covering all 8 published games
(`great-minds`, `starshot`, `melody-movie-maestro`, `trivia-showdown` Solo Sprint + Team Blitz,
`flag-quest`, `quick-bluff`, `english-codenames`, `telugu-codenames`, plus `bubble-hop` if published).

```bash
# Fast zero-socket verification (Gate 1 inside fixer branch / CI sandbox)
python3 scripts/validate_gameplay.py --in-process

# Local ephemeral HTTP+SSE server (full socket test without cloud deploy)
python3 scripts/validate_gameplay.py --local

# Live Staging validation + upload staging_validation.json receipt (Gate 2)
python3 scripts/release_pipeline.py validate --target staging --upload-receipt

# Target specific games or emit machine-readable JSON
python3 scripts/validate_gameplay.py --base-url https://great-minds-staging-4tmq3f3fcq-uc.a.run.app \
  --games english-codenames,telugu-codenames --report /tmp/val.json --json
```

> **Production/Staging safety:** Uses `QA-` prefixed players in isolated temporary rooms and
> cleans up every player (`leave_room`) and SSE stream in `finally`.

## 2. Optional Browser Visual Check (When `public/*.js` or `public/styles.css` Changed)

When a PR modifies frontend UI/CSS, delegate a quick check to the `browser` subagent against
Staging (`https://great-minds-staging-4tmq3f3fcq-uc.a.run.app`):
1. Open Staging Arcade Hub; verify all 8 game cards render cleanly with **zero** uncaught console errors.
2. Toggle light & dark themes (`html[data-theme="dark"]`) to verify button/badge contrast.
3. Spot-check the specific screen/game affected by the PR, then leave any test room cleanly.

## 3. Bisecting Multi-PR Failures on Staging

When a combined Staging deploy fails Gate 2 and multiple PRs touched shared files (`game_logic.py`, `app.py`):
1. Run `python3 scripts/release_pipeline.py diagnose --report <report.json> --json`.
2. If more than one suspect PR has overlapping files, test each suspect branch individually in a
   throwaway git worktree (`git worktree add --detach /tmp/cwc-bisect-<N> origin/<branch>`)
   using `python3 scripts/validate_gameplay.py --in-process --games <failed_games>` to prove
   which exact PR introduced the regression before calling `release_pipeline.py reject`.

## 4. Adding a Validator for Every New Game (Enforced Automatically)

`scripts/validate_gameplay.py` dynamically inspects `/api/arcade/games` and **fails loudly** if any published game lacks a validator in `GAME_VALIDATORS`. `tests/test_release_pipeline.py` also fails Gate 1 if any built-in game in `server/store.py` (`_default_games()`) is missing from `GAME_VALIDATORS` or `GAME_FILE_SIGNATURES`.

Every new game validator in `scripts/validate_gameplay.py` MUST use `RoomSession` and assert:
1. **Setup & SSE Sync:** `create_room`, multi-player `join_room` (+ TV display if applicable), and live concurrent SSE updates.
2. **Host Authorization Guards:** Non-host attempts at host-only actions return `403`.
3. **Viewer-Scoped Privacy:** Secret answers, roles, tiers, votes, or host-only media are never leaked during hidden phases.
4. **Core Gameplay & Scoring:** Deterministic round progression, scoring math, and special-case rules.
5. **Win Condition & Reset:** Reaching `finished` with expected winner(s) and `reset_game` returning cleanly to `lobby`.
6. **Guaranteed Cleanup:** `session.cleanup()` in `finally` leaving `activeRooms == 0`, `activePlayers == 0`, and `activeSse == 0`.
