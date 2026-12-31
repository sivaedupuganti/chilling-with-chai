# 01 — Product Overview, Personas & Design System

## 1. Product Vision

**Chilling with Chai** is a living-room and community party-game arcade paired with an invite-only **Creator Studio**.

- **For Players**: Zero-friction multiplayer party games designed for **TV browsers**, **iPads**, **laptops**, and **phones**. Players never create an account — a host opens a game on a shared screen (or device), everyone scans an offline-generated QR code or types a 4-character room code, and gameplay synchronizes in real time over Server-Sent Events (SSE).
- **For Creators (Authors & Editors)**: A guided, conversational **Creator Studio** where invited creators describe a game idea in plain English (via text or voice), preview a living structured blueprint, plan and iterate on a kid-safe content repository, build into an isolated **Staging** environment (either on a native multiplayer template or as a self-contained AI-coded HTML5 game), playtest solo with simulated bots, and submit for Editor review before publishing live to the arcade.

## 2. Core Design Principles

1. **Zero Backend Dependencies**: Runs on Python 3 standard library only (`http.server`, `threading`, `json`, `urllib`, `hmac`, `hashlib`, `secrets`). No database server, message broker, or third-party Python packages required.
2. **Zero Frontend Build Step**: Vanilla HTML, CSS, and modular ES5/ES6 JavaScript served directly from `public/` with offline QR rendering (`qr.js`), synthesized Web Audio sound effects (`audio.js`), and HTML5 Canvas gameplay (`bubble-hop.js`).
3. **Graceful Offline / No-Key Fallback**: Every feature works without external API keys. When `GEMINI_API_KEY` is configured, conversational game design, repository generation, and custom HTML5 coding activate automatically; without it, deterministic natural-language parsing and built-in starter banks keep the entire Studio functional.
4. **Strictly Kid-Friendly (Ages 6–12)**: Every creator input, AI prompt, generated question, feature request, and custom HTML5 bundle is enforced to be wholesome and appropriate for ages 6–12.
5. **No Accounts for Players; Invite-Only for Creators**: Anyone can play or submit feature requests; only invited `author`, `editor`, and `admin` accounts can access Creator Studio.
6. **Separation of Draft, Staging, Review, and Live**: Live games are never broken by in-progress edits. Changes flow through `Describe` → `Build` → `Test in Staging` → (`Submit for Review` for Authors) → `Publish Live`, with version history and one-click rollback.

## 3. Personas & Role Permissions

| Persona / Role | Authentication | Capabilities |
| --- | --- | --- |
| **Guest Player** | None | Browse public arcade, join rooms via QR/code, play solo or multiplayer games, rename self mid-game, submit public Feature Requests |
| **Room Host (TV / iPad)** | None (room creator `clientId`) | Create rooms, configure room settings (target score, timer, custom prompts), optionally join as a player, kick players, skip prompts, reveal early, merge/split Blank Slate answers, lock scores, randomize teams, play host-only audio clips, reset game |
| **Author** | Invite code or Google Sign-In | Everything Guest can do + open Creator Studio, create new games, import JSON packs, edit games they own or co-edit, plan/generate content repositories, trigger Builds into Staging, playtest Staging with simulated bots, mark Staging validated, **Submit for Review**, add co-editors, delete own games |
| **Editor** | Invite code or Google Sign-In | Everything Author can do + **Publish Live**, **Request Changes** on pending submissions, **Unpublish**, **Rollback** live versions, view & update status of all Feature Requests |
| **Admin** | `ADMIN_EMAIL` (Google or `ADMIN_INVITE_CODE`) | Everything Editor can do + view/edit/delete/reset **all** games, create single or batch invite links (for `author`, `editor`, or `admin`), revoke invites, inspect all users |

## 4. Visual Design System

The application uses a **Modern Minimal Light Theme** built for legibility from across a living room on TVs as well as one-handed touch use on phones.

### 4.1 Core CSS Tokens (`public/styles.css`)

