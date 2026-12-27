---
name: multiplayer-qa
description: >-
  Run and interpret live multiplayer gameplay QA across all Chilling with Chai games
  (HTTP + concurrent SSE streams) plus optional browser visual/console verification on
  Staging, Green previews, Production, or locally. Use when validating a PR, Staging
  deployment, or Green preview, or when bisecting gameplay regressions.
---

# Multiplayer Gameplay & Visual QA

## 1. Automated All-Games Multiplayer Suite (`scripts/validate_gameplay.py`)

Zero-dependency multi-client HTTP + live SSE verifier covering every published game
(`great-minds`, `starshot`, `melody-movie-maestro`, `trivia-showdown` Solo Sprint + Team Blitz,
`flag-quest`, `quick-bluff`, `english-codenames`, `telugu-codenames`, `imposter-word`, plus `bubble-hop` if published).
A failed game is run again up to twice. If it then passes, it counts as passed and is listed in
`flakyGames`: file an issue for it.

```bash
# Fast zero-socket verification (what every PR runs)
python3 scripts/validate_gameplay.py --in-process

# Local ephemeral HTTP+SSE server (full socket test without cloud deploy)
python3 scripts/validate_gameplay.py --local

# The Staging site (the Deploy Staging workflow runs this for every version)
python3 scripts/validate_gameplay.py --base-url https://great-minds-staging-4tmq3f3fcq-uc.a.run.app

# Target specific games or emit machine-readable JSON
python3 scripts/validate_gameplay.py --base-url https://great-minds-staging-4tmq3f3fcq-uc.a.run.app \
  --games english-codenames,telugu-codenames --report /tmp/val.json --json
```

> **Production/Staging safety:** Uses `QA-` prefixed players in isolated temporary rooms and
> cleans up every player (`leave_room`) and SSE stream in `finally`.

## 2. Optional Browser Visual Check (When `public/*.js` or `public/*.css` Changed)

When a PR modifies frontend UI/CSS, delegate a quick check to the `browser` subagent against
Staging (`https://great-minds-staging-4tmq3f3fcq-uc.a.run.app`):
1. Open Staging Arcade Hub; verify all game cards render cleanly with **zero** uncaught console errors.
2. Toggle light & dark themes (`html[data-theme="dark"]`) to verify button/badge contrast.
3. Spot-check the specific screen/game affected by the PR, then leave any test room cleanly.

## 3. When Staging Fails

The failed run lists the games. Look at what was merged since the last good run, run those games on each
of these commits with `--in-process --games <ids>`, and fix or revert the one that breaks them.

## 4. Adding a Validator for Every New Game (Enforced Automatically)

`scripts/validate_gameplay.py` dynamically inspects `/api/arcade/games` and **fails loudly** if any published game lacks a validator in `GAME_VALIDATORS`. `tests/test_release_pipeline.py` also fails if any built-in game in `server/store.py` (`_default_games()`) is missing from `GAME_VALIDATORS`.

Every new game validator in `scripts/validate_gameplay.py` MUST use `RoomSession` and assert:
1. **Setup & SSE Sync:** `create_room`, multi-player `join_room` (+ TV display if applicable), and live concurrent SSE updates.
2. **Host Authorization Guards:** Non-host attempts at host-only actions return `403`.
3. **Viewer-Scoped Privacy:** Secret answers, roles, tiers, votes, or host-only media are never leaked during hidden phases.
4. **Core Gameplay & Scoring:** Deterministic round progression, scoring math, and special-case rules.
5. **Win Condition & Reset:** Reaching `finished` with expected winner(s) and `reset_game` returning cleanly to `lobby`.
6. **Guaranteed Cleanup:** `session.cleanup()` in `finally` leaving `activeRooms == 0`, `activePlayers == 0`, and `activeSse == 0`.
