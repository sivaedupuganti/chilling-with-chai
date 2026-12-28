## Summary
<!-- Contributors: start with your team name, for example "From Team Clove." -->
<!-- Concise summary of the change and why it is needed -->

<!-- One line per issue, up to 3 related ones. You must have claimed each of them (comment /claim on the issue). -->
Fixes #

## Type of Change
- [ ] Bug fix
- [ ] UI / UX improvement
- [ ] Content / prompt / word bank update
- [ ] New game (follow the New Game Blueprint in `docs/DESIGN.md`)
- [ ] Docs / release pipeline / tests

## Pre-PR Checklist
- [ ] I claimed every issue linked above
- [ ] Zero backend third-party dependencies (Python 3 stdlib only) & zero frontend build step
- [ ] No runtime files committed (`data/*.json`, `data/rooms/`, `.env`, `.worktrees/`)
- [ ] Viewer-scoped SSE privacy preserved (`serialize_room_for_client`: hidden answers/roles/tiers, host-only audio, anonymous voting, Codenames spy key isolation)
- [ ] Host-only actions still enforce `403` for non-hosts
- [ ] Light & dark mode (`html[data-theme="dark"]`) contrast verified (if UI/CSS changed)
- [ ] No 1-phone Pass-and-Play mode added (separate phones/devices per player)
- [ ] Unit tests added/updated in `tests/`
- [ ] `python3 -m unittest discover -s tests -q` passes
- [ ] `python3 scripts/validate_gameplay.py --in-process` passes

## New Game Checklist *(only if creating or publishing a game)*
- [ ] Seeded in `server/store.py` (`_default_games()`, `maxPlayers >= 40`)
- [ ] End-to-end multiplayer validator registered in `scripts/validate_gameplay.py` (`GAME_VALIDATORS`)
- [ ] Added to `PUBLISHED_EXPECTED_GAMES` (if published)
- [ ] `python3 -m unittest tests/test_release_pipeline.py -v` passes
