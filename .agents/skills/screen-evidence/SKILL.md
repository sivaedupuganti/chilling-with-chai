---
name: screen-evidence
description: >-
  Set up a test room with made-up players and take matching screens of a problem, a mock-up or a
  change. Use for a report check, a design check, or a test on Staging.
---

# Screen evidence

Show what a player sees, so that Admin can decide without trying it first.

## Where
- A report check or design check runs on [Staging](https://great-minds-staging-4tmq3f3fcq-uc.a.run.app) or on the current `main` locally. Note the commit (`/api/health` gives Staging's).
- "Before" is a local run of the commit before the change. "After" is Staging, once `/api/health` shows the change.

## How
1. Make a test room (`create_room` with `"testRoom": true`), join made-up players, and leave the room when done.
2. Follow the steps of the report as a player would. Never type real names or data. Don't save anything that other people will see: add long or odd text on screen only.
3. Take the same screen, size and theme before and after: phone (`390x664` and `320x568`) and host or TV (`1366x850`), and dark mode where color matters. Look at every screenshot.
4. Measure what is claimed, such as pixels, rows or contrast.

## A mock-up
Change the live page in the browser (styles, or moving what is there). One rough screen is enough. Check it in every theme the request covers: a color that works in light may not in dark.

## Where it goes
- The text result goes on the issue as a `**Staging check**` comment: verdict (`pass`, `fail`, `no app changes`, or `not tested`), steps, what was expected, and what happened.
- Release screenshots are captured automatically by `stage-evidence.yml` (`scripts/stage_evidence.mjs`) and uploaded privately to Production (`POST /api/staging-evidence/<sha>`), where signed-in admins inspect them via **Screens ↗** at `/admin/evidence/<sha>`. Never post private links or secrets on GitHub.
- Simulated phones are not real phones or TVs: say so.
- A security problem is never written on an issue or a page others can see. Report it as `SECURITY.md` says.
