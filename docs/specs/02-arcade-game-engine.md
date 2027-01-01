# 02 — Arcade & Real-Time Multiplayer Game Engine

## 1. Real-Time Transport & Room Architecture

### 1.1 Protocol
- **Commands**: `POST /api/action` with JSON body `{ type, clientId, code, ... }`.
- **State Push**: `GET /api/events?room=<CODE>&clientId=<ID>` opens a persistent **Server-Sent Events (SSE)** stream (`text/event-stream`).
  - On connect: sends an immediate `state` snapshot tailored to `clientId` and marks the player `connected: true`.
  - Heartbeat: sends a `{"type": "ping"}` message after 5 seconds of silence. A phone that hears nothing for 15 seconds replaces its stream.
  - On disconnect: removes that subscription queue; if no other tab for `clientId` remains connected, marks the player `connected: false`, reassigns `hostId` to another connected client if the host left, and broadcasts updated state.
- **Concurrency**: A single global `threading.RLock` (`state_lock`) protects `rooms` and `subscribers`. Every state mutation runs under `state_lock`, then broadcasts per-viewer serialized payloads to each subscriber's bounded `queue.Queue(maxsize=40)`.

### 1.2 Room Identification & LAN / QR Join
- **Room Codes**: 4 uppercase characters drawn from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (excluding ambiguous `I`, `O`, `0`, `1`). Guaranteed unique among active rooms.
- **LAN IP Discovery (`GET /api/server-info`)**: Uses a UDP socket probe to discover the machine's Wi-Fi/LAN IP when accessed via `localhost` or `127.0.0.1`, returning `{ baseUrl, lanIp, port }`. Behind reverse proxies (e.g., Cloud Run), respects `Host` and `X-Forwarded-Proto`.
- **Offline QR Generator (`public/qr.js`)**: Generates a scannable QR code purely on the client pointing to `<baseUrl>/?room=<CODE>` so living-room TVs never rely on external QR image APIs.

### 1.3 Background Ticker
A daemon thread wakes every `300 ms` to:
1. Check `roundEndsAt` on every active room:
   - If `phase == "writing"` and expired → calls `enter_reveal(room)` and broadcasts `reveal` or `voting_started`.
   - If `phase == "voting"` and expired → calls `finalize_round_scores(room)` and broadcasts `scored` or `game_finished`.
2. Every 10 minutes, evict rooms that have zero connected subscribers and have been idle (`updatedAt`) for more than 6 hours.

### 1.4 Viewer-Scoped Serialization & Privacy Guarantees
`serialize_room_for_client(room, viewer_id)` strictly enforces anti-spoiler privacy on the server (never relying on client CSS hiding):
- **During `writing` phase**: Other players' `answer` strings are scrubbed to `""`. Only `viewer_id` receives their own submitted answer.
- **Trivia during `writing` phase**: `answerIndex`, `songTitle`, and `artistName` are stripped from `currentPrompt`. When `audioHostOnly` is enabled, `audioUrl` is sent **only** to the client where `viewer_id == room["hostId"]`.
- **Prompt & Vote during `voting` phase**: `voteEntries` are shuffled and `playerId` / `votes` counts are scrubbed; only `isMine` is exposed so a player cannot vote for themselves.
- **Codenames during active play**: Unrevealed card `role` values are masked as `"hidden"` for everyone except players with `cnRole == "spymaster"` (or once `phase == "finished"`). Spymaster `hints` and `hintsLeft` are sent exclusively to the active team's Spymaster.

### 1.5 Simulated Playtest Bots (Staging Only)
- When a creator opens a room with `previewDraft: true` (authorized via `can_edit_game`), `room["isPreview"] = True`, the creator is auto-seated, and 2 simulated bots (`Bot Maya`, `Bot Leo`, etc.) are added automatically.
- `add_bots` is restricted strictly to `isPreview` rooms (returns `403` in live rooms).
- `auto_play_bots_for_phase(room)` submits realistic answers/votes for bots during `writing` and `voting` so a creator can test full rounds solo.
- Note: If `start_game` or `next_round` is invoked when fewer than 2 players exist in a room, the server auto-seats bots to bring the count to 2.

### 1.6 Shared Room Phase State Machine

```text
LOBBY ──(start_game)──▶ WRITING ──(all locked / timer / reveal_now)──▶ VOTING* ──▶ REVEAL ──(lock_scores)──▶ SCORED ──(next_round)──▶ WRITING
                           │                                                                                     │
                           └───────────────────(winner reached / bubble-pop / codenames)─────────────────────────┴──▶ FINISHED ──(reset_game)──▶ LOBBY  (end_game: any phase ──▶ LOBBY)
```
*\*`VOTING` is used only by `prompt-vote`. `bubble-pop` and `codenames` transition directly from `WRITING` to `FINISHED`.*

