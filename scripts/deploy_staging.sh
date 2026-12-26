#!/usr/bin/env bash
# Isolated Staging deployment script for Chilling with Chai (Cloud Run).
#
# Deploys either the current branch OR a combined throwaway preview of multiple open PRs
# to the dedicated `great-minds-staging` Cloud Run service (backed by the isolated
# `gs://great-minds-party-8472-staging-data` GCS bucket), never touching production
# `great-minds` or `gs://great-minds-party-8472-data`.
#
# Usage:
#   ./scripts/deploy_staging.sh                       # Test & deploy current branch to Staging
#   ./scripts/deploy_staging.sh --skip-tests          # Deploy current branch without re-running unit tests
#   ./scripts/deploy_staging.sh --skip-gameplay-tests # Skip post-deploy all-games multiplayer gameplay validation
#   ./scripts/deploy_staging.sh --pr 3                # Tag a single PR number on Staging
#   ./scripts/deploy_staging.sh --prs 3,4,7           # Merge & deploy a combined preview of PRs 3, 4, 7
#   ./scripts/deploy_staging.sh --all-open-prs        # Merge & deploy all healthy open PRs into a Staging preview
#   ./scripts/deploy_staging.sh --clear-promotion     # Clear all queued Mark Publish approvals in Staging
#   ./scripts/deploy_staging.sh --clear-prs 3,4       # Remove specific promoted PRs from Staging's queue

set -euo pipefail

SERVICE="great-minds-staging"
REGION="us-central1"
PROJECT="great-minds-party-8472"
STAGING_BUCKET="gs://great-minds-party-8472-staging-data"
STAGING_URL="https://great-minds-staging-4tmq3f3fcq-uc.a.run.app"
PRODUCTION_URL="https://chillinwithchai.fun"
REPO="sivaedupuganti/chilling-with-chai"
CONCURRENCY="400"
MEMORY="1Gi"
MAX_INSTANCES="1"

if [[ -x "/opt/homebrew/bin/python3.13" ]]; then
  export CLOUDSDK_PYTHON="/opt/homebrew/bin/python3.13"
fi

