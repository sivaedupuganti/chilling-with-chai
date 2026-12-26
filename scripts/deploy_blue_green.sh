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
#   ./scripts/deploy_blue_green.sh                       # Full blue/green deploy + Green gameplay gate + promote
#   ./scripts/deploy_blue_green.sh --from-origin-main    # Build & test in a clean temp worktree off origin/main
#   ./scripts/deploy_blue_green.sh --wait                # Wait until activeRooms == 0 before cutover
#   ./scripts/deploy_blue_green.sh --stage-only          # Deploy & verify Green without shifting traffic
#   ./scripts/deploy_blue_green.sh --promote             # Promote already-staged Green to 100%
#   ./scripts/deploy_blue_green.sh --rollback            # Instantly roll back 100% traffic to Blue
#   ./scripts/deploy_blue_green.sh --skip-gameplay-tests # Skip live Green multiplayer gameplay validation
#   ./scripts/deploy_blue_green.sh --clear-promotion     # Clear queued publish approvals on Production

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
SKIP_GAMEPLAY_TESTS="false"
FROM_ORIGIN_MAIN="false"
CLEAR_PROMOTION="false"

for arg in "$@"; do
  case "$arg" in
    --wait) WAIT_FOR_IDLE="true" ;;
    --stage-only) MODE="stage" ;;
    --promote) MODE="promote" ;;
    --rollback) MODE="rollback" ;;
    --skip-tests) SKIP_TESTS="true" ;;
    --skip-gameplay-tests) SKIP_GAMEPLAY_TESTS="true" ;;
    --from-origin-main) FROM_ORIGIN_MAIN="true" ;;
    --clear-promotion) CLEAR_PROMOTION="true" ;;
    -h|--help)
      sed -n '2,25p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

WORKTREE_DIR=""
cleanup_worktree() {
  if [[ -n "$WORKTREE_DIR" && -d "$WORKTREE_DIR" ]]; then
    git worktree remove --force "$WORKTREE_DIR" >/dev/null 2>&1 || rm -rf "$WORKTREE_DIR"
  fi
}
trap cleanup_worktree EXIT

