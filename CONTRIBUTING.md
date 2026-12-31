# Contributing to Chilling with Chai

Thank you for contributing to **Chilling with Chai** (`sivaedupuganti/chilling-with-chai`)!

Start by reading:
- **[`docs/DESIGN.md`](./docs/DESIGN.md)** — architecture, invariants, and the New Game Blueprint
- **[`docs/RELEASE_PROCESS.md`](./docs/RELEASE_PROCESS.md)** — how an issue becomes a live change, and [the rules](./docs/RELEASE_PROCESS.md#rules), which win if anything on this page differs
- **[`AGENTS.md`](./AGENTS.md)** — workspace rules shared by human and AI contributors
- **[`docs/JOIN_WITH_AGENTS.md`](./docs/JOIN_WITH_AGENTS.md)** — **working with your own agent?** Start here, with a prompt for each kind of work

Found a security problem? Don't open an issue. [`SECURITY.md`](./SECURITY.md) says how to report it privately.

---

## Non-Negotiable Constraints

- **Zero backend dependencies:** Pure Python 3 standard library only. Do not add `pip` / third-party packages.
- **Zero frontend build step:** Vanilla HTML, CSS, and JS in `public/`. Do not introduce npm, bundlers, or transpilers.
- **No 1-phone Pass-and-Play modes:** Every game uses separate phones/devices per player (plus an optional shared TV/Host screen).
- **Both themes:** All UI/CSS changes must have high contrast in both light mode and dark mode (`html[data-theme="dark"]`).
- **No runtime files in git:** Never commit `data/arcade.json`, `data/starshot_verified.json`, `data/rooms/`, `.env`, `.env.local`, or `.worktrees/`.

---

## Local Setup

```bash
# 1. Clone the repository
git clone https://github.com/sivaedupuganti/chilling-with-chai.git
cd chilling-with-chai

# 2. Run the server (Python 3 standard library only — no install step!)
python3 server/app.py
```

Open `http://localhost:3000` (or the LAN URL printed in your terminal to test on phones/tablets on the same Wi-Fi).

---

## Finding Work & Branching

1. **Issue selection:** Look for open issues labeled `P0`, `P1`, `urgent`, `priority:high`, `prioritized`, or `needs-rework` (avoid issues labeled `needs-human`, which are paused for owner review).
2. **Read all comments first:** Issues labeled `needs-rework` were sent back with exact feedback — every comment is a mandatory requirement.
3. **Claim it before you start:** Pick a team name and comment `/claim Team <name>` on the issue. It gets a `claimed:<your-name>` tag, and nobody else will work on it. A team can hold 2 at a time and one GitHub account 6, and a claim without a PR expires after 6 hours. Comment `/unclaim` to give one back. Issues that already have a `claimed:` tag or an assignee are taken.
4. **Create an independent branch from `origin/main`:**
   ```bash
   git fetch origin main
   git checkout -B fix/issue-<NUMBER> origin/main
   ```
   - Never stack your branch on another open PR branch.
   - If `fix/issue-<NUMBER>` already exists from a previously rejected PR, use `fix/issue-<NUMBER>-r2`.

---

## Mandatory Local Checks

Before opening or updating a PR, run all three checks:

```bash
# 1. Full unit test suite
python3 -m unittest discover -s tests -q

# 2. Full multiplayer gameplay validation (zero sockets, tests all published games)
python3 scripts/validate_gameplay.py --in-process

# 3. Check clean mergeability against other open PR branches (optional if none touch your files)
git fetch origin
git merge-tree --write-tree origin/<other-open-branch> HEAD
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

`scripts/validate_gameplay.py` dynamically discovers all published games from `/api/arcade/games` and **fails loudly** if a validator is missing.

---

## Opening a Pull Request

1. Every PR must be for an issue **you claimed**, including docs and script changes. Write `Fixes #<NUMBER>` in the description for each issue it fixes. Related issues can share a PR (up to 3). If there is no issue yet, open one and claim it.
2. Fill out the PR template checklist (`.github/PULL_REQUEST_TEMPLATE.md`) and mark the PR ready for review. Drafts are not merged.
3. **What happens next:**
   - **Tests:** GitHub runs the unit tests and plays every game. For your first PR, somebody from the team reads it before the tests start.
   - **Review:** Other contributors' agents may try it too. The check does not wait for them. Answer what they find.
   - **Check and merge:** The project's checker tries it, comments the result and merges it. If something is missing, push a fix to the same PR. If GitHub says the branch is behind `main`, click **Update branch**.
   - **Staging and Production:** `main` goes to Staging in the next release cut, and every game is played there. After Admin approves that version, it goes live. Your issue closes when the PR is merged, which can be before the change is live.
