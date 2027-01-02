# Operations Handoff Guide

This document describes the access boundaries, cloud identity configuration, secrets, and approval workflow required to operate **Chilling with Chai** (`sivaedupuganti/chilling-with-chai`).

---

## 1. Two-Account GitHub Model

To separate code authoring from merging and release approvals, operations use two distinct GitHub account tiers:

| Role | Account Type | Repository Access | What It Can Do | What It Must Never Do |
| --- | --- | --- | --- | --- |
| **Owner / Maintainer (Write-Access Account)** | Repository owner (`sivaedupuganti`) or trusted maintainer collaborator | Write (and Owner/Admin for CODEOWNERS + branch protection) | Merge reviewed PRs into `main`, approve CODEOWNERS changes (`needs-admin`), manage GitHub Actions secrets, branch rules, and `production` environment approvers | Share admin credentials with untrusted automation |
| **Contributor / Issue-Fixer Accounts** | Separate GitHub accounts (for example a dedicated contributor/fork account) | Fork only (no direct push to `main`, no repo secrets) | Claim prioritized issues (`/claim`), push branches to a fork, open PRs against `sivaedupuganti/chilling-with-chai:main`, review peer PRs | Push directly to `main`, merge PRs, access Actions secrets, or approve releases |

### Why Fork-Based Issue Fixers Matter
- PRs opened from forks run `.github/workflows/tests.yml` with `contents: read` and zero secrets.
- Review workflows (`pending.yml`) always check out `refs/heads/main` and never execute untrusted fork code with repository secrets.
- Paths listed in `.github/CODEOWNERS` (workflows, agent instructions, `server/claims.py`, `scripts/release_*`, `scripts/deploy_*`, `Dockerfile`) require owner review and merge.

---

## 2. GCP Workload Identity Federation (No Stored Keys)

GitHub Actions authenticates to Google Cloud (`great-minds-party-8472`, region `us-central1`) using short-lived OIDC tokens via Workload Identity Federation. **No JSON service-account keys are stored in GitHub.**

Two separate providers enforce strict environment isolation:

1. **Staging Deployer (`stage.yml` on `main` only)**
   - **Workload Identity Provider:** `projects/357576762111/locations/global/workloadIdentityPools/github/providers/stage-workflow`
   - **Service Account:** `staging-deployer@great-minds-party-8472.iam.gserviceaccount.com`
   - **Scope:** Can build/push images to Artifact Registry (`us-central1-docker.pkg.dev/great-minds-party-8472/staging/chilling-with-chai`) and deploy/update only the `great-minds-staging` Cloud Run service. Cannot modify Production.
2. **Production Publisher (`publish.yml` on `main`, `production` environment only)**
   - **Workload Identity Provider:** `projects/357576762111/locations/global/workloadIdentityPools/github-publish/providers/publish-workflow`
   - **Service Account:** `production-publisher@great-minds-party-8472.iam.gserviceaccount.com`
   - **Scope:** Can deploy already-verified `passed-<sha>` images to the `great-minds` Cloud Run service and shift blue/green traffic. Can only be assumed after a required reviewer approves the GitHub `production` environment gate.

### Cloud Run Services & Storage
- **Production (`great-minds`):** Serves `https://chillinwithchai.fun`. Mounts persistent storage at `ARCADE_DATA_DIR` (`arcade.json`, `rooms/`, `staging-evidence/`). Runs with `ADMIN_EMAIL`, `GOOGLE_CLIENT_ID`, `ARCADE_SESSION_SECRET`, `GITHUB_TOKEN`, `GROWTH_REPORT_KEY`, and `STAGING_EVIDENCE_KEY`.
- **Staging (`great-minds-staging`):** Serves `https://great-minds-staging-4tmq3f3fcq-uc.a.run.app`. Runs with `APP_ENV=staging` and isolated data/secrets. Redirects `/admin` and `/admin/evidence/*` to Production and returns `404` on `/api/analytics/*` and `/api/staging-evidence/*`.

---

## 3. `STAGING_EVIDENCE_KEY` Setup & Rotation

Staging evidence bundles (end-to-end summary + before/after PNG screens) are uploaded from GitHub Actions (`stage-evidence.yml`) to Production (`https://chillinwithchai.fun/api/staging-evidence/<sha>`) and viewed privately by signed-in admins at `/admin/evidence/<sha>`.

### Generating and Configuring the Key
1. Generate a high-entropy secret (minimum 32 characters; 64 hex characters recommended):
   ```bash
   openssl rand -hex 32
   ```
2. **Set on Production Cloud Run (`great-minds`):**
   - Store the secret in Google Secret Manager (or Cloud Run env/secret mount) as `STAGING_EVIDENCE_KEY` on `great-minds` only.
   - **Never** set `STAGING_EVIDENCE_KEY` on `great-minds-staging`.
3. **Set on GitHub Actions:**
   - In `sivaedupuganti/chilling-with-chai` → **Settings → Secrets and variables → Actions**, create repository secret `STAGING_EVIDENCE_KEY` with the exact same value.
4. **Verify:**
   - Unauthenticated `POST /api/staging-evidence/<sha>` returns `401` (or `404` if key is unset/<32 chars or called on Staging).
   - Unauthenticated `GET /admin/evidence/<sha>` returns `401` on Production and `302` to Production on Staging.
   - Signed-in Admin on `/admin#releases` automatically sees **Screens ↗** pointing to `/admin/evidence/<sha>` once a bundle is uploaded for `stagingGitSha`.

### Rotating the Key
1. Generate a new 64-char hex value with `openssl rand -hex 32`.
2. Update `STAGING_EVIDENCE_KEY` on Production Cloud Run (`great-minds`).
3. Immediately update the `STAGING_EVIDENCE_KEY` Actions secret in GitHub.
4. Optionally trigger `stage-evidence.yml` manually on the current Staging SHA to confirm `200 OK` uploads.

---

## 4. Production Environment Approvers

Production releases require human approval via the GitHub `production` environment protection rule.

### Adding a New Approver
1. **In the app (`/admin` → Admin Access):** Invite the person with their email address and GitHub username. They sign in with Google to accept admin access (which lets them view `/admin#releases` and `/admin/evidence/<sha>`).
2. **On GitHub (Repository Collaborators):** Add their GitHub username as a collaborator on `sivaedupuganti/chilling-with-chai` and wait for them to accept.
3. **On GitHub (Environment Reviewers):** Go to **Settings → Environments → `production` → Required reviewers** and add their GitHub username (GitHub allows up to 6 reviewers; 1 approval deploys).

### Removing an Approver
Removing an admin in `/admin` does **not** automatically update GitHub. You must remove them in all three places:
1. `/admin` → Admin Access → Remove admin.
2. GitHub **Settings → Environments → `production` → Required reviewers**.
3. GitHub **Settings → Collaborators and teams**.

---

## 5. Emergency Rollback

- **Standard rollback (preferred):** In GitHub **Actions → Publish → Run workflow**, enter the full 40-character commit SHA of a prior `passed-<sha>` build and approve the `production` deployment.
- **Immediate Cloud Run traffic switch (seconds):** From a workstation authenticated to `gcloud` with Production access:
  ```bash
  ./scripts/deploy_blue_green.sh --rollback
  ```
  Then revert the offending PR on `main` so the next Staging cut does not re-introduce it.
