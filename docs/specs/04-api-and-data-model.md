# 04 — API & Data Model Specification

## 1. HTTP & SSE API Surface

All JSON responses include `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Cache-Control: no-store`. Maximum POST JSON payload size is `512 KB`.
Authenticated endpoints read `Authorization: Bearer <session_token>`.

### 1.1 Public & Arcade Endpoints

| Method | Path | Auth | Rate Limit | Description |
| --- | --- | --- | --- | --- |
| `GET` | `/api/server-info` | Public | — | Returns `{ baseUrl, lanIp, port }` for QR codes and invite links |
| `GET` | `/api/arcade/games` | Public | — | Returns `{ games: [...], themes }` for published games sorted by `(featured desc, plays desc, title asc)` |
| `GET` | `/api/arcade/game?id=<id>` | Public | — | Returns `{ game: liveConfig, version }` |
| `GET` | `/api/arcade/custom-html?id=<id>&mode=live\|draft` | Public | — | Serves sandboxed `text/html` bundle with strict CSP; injects runtime error reporter when `mode=draft` |
| `GET` | `/api/events?room=<CODE>&clientId=<ID>` | Public | — | Server-Sent Events stream pushing viewer-scoped room `state` snapshots + a `ping` message after 5s without one |
| `POST` | `/api/action` | Public (optional Bearer for `previewDraft`) | 120 req / 60s per IP | Executes a real-time room action (see Section 2) |
| `POST` | `/api/feature-request` | Public (optional Bearer) | 10 req / 60s per user/IP | Submits a kid-safe feature request `{ title, details, category?, contact?, gameId?, gameTitle? }` |

### 1.2 Authentication Endpoints

| Method | Path | Auth | Rate Limit | Description |
| --- | --- | --- | --- | --- |
| `GET` | `/api/auth/config` | Public | — | Returns `{ googleEnabled, googleClientId, inviteOnly: true }` |
| `GET` | `/api/auth/me` | Optional Bearer | — | Returns `{ user: User \| null }` |
| `POST` | `/api/auth/google` | Public | 15 req / 60s per IP | Verifies Google ID token `{ idToken, inviteCode? }` → `{ token, user }` |
| `POST` | `/api/auth/claim-invite` | Public | 10 req / 60s per IP | Claims single-use invite or admin bootstrap code `{ code, name?, email? }` → `{ token, user }` |

### 1.3 Creator Studio Endpoints (`/api/studio/*` — Require Valid Creator Session)

| Method | Path | Role Required | Rate Limit | Description |
| --- | --- | --- | --- | --- |
| `GET` | `/api/studio/agent-status` | Public | — | Returns `{ aiEnabled, model, designModel, codeModel }` |
| `GET` | `/api/studio/games` | Author+ | — | Lists games editable by the user (all games for Admin), each with computed `stage` and `description` |
| `GET` | `/api/studio/feature-requests` | Author+ | — | Lists feature requests (own for Author; all for Editor/Admin) |
| `GET` | `/api/studio/itunes-search?q=<query>` | Author+ | 30 req / 60s per user | Searches Apple iTunes API for kid-safe 30s song preview URLs |
| `POST` | `/api/studio/feature-request/status` | Editor/Admin | — | Updates feature request status (`open` \| `planned` \| `done` \| `dismissed`) |
| `POST` | `/api/studio/chat` | Author+ | 20 req / 60s per user | Multi-turn Design Agent conversation `{ messages, template?, currentDraft? }` |
| `POST` | `/api/studio/save-draft` | Author+ | — | Creates a new game record from a drafted config `{ config, publishNow? }` |
| `POST` | `/api/studio/create` | Author+ | — | Creates from `{ importGame, publishNow? }` or one-shot `{ instruction, template? }` |
| `POST` | `/api/studio/update-draft` | Game Editor / Admin | — | Saves manual form edits `{ gameId, config, note? }`, bumps `descVersion` |
| `POST` | `/api/studio/edit` | Game Editor / Admin | 20 req / 60s per user | Directly applies a text/voice edit instruction `{ gameId, instruction }` |
| `POST` | `/api/studio/propose-edit` | Game Editor / Admin | 25 req / 60s per user | Non-destructively previews `{ reply, proposedConfig, proposedDescription, diff, hasChanges }` |
| `POST` | `/api/studio/confirm-spec` | Game Editor / Admin | — | Commits a confirmed proposed config `{ gameId, config, note? }`, bumps `descVersion` |
| `POST` | `/api/studio/generate-questions` | Game Editor / Admin | 25 req / 60s per user | Generates 1–20 kid-safe sample items `{ gameId, theme, questionType?, count?, feedback? }` |
| `POST` | `/api/studio/save-repository-plan` | Game Editor / Admin | — | Saves a pending `repositoryPlan` on draft and bumps `descVersion` |
| `POST` | `/api/studio/add-questions` | Game Editor / Admin | — | Appends approved kid-safe items directly to draft content and bumps `descVersion` |
| `POST` | `/api/studio/build` | Game Editor / Admin | 10 req / 60s per user | Builds draft into Staging (`{ gameId, mode?, force?, async? }`). Returns `202` when `async: true` |
| `POST` | `/api/studio/fix-build` | Game Editor / Admin | 10 req / 60s per user | Async background bug-fix patch `{ gameId, errorMessage?, note? }` on `custom-code` draft (`202`) |
| `POST` | `/api/studio/cancel-build` | Game Editor / Admin | — | Resets an in-progress/stalled build back to `idle` |
| `POST` | `/api/studio/verify` | Game Editor / Admin | — | Runs `verify_game_end_to_end` on current draft without modifying state |
| `POST` | `/api/studio/mark-tested` | Game Editor / Admin | — | Sets `stagingTested = true` after creator validates Staging |
| `POST` | `/api/studio/submit-review` | Game Editor / Admin | — | Sets `reviewStatus = "pending_review"` (requires built + `stagingTested`) |
| `POST` | `/api/studio/request-changes` | Editor/Admin | — | Sends submission back with `reviewNote` (`reviewStatus = "changes_requested"`) |
| `POST` | `/api/studio/publish` | Editor/Admin | — | Promotes Staging `draft` to `live`, snapshots prior live into `history`, increments `version` |
| `POST` | `/api/studio/discard-draft` | Game Editor / Admin | — | Reverts `draft` back to `live` |
| `POST` | `/api/studio/rollback` | Editor/Admin | — | Pops previous snapshot from `history` into `live` and `draft` |
| `POST` | `/api/studio/add-editor` | Game Editor / Admin | — | Adds collaborator email to `game.editors` (and auto-issues an invite if new) |
| `POST` | `/api/studio/set-published` | Editor/Admin | — | Toggles `published` boolean (`{ gameId, published }`) |
| `POST` | `/api/studio/reset-builtin` | Owner / Admin | — | Restores a built-in game to its default multiplayer template |
| `POST` | `/api/studio/delete` | Owner / Admin | — | Permanently removes a game record |

