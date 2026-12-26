#!/usr/bin/env bash
# Zero-downtime Blue/Green deployment script for Chilling with Chai (Cloud Run).
#
# How it keeps players online with zero downtime:
#   1. Tags the currently serving revision as `blue` (instant rollback target).
#   2. Deploys the new build with `--no-traffic --tag green` (production stays 100% on Blue).
#   3. Smoke-tests the isolated Green preview URL (/api/health + /api/arcade/games).
#      If Green fails, aborts immediately without touching Blue.
#   4. Optionally waits (`--wait`) until active live rooms finish between games;
#      even on immediate switch, active rooms persist via /data/rooms/<CODE>.json
#      so Green seamlessly hydrates live rooms on reconnect.
#   5. Flips 100% traffic to `green` while keeping `blue` tagged at 0% for instant rollback.
#
# Usage:
#   ./scripts/deploy_blue_green.sh              # Full blue/green deploy + promote
#   ./scripts/deploy_blue_green.sh --wait       # Wait until activeRooms == 0 before cutover
#   ./scripts/deploy_blue_green.sh --stage-only # Deploy & verify Green without shifting traffic
#   ./scripts/deploy_blue_green.sh --promote    # Promote already-staged Green to 100%
#   ./scripts/deploy_blue_green.sh --rollback   # Instantly roll back 100% traffic to Blue
#   ./scripts/deploy_blue_green.sh --clear-promotion  # Clear queued 6 PM publish approvals on Production

set -euo pipefail

SERVICE="great-minds"
REGION="us-central1"
PROJECT="great-minds-party-8472"
PROD_BUCKET="gs://great-minds-party-8472-data"
LIVE_DOMAIN="https://chillinwithchai.fun"
STAGING_URL="https://great-minds-staging-4tmq3f3fcq-uc.a.run.app"
CONCURRENCY="400"
MEMORY="1Gi"
MAX_INSTANCES="1"

if [[ -x "/opt/homebrew/bin/python3.13" ]]; then
  export CLOUDSDK_PYTHON="/opt/homebrew/bin/python3.13"
fi

MODE="deploy"
WAIT_FOR_IDLE="false"
SKIP_TESTS="false"
CLEAR_PROMOTION="false"

for arg in "$@"; do
  case "$arg" in
    --wait) WAIT_FOR_IDLE="true" ;;
    --stage-only) MODE="stage" ;;
    --promote) MODE="promote" ;;
    --rollback) MODE="rollback" ;;
    --skip-tests) SKIP_TESTS="true" ;;
    --clear-promotion) CLEAR_PROMOTION="true" ;;
    -h|--help)
      sed -n '2,23p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

get_live_revision() {
  gcloud run services describe "$SERVICE" \
    --region "$REGION" --project "$PROJECT" \
    --format="value(status.traffic[0].revisionName)"
}

get_tag_url() {
  local tag="$1"
  gcloud run services describe "$SERVICE" \
    --region "$REGION" --project "$PROJECT" \
    --format="json" | python3 -c "
import json, sys
svc = json.load(sys.stdin)
for t in svc.get('status', {}).get('traffic', []):
    if t.get('tag') == '$tag' and t.get('url'):
        print(t['url'])
        break
"
}

check_health_url() {
  local url="$1"
  curl -fsS --max-time 10 "${url}/api/health"
}

if [[ "$CLEAR_PROMOTION" == "true" ]]; then
  echo "🧹 Clearing Production 6 PM publish approval in ${PROD_BUCKET}/promotion_approval.json..."
  IDLE_JSON='{"status":"idle","revision":"","gitRef":"","gitSha":"","prNumber":"","approvedPrs":[],"approvedAt":0,"approvedBy":"","notes":""}'
  printf '%s\n' "$IDLE_JSON" | gcloud storage cp - "${PROD_BUCKET}/promotion_approval.json" --project "$PROJECT" --content-type "application/json" --quiet
  echo "✅ Production publish approval cleared."
  exit 0
fi

if [[ "$MODE" == "rollback" ]]; then
  echo "⏪ Rolling back 100% traffic to tagged 'blue' revision..."
  gcloud run services update-traffic "$SERVICE" \
    --region "$REGION" --project "$PROJECT" \
    --to-tags blue=100 --quiet
  echo "✅ Rollback complete. Live health:"
  check_health_url "$LIVE_DOMAIN" | python3 -m json.tool
  exit 0
fi

