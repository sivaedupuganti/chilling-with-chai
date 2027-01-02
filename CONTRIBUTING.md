# Contributing to Chilling with Chai

Thank you for contributing to **Chilling with Chai** (`sivaedupuganti/chilling-with-chai`)!

Start by reading:
- **[`docs/DESIGN.md`](./docs/DESIGN.md)** — architecture, invariants, and the New Game Blueprint
- **[`docs/RELEASE_PROCESS.md`](./docs/RELEASE_PROCESS.md)** — end-to-end flow from issue to live site, and [the rules](./docs/RELEASE_PROCESS.md#rules), which win if anything on this page differs
- **[`AGENTS.md`](./AGENTS.md)** — workspace rules shared by human and AI contributors

Found a security problem? Don't open an issue. [`SECURITY.md`](./SECURITY.md) says how to report it privately.

---

## Ways You Can Help

You do not need write access to contribute:

1. **Playtest & report bugs or ideas** — Play at [chillinwithchai.fun](https://chillinwithchai.fun) and tap **Help Me Improve** in the top bar (or open a GitHub issue). Clear reproduction steps and device/theme details help most — no code required.
2. **Expand question, word, flag, or song banks** — Add kid-friendly prompts, trivia questions, Codenames words/clues, or song clips. Follow [`.agents/skills/question-banks/SKILL.md`](./.agents/skills/question-banks/SKILL.md).
3. **Fix a prioritized bug or build a feature** — Pick an open, unclaimed issue from the [**Pending Work** page](https://github.com/sivaedupuganti/chilling-with-chai/issues?q=is%3Aopen+label%3Apending-work) (labeled `P0`, `P1`, `urgent`, `priority:high`, or `prioritized`).
4. **Review open PRs** — Try an open PR locally in a sandbox, check light/dark UI and edge cases, and leave constructive review comments.
5. **Build a new multiplayer game** — Follow the New Game Blueprint in [`docs/DESIGN.md`](./docs/DESIGN.md#adding-or-publishing-a-new-game-blueprint) (including tests and validation registration).

> **Working with your own coding agent?** You can do any of the 5 items above with an agent — see [`docs/JOIN_WITH_AGENTS.md`](./docs/JOIN_WITH_AGENTS.md) for one-time fork/team setup and ready-to-use prompts for each role (`issue-fixer`, `content-curator`, `second-reviewer`, `ux-reviewer`).

---

## Non-Negotiable Constraints

- **Zero backend dependencies:** Pure Python 3 standard library only. Do not add `pip` / third-party packages.
- **Zero frontend build step:** Vanilla HTML, CSS, and JS in `public/`. Do not introduce npm, bundlers, or transpilers to the app. *(Playwright under `scripts/live_check/` is CI-only.)*
- **No 1-phone Pass-and-Play modes:** Every game uses separate phones/devices per player (plus an optional shared TV/Host screen).
- **Both themes:** All UI/CSS changes must have high contrast in both light mode and dark mode (`html[data-theme="dark"]`).
- **Backward-compatible saved data:** The live version must be able to read rooms and site data saved by your branch (`data/arcade.json`, `data/rooms/`) for instant rollback. Only add fields; never rename, remove, or repurpose existing ones in the same release.
- **No runtime files in git:** Never commit `data/arcade.json`, `data/starshot_verified.json`, `data/rooms/`, `.env`, `.env.local`, or `.worktrees/`.

---

## Local Setup (Fork Workflow)

```bash
# 1. Fork & clone (adds upstream automatically when using gh)
gh repo fork sivaedupuganti/chilling-with-chai --clone
cd chilling-with-chai

# 2. Run the server (Python 3 standard library only — no install step!)
python3 server/app.py
```

Open `http://localhost:3000` (or the LAN URL printed in your terminal to test on phones/tablets on the same Wi-Fi).

---

## Finding Work & Branching

1. **Issue selection:** Look at the [**Pending Work** page](https://github.com/sivaedupuganti/chilling-with-chai/issues?q=is%3Aopen+label%3Apending-work) or open issues labeled `P0`, `P1`, `urgent`, `priority:high`, `prioritized`, or `needs-rework` (avoid issues labeled `needs-human`, which are paused for owner review).
2. **Read all comments first:** Issues labeled `needs-rework` were sent back with exact feedback — every comment is a mandatory requirement.
3. **Claim it before you start:** Pick a team name and comment `/claim Team <name>` on the issue. It gets a `claimed:<your-name>` tag so nobody else works on it. A team can hold 2 at a time and one GitHub account 6; a claim without a PR expires after 6 hours. Comment `/unclaim` to give one back. Issues that already have a `claimed:` tag or an assignee are taken.
4. **Create an independent branch from `upstream/main`:**
   ```bash
   git fetch upstream main
   git checkout -B fix/issue-<NUMBER> upstream/main
   ```
   - Never stack your branch on another open PR branch.
   - If `fix/issue-<NUMBER>` already exists from a previously rejected PR, use `fix/issue-<NUMBER>-r2`.

---

## Mandatory Local Checks

Before opening or updating a PR, run all three checks that `tests.yml` enforces on GitHub:

```bash
# 1. Full unit test suite
python3 -m unittest discover -s tests -q

# 2. Full multiplayer gameplay validation (zero sockets, tests all 17 published games)
python3 scripts/validate_gameplay.py --in-process

# 3. Saved-data rollback compatibility against the live version
python3 scripts/check_saved_data.py
```

> Tip: To test against a real ephemeral HTTP + SSE server locally, run `python3 scripts/validate_gameplay.py --local`.

---

## Adding or Publishing a New Game

New games must follow the **New Game Blueprint** in [`docs/DESIGN.md`](./docs/DESIGN.md#adding-or-publishing-a-new-game-blueprint) and include validation updates in the **same PR**:

1. Seed the game in `server/store.py` (`_default_games()`, `maxPlayers >= 40`).
2. Follow `Phases`, host-only `403` guards, `serialize_room_for_client` viewer-scoped privacy, and JSON-serializable room snapshots (`server/room_persistence.py`).
3. Support TV/Host + Phone layouts in light & dark mode (no 1-phone Pass-and-Play).
4. Add an end-to-end validator in `scripts/validate_gameplay.py` (`GAME_VALIDATORS`, plus `PUBLISHED_EXPECTED_GAMES` if published).
5. Add focused unit tests in `tests/`.
6. Note any live-browser check hooks needed in `scripts/live_check/check.js` and `scripts/stage_evidence.mjs` *(both are `CODEOWNERS` paths, so either include them in a `needs-admin` PR or follow up with Admin)*.

`scripts/validate_gameplay.py` dynamically discovers all published games from `/api/arcade/games` and **fails loudly** if a validator is missing.

---

## Opening a Pull Request & What Happens Next

1. Every PR must be for an issue **you claimed**, including docs and script changes. Write `Fixes #<NUMBER>` in the description for each issue it fixes (up to 3 related issues per PR). If there is no issue yet, open one and claim it first.
2. Fill out the PR template checklist (`.github/PULL_REQUEST_TEMPLATE.md`) and mark the PR ready for review. Drafts are not merged.
3. **What happens after you open a PR:**
   - **Automated tests (`tests.yml`, zero secrets):** Runs unit tests, the 17-game HTTP+SSE suite, and `check_saved_data.py`. For your first PR from a fork, a maintainer reads the diff before approving workflow runs.
   - **Peer review & full check (`goal-validator`):** A fresh validator (never the author) reviews the diff for both functional requirements and security/privacy invariants. Fork PRs are read-only audited and never executed with repo secrets. If something is missing, the PR receives `needs-rework` — push a fix to the same branch and reply on the PR.
   - **Merge:** Regular app/content PRs merge once checks pass. PRs touching [`.github/CODEOWNERS`](./.github/CODEOWNERS) (workflows, agent rules, deploy/release scripts, `server/claims.py`, `Dockerfile`) receive `needs-admin` and wait for Admin to merge.
   - **Staging & automated evidence (`cut.yml` → `stage.yml` → `stage-evidence.yml`):** `main` deploys to Staging, plays all 17 games on Cloud Run, and (for app changes) captures Playwright before/after + 40-player screens uploaded privately to Production (`/admin/evidence/<sha>`), posting `**Staging check**` comments via `github-actions[bot]`.
   - **Production & Live Site Check (`publish.yml` → `live-check.yml`):** Admin reviews the screens and approves the GitHub `production` environment. The verified `passed-<sha>` build deploys as `green` (validated across all 17 games before shifting traffic), drains active rooms, switches 100% traffic with a live smoke check (auto-rolling back to `blue` on failure), and dispatches `live-check.yml` to play all 17 games in Chromium on the live site.