---

## 2. Game Templates (6 Engines)

### 2.1 `blank-slate` (Word Match)
- **Built-in Game**: **Great Minds** (`great-minds`, 267 cue cards in `server/prompts.py`, target 25, timer 45s).
- **Content Format**: Array of cue cards `{ id, blank: "before"|"after", word: "UPPER", text: "____ WORD" | "WORD ____" }`. Hosts can also prepend up to 50 custom prompts in the lobby.
- **Loop**:
  1. Everyone sees the same fill-in-the-blank cue card and secretly submits one word (`max 32 chars`).
  2. Players can unlock & edit their answer until everyone locks in or the timer ends.
  3. On `REVEAL`, answers are normalized (lowercased, punctuation stripped, whitespace collapsed) and grouped.
  4. **Host Merge / Split**: Host can merge two groups (`merge_groups`, e.g., `COLOR` + `COLOUR`) or split a player back out (`split_player`) before locking scores.
- **Scoring (`score_for_group_size`)**:
  - Exact **2-player match ("Great Minds!")**: `+3` points each
  - **3+ player match ("Crowd Think")**: `+1` point each
  - **Unique answer (1 player)**: `0` points
- **Win Condition**: First player to reach `settings.targetScore` (ties share victory).

### 2.2 `prompt-vote` (Prompt & Vote)
- **Built-in Game**: **Quick Bluff** (`quick-bluff`, 12 prompts, 3–14 players, target 10, timer 50s).
- **Content Format**: Array of `{ id, text }`.
- **Loop**:
  1. Everyone secretly submits a funny/creative answer (`max 90 chars`) to the active prompt.
  2. Transition to `VOTING`: submissions are shuffled anonymously; voting timer is `min(30, timerSeconds)`.
  3. Each player votes for one entry; **self-voting is rejected** by the server.
  4. When all connected players vote (or timer expires / host clicks Reveal Now), authors and vote totals are revealed and scored.
- **Scoring**: `+2` points per vote received.
- **Win Condition**: First player to reach `settings.targetScore`.

### 2.3 `trivia` (Multiple-Choice Quiz + Rich Modifiers)
- **Built-in Games**:
  - **Trivia Pulse** (`trivia-pulse`, 105 kid-safe general-knowledge questions in `server/trivia_bank.py`, target 12, timer 25s, `+2` pts).
  - **Flag Quest** (`flag-quest`, 36 world flags with `flagCode` + `flagEmoji`, target 15, timer 20s, `+3` pts).
- **Content Format**: Array of `{ id, text, options: [A, B, C, D], answerIndex: 0..3, flagCode?, flagEmoji?, audioUrl?, songTitle?, artistName?, clipSeconds? }`.
- **Standard Loop**:
  1. Players tap A/B/C/D before timer expires.
  2. `REVEAL` shows which players picked each option and highlights the correct answer.
  3. `lock_scores` awards `+pointsCorrect` (default `+2`) for right answers, `0` for wrong answers.
- **Composable Modifiers (`settings`)**:
  - `teamMode` + `teamCount` (`2`, `3`, or `4` teams: `red`, `blue`, `green`, `amber`): Auto-balances players across teams on join; supports `trivia_set_team` and `trivia_randomize_teams`; displays aggregated `teamScores`.
  - `scribeMode`: Auto-ensures exactly 1 `scribe` per non-empty team (`trivia_set_scribe`). Only the team's Scribe can submit answers.
  - `alternatingTurns`: Teams take turns (`activeTurnTeam` rotates round by round); only the active team can answer.
  - `lightningMode` (Rapid-Fire Team Turns): Enables team turns where each submitted answer is scored **immediately** without stopping the clock, logs the result into `lightningLog` (last 6 items), updates `lightningTurnStats`, and draws the next question until the turn timer expires. Transitions straight to `SCORED` or `FINISHED` when a team total reaches `targetScore`.
  - `speedBonus`: Adds `+1` bonus point when a correct answer is submitted with at least 50% of `timerSeconds` remaining.
  - `streakBonus`: Adds `+1` bonus point on `3+` consecutive correct answers.
  - `audioMode` + `audioHostOnly`: Plays verified 30-second iTunes song preview clips (`https://audio-ssl.itunes.apple.com/...`, clamped to `clipSeconds` 5–30s) on the **Host screen only** while phones show the answer buttons without leaking song titles.

### 2.4 `bubble-pop` (Real-Time Stick-Figure Typing Survival)
- **Built-in Game**: **Bubble Hop** (`bubble-hop`, 60 easy/medium/hard words, 1–12 players, target 25 words, base timer 8s).
- **Dual Play Modes**:
  - **Solo Canvas Mode** (`/game/bubble-hop`, `public/bubble-hop.js`): Smooth 60fps HTML5 Canvas animation of a stick figure hopping across inflating soap bubbles, tracking local best score in `localStorage`.
  - **Multiplayer Room Mode**: Synchronized lobby and live race where each player has independent `wordIdx`, `lives` (starts at `3`), `popped`, `streak`, `maxStreak`, and `score`.
