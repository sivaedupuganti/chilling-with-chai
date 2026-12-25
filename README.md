# Chilling with Chai ☕🎮

A zero-dependency, real-time multiplayer **Community Party Game Arcade** built for **TV browsers**, **iPads**, **laptops**, and **phones**.

Play live at **[chillinwithchai.fun](https://chillinwithchai.fun)**.

- **Zero backend dependencies**: Pure Python 3 standard library (`ThreadingHTTPServer` + Server-Sent Events + atomic JSON persistence).
- **Zero frontend build step**: Vanilla HTML, CSS, and JavaScript with an offline QR code generator, synthesized Web Audio SFX, and HTML5 Canvas gameplay.
- **No player accounts required**: Open a game on the TV or laptop, scan the QR code (or type the 4-letter room code) on any phone, and play instantly.
- **Built for big living-room parties**: Supports up to **40 players per game** (hard cap **50**) on the same shared Wi-Fi network without throttling or room caps.
- **Auto spell-check built in**: Both **Great Minds** and **Shooting Stars** automatically fix typos and match spelling variants while protecting distinct valid words.
- **Zero-downtime Blue/Green deployments**: Cloud Run staging, automated smoke tests, per-room snapshot handoff, silent SSE reconnects, and ~2-second rollback keep active games alive across updates.
- **Built-in player feedback**: Tap **Help improve** in the top bar anytime mid-game to suggest features or report bugs straight to GitHub Issues — similar asks auto-upvote without interrupting your round.

---

## Built-In Arcade Games

All built-in games support **up to 40 simultaneous players** and are ranked daily on the Arcade Hub based on live room activity:

| Game | Template | Players | Highlights |
| --- | --- | :---: | --- |
| **🌠 Shooting Stars** | `starshot` | 2–40 | Niche space-launch trivia with **225 prompts** across 7 altitude tiers (`+10` to `+100 pts` / `1,000 km`), auto spell-check, and optional live Gemini fact-checking |
| **🕵️ English Codenames** | `codenames` | 2–40 | Classic 5×5 two-team word association (**1,015 words**, **48 clue themes**) with separate Spymaster color key & Operatives board |
| **🕵️ తెలుగు Codenames** | `codenames` | 2–40 | 5×5 Telugu-in-English Codenames (**808 words**, **72 clue themes**) with private Spymaster color key & safe team hints |
| **🧠 Great Minds** | `blank-slate` | 2–40 | Fill-in-the-blank word matching (`+3` exact pair, `+1` crowd match) with **267 cue cards**, **automatic spell-fixing & variant matching**, and host merge/split controls |
| **🏁 Flag Quest** | `trivia` | 1–40 | 36 world flags — `+3` per right answer, `0` for wrong (lose nothing) |
| **🫧 Bubble Hop** | `bubble-pop` | 1–40 | Stick-figure bubble-typing survival (solo HTML5 Canvas or live multiplayer race) |
| **🎭 Quick Bluff** | `prompt-vote` | 3–40 | Secretly write the funniest answer, then vote anonymously (`+2` per vote) |
| **🎯 Trivia Pulse** | `trivia` | 2–40 | **105 kid-safe** 4-choice trivia questions (`+2` per right answer) with optional Teams, Lightning Rounds, Scribes, Speed/Streak bonuses & Host-only Song Clips |

> On container startup, `server/store.py` automatically seeds newly added built-in games, syncs upgraded decks, and upgrades built-in player caps into the persistent `arcade.json` store without overwriting existing user data.

### Great Minds Auto Spell-Check

Great Minds (`server/spell_fix.py`) automatically cleans up spelling during Reveal so typos never cost a pair match:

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
| `GITHUB_REPO` | `sivaedupuganti/chilling-with-chai` | Target GitHub repo for player feedback & bug reports |
| `GITHUB_TOKEN` | *(unset)* | Fine-grained PAT (`Issues: Read and write`) for live issue creation & upvoting |
| `GEMINI_API_KEY` | *(unset)* | Optional Gemini API key for Shooting Stars live fact-checking & semantic issue matching |
| `GEMINI_VALIDATOR_MODEL` | `gemini-3.5-flash-lite` | Optional Gemini model override |
| `DEFAULT_MAX_PLAYERS` | `40` | Default per-room player limit |
| `MAX_PLAYERS_PER_ROOM` | `50` | Hard ceiling for players in a single room |
| `MAX_ROOMS` | `2000` | Max concurrent rooms in memory |
| `MAX_SSE_PER_ROOM` | `120` | Max concurrent SSE streams per room |
| `MAX_SSE_PER_IP` | `200` | Max concurrent SSE streams per shared Wi-Fi NAT IP |
| `MAX_SSE_GLOBAL` | `3000` | Global SSE connection ceiling |

---

## Zero-Downtime Blue/Green Deployment (Cloud Run)

Production runs on Google Cloud Run (`great-minds` in `us-central1`) with a persistent GCS bucket mounted at `/data` (`ARCADE_DATA_DIR`). Active rooms persist atomically to `/data/rooms/<CODE>.json`, and `SIGTERM` triggers a graceful flush + silent SSE reconnect so live games continue seamlessly across revision cutovers.

Use [`scripts/deploy_blue_green.sh`](./scripts/deploy_blue_green.sh):

```bash
./scripts/deploy_blue_green.sh              # Run tests, tag Blue, stage & smoke-test Green, hand off & switch 100%
./scripts/deploy_blue_green.sh --wait       # Wait until activeRooms == 0 (between games) before flipping traffic
./scripts/deploy_blue_green.sh --stage-only # Deploy & verify Green preview URL with 0% live traffic
./scripts/deploy_blue_green.sh --promote    # Promote an already-staged Green revision to 100%
./scripts/deploy_blue_green.sh --rollback   # Instant ~2-second rollback to Blue
```

Check live service health and active room counts anytime:

```bash
curl -s https://chillinwithchai.fun/api/health | python3 -m json.tool
```

---

## Help Me Improve (GitHub Issues Feedback)

Players can open the **Help Me Improve** drawer from the top bar without leaving their room or interrupting live SSE game updates:

- **Duplicate detection & auto-upvote**: Matches paraphrased asks deterministically (with optional Gemini semantic matching) and upvotes existing open issues automatically.
- **Privacy-first context chips**: Players choose exactly which context fields to attach; deselected fields are omitted and tokens/secrets are scrubbed before posting.
- **Kid-safe & anti-spam guards**: Validates submissions and falls back gracefully with a pre-filled GitHub New Issue link when `GITHUB_TOKEN` is unset.

---

## Project Layout

```text
├── server/
│   ├── app.py                  # ArcadeHTTPServer, REST API, /api/health, SSE stream & SIGTERM drain
│   ├── game_logic.py           # Multi-template room state machine & viewer-scoped serialization
│   ├── spell_fix.py            # Great Minds offline spell-check, US/UK & OOV typo grouping engine
│   ├── room_persistence.py     # Per-room atomic JSON snapshots (/data/rooms/<CODE>.json) for handoff
│   ├── store.py                # Atomic JSON persistence, built-in catalog, daily ranking & seeding
│   ├── github_feedback.py      # Direct GitHub Issues feedback, similarity matcher & auto-upvoting
│   ├── live_validator.py       # Optional Gemini live fact-checker with caching & offline fallback
│   ├── security.py             # Shared-Wi-Fi rate limiter, abuse guard, kid-safe filter & origin checks
│   ├── prompts.py              # 267 Great Minds cue cards
│   ├── trivia_bank.py          # 105 kid-safe Trivia Pulse questions
│   ├── starshot_bank*.py       # 225 Shooting Stars prompts across core + packs 1–4
│   ├── english_words.py        # 1,015 English Codenames words & 48 clue themes
│   ├── telugu_words.py         # 808 Telugu Codenames words (English + Telugu script)
│   └── telugu_clues.py         # 72 curated Telugu clue themes for Spymaster hints
├── public/
│   ├── index.html              # SPA shell, How to Play & Rename modals
│   ├── app.js                  # Arcade Hub, multiplayer views, silent SSE reconnect & URL router
│   ├── styles.css              # Modern Minimal Light Theme & responsive TV/mobile layout
│   ├── starshot.js             # Shooting Stars space-launch visuals & UI
│   ├── bubble-hop.js           # 60fps HTML5 Canvas Bubble Hop game
│   ├── feedback.js             # Non-intrusive Help Me Improve drawer
│   ├── audio.js                # Web Audio API synthesized sound effects
│   └── qr.js                   # Offline QR code generator
├── scripts/
│   └── deploy_blue_green.sh    # Zero-downtime Cloud Run Blue/Green deploy, smoke-test & rollback script
├── tests/                      # Standard-library unittest suite (66 tests)
├── docs/specs/                 # Design & architecture specifications (historical reference)
├── Dockerfile                  # Zero-dependency python:3.12-slim container
└── .env.example                # Configuration reference
```

---

## Tests

Run the full standard-library test suite (66 tests covering game logic, spell-fixing, Codenames, Shooting Stars, feedback, security/shared-Wi-Fi limits, and Blue/Green handoff):

```bash
python3 -m unittest discover -s tests -v
```
