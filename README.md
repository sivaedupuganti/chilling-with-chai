# Chilling with Chai ☕🎮

A zero-dependency, real-time multiplayer **Community Party Game Arcade** built for **TV browsers**, **iPads**, **laptops**, and **phones**.

Play live at **[chillinwithchai.fun](https://chillinwithchai.fun)**.

- **Zero backend dependencies**: Pure Python 3 standard library (`ThreadingHTTPServer` + Server-Sent Events + atomic JSON persistence).
- **Zero frontend build step**: Vanilla HTML, CSS, and JavaScript with an offline QR code generator, synthesized Web Audio SFX, and HTML5 Canvas gameplay.
- **No player accounts required**: Open a game on the TV or laptop, scan the QR code (or type the 4-letter room code) on any phone, and play instantly.
- **Built for big living-room parties**: Supports up to **40 players per game** (hard cap **50**) on the same shared Wi-Fi network without throttling or room caps.
- **Auto spell-check in Think Alike**: it fixes typos and matches spelling variants while protecting distinct valid words. Multiplayer **Shooting Stars** never corrects spelling; the host can award a misspelled answer. Solo `/daily` has no host, so it still accepts near misses.
- **Releases run on GitHub, without downtime**: One locked release at a time is tried on Staging, the owner approves it, and GitHub releases the same build with a Blue/Green switch. Per-room snapshots, silent SSE reconnects and a ~2-second rollback keep active games alive across updates.
- **Owner Admin & Issue Triage**: Single owner-only dashboard on Production (`/admin`) with real-time analytics, GitHub issue priority triage (`P0`/`P1`/`prioritized`), and what is on Staging, waiting for approval or live.
- **Built-in player feedback**: Tap **Help improve** in the top bar anytime mid-game to suggest features or report bugs straight to GitHub Issues — without interrupting your round. If an open request looks the same, you can upvote it or send yours as a new one.

**Documentation:** [Design & Architecture](./docs/DESIGN.md) · [Contributing Guide](./CONTRIBUTING.md) · [Join with Your Agent](./docs/JOIN_WITH_AGENTS.md) · [Security](./SECURITY.md) · [Release Process](./docs/RELEASE_PROCESS.md) · [Agent Rules](./AGENTS.md)

---

## Built-In Arcade Games

All **17 published games** support **up to 40 simultaneous players** and are ranked daily on the Arcade Hub based on live room activity:

| Game | Mode | Players | Bank Size | Description |
| --- | --- | :---: | :---: | --- |
| **🧠 Think Alike** | Word Match (`blank-slate`) | 2–40 | **267** cue cards | Fill in the blank with one word. Earn **1 point for each other player who matches your answer**. Includes automatic spell-check, variant matching, and host merge/split controls. |
| **🌠 Shooting Stars** | Space-Launch Trivia (`starshot`) | 2–40 | **225** prompts | Think obscure! Type the rarest valid answer you know to blast your rocket farthest across 7 altitude tiers (`+10` to `+100 pts` / `1,000 km`), with optional live Gemini fact-checking. Spelling counts, and the host can award a near miss. |
| **🎵 Melody Maestro** | Audio Movie Trivia (`trivia`) | 1–40 | **74** song clips | Listen to 15-second Hollywood, Bollywood, and Telugu movie song clips played on the host TV/laptop and guess the film fast on your phone, with speed and streak bonuses. |
| **[🕵️ Code Rush](https://chillinwithchai.fun/games/code-rush)** | Team Word Grid (`codenames`) | 2–40 | **1,015** words (48 themes) | Classic 5×5 Red vs. Blue word association with a private Spymaster color key, Operatives board, and safe 2-per-game Spymaster clue hints. |
| **[🕵️ తెలుగు Code Rush](https://chillinwithchai.fun/games/telugu-code-rush)** | Team Word Grid (`codenames`) | 2–40 | **808** words (72 themes) | 5×5 Telugu word grid with Telugu script and English transliteration, separate Spymaster color key & Operatives board, and curated Telugu clue-theme hints. |
| **🎯 Trivia Showdown** | Solo Sprint / Team Blitz (`trivia`) | 2–40 | **555** questions | Switch between **Solo Sprint** (answer fast for `+1` speed bonus, first to reach the target score wins) and **Team Blitz** (2–4 teams + Scribes racing a fixed clock across 1–5 equal rounds per team — most points wins!). |
| **🏁 Flag Quest** | World Flag Trivia (`trivia`) | 1–40 | **155** country flags | Identify flags from 155 countries around the globe — `+3` for every right answer and `0` for wrong (lose nothing!). |
| **🎭 Quick Bluff** | Prompt & Vote (`prompt-vote`) | 3–40 | **12** prompts | Secretly write the funniest answer to a party prompt, then vote anonymously for your favorite (`+2` per vote received). |
| **🏆 Most Likely To** | Secret Vote (`most-likely`) | 3–40 | **178** questions | Secretly pick the player each kind, kid-safe question fits best. Picking the most-voted player earns `+1`, and everyone takes home friendly titles. Players can check their own pick while voting. The room sees only totals. |
| **🃏 Keep One** | Lowest Unique Number (`keep-one`) | 3–40 | Numbers 1–20 | Show two numbers, then secretly keep one. The lowest number nobody else kept earns `+1`. |
| **🎯 Mind Dial** | Guess the Spot (`mind-dial`) | 2–40 | **170** cards | One player sees a secret spot between two opposites and gives a clue. Everyone else turns a dial on their phone: bullseye `+4`, close `+3`, near `+2`, and the clue giver earns the average. Free-for-all or 2 teams. |
| **🎨 Hidden Artist** | Draw & Guess (`hidden-artist`) | 3–40 | **765** words | One player picks a secret word and draws it live while everyone else guesses on their phone with private Almost hints. |
| **⏱️ Hold the Clock** | Time-Bank Bidding (`hold-the-clock`) | 3–40 | Zero-trivia | Every player starts with a secret 2-minute time bank and holds to bid each round. Longest hold wins `+1` point (ties within 100 ms share the win); remaining clocks stay secret until the final screen. |
| **🔢 Two Thirds** | Number Guess (`two-thirds`) | 3–40 | No cards | Secretly pick a number from 0 to 100. The closest to two thirds of the room average earns `+2`, or `+3` for hitting it. In the second half, shared numbers cannot win. |
| **⚖️ Tipping Point** | Secret Weight-Loading (`tipping-point`) | 3–40 | — | Secretly drop a weight (1–5) onto Platform ▲ A, ● B, or ■ C. Safe platforms (`total <= limit`) add `+weight`; tipped ones subtract `-weight` (floored at `0`). Limit is `13` for 3–7 players and scales to `ceil(playerCount × 1.9)` for 8–40. |
| **🧊 Cube Count** | Visual Puzzle (`cube-count`) | 2–40 | 8 rounds | Count every cube in a 3D stack, including the cubes underneath. Exact counts earn `+3`, the fastest exact count earns `+1` more, and counts off by one earn `+1`. |

> **Staging (unpublished):** **🫧 Bubble Hop** (`bubble-pop`) is currently moved to staging (`published: false`) and hidden from the live Arcade Hub.
>
> On container startup, `server/store.py` automatically seeds all built-in games, syncs upgraded question/word decks, and enforces 40-player caps into the persistent `arcade.json` store without overwriting existing room stats or user data.

### Think Alike Auto Spell-Check

Think Alike (`server/spell_fix.py`) automatically cleans up spelling during Reveal so minor typos can still match:

- **Fixes typos & misspellings**: Missing/doubled/transposed/phonetic errors (`Choclate` + `Chocolat` → `CHOCOLATE`, `Strawbery` → `STRAWBERRY`, `Sandwhich` → `SANDWICH`, `Ice creem` → `ICE CREAM`).
- **Matches standard variants**: US/UK spellings (`Color` / `Colour`, `Gray` / `Grey`, `Donut` / `Doughnut`), spacing/compounds (`Ice cream` / `Icecream`), accents (`Café` / `Cafe`), leading articles (`The Moon` / `Moon`), and regular plurals (`Cookie` / `Cookies`).
- **Pairs OOV / proper-noun typos**: Fuzzy-matches brands and names between players (`Pikachu` + `Pikachuu`).
- **Zero false merges on distinct valid words**: Never merges distinct known English words (`House` vs `Mouse`, `Night` vs `Light`, `Cream` vs `Dream`, `Shorts` vs `Short`, `News` vs `New`), and never corrupts short cultural/brand words (`Chai`, `Boba`, `Dosa`).
- **Transparent & overrideable**: Cards show a subtle `✨` spell-fix note with each player's original text, and the Host can still split (`✕`) or merge any cards manually.

---

## Quick Start

### Run Locally

```bash
python3 server/app.py
```

The server prints both your local URL and your Wi-Fi/LAN URL:

```text
  Chilling with Chai is running!
  Local:   http://localhost:3000
  Network: http://192.168.1.42:3000  (open on TV, iPad, or phones!)
```

### Run with Docker

```bash
docker build -t chilling-with-chai .
docker run -p 8080:8080 \
  -e PORT=8080 \
  -e GITHUB_REPO="sivaedupuganti/chilling-with-chai" \
  -e GITHUB_TOKEN="ghp_optional_issues_token" \
  -e GEMINI_API_KEY="optional_gemini_key" \
  chilling-with-chai
```

### Environment Variables

See [`.env.example`](./.env.example) for the configuration template:

| Variable | Default | Purpose |
| --- | --- | --- |
| `PORT` | `3000` (`8080` in Docker) | HTTP server listen port |
| `ARCADE_DATA_DIR` | `./data` | Persistent directory for `arcade.json`, `starshot_verified.json`, and `rooms/` snapshots |
| `APP_ENV` | `production` | Runtime environment (`production` or `staging`; Staging redirects `/admin` to Production) |
| `PRODUCTION_URL` | `https://chillinwithchai.fun` | Canonical Production URL (used by Admin & Staging redirects) |
| `STAGING_URL` | `https://great-minds-staging-4tmq3f3fcq-uc.a.run.app` | Isolated Staging preview URL queried by Production `/admin#releases` |
| `GOOGLE_CLIENT_ID` | *(unset)* | Google OAuth Client ID for owner-only Sign-In on `/admin` |
| `ADMIN_EMAIL` | `admin@localhost` | Owner email permitted to access `/admin`. Set it on the Production service; a release stops without it |
| `ADMIN_INVITE_CODE` | *(unset)* | Local/dev passcode fallback when `GOOGLE_CLIENT_ID` is unset |
| `GITHUB_REPO` | `sivaedupuganti/chilling-with-chai` | Target GitHub repo for player feedback & bug reports |
| `GITHUB_TOKEN` | *(unset)* | Fine-grained PAT. `Issues: Read and write` is enough for player feedback. The admin view also needs `Pull requests: Read and write` (see [Access](./docs/RELEASE_PROCESS.md#access)) |
| `GEMINI_API_KEY` | *(unset)* | Optional Gemini API key for Shooting Stars live fact-checking & semantic issue matching |
| `GEMINI_VALIDATOR_MODEL` | `gemini-3.5-flash-lite` | Optional Gemini model override |
| `GROWTH_REPORT_KEY` | *(unset)* | Turns on the read-only [growth report](./docs/specs/05-security-auth-deployment.md#26-growth-report-for-scheduled-checks). At least 32 characters |
| `STAGING_EVIDENCE_KEY` | *(unset)* | Production only. Accepts Staging evidence uploads at `/api/staging-evidence/<sha>` (`X-Evidence-Key`). At least 32 characters |
| `DEFAULT_MAX_PLAYERS` | `40` | Default per-room player limit |
| `MAX_PLAYERS_PER_ROOM` | `50` | Hard ceiling for players in a single room |
| `MAX_ROOMS` | `2000` | Max concurrent rooms in memory |
| `MAX_SSE_PER_ROOM` | `120` | Max concurrent SSE streams per room |
| `MAX_SSE_PER_IP` | `200` | Max concurrent SSE streams per shared Wi-Fi NAT IP |
| `MAX_SSE_GLOBAL` | `3000` | Global SSE connection ceiling |

---

## How a Change Goes Live

Before an issue is prioritized, an agent checks that a bug is real, or mocks up a requested feature.

1. **Claim.** The owner prioritizes an issue in the [admin view](https://chillinwithchai.fun/admin#releases), and a team or contributor claims it.
2. **PR.** GitHub runs the unit tests and plays every game.
3. **Check and merge.** An agent that did not write the change confirms that it does what the issue asked for, and merges it.
4. **Staging.** When no release waits for the owner, every merge goes to [Staging](https://great-minds-staging-4tmq3f3fcq-uc.a.run.app) straight away, and every game is played there. What is merged while a release waits is cut at the end of that release. An agent then records before and after for each issue in the release.
5. **Approve.** GitHub names the issues in that version. The owner reads that evidence, tries it on Staging if they want, then approves or rejects it on GitHub.
6. **Production.** The same build goes live. If a check fails after the switch, the previous version comes back.

The rules, and what happens when a step fails, are in [`docs/RELEASE_PROCESS.md`](./docs/RELEASE_PROCESS.md).

| Workflow | What it does | Starts |
| --- | --- | --- |
| [`tests.yml`](./.github/workflows/tests.yml) | Runs the unit tests and plays every game | On every PR |
| [`stage.yml`](./.github/workflows/stage.yml) | Puts `main` on Staging, plays every game (with one more try if that fails), waits for the Staging tester and asks for approval | Started by the cut, or by hand to update the waiting release |
| [`cut.yml`](./.github/workflows/cut.yml) | Starts `stage.yml` when no release waits and something was merged | On every merge, after each release, and hourly |
| [`publish.yml`](./.github/workflows/publish.yml) | Waits for the owner's approval, then releases that version | After Staging passes, or by hand to go back to an older version |
| [`check.yml`](./.github/workflows/check.yml) | Puts a ready PR on the page of pending work at once | When a PR is ready |
| [`pending.yml`](./.github/workflows/pending.yml) | Updates the [page of pending work](https://github.com/sivaedupuganti/chilling-with-chai/issues?q=is%3Aopen+label%3Apending-work), frees old claims, starts due PR checks, and tells Admin when releases stopped | Every 30 minutes, on changes, and when a release or Staging run fails |
| [`claim.yml`](./.github/workflows/claim.yml) | Handles `/claim` and `/unclaim` comments on issues | On a comment |
| [`credits.yml`](./.github/workflows/credits.yml) | Removes credit lines that tools add to issues, PRs and comments | When one is posted or edited |

See the runs under [Actions](https://github.com/sivaedupuganti/chilling-with-chai/actions).

---

## Owner Admin, Staging & Production

### Single Admin Dashboard (`chillinwithchai.fun/admin`)

Production hosts the single owner-only Admin dashboard (secured via Google Sign-In for `ADMIN_EMAIL`; visiting `/admin` on Staging automatically redirects to `https://chillinwithchai.fun/admin#releases`):

- **📊 Analytics (`/admin#analytics`)**: Players and rooms active now (a player connected and activity in the last 15 minutes), in the last 30 minutes and in the last hour, including rooms that everybody left, with test rooms listed apart; SSE connections, 30-day game activity trends, daily Arcade Hub ranking recalculation, and deployment capacity health. "Replace a silent host after (seconds)" sets how long a room waits for a host who went silent (60 unless changed).
- **🚀 Issues & Releases (`/admin#releases`)**, explained in the [release guide](./docs/RELEASE_PROCESS.md#the-admin-view):
  - **1 · Staging** and **2 · Production**: The PRs that are on Staging but not live yet, with the test result of each issue. The **Staging report** says what the tester tried and saw. A warning appears when Staging shows another version than the one waiting for approval. The state of the release appears once, with **Approve on GitHub** (or what the release is doing now). The PRs queued for the next release are listed below that button, because it is not for them.
  - **New Issues** and **Older Unprioritized Issues**: Label player feedback `P0`, `P1` or `prioritized`, so the teams pick up only owner-approved work. **Reject** closes an issue as "not planned" with a required reason that is posted on GitHub; rejected issues are listed with their reason and can be reopened. Claimed issues and issues with an open PR cannot be rejected.
  - **Work in Progress** and **Done Requests**: Who works on what, with one row per issue. Merged work counts as done only once it is live.

### Staging (`great-minds-staging`)

Staging runs on a dedicated Cloud Run service (`great-minds-staging`, backed by the isolated `gs://great-minds-party-8472-staging-data` bucket) so every release is tried across **every published game** before it can reach Production:

```bash
python3 scripts/validate_gameplay.py --in-process      # Fast zero-socket multiplayer validation (all games)
python3 scripts/validate_gameplay.py --local           # Full HTTP+SSE validation on ephemeral local server
export CWC_TEAM=your-github-login CWC_TEAM_NAME=Clove  # your account, and the team name to show
python3 scripts/release_pipeline.py plan-fixes         # Issues this team may pick up
python3 scripts/release_pipeline.py claim --issues 16  # Claim before starting work
```

### Zero-Downtime Blue/Green Production Rollout (`great-minds`)

Production runs on Google Cloud Run (`great-minds` in `us-central1`) with a persistent GCS bucket mounted at `/data` (`ARCADE_DATA_DIR`). Active rooms persist atomically to `/data/rooms/<CODE>.json`, and `SIGTERM` triggers a graceful flush + silent SSE reconnect so live games continue seamlessly across revision cutovers.

The Publish workflow runs [`scripts/deploy_blue_green.sh`](./scripts/deploy_blue_green.sh). The only deploy command to run by hand is the emergency rollback:

```bash
./scripts/deploy_blue_green.sh --rollback        # ~2-second rollback to the previous version (Blue)
```

Check live service health and active room counts anytime:

```bash
curl -s https://chillinwithchai.fun/api/health | python3 -m json.tool
```

---

## Help Me Improve (GitHub Issues Feedback)

Players can open the **Help Me Improve** drawer from the top bar without leaving their room or interrupting live SSE game updates:

- **Duplicate detection**: Matches paraphrased asks deterministically (with optional Gemini semantic matching). The player chooses between upvoting the open issue, which keeps their words as a comment, and sending a new one.
- **Privacy-first context chips**: Players choose exactly which context fields to attach; deselected fields are omitted and tokens/secrets are scrubbed before posting.
- **Kid-safe & anti-spam guards**: Validates submissions and falls back gracefully with a pre-filled GitHub New Issue link when `GITHUB_TOKEN` is unset.

---

## Project Layout

```text
├── server/
│   ├── app.py                  # ArcadeHTTPServer, REST API, /api/health, Admin/Releases API, SSE & SIGTERM drain
│   ├── auth.py                 # Owner-only Google Sign-In verification & signed HttpOnly admin sessions
│   ├── game_logic.py           # Multi-template room state machine & viewer-scoped serialization
│   ├── identity.py             # Keeps each browser's key private; rooms show players under a public id
│   ├── spell_fix.py            # Think Alike offline spell-check, US/UK & OOV typo grouping engine
│   ├── room_persistence.py     # Per-room atomic JSON snapshots (/data/rooms/<CODE>.json) for handoff
│   ├── store.py                # Atomic JSON persistence, analytics, daily ranking & seeding
│   ├── github_feedback.py      # Direct GitHub Issues feedback, PR listing, issue priority labels & upvoting
│   ├── staging_evidence.py     # Per-SHA Staging evidence storage (<ARCADE_DATA_DIR>/staging-evidence) & admin HTML viewer
│   ├── live_validator.py       # Optional Gemini live fact-checker with caching & offline fallback
│   ├── security.py             # Shared-Wi-Fi rate limiter, abuse guard, kid-safe filter & origin checks
│   ├── prompts.py              # 267 Think Alike cue cards
│   ├── trivia_bank.py          # 555 kid-safe Trivia Showdown questions
│   ├── flag_bank.py            # 155 world country flags for Flag Quest
│   ├── melody_bank.py          # 74 verified Hollywood, Bollywood & Telugu movie song clips
│   ├── starshot_bank*.py       # 225 Shooting Stars prompts across core + packs 1–4
│   ├── daily.py                # Today's Shooting Stars at /daily: three prompts a day to play alone
│   ├── english_words.py        # 1,015 English Code Rush words & 48 clue themes
│   ├── telugu_words.py         # 808 Telugu Code Rush words (English + Telugu script)
│   └── telugu_clues.py         # 72 curated Telugu clue themes for Spymaster hints
├── public/
│   ├── index.html              # SPA shell, How to Play & Rename modals
│   ├── app.js                  # Starts the page: URL router, which screen to show (loaded last)
│   ├── core.js, connection.js  # Shared state and API calls; live room updates & silent SSE reconnect
│   ├── hub.js, room.js, …      # One script per game or feature, listed in docs/DESIGN.md
│   ├── admin.js                # Unified Production Admin dashboard (Analytics, Releases & Issue Triage)
│   ├── styles.css              # Light & dark themes and shared layout; games and features have their own .css
│   ├── starshot.js             # Shooting Stars space-launch visuals & UI
│   ├── daily.js, daily.css     # The /daily page (reuses starshot.js/starshot.css; not loaded by index.html)
│   ├── bubble-hop.js           # 60fps HTML5 Canvas Bubble Hop game
│   ├── feedback.js             # Non-intrusive Help Me Improve drawer
│   ├── audio.js                # Web Audio API synthesized sound effects
│   └── qr.js                   # Offline QR code generator
├── scripts/
│   ├── deploy_blue_green.sh    # Blue/Green deploy step with automatic rollback, used by publish.yml
│   ├── deploy_staging.sh       # Staging deploy step, used by stage.yml
│   ├── check_saved_data.py     # Tests that the live version can read what this one saves, used by tests.yml
│   ├── release_pipeline.py     # Issue claims and PRs for the teams (plan-fixes, claim, open-pr)
│   ├── release_support.py      # GitHub access and issue claims for release_pipeline.py
│   ├── request_approval.sh     # Checks a version and asks the owner to approve it, used by publish.yml
│   ├── release_changes.py      # Names the issues and PRs in a version with their test results, for the approval request
│   ├── stage_evidence.mjs      # Automated Playwright before/after & 40-player Staging evidence capture (stage-evidence.yml)
│   ├── live_check/             # In-repo Playwright live-site checker (check.js + lockfile, run by live-check.yml)
│   ├── validate_gameplay.py    # All-games multiplayer HTTP+SSE validation suite (auto-discovers published games)
│   └── workflows/              # Agent workflow scripts (fix_and_stage)
├── .agents/                    # Checked-in workspace skills & specialist agents for triage, review, and QA
├── .github/                    # Workflows (tests, Staging, Stage Evidence, Publish, Live Site Check, claims) & PR template
├── tests/                      # Standard-library unittest suite (game logic, privacy, security, Blue/Green, pipeline)
├── docs/
│   ├── DESIGN.md               # Live system design, privacy invariants & New Game Blueprint
│   ├── RELEASE_PROCESS.md      # End-to-end flow from issue to live site, rules, and rollback guide
│   ├── JOIN_WITH_AGENTS.md     # Fork & team setup + prompts for contributors using coding agents
│   ├── OPERATIONS_HANDOFF.md   # Two-account model, GCP Workload Identity, STAGING_EVIDENCE_KEY & approvers
│   └── specs/                  # Design & security architecture specifications
├── CONTRIBUTING.md             # Contributor setup, branching, local checks & PR flow
├── AGENTS.md                   # Always-on rules shared by human and AI contributors
├── Dockerfile                  # Zero-dependency python:3.12-slim container
└── .env.example                # Configuration reference
```

---

## How to Contribute & Local Checks

Contributions are welcome — with or without a coding agent:
- **Start here:** [`CONTRIBUTING.md`](./CONTRIBUTING.md) (5 ways to help, fork setup, branching, and New Game Blueprint)
- **Find open work:** [Pending Work board](https://github.com/sivaedupuganti/chilling-with-chai/issues?q=is%3Aopen+label%3Apending-work)
- **Using a coding agent?** [`docs/JOIN_WITH_AGENTS.md`](./docs/JOIN_WITH_AGENTS.md)
- **How changes reach Production:** [`docs/RELEASE_PROCESS.md`](./docs/RELEASE_PROCESS.md) · [`docs/OPERATIONS_HANDOFF.md`](./docs/OPERATIONS_HANDOFF.md)

Before opening a PR, run the three checks enforced by `tests.yml`:

```bash
python3 -m unittest discover -s tests -q
python3 scripts/validate_gameplay.py --in-process
python3 scripts/check_saved_data.py
```