- **Mechanics & Scaling**:
  - Bubble inflation duration scales with progress and word length: `max(3.4, baseTimer - min(4.2, (popped // 3) * 0.55)) + len(word) * 0.22`.
  - `bubble_pop`: Increments `popped` and `streak`. Awards `(10 + clamp(bonus, 0..5)) * (2 if streak >= 5 else 1)` points.
  - `bubble_burst`: Costs 1 life, resets streak to 0; at 0 lives marks `eliminated: true`.
  - Supports visual `bubbleColorMode`: `classic`, `rainbow`, `neon`, `pastel`, `sunset`.
- **Win Condition**: First player to pop `targetScore` words (default `25`), OR last stick figure standing when `>= 2` players start.

### 2.5 `codenames` (Two-Team Word Deduction)
- **Built-in Game**: **తెలుగు Codenames** (`telugu-codenames`, 808 Telugu words written in English transliteration + Telugu script in `server/telugu_words.py`, plus 55 curated semantic hint themes in `server/telugu_clues.py`, 2–16 players).
- **Board Setup (`init_codenames_board`)**:
  - 5×5 grid of 25 unique cards. Avoids repeating any word from the immediately preceding board when deck size `>= 50`.
  - Random starting team (`red` or `blue`) gets **9** agents; other team gets **8**; **7** neutral bystanders; **1** assassin.
- **Roles & Lobby**:
  - Players choose or are shuffled into `red` / `blue` teams and `spymaster` / `operative` roles (`cn_set_role`, `cn_randomize_teams`).
  - Enforces at most one Spymaster per team in live rooms.
  - During a game only the Host may change roles or shuffle. Whoever was a Spymaster in that game may not guess in it, also after a role change or after leaving and joining again.
- **Turn Loop**:
  1. **`clue` phase**: Active team's Spymaster gives a one-word clue + count (`0..9`, where `0` = unlimited/`99` guesses; otherwise `guessesLeft = count + 1`).
  2. **Spymaster Safe Hint Helper (`cn_request_hint`)**: Each team gets **2 hints per game**. `codenames_spymaster_hints()` searches `CLUE_THEMES` for clues linking `>= 2` unrevealed own words while **strictly excluding** any theme overlapping an unrevealed assassin card, ranking zero-conflict clues first.
  3. **`guess` phase**: Active team's Operatives (or Host on a shared living-room screen) tap unrevealed cards (`cn_guess`) or pass (`cn_end_turn`):
     - Own color: decrements remaining count and `guessesLeft`; turn switches when `guessesLeft == 0`, or wins immediately when remaining hits `0`.
     - Neutral or opponent color: immediately ends turn (and if opponent's last card was revealed, opponent wins).
     - Assassin: immediately ends the game (`winReason: "assassin"`), revealing the entire board and declaring the opposing team winner.

### 2.6 `custom-code` (AI-Built Sandboxed HTML5 Games)
- Stores a single self-contained HTML5 document (`content.gameHtml`) with inline `<style>` and `<script>`.
- Served via `GET /api/arcade/custom-html?id=<id>&mode=live|draft` inside a sandboxed `<iframe>` with strict CSP (`default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data: https:; connect-src 'none';`).
- In `draft` (Staging) mode, the server injects a lightweight error-reporting shim into `<head>` that posts `chai-runtime-error` events via `window.parent.postMessage` so the Creator Studio can capture crashes and trigger one-click AI bug fixing.

---

## 3. Built-In Arcade Catalog (Seeded on First Boot)

| ID | Title | Template | Theme | Players | Default Settings | Seeded Items |
| --- | --- | --- | --- | --- | --- | --- |
| `telugu-codenames` | తెలుగు Codenames | `codenames` | `coral` | 2–16 | target 25, timer off | 808 words |
| `flag-quest` | Flag Quest | `trivia` | `ocean` | 1–20 | target 15, 20s, +3/right | 36 flags |
| `bubble-hop` | Bubble Hop | `bubble-pop` | `ocean` | 1–12 | target 25, 8s base | 60 words |
| `great-minds` | Great Minds | `blank-slate` | `midnight` | 2–16 | target 25, 45s | 267 cue cards |
| `quick-bluff` | Quick Bluff | `prompt-vote` | `purple` | 3–14 | target 10, 50s | 12 prompts |
| `trivia-pulse` | Trivia Pulse | `trivia` | `forest` | 2–20 | target 12, 25s, +2/right | 105 questions |
