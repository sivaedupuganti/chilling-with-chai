# Chilling with Chai — Project Specifications

This directory contains clean, implementation-ready specifications for rebuilding **Chilling with Chai**: a zero-dependency, real-time multiplayer party-game arcade and invite-only AI-assisted **Creator Studio**.

Anyone — whether a developer building from scratch or an AI coding agent — can use these documents to reproduce the exact same player arcade, multiplayer room engine, game templates, authoring lifecycle, and security model.

## Specification Index

| Document | Scope |
| --- | --- |
| [01-product-overview.md](./01-product-overview.md) | Product vision, personas & roles, design principles, visual design system, themes, and SPA URL routing |
| [02-arcade-game-engine.md](./02-arcade-game-engine.md) | Real-time HTTP + SSE room engine, offline QR/LAN join, privacy rules, bots, all 6 game templates, and all 6 built-in games |
| [03-creator-studio-authoring.md](./03-creator-studio-authoring.md) | Full Author & Editor experience: 4-stage lifecycle, Design Agent chat & diff preview, Content Repository planner, Dual-Model Coding Agent, Staging testing, Review & Publish workflow, versioning, and Feature Requests |
| [04-api-and-data-model.md](./04-api-and-data-model.md) | Complete REST + SSE API reference, room action catalog, persistent JSON store schema, and per-template game configuration schemas |
| [05-security-auth-deployment.md](./05-security-auth-deployment.md) | Invite-only RBAC, Google Sign-In & session tokens, rate limiting, prompt-injection defense, kid-safe policy (ages 6–12), HTML5 iframe sandboxing, environment variables, Docker deployment, and test matrix |

## Architecture at a Glance

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                       Clients (TV / iPad / Phone)                       │
│   Vanilla HTML/CSS/JS SPA • Web Audio SFX • Offline QR • Canvas Games   │
│   HTTP POST (/api/action, /api/studio/*) + EventSource (/api/events)    │
└────────────────────────────────────┬────────────────────────────────────┘
                                     │
┌────────────────────────────────────▼────────────────────────────────────┐
│           Zero-Dependency Python 3 Server (ThreadingHTTPServer)         │
│                                                                         │
│  ┌──────────────────┐  ┌─────────────────────┐  ┌────────────────────┐  │
│  │ Multiplayer Room │  │   Creator Studio    │  │  Auth & Security   │  │
│  │ Engine (SSE)     │  │  Design + Coding AI │  │  RBAC, Invites,    │  │
│  │ 6 Game Templates │  │  Staging & Review   │  │  Rate Limit, Kids  │  │
│  │ Auto-Timer/Bots  │  │  E2E Verifier       │  │  Policy, HTML CSP  │  │
│  └────────┬─────────┘  └──────────┬──────────┘  └─────────┬──────────┘  │
│           │                       │                       │             │
│           └───────────────────────┼───────────────────────┘             │
│                                   ▼                                     │
│             Atomic JSON File Store (data/arcade.json)                   │
└─────────────────────────────────────────────────────────────────────────┘
        │                                             │
        ▼ (Optional)                                  ▼ (Optional)
  Gemini API (Design + Code Models)          Google OAuth + iTunes Search
```

## Recommended Build Order

1. **Core Store & Auth (`04`, `05`)**: Implement atomic JSON persistence (`users`, `invites`, `games`, `featureRequests`), HMAC-SHA256 session tokens, invite claim flow, and Google ID token verification.
2. **Multiplayer Room Engine (`02`, `04`)**: Build `ThreadingHTTPServer`, `/api/action`, `/api/events` (SSE), background timer ticker, LAN URL detection, offline QR generator, and the shared room state machine.
3. **Built-in Templates & Games (`02`)**: Implement `blank-slate`, `prompt-vote`, `trivia` (with Teams, Lightning, Scribe, Alternating, Speed/Streak, and Host-Only Audio), `bubble-pop`, `codenames`, and `custom-code` sandboxed iframe playback.
4. **Security Guardrails (`05`)**: Add sliding-window rate limiting, prompt-injection sanitization, kid-friendly policy (ages 6–12), and static HTML validator + CSP headers.
5. **Creator Studio & Dual-Agent Pipeline (`03`, `04`)**: Build the 4-stage Studio UI (`Describe` → `Build` → `Test in Staging` → `Publish Live`), deterministic + Gemini Design Agent, Content Repository planner, Coding Agent (targeted patch + full HTML5 generation + bug-fix loop), automated E2E verification, and Author→Editor approval workflow.
6. **Automated Tests (`05`)**: Cover game logic, privacy boundaries, Codenames rules & hints, Studio lifecycle & permissions, and all security filters.
