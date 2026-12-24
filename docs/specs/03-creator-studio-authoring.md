# 03 — Creator Studio & Authoring Experience

## 1. Studio Overview

The **Creator Studio** (`/studio`) empowers invited community members to design, iterate, build, test, review, and publish new arcade games without touching code or hosting infrastructure.

### 1.1 Studio Views
1. **Dashboard (`/studio`)**:
   - Summary stats strip: `Games`, `Live`, `Needs Review`, `In Progress`.
   - Status filter pills: `All`, `👀 Needs Review`, `Live`, `Staging`, `Needs Build`, `Drafts`.
   - Game cards displaying icon, stage badge (`⏳ Building…`, `⚠ Build Failed`, `👀 Needs Review`, `↩ Changes Requested`, `Needs Build`, `🧪 Ready to Test`, `🧪 Tested`, `Draft`, `Live vN`), template, item count, play count, and quick `Open Studio` / `🧪 Test` / `▶ Playtest` buttons.
   - **Feature Requests** panel showing submitted requests (Authors see their own; Editors/Admins see all and can update status between `open`, `planned`, `done`, `dismissed`).
2. **New Game Designer (`/studio/new`)**:
   - **State 1 (Focused Prompt)**: Single distraction-free input box ("What game should we build?"), clickable example chips, and optional style selector (`Auto`, `Trivia`, `Prompt & Vote`, `Word Match`, `Bubble Typing`, plus "Skip chat — start blank template").
   - **State 2 (Split Blueprint + Chat)**: Sticky left **Live Blueprint** panel paired with a right **Refine Your Blueprint** chat workspace. Once satisfied, creator clicks **Confirm & Continue to Build →** (`/api/studio/save-draft`).
3. **Import JSON Pack (`/studio/import`)**:
   - Paste any valid game config JSON manifest, choose whether to publish immediately or save as draft, and import directly into Studio (`/api/studio/create` with `importGame`).
4. **Game Studio Editor (`/studio/games/:id`)**:
   - Top action bar with context-aware primary CTA matched to the current lifecycle stage and user role (`Author` vs `Editor`/`Admin`).
   - 4-step progress strip: `1 Describe` → `2 Build` → `3 Test in Staging` → `4 Publish Live`.
   - Split workspace: Sticky left **Living Blueprint** (with `New` vs `Current` toggle whenever an unconfirmed proposal is active) + right 3-tab editor (`Design Chat`, `Edit Content`, `Settings`).
5. **Admin Invites (`/studio/invites`)**:
   - Batch-generate single-use invite links by email (comma/newline separated) with role selector (`author` or `editor`), copy link button, and revoke action.

---

## 2. Four-Stage Authoring Lifecycle

Every game maintains separate `draft` and `live` configurations plus version counters `descVersion` and `builtDescVersion`:

```text
  [1. Describe]                 [2. Build]                   [3. Test in Staging]              [4. Publish Live]
  Confirm spec / edit           Build Game into Staging      Playtest (bots or iframe)         Author: Submit for Review
  bumps descVersion       ──▶   sets builtDescVersion    ──▶ Mark Staging Validated      ──▶   Editor: Publish Live
  stage = "needs_build"         stage = "building"           stagingTested = true              live = copy(draft)
                                   └─▶ "in_staging"                                            version += 1, stage = "live"
```

### Stage Rules & Gates
- **Stage computation (`_summarize_studio_game`)**:
  1. `building` if `buildStatus == "building"` (auto-recovers to `failed` if older than 4 minutes due to server restart).
  2. `needs_build` if `descVersion > builtDescVersion`.
  3. `pending_review` if unpublished changes exist and `reviewStatus == "pending_review"`.
  4. `in_staging` if not published or `draft != live`.
  5. `live` otherwise.