### 1.4 Admin Endpoints (`/api/admin/*` — Require `role == "admin"`)

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/admin/invites` | Returns `{ invites, users }` |
| `POST` | `/api/admin/invites` | Creates 1 generic invite or up to 30 email-bound single-use invites `{ emails, role }` with shareable `link` |
| `POST` | `/api/admin/invites/revoke` | Marks invite `{ code }` as `revoked: true` |

---

## 2. Room Action Catalog (`POST /api/action`)

Every request sends `{ type, clientId, code?, ... }`:

| Action `type` | Payload Fields | Behavior |
| --- | --- | --- |
| `create_room` | `gameId`, `previewDraft?`, `joinAsPlayer?`, `name?` | Creates a 4-char room; increments `plays` for live games; seeds creator + 2 bots if `previewDraft` |
| `join_room` | `code`, `name?`, `asDisplay?` | Joins room as player or non-playing TV display |
| `rejoin` | `code` | Marks player connected and returns latest serialized state (or `session_expired`) |
| `leave_room` | `code` | Removes player and promotes another host if needed |
| `update_settings` | `targetScore?`, `timerSeconds?`, `customPrompts?` | Host updates lobby/room settings |
| `join_as_player` | `name` | Seats an existing display/host client into the player roster |
| `rename_player` | `name` | Updates caller's display name (max 18 chars) |
| `kick_player` | `playerId` | Host removes a player from the room |
| `add_bots` | `count?` | Adds simulated bots (`isPreview` rooms only) |
| `start_game` / `next_round` | — | Starts a round (auto-adds bots if `< 2` players) and triggers bot actions |
| `skip_prompt` | — | Draws a fresh prompt during `writing` and resets timer. Host only; in Mind Dial the clue giver may also use it |
| `submit_answer` | `answer` | Submits/locks answer (or immediately scores + advances in Trivia Lightning mode) |
| `unlock_answer` | — | Unlocks caller's answer during `writing` |
| `submit_vote` | `entryId` | Casts anonymous vote in `prompt-vote` (blocks self-vote) |
| `reveal_now` | — | Host ends `writing` or `voting` early |
| `merge_groups` | `sourceGroupId`, `targetGroupId` | Host merges two `blank-slate` groups on Reveal |
| `split_player` | `groupId`, `playerId` | Host splits a player out of a `blank-slate` group on Reveal |
| `lock_scores` | — | Applies round points and transitions to `scored` or `finished` |
| `reset_game` | — | Returns room to `lobby`, resets scores (keeps remaining deck so Play Again avoids repeats) |
| `end_game` | — | Host ends a game partway from the room menu: back to `lobby` with scores cleared, not counted as a replay |
| `host_alive` | — | Sent by the host's page, and by a player shown as away, so that a former host is shown as connected again |
| `bubble_pop` | `bonus?` | Records popped word, awards `(10 + bonus) * streakMult`, checks 25-word win |
| `bubble_burst` | — | Deducts 1 life, eliminates at 0, checks last-stick-standing win |
| `trivia_set_team` | `playerId?`, `team` | Moves player to `red`/`blue`/`green`/`amber` |
| `trivia_set_scribe` | `playerId?` | Assigns single Scribe for a Trivia team |
| `trivia_randomize_teams` | — | Host randomly balances players across configured teams |
| `cn_set_role` | `playerId?`, `team`, `cnRole` | Assigns Codenames team (`red`/`blue`) and role (`spymaster`/`operative`). Players set their own in the lobby; during a game only the Host may change roles |
| `cn_randomize_teams` | — | Host shuffles teams and assigns 1 Spymaster per team |
| `cn_give_clue` | `word`, `count` | Active Spymaster submits clue + count (`0..9`) |
| `cn_guess` | `index` | Active Operative (or Host) reveals card `0..24`. Nobody who was a Spymaster in this game |
| `cn_end_turn` | — | Active Operative (or Host) passes remaining guesses |
| `cn_request_hint` | — | Active Spymaster spends 1 of 2 game hints for safe AI/curated theme suggestions |

---

## 3. Persistent Store Schema (`data/arcade.json`)

Writes are serialized under a re-entrant lock (`threading.RLock`) and persisted atomically by writing `arcade.tmp` followed by `os.replace(tmp, path)`. Data directory defaults to `<repo>/data` and can be overridden via `ARCADE_DATA_DIR`.

```json
{
  "version": 1,
  "users": [
    {
      "email": "admin@example.com",
      "name": "Arcade Admin",
      "role": "admin | editor | author",
      "picture": "https://...",
      "createdAt": 1700000000000
    }
  ],
  "invites": [
    {
      "code": "AB12CD34",
      "email": "creator@example.com",
      "role": "author | editor | admin",
      "createdBy": "admin@example.com",
      "createdAt": 1700000000000,
      "usedBy": null,
      "usedAt": null,
      "revoked": false
    }
  ],
  "games": [
    {
      "id": "my-game-slug",
      "slug": "my-game-slug",
      "ownerEmail": "creator@example.com",
      "editors": ["creator@example.com"],
      "published": true,
      "featured": false,
      "version": 2,
      "descVersion": 3,
      "builtDescVersion": 3,
      "stagingTested": true,
      "buildStatus": "idle | building | ready | failed",
      "buildStartedAt": 0,
      "buildFinishedAt": 0,
      "buildMessage": "",
      "reviewStatus": "none | pending_review | changes_requested",
      "submittedBy": "",
      "submittedAt": 0,
      "reviewNote": "",
      "lastVerification": {
        "ok": true,
        "passed": 4,
        "total": 4,
        "checks": [{ "name": "...", "ok": true, "detail": "..." }]
      },
      "plays": 42,
      "createdAt": 1700000000000,
      "updatedAt": 1700000000000,
      "live": { "...GameConfig..." },
      "draft": { "...GameConfig..." },
      "history": [
        { "version": 1, "publishedAt": 1700000000000, "config": { "...GameConfig..." } }
      ],
      "changelog": [
        { "at": 1700000000000, "by": "editor@example.com", "note": "Published v2", "version": 2 }
      ]
    }
  ],
  "featureRequests": [
    {
      "id": "fr-1a2b3c4d",
      "title": "Add buzzer mode to Trivia",
      "details": "First player to tap buzzes in...",
      "category": "game-logic | template | ui | other",
      "gameId": "trivia-pulse",
      "gameTitle": "Trivia Pulse",
      "requestedBy": "guest-or-email",
      "status": "open | planned | done | dismissed",
      "createdAt": 1700000000000,
      "updatedAt": 1700000000000
    }
  ]
}
```

### 3.1 `GameConfig` Schema

```json
{
  "id": "slug",
  "slug": "slug",
  "title": "Max 40 chars",
  "tagline": "Max 180 chars",
  "icon": "🎮",
  "template": "blank-slate | prompt-vote | trivia | bubble-pop | codenames | custom-code",
  "buildMode": "template | custom-code",
  "theme": "midnight | coral | purple | forest | ocean",
  "minPlayers": 2,
  "maxPlayers": 16,
  "customFeatures": ["Concise rule or visual twist strings (max 20)"],
  "repositoryPlan": {
    "status": "pending | built",
    "description": "Topic & age range guidance",
    "themes": ["Space", "Animals"],
    "questionType": "Multiple Choice Fun Facts",
    "targetCount": 15,
    "feedback": "",
    "approvedSamples": []
  },
  "settings": {
    "targetScore": 25,
    "timerSeconds": 30,
    "pointsCorrect": 2,
    "bubbleColorMode": "classic | rainbow | neon | pastel | sunset",
    "teamMode": false,
    "teamCount": 2,
    "lightningMode": false,
    "scribeMode": false,
    "alternatingTurns": false,
    "speedBonus": false,
    "streakBonus": false,
    "audioMode": false,
    "audioHostOnly": true
  },
  "content": {
    "prompts": [],
    "questions": [],
    "words": [],
    "gameHtml": "<!DOCTYPE html>..."
  }
}
```