SKIP_TESTS="false"
SKIP_GAMEPLAY_TESTS="false"
VALIDATION_REPORT=""
CLEAR_PROMOTION="false"
CLEAR_PRS=""
ALL_OPEN_PRS="false"
PR_NUMBER=""
PRS_LIST=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-tests)
      SKIP_TESTS="true"
      shift
      ;;
    --skip-gameplay-tests)
      SKIP_GAMEPLAY_TESTS="true"
      shift
      ;;
    --validation-report)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for --validation-report" >&2
        exit 2
      fi
      VALIDATION_REPORT="$2"
      shift 2
      ;;
    --clear-promotion)
      CLEAR_PROMOTION="true"
      shift
      ;;
    --clear-prs)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for --clear-prs" >&2
        exit 2
      fi
      CLEAR_PRS="$2"
      shift 2
      ;;
    --all-open-prs)
      ALL_OPEN_PRS="true"
      shift
      ;;
    --pr)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for --pr" >&2
        exit 2
      fi
      PR_NUMBER="$2"
      shift 2
      ;;
    --prs)
      if [[ $# -lt 2 ]]; then
        echo "Missing value for --prs" >&2
        exit 2
      fi
      PRS_LIST="$2"
      shift 2
      ;;
    -h|--help)
      sed -n '2,18p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [[ "$CLEAR_PROMOTION" == "true" ]]; then
  echo "🧹 Clearing Staging publish approval in ${STAGING_BUCKET}/promotion_approval.json..."
  IDLE_JSON='{"status":"idle","revision":"","gitRef":"","gitSha":"","prNumber":"","approvedPrs":[],"approvedAt":0,"approvedBy":"","notes":""}'
  printf '%s\n' "$IDLE_JSON" | gcloud storage cp - "${STAGING_BUCKET}/promotion_approval.json" --project "$PROJECT" --content-type "application/json" --quiet
  echo "✅ Staging publish approval cleared."
  exit 0
fi

if [[ -n "$CLEAR_PRS" ]]; then
  echo "🧹 Removing promoted PR(s) (${CLEAR_PRS}) from ${STAGING_BUCKET}/promotion_approval.json..."
  EXISTING_JSON="$(gcloud storage cat "${STAGING_BUCKET}/promotion_approval.json" --project "$PROJECT" 2>/dev/null || echo '{}')"
  UPDATED_JSON="$(CLEAR_PRS="$CLEAR_PRS" python3 -c '
import json, os, sys
raw = sys.stdin.read().strip() or "{}"
try:
    data = json.loads(raw)
except Exception:
    data = {}
to_remove = {int(x.strip().lstrip("#")) for x in os.environ.get("CLEAR_PRS", "").replace(" ", ",").split(",") if x.strip().lstrip("#").isdigit()}
remaining = [p for p in (data.get("approvedPrs") or []) if isinstance(p, dict) and int(p.get("number") or 0) not in to_remove]
if not remaining:
    out = {"status": "idle", "revision": "", "gitRef": "", "gitSha": "", "prNumber": "", "approvedPrs": [], "approvedAt": 0, "approvedBy": "", "notes": ""}
else:
    data["status"] = "approved"
    data["approvedPrs"] = remaining
    data["prNumber"] = str(remaining[0]["number"])
    out = data
print(json.dumps(out))
' <<< "$EXISTING_JSON")"
  printf '%s\n' "$UPDATED_JSON" | gcloud storage cp - "${STAGING_BUCKET}/promotion_approval.json" --project "$PROJECT" --content-type "application/json" --quiet
  echo "✅ Updated Staging publish approval queue."
  exit 0
fi

DEPLOY_SOURCE="."
WORKTREE_DIR=""
cleanup_worktree() {
  if [[ -n "$WORKTREE_DIR" && -d "$WORKTREE_DIR" ]]; then
    git worktree remove --force "$WORKTREE_DIR" >/dev/null 2>&1 || rm -rf "$WORKTREE_DIR"
  fi
}
trap cleanup_worktree EXIT

STAGED_PR_NUMBERS=""
SKIPPED_PRS=""

if [[ "$ALL_OPEN_PRS" == "true" || -n "$PRS_LIST" ]]; then
  echo "🔄 Fetching latest origin refs for combined Staging preview..."
  git fetch origin --prune --quiet

  TARGET_PRS_JSON="$(PRS_LIST="$PRS_LIST" ALL_OPEN_PRS="$ALL_OPEN_PRS" REPO="$REPO" python3 -c '
import json, os, subprocess, sys
repo = os.environ["REPO"]
raw = subprocess.check_output(
    ["gh", "pr", "list", "--repo", repo, "--state", "open", "--limit", "30", "--json", "number,headRefName,title,labels"],
    text=True,
)
prs = json.loads(raw or "[]")
prs.sort(key=lambda p: int(p["number"]))
wanted_raw = os.environ.get("PRS_LIST", "").strip()
excluded_labels = {"release-rejected", "do-not-stage"}
if wanted_raw:
    wanted = {int(x.strip().lstrip("#")) for x in wanted_raw.replace(" ", ",").split(",") if x.strip().lstrip("#").isdigit()}
    prs = [p for p in prs if int(p["number"]) in wanted]
else:
    kept = []
    for p in prs:
        lbls = {str(l.get("name") or "").strip().lower() for l in (p.get("labels") or []) if isinstance(l, dict)}
        if lbls & excluded_labels:
            pnum = p.get("number")
            pref = p.get("headRefName")
            print(f"   ⏭️  Excluding PR #{pnum} ({pref}) due to label {sorted(lbls & excluded_labels)}", file=sys.stderr)
            continue
        kept.append(p)
    prs = kept
print(json.dumps(prs))
')"

  WORKTREE_DIR="$(mktemp -d "/tmp/cwc-staging-preview.XXXXXX")"
  rm -rf "$WORKTREE_DIR"
  git worktree add --detach "$WORKTREE_DIR" origin/main --quiet

  INCLUDED_ARR=()
  SKIPPED_ARR=()

  while IFS=$'\t' read -r pr_num pr_branch pr_title; do
    [[ -z "$pr_num" ]] && continue
    echo "   ➕ Merging PR #${pr_num} (${pr_branch}): ${pr_title}"
    if git -C "$WORKTREE_DIR" merge --no-edit "origin/${pr_branch}" >/dev/null 2>&1; then
      INCLUDED_ARR+=("$pr_num")
    else
      echo "   ⚠️  Skipping PR #${pr_num} (${pr_branch}) due to merge conflict with other staged PRs."
      git -C "$WORKTREE_DIR" merge --abort >/dev/null 2>&1 || true
      SKIPPED_ARR+=("$pr_num")
    fi
  done < <(python3 -c '
import json, sys
for p in json.load(sys.stdin):
    print(p["number"], p["headRefName"], p.get("title", ""), sep="\t")
' <<< "$TARGET_PRS_JSON")

  DEPLOY_SOURCE="$WORKTREE_DIR"
  GIT_SHA="$(git -C "$WORKTREE_DIR" rev-parse HEAD)"
  if [[ ${#INCLUDED_ARR[@]} -gt 0 ]]; then
    STAGED_PR_NUMBERS="$(IFS=,; echo "${INCLUDED_ARR[*]}")"
    if [[ ${#INCLUDED_ARR[@]} -eq 1 ]]; then
      PR_NUMBER="${INCLUDED_ARR[0]}"
      GIT_REF="$(python3 -c 'import json,sys; prs=json.load(sys.stdin); print(next((p["headRefName"] for p in prs if str(p["number"])==sys.argv[1]), "staging-preview"))' "$PR_NUMBER" <<< "$TARGET_PRS_JSON")"
    else
      PR_NUMBER=""
      GIT_REF="staging-preview"
    fi
  else
    PR_NUMBER=""
    GIT_REF="main"
  fi
  if [[ ${#SKIPPED_ARR[@]} -gt 0 ]]; then
    SKIPPED_PRS="$(IFS=,; echo "${SKIPPED_ARR[*]}")"
  fi

  if [[ "$SKIP_TESTS" != "true" ]]; then
    echo "🧪 Running unit tests on combined Staging preview..."
    (cd "$WORKTREE_DIR" && python3 -m unittest discover -s tests -v)
  fi
else
  if [[ "$SKIP_TESTS" != "true" ]]; then
    echo "🧪 Running unit tests before deploying to Staging..."
    python3 -m unittest discover -s tests -v
  fi

  GIT_REF="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
  GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo "")"

  if [[ -z "$PR_NUMBER" && "$GIT_REF" != "main" && "$GIT_REF" != "HEAD" ]] && command -v gh >/dev/null 2>&1; then
    PR_NUMBER="$(gh pr list --repo "$REPO" --head "$GIT_REF" --state open --json number --jq '.[0].number // ""' 2>/dev/null || true)"
  fi
  STAGED_PR_NUMBERS="$PR_NUMBER"
fi

echo "🧪 Deploying '${GIT_REF}' (${GIT_SHA:0:7}${STAGED_PR_NUMBERS:+, PR(s) #$STAGED_PR_NUMBERS}) to isolated Staging service '${SERVICE}'..."
gcloud run deploy "$SERVICE" \
  --source "$DEPLOY_SOURCE" \
  --region "$REGION" \
  --project "$PROJECT" \
  --concurrency "$CONCURRENCY" \
  --memory "$MEMORY" \
  --max-instances "$MAX_INSTANCES" \
  --update-env-vars "^@^APP_ENV=staging@ALLOW_ADMIN_PASSCODE_FALLBACK=0@PRODUCTION_URL=${PRODUCTION_URL}@STAGING_URL=${STAGING_URL}@STAGING_GIT_REF=${GIT_REF}@STAGING_GIT_SHA=${GIT_SHA}@STAGING_PR_NUMBER=${PR_NUMBER}@STAGING_PR_NUMBERS=${STAGED_PR_NUMBERS}" \
  --quiet

RESOLVED_URL="$(gcloud run services describe "$SERVICE" --region "$REGION" --project "$PROJECT" --format='value(status.url)')"
TARGET_URL="${RESOLVED_URL:-$STAGING_URL}"

echo "🔍 Smoke-testing Staging at: ${TARGET_URL}"
HEALTH_JSON="$(curl -fsS --max-time 15 "${TARGET_URL}/api/health")" || {
  echo "❌ Staging /api/health failed!" >&2
  exit 1
}
echo "   /api/health -> ${HEALTH_JSON}"

GAMES_COUNT="$(curl -fsS --max-time 15 "${TARGET_URL}/api/arcade/games" | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d.get('games', [])))")" || {
  echo "❌ Staging /api/arcade/games failed!" >&2
  exit 1
}
if [[ "${GAMES_COUNT:-0}" -lt 5 ]]; then
  echo "❌ Staging returned only ${GAMES_COUNT:-0} games!" >&2
  exit 1
fi
echo "   /api/arcade/games -> ${GAMES_COUNT} published games OK"

GAMEPLAY_OK="skipped"
if [[ "$SKIP_GAMEPLAY_TESTS" != "true" ]]; then
  REPORT_FILE="${VALIDATION_REPORT:-$(mktemp "/tmp/cwc-staging-validation.XXXXXX.json")}"
  echo ""
  echo "🎮 Running all-games live multiplayer gameplay validation against Staging..."
  if python3 scripts/validate_gameplay.py --base-url "$TARGET_URL" --report "$REPORT_FILE"; then
    GAMEPLAY_OK="passed"
  else
    GAMEPLAY_OK="failed"
  fi
  if [[ -f "$REPORT_FILE" ]]; then
    echo "📤 Uploading staging_validation.json receipt to ${STAGING_BUCKET}..."
    gcloud storage cp "$REPORT_FILE" "${STAGING_BUCKET}/staging_validation.json" \
      --project "$PROJECT" --content-type "application/json" --quiet || true
  fi
  if [[ "$GAMEPLAY_OK" != "passed" ]]; then
    echo ""
    echo "❌ Staging multiplayer gameplay validation FAILED!" >&2
    echo "   Staging URL: ${TARGET_URL}" >&2
    echo "   Report JSON: ${REPORT_FILE}" >&2
    echo "   Diagnose suspect PRs: python3 scripts/release_pipeline.py diagnose --report ${REPORT_FILE}" >&2
    exit 1
  fi
fi

echo ""
echo "✅ Isolated Staging deployment complete!"
echo "   Staging URL:       ${TARGET_URL}"
echo "   Release Manager:   ${PRODUCTION_URL}/admin#releases"
echo "   Ref / Commit:      ${GIT_REF} (${GIT_SHA:0:7})"
echo "   Gameplay Gate:     ${GAMEPLAY_OK}"
if [[ -n "$STAGED_PR_NUMBERS" ]]; then
  echo "   Included PR(s):    #${STAGED_PR_NUMBERS//,/, #}"
fi
if [[ -n "$SKIPPED_PRS" ]]; then
  echo "   Skipped (conflict):#${SKIPPED_PRS//,/, #}"
fi
