#!/usr/bin/env bash
# Isolated Staging deployment script for Chilling with Chai (Cloud Run).
#
# Deploys the current branch to the dedicated `great-minds-staging` Cloud Run service
# (backed by the isolated `gs://great-minds-party-8472-staging-data` GCS bucket),
# never touching production `great-minds` or `gs://great-minds-party-8472-data`.
#
# Usage:
#   ./scripts/deploy_staging.sh                    # Run tests, deploy current branch to Staging, smoke-test
#   ./scripts/deploy_staging.sh --skip-tests       # Deploy current branch without re-running unit tests
#   ./scripts/deploy_staging.sh --pr 3             # Explicitly tag PR number on Staging
#   ./scripts/deploy_staging.sh --clear-promotion  # Clear pending Mark Publish approval in Staging bucket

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
CLEAR_PROMOTION="false"
PR_NUMBER=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --skip-tests)
      SKIP_TESTS="true"
      shift
      ;;
    --clear-promotion)
      CLEAR_PROMOTION="true"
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
    -h|--help)
      sed -n '2,14p' "$0"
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
  IDLE_JSON='{"status":"idle","revision":"","gitRef":"","gitSha":"","prNumber":"","approvedAt":0,"approvedBy":"","notes":""}'
  printf '%s\n' "$IDLE_JSON" | gcloud storage cp - "${STAGING_BUCKET}/promotion_approval.json" --project "$PROJECT" --content-type "application/json" --quiet
  echo "✅ Staging publish approval cleared."
  exit 0
fi

if [[ "$SKIP_TESTS" != "true" ]]; then
  echo "🧪 Running unit tests before deploying to Staging..."
  python3 -m unittest discover -s tests -v
fi

GIT_REF="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo "")"

if [[ -z "$PR_NUMBER" && "$GIT_REF" != "main" && "$GIT_REF" != "HEAD" ]] && command -v gh >/dev/null 2>&1; then
  PR_NUMBER="$(gh pr list --repo "$REPO" --head "$GIT_REF" --state open --json number --jq '.[0].number // ""' 2>/dev/null || true)"
fi

echo "🧪 Deploying branch '${GIT_REF}' (${GIT_SHA:0:7}${PR_NUMBER:+, PR #$PR_NUMBER}) to isolated Staging service '${SERVICE}'..."
gcloud run deploy "$SERVICE" \
  --source . \
  --region "$REGION" \
  --project "$PROJECT" \
  --concurrency "$CONCURRENCY" \
  --memory "$MEMORY" \
  --max-instances "$MAX_INSTANCES" \
  --update-env-vars "APP_ENV=staging,ALLOW_ADMIN_PASSCODE_FALLBACK=1,PRODUCTION_URL=${PRODUCTION_URL},STAGING_URL=${STAGING_URL},STAGING_GIT_REF=${GIT_REF},STAGING_GIT_SHA=${GIT_SHA},STAGING_PR_NUMBER=${PR_NUMBER}" \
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

echo ""
echo "✅ Isolated Staging deployment complete!"
echo "   Staging URL:       ${TARGET_URL}"
echo "   Staging Admin URL: ${TARGET_URL}/admin"
echo "   Branch / Commit:   ${GIT_REF} (${GIT_SHA:0:7})${PR_NUMBER:+ · PR #$PR_NUMBER}"
