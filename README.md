# Chilling with Chai ☕🎮

A zero-dependency, real-time multiplayer **Community Party Game Arcade** and AI-assisted **Creator Studio** built for **TV browsers**, **iPads**, **laptops**, and **phones**.

- **Zero backend dependencies**: Pure Python 3 standard library (`ThreadingHTTPServer` + Server-Sent Events + atomic JSON persistence).
- **Zero frontend build step**: Vanilla HTML, CSS, and JavaScript with an offline QR code generator, synthesized Web Audio SFX, and HTML5 Canvas gameplay.
- **No player accounts required**: Open a game on the TV or laptop, scan the QR code (or type the 4-letter room code) on any phone, and play instantly.
- **Invite-only Creator Studio**: Design new kid-friendly games via conversational chat, iterate on content repositories, build into Staging (native multiplayer templates or sandboxed AI-coded HTML5 games), playtest solo with bots, and review/publish live with version history and rollback.

---

## Quick Start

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
  -e ADMIN_EMAIL="you@example.com" \
  -e ADMIN_INVITE_CODE="MYSECRET1" \
  -e ARCADE_SESSION_SECRET="replace-with-random-hex" \
  chilling-with-chai
```

See [`.env.example`](./.env.example) for all optional environment variables (including `GOOGLE_CLIENT_ID` and `GEMINI_API_KEY` for live AI Design & Coding Agents).

---

## Built-In Arcade Games

| Game | Template | Players | Summary |
| --- | --- | --- | --- |
| **🕵️ తెలుగు Codenames** | `codenames` | 2–16 | 5×5 Telugu-in-English Codenames (808 words) with private Spymaster color key & 2 safe hints per team |
| **🏁 Flag Quest** | `trivia` | 1–20 | 36 world flags — `+3` per right answer, `0` for wrong |
| **🫧 Bubble Hop** | `bubble-pop` | 1–12 | Stick-figure bubble-typing survival (solo Canvas or live multiplayer race) |
| **🧠 Great Minds** | `blank-slate` | 2–16 | Fill-in-the-blank word matching (`+3` exact pair, `+1` crowd match) with 267 cue cards & host merge/split |
| **🎭 Quick Bluff** | `prompt-vote` | 3–14 | Secretly write the funniest answer, then vote anonymously (`+2` per vote) |
| **🎯 Trivia Pulse** | `trivia` | 2–20 | 105 kid-safe 4-choice trivia questions with optional Teams, Lightning Rounds, Scribes, Speed/Streak bonuses & Host-only Song Clips |

---

## Creator Studio Experience

Invited creators sign in via single-use invite links or Google Sign-In and follow a clean 4-stage workflow:

1. **Describe**: Chat with the Design Agent to shape rules, scoring, theme, and content repository plans — previewing diffs side-by-side before confirming.
2. **Build**: Generate into **Staging** (using native multiplayer templates or a self-contained, CSP-sandboxed AI HTML5 bundle) with automated end-to-end verification.
3. **Test in Staging**: Playtest solo with auto-seated simulated bots (or inside the Staging iframe with automatic JS error capture and one-click AI bug fixing).
4. **Publish Live**: Authors **Submit for Review**; Editors & Admins test, request changes, or **Publish Live** with 10-version rollback history.

---

## Project Specifications

Want to understand or rebuild the exact same arcade and authoring experience from scratch? Start with the full specification suite in [`docs/specs/`](./docs/specs/README.md):

1. [Product Overview, Personas & Design System](./docs/specs/01-product-overview.md)
2. [Arcade & Real-Time Multiplayer Game Engine](./docs/specs/02-arcade-game-engine.md)
3. [Creator Studio & Authoring Experience](./docs/specs/03-creator-studio-authoring.md)
4. [API & Data Model Specification](./docs/specs/04-api-and-data-model.md)
5. [Security, Auth, Deployment & Verification](./docs/specs/05-security-auth-deployment.md)

---

## Project Layout

```text
├── server/
│   ├── app.py            # ThreadingHTTPServer, REST API, SSE stream, background ticker
│   ├── game_logic.py     # Multi-template room state machine & viewer-scoped serialization
│   ├── builder.py        # Design Agent, Repository generator, Coding Agent, E2E verifier
│   ├── store.py          # Atomic JSON persistence, built-in catalog, versioning & invites
│   ├── auth.py           # Google Sign-In, single-use invites, HMAC-SHA256 session tokens
│   ├── security.py       # Rate limiter, prompt-injection guard, kid-safe filter, HTML validator
│   ├── prompts.py        # 267 Blank Slate cue cards
│   ├── trivia_bank.py    # 105 kid-safe Trivia Pulse questions
│   ├── telugu_words.py   # 808 Telugu Codenames words (English + Telugu script)
│   └── telugu_clues.py   # 55 curated semantic clue themes for Spymaster hints
├── public/
│   ├── index.html        # SPA shell & modals
│   ├── app.js            # Arcade Hub, Multiplayer views, Creator Studio & URL router
│   ├── styles.css        # Modern Minimal Light Theme & responsive TV/mobile layout
│   ├── bubble-hop.js     # 60fps HTML5 Canvas Bubble Hop game
│   ├── audio.js          # Web Audio API synthesized sound effects
│   └── qr.js             # Offline QR code generator
├── tests/                # Standard-library unittest suite
├── docs/specs/           # Complete rebuild specifications
├── Dockerfile            # Zero-dependency python:3.12-slim container
└── .env.example          # Configuration reference
```

---

## Tests

```bash
python3 -m unittest discover -s tests -v
```