- **Build Gate**: `/api/studio/build` rejects requests if `descVersion <= builtDescVersion` unless `force: true`, preventing wasted AI calls when nothing changed.
- **Test-Before-Publish Gate**: Both `/api/studio/submit-review` (Authors) and `/api/studio/publish` (Editors/Admins) strictly require `descVersion <= builtDescVersion` AND `stagingTested == True`.
- **Role Gate**:
  - **Authors** cannot call `/api/studio/publish`, `/api/studio/rollback`, `/api/studio/set-published`, or `/api/studio/request-changes`. After validating Staging, Authors click **📨 Submit for Review** (`reviewStatus = "pending_review"`).
  - **Editors / Admins** see pending submissions under `👀 Needs Review`, test them in Staging, and either **🚀 Publish Live** or **↩ Request Changes** with a written `reviewNote` sent back to the Author (`reviewStatus = "changes_requested"`).

---

## 3. Dual-Agent AI Architecture (`server/builder.py`)

To optimize latency, reliability, and token cost, the Studio separates responsibilities across two specialized agents (with full deterministic fallback when `GEMINI_API_KEY` is unset):

| Agent | Default Model Env Var | Default Model | Responsibilities |
| --- | --- | --- | --- |
| **Design Agent** | `GEMINI_DESIGN_MODEL` | `gemini-3.5-flash-lite` | Multi-turn blueprint chat, tiny JSON edit patches, question/content repository generation |
| **Coding Agent** | `GEMINI_CODE_MODEL` (or `GEMINI_MODEL`) | `gemini-4-hydrogen` | Custom HTML5 single-file game generation, targeted HTML find/replace patching, runtime bug fixes |

### 3.1 Design Agent & Spec Diff Preview
1. **New Game Conversation (`POST /api/studio/chat`)**:
   - Sanitizes input, checks kid-friendly policy, and maintains a rolling 12-message window.
   - Asks at most 1 concise clarifying question when the idea is vague or missing repository details (themes, question type, target count).
   - Continuously emits a structured **Finalized Game Description** (`build_finalized_description`) containing: `title`, `icon`, `tagline`, `style`, `template`, `buildMode` (`template` vs `custom-code`), `theme`, `rules`, `winRule`, `timerText`, `playersText`, `contentLabel`, `controls`, `coreLoop`, `acceptanceCriteria`, `customFeatures`, `repositoryPlan`, `unsupportedRules`, `readyForBuild`, and `openQuestions`.
2. **Safe Proposal + Diff Workflow (`POST /api/studio/propose-edit` → `POST /api/studio/confirm-spec`)**:
   - In the Editor's **Design Chat**, user instructions do **not** immediately overwrite the saved draft.
   - Instead, `propose-edit` runs a fast deterministic parser first (0 AI tokens for title, tagline, timer, target score, max players, Trivia modifiers, bubble colors, themes, icons, add/remove items) and falls back to the Design Model for tiny JSON patches (`set`, `settings`, `addFeatures`, `removeFeatures`, `addItems`).
   - Returns `proposedConfig`, `proposedDescription`, and a structured `diff` list (`{ field, before, after }`).
   - The creator inspects the proposed blueprint on the left (toggling `New` vs `Current`), continues chatting to refine, or clicks **✓ Confirm Description** (`confirm-spec`), which commits the draft and bumps `descVersion`.
3. **Unsupported Native Rule Detection**:
   - `detect_unsupported_template_rules` scans rules/custom features for mechanics not yet supported by native multiplayer templates (e.g., buzzer/first-to-buzz, steals/rebounds, wagers, lifelines, power-ups, elimination).
   - Surfaces a yellow callout on the blueprint offering either **💡 Request This Feature** (pre-filled modal) or switching Build Mode to **Custom AI HTML5**.

### 3.2 Content Repository Planner & Sample Iterator
For template-backed games (`trivia`, `prompt-vote`, `blank-slate`, `bubble-pop`), creators can build rich kid-safe content banks without manual typing:
1. **Preview Samples (`POST /api/studio/generate-questions`)**: Generates 1–20 kid-safe sample items for a theme/type, deduplicated against existing items and filtered through `check_kids_friendly`.
   - For song/music Trivia, automatically enriches items with verified 30s Apple iTunes audio preview URLs via `search_itunes_song_previews` (skipping explicit tracks and validating URL prefix `https://audio-ssl.itunes.apple.com/`).
