#!/usr/bin/env bash
# First step of publish.yml: checks that $VERSION can be offered to the owner, writes what it changes to
# the run's summary, and cancels requests that it replaces. It never releases anything.
set -euo pipefail

API="repos/$GITHUB_REPOSITORY"
stop() { echo "::error::$1" >&2; exit 1; }

[[ "$VERSION" =~ ^[0-9a-f]{40}$ ]] && git merge-base --is-ancestor "$VERSION" HEAD ||
  stop "$VERSION is not a full commit id on main"

# Without this rule GitHub would release right away instead of waiting.
reviewers="$(gh api "$API/environments/production" --jq '[.protection_rules[] | select(.type == "required_reviewers") | .reviewers[].reviewer.id] | join(",")')"
[[ -n "$reviewers" && "$reviewers" == "$GITHUB_REPOSITORY_OWNER_ID" ]] ||
  stop "The production environment must have the repository owner as its only required reviewer. Nothing was released."

live="$(curl -fsS --max-time 20 https://chillinwithchai.fun/api/health | python3 -c 'import json, sys; print(json.load(sys.stdin)["gitSha"])' 2>/dev/null || true)"
git cat-file -e "$live^{commit}" 2>/dev/null || live=""
# The list must never stop a request, so the commits stand in for it if it cannot be made.
list_changes() { python3 "$(dirname "$0")/release_changes.py" "$1" "$2" || git log --first-parent --format='- %s' "$1..$2"; }
includes_live() { [[ -n "$live" ]] && git merge-base --is-ancestor "$live" "$1"; }
{
  echo "## Version ${VERSION:0:7}"
  echo "Try it on [Staging](https://great-minds-staging-4tmq3f3fcq-uc.a.run.app), then approve or reject it here."
  echo
  if [[ -z "$live" ]]; then
    echo "**The live site did not say which version it runs**, so the changes cannot be listed."
  elif [[ "$live" == "$VERSION" ]]; then
    echo "This version is already live."
  elif includes_live "$VERSION"; then
    echo "### What you approve"
    echo "New since the live version:"
    list_changes "$live" "$VERSION"
  else
    echo "**This goes back to an older version.** Staging shows a newer one. It removes:"
    list_changes "$VERSION" "$live"
  fi
} >> "$GITHUB_STEP_SUMMARY"

# Only requests to go forward are replaced. A request to go back stays until the owner decides.
gh api "$API/actions/workflows/publish.yml/runs?status=waiting&per_page=100" --jq '.workflow_runs[] | "\(.id) \(.display_title)"' |
  while read -r id title; do
    version="${title##* }" # a title ends with its version
    if (( id < GITHUB_RUN_ID )) && includes_live "$version" 2>/dev/null; then
      echo "Cancelling the older request for ${version:0:7}"
      gh api -X POST "$API/actions/runs/$id/cancel" || true # it may have just been approved
    fi
  done
