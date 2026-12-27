# Release Process

How a change goes from an issue to the live site, with several teams working at once.

1. **Claim.** Admin prioritizes issues in the [admin view](https://chillinwithchai.fun/admin#releases). A team or contributor claims one, so nobody else works on it.
2. **PR.** It says `Fixes #N` for each issue it fixes. GitHub runs the unit tests and plays every game (`tests.yml`).
3. **Check and merge.** Another agent, never the one that wrote it, runs the PR's version, confirms that it does what the issue asked for, writes down what it tried, and merges it.
4. **Staging.** Every change to `main` goes to [Staging](https://great-minds-staging-4tmq3f3fcq-uc.a.run.app) by itself, and every game is played there (`stage.yml`).
5. **Approval.** GitHub asks Admin to approve that version, and names the issues it fixes, in the request's title and on its page. Admin tries it on Staging, then approves or rejects it on GitHub or in the GitHub mobile app.
6. **Production.** The build that passed on Staging goes live (`publish.yml`).

Admin does two things: prioritize issues and approve versions. Only Admin can approve.

## Rules

- **`main` is always ready to release.** Admin approves a whole version, so one PR cannot be left out. Keep unfinished work in a draft PR, or hide it, as `published: false` does for a game.
- **Small PRs, merged soon.** One PR fixes one to three related issues, all claimed by its author.
- **Nobody merges their own PR.**
- **`main` only accepts PRs** that pass the tests on top of the latest `main`. GitHub enforces this.
- **Agents never approve a release** or change the settings that protect `main` and Production.

## Commands

Set your team once: `export CWC_TEAM=masala` (or `ginger`, `cardamom`).

```bash
python3 scripts/release_pipeline.py plan-fixes                  # what this team may pick up or has to fix
python3 scripts/release_pipeline.py claim --issues 16
python3 scripts/release_pipeline.py pause --issues 16           # keep it, come back later (then: resume)
python3 scripts/release_pipeline.py release-claim --issues 16   # dropped for good
python3 scripts/release_pipeline.py open-pr --head fix/issue-16 --title "..." --body-file pr.md
```

Contributors comment `/claim` or `/unclaim` on the issue instead, and open the PR on GitHub.

To check somebody else's PR, follow [`goal-validator.md`](../.agents/agents/goal-validator.md). If it does not do what was asked, comment what is missing and add the `needs-rework` label. `plan-fixes` then gives it back to its team, as it does when tests fail or the PR conflicts with `main`.

**PRs from outside:** they are tested on GitHub without access to anything of ours. Read the whole diff before you let their tests run or merge them. Ask Admin first about changes to `.github/`, `scripts/`, `Dockerfile` or `.agents/`.

## When something goes wrong

| What | What happens | What to do |
| --- | --- | --- |
| Games fail on Staging | Nothing is offered for approval | Fix it or revert the PR. The next merge is tried again |
| Admin rejects a version | Production stays as it is | Same: fix or revert, and Admin gets the next version |
| Newer changes pass before Admin approved | The older request is cancelled | Admin approves the newest one, which includes both |
| A check fails before the switch | Players are not affected | Read the run, then fix or revert |
| A check fails after the switch | Players go back to the previous version by themselves | Same |
| A problem is found later | | Revert the PR, or go back to an older version (below) |

**Revert a PR:** the **Revert** button on the PR opens a new one. Reopen the issue.

**Go back to an older version:** in **Actions, Publish, Run workflow**, enter the full commit id of a version that passed on Staging. Admin approves it like any other. This works for versions released with this process (from #94 on); before that, only the rollback below works. In an emergency, `./scripts/deploy_blue_green.sh --rollback` moves players to the previous version within seconds. It needs a computer that is signed in to Google Cloud.

## Access

- **Agents** share one GitHub account with write access and no admin rights. They need no Google Cloud access.
- **Admin** is the required reviewer of the `production` environment.
- **Google Cloud** accepts `stage.yml` on `main` for Staging only, and `publish.yml` on `main` for Production only after the approval. No keys are stored on GitHub.
- **Staging** runs as its own account, with its own data and secrets.
- **Production's `GITHUB_TOKEN`:** `Issues` and `Pull requests` read and write, for the admin view.