2. **Iterate with Feedback**: Creators remove unwanted samples or submit steering feedback (e.g., *"easier for 7-year-olds"*).
3. **Save Repository Plan (`POST /api/studio/save-repository-plan`)**: Stores `draft.repositoryPlan` (`{ status: "pending", description, themes, questionType, targetCount: 5..60, feedback, approvedSamples }`) and bumps `descVersion`.
4. **Deferred Bulk Generation**: On **Build Game**, the Builder executes the pending `repositoryPlan` using the cost-saving Design Model (`GEMINI_DESIGN_MODEL`), merges approved samples + newly generated unique items, and flips `repositoryPlan.status = "built"`.
5. **Manual Content Editing (`Edit Content` tab)**: Direct form editor for every field (title, icon, theme, tagline, target score, timer, points/right, min/max players, build mode, Trivia modifier checkboxes, per-item add/edit/remove, and inline iTunes clip search + audio preview per Trivia question).

### 3.3 Coding Agent, Async Builds & Bug-Fix Loop
Triggered via `POST /api/studio/build` (supports `async: true` returning `202 Accepted` while the client polls `/api/studio/games`):
1. **Validation**: Ensures `readyForBuild == True` and `check_kids_friendly` passes.
2. **Repository Plan Execution**: Fulfills any `pending` `repositoryPlan`.
3. **Mode Selection**: Uses `mode` (`auto` | `template` | `custom-code`) and `recommend_build_mode(cfg)` (which detects arcade/canvas keywords like `platformer`, `snake`, `pong`, `maze`, `physics`, `memory match`, etc.).
4. **Custom HTML5 Path**:
   - **Patch-First Optimization**: If `existing_html` already exists, `_try_patch_existing_html` asks the Coding Agent for minimal `{ find, replace }` patches first, validating the patched output before falling back to a full rewrite.
   - **Full Generation**: Instructs the Coding Agent to emit a single self-contained `<!DOCTYPE html>...</html>` (~12–22 KB), matching the light Chilling with Chai visual theme, working on both touchscreens and keyboards, with start screen, live HUD, end screen, and Play Again button, and zero external dependencies or forbidden APIs.
   - **Static Safety Gate**: Runs `validate_generated_html()` before accepting output.
5. **Automated End-to-End Verification (`verify_game_end_to_end`)**:
   - Every build runs automated checks and persists `lastVerification` (`{ ok, passed, total, checks }`):
     - Design spec ready & kid-friendly policy checks.
     - For `custom-code`: HTML security/sandbox check, balanced `<script>` / `</html>` completeness check, live HUD detection, Play Again flow detection, touch/keyboard listener detection.
     - For native templates: instantiates a real in-memory `TEST` room with 2 players, starts a round, simulates gameplay actions (answers, voting with self-vote rejection, scoring, bubble pops/bursts, lightning turns), and verifies expected state transitions and points.
6. **Staging Runtime Error Capture & One-Click Bug Fix (`POST /api/studio/fix-build`)**:
   - When testing a `custom-code` draft in Staging, any `window.error` or `unhandledrejection` inside the iframe is reported to the parent Studio shell.
   - Creators can also type a custom bug description. `fix-build` runs asynchronously in the background, feeds the captured error + bug report + `existing_html` to the Coding Agent, re-verifies, and updates Staging.

---

## 4. Versioning, Collaboration & Lifecycle Controls

- **Draft Discard (`POST /api/studio/discard-draft`)**: Reverts `draft` back to `live`, clears verification/review/build flags, and records a changelog entry.
- **Publish & Snapshot History (`POST /api/studio/publish`)**: Pushes the prior `live` config into `history` (retaining up to 10 snapshots), increments `version`, copies `draft` to `live`, sets `published: true`, and resets staging/review flags.
- **Rollback (`POST /api/studio/rollback`)**: Pops the latest snapshot from `history`, restores both `live` and `draft`, increments `version` (Editor/Admin only).
- **Reset to Built-In (`POST /api/studio/reset-builtin`)**: Restores any of the 6 seeded games back to its native multiplayer template (Owner or Admin).
- **Collaborators (`POST /api/studio/add-editor`)**: Adds an email to `game.editors` and automatically creates an invite if the user doesn't exist yet.
- **Unpublish / Delete**: Editors/Admins can toggle `published` (`/api/studio/set-published`); Owners/Admins can permanently delete a game (`/api/studio/delete`).
