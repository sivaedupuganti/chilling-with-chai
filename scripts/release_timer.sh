#!/usr/bin/env bash
# Creates, or updates, the Google Cloud Scheduler job that starts the release cut every hour
# (.github/workflows/cut.yml). GitHub's own timer is often hours late. Admin runs this once on a computer
# signed in to Google Cloud, and again when the GitHub token expires (docs/RELEASE_PROCESS.md).
#
# The token is a fine-grained personal access token for this repository only, with "Actions: Read and
# write" and nothing else. It cannot approve a release, which needs "Deployments". It is kept in the job,
# where people with access to the Google Cloud project can read it.
set -euo pipefail

PROJECT="great-minds-party-8472"
LOCATION="us-central1"
JOB="release-cut"
REPO="sivaedupuganti/chilling-with-chai"
SCHEDULE="23 * * * *"
URI="https://api.github.com/repos/$REPO/actions/workflows/cut.yml/dispatches"

read -rsp "Paste the GitHub token (it is not shown): " TOKEN
echo
[[ "$TOKEN" == github_pat_* ]] || { echo "❌ That is not a fine-grained token (it starts with github_pat_)." >&2; exit 1; }

gcloud services enable cloudscheduler.googleapis.com --project "$PROJECT"

HEADERS="Authorization=Bearer $TOKEN,Accept=application/vnd.github+json,Content-Type=application/json"
if gcloud scheduler jobs describe "$JOB" --location "$LOCATION" --project "$PROJECT" >/dev/null 2>&1; then
  ACTION=update HEADER_FLAG=--update-headers
else
  ACTION=create HEADER_FLAG=--headers
fi
# gcloud prints the job, with its headers, so its output is not shown.
gcloud scheduler jobs "$ACTION" http "$JOB" --location "$LOCATION" --project "$PROJECT" \
  --schedule "$SCHEDULE" --time-zone "Etc/UTC" --uri "$URI" --http-method POST \
  "$HEADER_FLAG" "$HEADERS" --message-body '{"ref":"main"}' --quiet >/dev/null

echo "Starting it once, to check the token..."
gcloud scheduler jobs run "$JOB" --location "$LOCATION" --project "$PROJECT" >/dev/null
sleep 20
echo "Done. Look for a new run at https://github.com/$REPO/actions/workflows/cut.yml"
echo "If there is none, the token is wrong: run this script again."
