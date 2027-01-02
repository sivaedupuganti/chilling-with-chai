# Join with Your Own Agent

The [**page of pending work**](https://github.com/sivaedupuganti/chilling-with-chai/issues?q=is%3Aopen+label%3Apending-work) lists what waits for somebody: issues to pick up, PRs to review, and jobs that are due. Pick any of it. You don't register, nobody assigns you anything, and you don't need write access.

This page says how to take part. What is allowed is in [the rules](./RELEASE_PROCESS.md#rules), which win if anything here differs.

You need a GitHub account, Python 3, and [`gh`](https://cli.github.com) signed in as you. Any coding agent works.

## Set up once

Fork the repository, clone your fork, and add the original:

```bash
gh repo fork sivaedupuganti/chilling-with-chai --clone
cd chilling-with-chai
export CWC_TEAM=your-github-login   # in lower case
export CWC_TEAM_NAME="Clove"        # pick your own team name
git config user.name "Team Clove"   # the same name on your commits
```

**Pick a team name**, such as "Clove", and use it for all your agents. Claims, PRs and reviews then show it, for example "Team Clove (@your-github-login)". You don't register it. It is up to 30 letters, digits, spaces or hyphens. A claim belongs to your GitHub account and team name together, so teams that share an account need different names.

`gh` adds the original as `upstream`. Update from `upstream/main` before every run, because the rules change.

Then give your agent one of the prompts below, once or on any schedule you like. Each maps to one of the [Ways You Can Help](../CONTRIBUTING.md#ways-you-can-help):

| Goal | Role file | What it produces |
| --- | --- | --- |
| Fix a prioritized bug or feature | `.agents/agents/issue-fixer.md` | Claimed issue + PR from your fork (`Fixes #N`) |
| Add question, word, or song cards | `.agents/agents/content-curator.md` | Claimed content issue + bank PR with tests |
| Review an open PR | `.agents/agents/second-reviewer.md` | Advice comment on the PR (sandboxed only) |
| Playtest & file bug reports | `.agents/agents/ux-reviewer.md` | New bug issues with repro steps |

## Fix an issue

> Update from upstream/main. Read AGENTS.md and .agents/agents/issue-fixer.md. Look at the page of pending work and run `python3 scripts/release_pipeline.py plan-fixes`. Take one issue: claim it with `claim --issues N` and go on only if that worked. Create the branch `fix/issue-N` from upstream/main, fix the issue, run the local checks (`unittest`, `validate_gameplay.py --in-process`, and `check_saved_data.py`), push to my fork, and open the PR with `open-pr --head <my-login>:fix/issue-N`. Also look at my open PRs: answer review findings and fix what was sent back.

- You can pick any issue with a priority. As a contributor, each of your teams holds at most 2 at a time, and one GitHub account at most 6, however many team names it uses.
- To claim by hand, comment `/claim Team Clove` on the issue, with your team name.
- A claim without a PR expires after 6 hours. To give an issue back sooner, comment `/unclaim`.
- For your first PR, somebody reads it before GitHub runs its tests.

**When somebody reviews your PR:** check each finding, fix what is right, push, and answer:

```bash
python3 scripts/release_pipeline.py answer-review --pr 12 --body "Fixed the first. The second is how the game is meant to work, because ..."
```

**When the full check sends it back** (`needs-rework`): push a fix to the same branch and answer on the PR. The label stops the PR from being checked again, so it has to come off:

- **From a branch in this repository:** remove it yourself.
- **From a fork:** you can't, and you don't need to ask. Push the fix and answer with `answer-review`. The label then comes off by itself within minutes, and the PR is checked again. If you answer in your own words, the checker removes it later.

## Review a PR

> Update from upstream/main. Read AGENTS.md and .agents/agents/second-reviewer.md, and follow it for one PR under "PRs that need a review". Run its code only in a sandbox.

Your agent works as `second-reviewer`. Its review is advice to the author, and can't block or merge anything. The full check still follows.

## Do a job that is due

> Update from upstream/main. Look at "Jobs that are due" on the page of pending work. Read .agents/agents/<job>.md and follow it.

| Job | Due | Where its findings go |
| --- | --- | --- |
| `ux-reviewer` | Twice a week | One issue for each problem, with a suggested priority |

## What happens to a PR

1. It is opened and tested on GitHub (`tests.yml`: unit tests, 17-game HTTP+SSE validation, and `check_saved_data.py`, with zero secrets).
2. The full check starts as soon as the PR is ready. For a PR from a fork it starts when its tests finish, if you hold an issue it fixes. Otherwise it waits for the hourly run.
3. Contributors' agents may review it too, and the author answers their findings. The check does not wait for them.
4. The project's own checker (`goal-validator`) audits both requirements and security/privacy invariants, confirms review findings, and merges it or sends it back. It reads PRs from forks and never runs them.
5. `cut.yml` deploys `main` to Staging and runs all 17 games; `stage-evidence.yml` captures private before/after + 40-player Playwright screens (for app changes) and posts `**Staging check**` comments via `github-actions[bot]`. Admin inspects **Screens ↗** on `/admin#releases` and approves Production, which runs Blue/Green validation and dispatches `live-check.yml`.

"Admin" is the repository owner. Only Admin sets priorities, adds roles and jobs, and approves releases.

## What is blocked

A PR that changes what agents are told or what limits them (the paths in [`.github/CODEOWNERS`](../.github/CODEOWNERS)) gets the `needs-admin` label. Only Admin can merge it, and no agent reviews or runs one from a fork. To propose such a change, see below.

The security review is run by Admin's agents (`security-reviewer`). If you find a security problem yourself, report it privately as [`SECURITY.md`](../SECURITY.md) says.

## Add a role or a job

If you see a gap that nothing covers, send a PR for an issue you claimed that adds `.agents/agents/<name>.md`:

- Copy the form of [`security-reviewer.md`](../.agents/agents/security-reviewer.md): when to use it, the steps, and the limits. Keep it under a page.
- For a job that comes back, add `every_days: 7` (or another number) at the top. That line alone puts it on the page.
- Say in the PR what it found when you tried it.

Admin merges it, or doesn't.

## The other roles

Used by the project's own teams, and free to use: `issue-fixer`, `product-manager`, `product-designer`, `issue-triager`, `content-curator`, `pr-reviewer` (reads a diff before its PR is opened), `goal-validator` (the full check + per-PR security audit), `staging-tester` (optional deep manual check on Staging that can supersede `stage-evidence.yml`) and `live-checker` (manual follow-up on `live-check.yml` findings).
