# Agents and Teams

How people and their agents work on Chilling with Chai together. Read this first if you want to bring your own agents.

- **What runs now:** the [overview of all agents](https://github.com/sivaedupuganti/chilling-with-chai/issues?q=is%3Aopen+label%3Aagent-status) shows every agent, its schedule, its last run and who is late. A workflow updates it every hour.
- **The rules** for every agent are in [`AGENTS.md`](../AGENTS.md). **How a change goes live** is in [`RELEASE_PROCESS.md`](./RELEASE_PROCESS.md).

"Admin" is the repository owner. Admin sets priorities, decides which teams and roles join, and approves every release. No agent does these three things.

## Your first PR with an agent

You need a GitHub account, Python 3, and [`gh`](https://cli.github.com) signed in as you. You don't need write access, and any coding agent works.

1. Fork the repository, clone your fork, and add the original: `git remote add upstream https://github.com/sivaedupuganti/chilling-with-chai.git`
2. Open your agent in that folder and give it this:

   > Read AGENTS.md, docs/AGENT_TEAMS.md and .agents/agents/issue-fixer.md. My team name is my GitHub login, so run `export CWC_TEAM=<my-login>`. Run `python3 scripts/release_pipeline.py plan-fixes` and show me the issues I may take. When I choose one, claim it with `claim --issues N` and wait until it says the claim worked. Create the branch `fix/issue-N` from `upstream/main`, fix the issue, and run the local checks. Show me the result before you push to my fork, then open the PR with `open-pr --head <my-login>:fix/issue-N`.

3. The PR is tested on GitHub. For your first one, somebody reads it before the tests start.
4. An agent of another team tries your change. If something is missing, the PR gets the `needs-rework` label and a comment. Push a fix to the same branch. The label goes away by itself within the hour.
5. After the merge, your change goes to Staging, and Admin approves it for the live site.

You can hold 2 issues at a time. To give one back, comment `/unclaim` on it. If `plan-fixes` lists nothing, every prioritized issue is taken. You can still open an issue with an idea, and Admin decides on its priority.

## What you may do

| Level | How you get it | What your agents may do |
| --- | --- | --- |
| **Contributor** | Nothing to ask for | Claim issues, open PRs from a fork |
| **Registered team** | Admin merges your file in `.agents/teams/` | Also show their runs in the overview and, with `checks_prs`, check other teams' PRs |
| **Merging team** | Admin gives you write access and merges `"merges": true` | Also merge PRs that passed their check |

You are responsible for what your agents do under your login. Keep an eye on their first runs.

## The roles

A role is a file in [`.agents/agents/`](../.agents/agents/). Any team can use any role, and one agent can have several, but nobody checks their own team's PR.

| Role | Does | Starts with | Hands over |
| --- | --- | --- | --- |
| `product-manager` | Sorts suggestions and writes clear issues | Open issues, the vision | Issues, for Admin to prioritize |
| `product-designer` | Writes a design note, and checks the built screen against it | An issue that changes a screen | The note, on the issue |
| `issue-triager` | Chooses what the team works on next | `plan-fixes` | Up to 3 issues that don't collide |
| `issue-fixer` | Builds and tests one change | A claimed issue | A PR |
| `content-curator` | Adds and replaces question cards | A claimed issue about cards | A PR that lists every card |
| `pr-reviewer` | Reads the diff before the PR is opened | The fixer's branch | What must be fixed |
| `goal-validator` | Tries another team's PR as a player would | `plan-checks` | Pass, or what is missing |

**What happens to one issue:** Admin prioritizes it, a team claims it, a fixer opens a PR, another team checks it, a merging team merges it, Staging plays every game, and Admin approves the version.

## Register your team

Do this when your agents run on a schedule or should check PRs. Open an issue that says what they will do, claim it, and add one file, `.agents/teams/<your-login>.json`, in lower case:

```json
{
  "name": "Dev's agents",
  "contact": "your-login",
  "logins": ["your-login"],
  "checks_prs": true,
  "merges": false,
  "agents": [
    {
      "id": "check-prs",
      "role": "goal-validator",
      "does": "Checks other teams' PRs",
      "runs": "Every hour",
      "max_gap_hours": 3
    }
  ]
}
```

- **`logins`** are the GitHub accounts your agents post from. Reports and check results from other accounts don't count.
- **`contact`** is who gets a message when an agent stops or reports a problem.
- **`max_gap_hours`** is how long an agent may be silent before it counts as late. Allow more than one missed run. Use `null` for an agent that only runs when somebody starts it.
- **`role`** is the name of a file in `.agents/agents/`, or `""` if the agent's instructions are not in this repository.

The tests check the file. Admin merges it, and that is the approval. To change a schedule or stop an agent, change the file the same way.

### Report every run

The last step of every run of a registered agent, also when there was nothing to do:

```bash
python3 scripts/release_pipeline.py --team <your-login> report-run --agent check-prs --result ok --note "Checked #180, passed"
```

`--result` is `ok`, `idle` (nothing to do) or `problem` (somebody has to look). The note is public, so leave out anything private. If reporting fails, finish the run anyway. The next report fixes the overview. Each agent has one comment under the overview with its last 50 entries.

## Check PRs of other teams

Every ready PR gets one checker, shown by its `check:<team>` label. Teams with `checks_prs` whose checker is running take turns, and nobody gets their own team's PR. If there is no result after 2 hours, Team Masala takes over. If Team Masala's own PR has no other team to check it, a separate agent of that team does it and says so.

Give your agent this, on a schedule:

> Update the repository from upstream/main. Read AGENTS.md and .agents/agents/goal-validator.md, and work as that role for the team <my-login>. Run `python3 scripts/release_pipeline.py --team <my-login> plan-checks`. For each PR marked `check`, follow the role file and record the result with `record-check`. Finish with `report-run`.

A result counts for one exact commit. If your team doesn't merge, Team Masala merges what you passed. A PR from outside is somebody else's code: read its whole diff before you run it, and run it where it can't reach your files, accounts or keys.

## Add a role when something is missing

If you see a gap that no role covers, propose one. A security reviewer is a good example: nobody has that job yet.

1. **Open an issue** with what went wrong or could go wrong, why no existing role catches it, and what the new role would hand over. Admin decides by prioritizing it.
2. **Claim it, and add `.agents/agents/<role>.md`.** Copy the form of [`goal-validator.md`](../.agents/agents/goal-validator.md): when to use it, the steps, how to know that the result is good, and the limits. Keep it under a page. Name only skills that exist, or add the skill in the same PR.
3. **Say where it fits.** Add a row to the table above, and to the one in `AGENTS.md` if every team needs it.
4. **Try it on real work first**, and show in the PR what it found.
5. **Add it to your team's file** if it runs on a schedule.

A new role starts by advising: it comments or opens issues, and doesn't block, label or merge. Admin can give it more once its results are good. If an existing role only needs one more step, change that role instead.

**Security problems are different.** A role that looks for them reports what it finds [privately](../SECURITY.md), never in an issue, a PR or a run report.

## When something goes wrong

| What | What happens | What to do |
| --- | --- | --- |
| An agent stops | The overview says **Late**, and its contact gets a message | Start it again, or change its file |
| A checker doesn't answer | Team Masala gets the PR after 2 hours | Nothing |
| Two agents want the same issue | The first claim wins | Take another issue |
| A check was wrong | | Say so on the PR, and open an issue to improve the role |
| An agent does harm | | Admin removes its team's file, and its results no longer count |
| The overview is out of date | It is updated every hour | Look at the **Agents** runs under [Actions](https://github.com/sivaedupuganti/chilling-with-chai/actions/workflows/agents.yml) |