| Token | Value | Usage |
| --- | --- | --- |
| `--bg` | `#f6f6f3` | Warm alabaster page canvas with subtle radial indigo/amber glow |
| `--surface` | `#ffffff` | Primary elevated cards and panels |
| `--surface-inset` | `#f2f2ee` | Secondary inset regions, form groups, pills |
| `--border` | `#e5e5df` | 1px hairline card and container borders |
| `--ink` / `--text` | `#111827` | Primary high-contrast ink |
| `--ink-soft` | `#4b5563` | Secondary body copy |
| `--text-muted` | `#6b7280` | Labels, metadata, helper text |
| `--primary` | `#4f46e5` | Electric Indigo primary accent |
| `--gold` | `#d97706` | Warm Chai Amber primary CTA / highlight |
| `--teal` | `#0d9488` | Emerald Teal accent / staging badge |
| `--teal-deep` | `#0f766e` | Secondary action buttons (`btn-teal`) in light and dark, dark enough for white text |
| `--coral` | `#e11d48` | Rose destructive / error / Red Team accent |
| `--success` | `#059669` | Verified / correct / live status |
| `--radius-xl` / `lg` / `md` / `sm` | `24px` / `20px` / `14px` / `10px` | Consistent rounded geometry |
| `--font-display` | `"Plus Jakarta Sans", "Inter", system-ui` | Headings, game titles, scoreboards |
| `--font-body` | `"Inter", system-ui, sans-serif` | Body copy, controls, inputs |

### 4.2 Game Card Themes

Games choose one of five curated palettes (`THEMES` in `server/store.py`):

| Theme ID | Display Name | Accent | Secondary | Card Background |
| --- | --- | --- | --- | --- |
| `midnight` | Chai Indigo | `#4f46e5` | `#0d9488` | `#ffffff` |
| `coral` | Modern Rose | `#e11d48` | `#d97706` | `#fff1f2` |
| `purple` | Studio Violet | `#7c3aed` | `#0284c7` | `#f5f3ff` |
| `forest` | Emerald Mint | `#059669` | `#d97706` | `#ecfdf5` |
| `ocean` | Sky Teal | `#0284c7` | `#4f46e5` | `#f0f9ff` |

### 4.3 Audio & Delight Feedback

- **Synthesized Web Audio SFX (`public/audio.js`)**: Zero external audio files. Provides `join`, `lock`, `roundStart`, `reveal`, `pairMatch`, `scored`, `win`, and `tick` chimes, plus Bubble Hop pop/type/miss/burst sounds, toggleable via the topbar mute button.
- **Confetti Overlay**: Full-viewport `<canvas id="confetti-canvas">` triggered on win states and special match moments.
- **Voice Input**: Optional Web Speech API dictation helper (`toggleVoiceInput`) for creator prompts.

## 5. Client-Side URL Routing (History API)

The server serves `public/index.html` for all SPA routes so refresh and deep-linking work seamlessly:

| Route Pattern | View Rendered |
| --- | --- |
| `/` | Public Arcade Hub (featured & published games + Join Room by code) |
| `/room/:code` | Active multiplayer room (Lobby, Playing, Voting, Reveal, Scored, Finished) |
| `/game/bubble-hop` | Solo Bubble Hop Canvas experience |
| `/game/:id` | Live sandboxed Custom AI HTML5 game view |
| `/studio` | Creator Studio Dashboard (requires creator auth) |
| `/studio/new` | New Game conversational Design Agent workspace |
| `/studio/import` | JSON Game Pack importer |
| `/studio/invites` | Admin Invite Manager (`admin` role only) |
| `/studio/games/:id` | Studio Editor (`?tab=chat` default, `?tab=content`, `?tab=settings`) |
| `/studio/games/:id/test` | Staging test view for a Custom AI HTML5 draft |
| `/?invite=:code` | Opens Auth Modal pre-filled with the single-use invite code |
| `/?room=:code` or `/play` | Quick room join pre-filled from QR code scan |

## 6. Topbar & Global Modals

The persistent frosted-glass topbar contains:
- **Left**: Brand home button (`☕ Chilling with Chai`), active `ROOM XXXX` pill, and `Round N` pill.
- **Right**: `Arcade` nav pill (when in Studio), `💡 Request Feature` button (open to everyone), `Creator Studio` button, editable player name pill (when seated in a room), `?` How to Play modal button, `🔊` mute toggle, and `✕` Leave Room button.