get_live_revision() {
  gcloud run services describe "$SERVICE" \
    --region "$REGION" --project "$PROJECT" \
    --format="json" | python3 -c "
import json, sys
svc = json.load(sys.stdin)
traffic = svc.get('status', {}).get('traffic', [])
best = max(traffic, key=lambda t: int(t.get('percent') or 0), default={})
print(best.get('revisionName', ''))
"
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
  DEPLOY_SOURCE="."
  if [[ "$FROM_ORIGIN_MAIN" == "true" ]]; then
    echo "🔄 Fetching latest origin/main into an isolated temp worktree..."
    git fetch origin main --prune --quiet
    WORKTREE_DIR="$(mktemp -d "/tmp/cwc-prod-deploy.XXXXXX")"
    rm -rf "$WORKTREE_DIR"
    git worktree add --detach "$WORKTREE_DIR" origin/main --quiet
    DEPLOY_SOURCE="$WORKTREE_DIR"
    GIT_REF="main"
    GIT_SHA="$(git -C "$WORKTREE_DIR" rev-parse HEAD)"
  else
    GIT_REF="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo main)"
    GIT_SHA="$(git rev-parse HEAD 2>/dev/null || echo "")"
  fi

  if [[ "$SKIP_TESTS" != "true" ]]; then
    echo "🧪 Running unit tests before staging Green..."
    (cd "$DEPLOY_SOURCE" && STAGING_URL="" python3 -m unittest discover -s tests -v)
  fi

  CURRENT_REV="$(get_live_revision)"
  if [[ -n "$CURRENT_REV" ]]; then
    echo "🔵 Pinning current live revision ($CURRENT_REV) as tag 'blue'..."
    gcloud run services update-traffic "$SERVICE" \
      --region "$REGION" --project "$PROJECT" \
      --set-tags "blue=${CURRENT_REV}" --quiet
  fi

  echo "🟢 Building & staging new revision (${GIT_REF} @ ${GIT_SHA:0:7}) with --no-traffic --tag green..."
  gcloud run deploy "$SERVICE" \
    --source "$DEPLOY_SOURCE" \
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

  if [[ "$SKIP_GAMEPLAY_TESTS" != "true" ]]; then
    echo "🎮 Running all-games live multiplayer gameplay validation against isolated Green..."
    if ! python3 scripts/validate_gameplay.py --base-url "$GREEN_URL"; then
      echo "❌ Green multiplayer gameplay validation FAILED! Aborting — Blue remains 100% live." >&2
      exit 1
    fi
  fi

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
  WAIT_MAX_SECONDS="${WAIT_MAX_SECONDS:-600}"
  WAIT_STARTED_AT="$(date +%s)"
  echo "⏳ Waiting for active live players on Blue to finish (--wait, max ${WAIT_MAX_SECONDS}s)..."
  while true; do
    INFO="$(curl -fsS --max-time 10 "${LIVE_DOMAIN}/api/health" 2>/dev/null || echo '{"activeRooms":0,"activePlayers":0,"activeSse":0}')"
    read -r ACTIVE_ROOMS ACTIVE_PLAYERS ACTIVE_SSE <<< "$(echo "$INFO" | python3 -c "import json,sys; d=json.load(sys.stdin); print(int(d.get('activeRooms', 0) or 0), int(d.get('activePlayers', 0) or 0), int(d.get('activeSse', 0) or 0))")"
    if [[ "$ACTIVE_ROOMS" -eq 0 ]] || [[ "$ACTIVE_PLAYERS" -eq 0 && "$ACTIVE_SSE" -eq 0 ]]; then
      echo "   Idle window reached (${ACTIVE_ROOMS} room(s), ${ACTIVE_PLAYERS} player(s), ${ACTIVE_SSE} SSE) — safe to switch!"
      break
    fi
    ELAPSED="$(( $(date +%s) - WAIT_STARTED_AT ))"
    if [[ "$ELAPSED" -ge "$WAIT_MAX_SECONDS" ]]; then
      echo "   Reached --wait cap (${ELAPSED}s); rooms persist via /data/rooms/ for seamless Green hydration — proceeding with cutover."
      sleep 3
      break
    fi
    echo "   Currently active: ${ACTIVE_ROOMS} room(s), ${ACTIVE_PLAYERS} player(s), ${ACTIVE_SSE} SSE... checking again in 10s"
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

echo "✅ Gate 4: Verifying live production domain ($LIVE_DOMAIN) with auto-rollback watchdog..."
rollback_on_cutover_failure() {
  echo "❌ Post-cutover verification FAILED on $LIVE_DOMAIN — auto-rolling back 100% traffic to Blue!" >&2
  gcloud run services update-traffic "$SERVICE" \
    --region "$REGION" --project "$PROJECT" \
    --to-tags blue=100 --quiet || true
  echo "⏪ Rolled back to Blue. Live health:" >&2
  check_health_url "$LIVE_DOMAIN" || true
  exit 1
}

LIVE_HEALTH="$(check_health_url "$LIVE_DOMAIN")" || rollback_on_cutover_failure
LIVE_OK="$(python3 -c 'import json,sys; d=json.loads(sys.stdin.read()); print("ok" if d.get("status")=="ok" and not d.get("draining") else "bad")' <<< "$LIVE_HEALTH" 2>/dev/null || echo bad)"
if [[ "$LIVE_OK" != "ok" ]]; then
  rollback_on_cutover_failure
fi
LIVE_GAMES="$(curl -fsS --max-time 10 "${LIVE_DOMAIN}/api/arcade/games" | python3 -c "import json,sys; d=json.load(sys.stdin); print(len(d.get('games', [])))" 2>/dev/null || echo 0)"
if [[ "${LIVE_GAMES:-0}" -lt 8 ]]; then
  rollback_on_cutover_failure
fi
echo "$LIVE_HEALTH" | python3 -m json.tool
echo "   /api/arcade/games -> ${LIVE_GAMES} published games OK"
echo ""
echo "🎉 Blue/Green cutover complete!"
echo "   Instant rollback if needed: ./scripts/deploy_blue_green.sh --rollback"