if [[ "$MODE" == "deploy" || "$MODE" == "stage" ]]; then
  if [[ "$SKIP_TESTS" != "true" ]]; then
    echo "🧪 Running unit tests before staging Green..."
    python3 -m unittest discover -s tests -v
  fi

  CURRENT_REV="$(get_live_revision)"
  if [[ -n "$CURRENT_REV" ]]; then
    echo "🔵 Pinning current live revision ($CURRENT_REV) as tag 'blue'..."
    gcloud run services update-traffic "$SERVICE" \
      --region "$REGION" --project "$PROJECT" \
      --set-tags "blue=${CURRENT_REV}" --quiet
  fi

  GIT_REF="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo main)"
  GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo "")"

  echo "🟢 Building & staging new revision with --no-traffic --tag green..."
  gcloud run deploy "$SERVICE" \
    --source . \
    --region "$REGION" \
    --project "$PROJECT" \
    --no-traffic \
    --tag green \
    --concurrency "$CONCURRENCY" \
    --memory "$MEMORY" \
    --max-instances "$MAX_INSTANCES" \
    --update-env-vars "APP_ENV=production,PRODUCTION_URL=${LIVE_DOMAIN},STAGING_URL=${STAGING_URL},DEPLOY_GIT_REF=${GIT_REF},DEPLOY_GIT_SHA=${GIT_SHA}" \
    --quiet

  GREEN_URL="$(get_tag_url green)"
  if [[ -z "$GREEN_URL" ]]; then
    echo "❌ Could not resolve Green preview URL. Production Blue was NOT touched." >&2
    exit 1
  fi
  echo "🔍 Smoke-testing Green at: $GREEN_URL"

  HEALTH_JSON="$(check_health_url "$GREEN_URL")" || {
    echo "❌ Green /api/health failed! Aborting — Blue remains 100% live." >&2
    exit 1
  }
  echo "   /api/health -> $HEALTH_JSON"

  GAMES_COUNT="$(curl -fsS --max-time 10 "${GREEN_URL}/api/arcade/games" | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d.get('games', [])))")" || {
    echo "❌ Green /api/arcade/games failed! Aborting — Blue remains 100% live." >&2
    exit 1
  }
  if [[ "${GAMES_COUNT:-0}" -lt 5 ]]; then
    echo "❌ Green returned only ${GAMES_COUNT:-0} games! Aborting — Blue remains 100% live." >&2
    exit 1
  fi
  echo "   /api/arcade/games -> ${GAMES_COUNT} published games OK"

  if [[ "$MODE" == "stage" ]]; then
    echo ""
    echo "✅ Green is staged & verified (0% live traffic)."
    echo "   Preview URL: $GREEN_URL"
    echo "   Promote when ready: ./scripts/deploy_blue_green.sh --promote"
    exit 0
  fi
fi

# --- Promote Green -> 100% traffic ---
if [[ "$WAIT_FOR_IDLE" == "true" ]]; then
  echo "⏳ Waiting for active live rooms on Blue to finish (--wait)..."
  while true; do
    INFO="$(curl -fsS --max-time 10 "${LIVE_DOMAIN}/api/health" 2>/dev/null || echo '{"activeRooms":0,"activePlayers":0}')"
    ACTIVE_ROOMS="$(echo "$INFO" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('activeRooms', 0))")"
    ACTIVE_PLAYERS="$(echo "$INFO" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('activePlayers', 0))")"
    if [[ "$ACTIVE_ROOMS" -eq 0 ]]; then
      echo "   0 active rooms — safe window reached!"
      break
    fi
    echo "   Currently active: ${ACTIVE_ROOMS} room(s), ${ACTIVE_PLAYERS} player(s)... checking again in 10s"
    sleep 10
  done
else
  # Allow 3 seconds so Blue's 2s snapshot ticker flushes any in-flight room state to /data/rooms/
  echo "💾 Waiting 3s for active room snapshot flush before cutover..."
  sleep 3
fi

echo "🚀 Switching 100% traffic to Green (keeping Blue tagged at 0% for instant rollback)..."
gcloud run services update-traffic "$SERVICE" \
  --region "$REGION" --project "$PROJECT" \
  --to-tags green=100 --quiet

echo "✅ Verifying live production domain ($LIVE_DOMAIN)..."
check_health_url "$LIVE_DOMAIN" | python3 -m json.tool
echo ""
echo "🎉 Blue/Green cutover complete!"
echo "   Instant rollback if needed: ./scripts/deploy_blue_green.sh --rollback"
