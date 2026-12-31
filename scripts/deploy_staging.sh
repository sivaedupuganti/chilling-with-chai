#!/usr/bin/env bash
# Builds this checkout, puts it on Staging and plays every game there. stage.yml runs this for `main`.
# A build that passes gets the tag `passed-<commit>`. Only such a build can go to Production.
#
# --put-back SHA   Shows a version again that passed before, without building or testing it. stage.yml uses this when
#                  an update failed while that version still waits for approval.
set -euo pipefail

SERVICE="great-minds-staging"
REGION="us-central1"
PROJECT="great-minds-party-8472"
IMAGE="us-central1-docker.pkg.dev/$PROJECT/staging/chilling-with-chai"
STAGING_URL="https://great-minds-staging-4tmq3f3fcq-uc.a.run.app"
PRODUCTION_URL="https://chillinwithchai.fun"

# Puts the build with the tag $1 of version $2 on Staging, and makes sure that it answers.
show() {
  local answer
  gcloud run deploy "$SERVICE" --image "$IMAGE:$1" --region "$REGION" --project "$PROJECT" \
    --concurrency 400 --memory 1Gi --max-instances 1 --quiet \
    --update-env-vars "APP_ENV=staging,ALLOW_ADMIN_PASSCODE_FALLBACK=0,PRODUCTION_URL=$PRODUCTION_URL,STAGING_URL=$STAGING_URL,STAGING_GIT_REF=main,STAGING_GIT_SHA=$2,STAGING_BASE_SHA=$2,STAGING_PR_NUMBER=,STAGING_PR_NUMBERS=,STAGING_PR_SHAS=,STAGING_SKIPPED_PRS="
  answer="$(curl -fsS --max-time 15 "$STAGING_URL/api/health")"
  grep -q "\"gitSha\": *\"$2\"" <<< "$answer" || { echo "❌ Staging does not serve ${2:0:7}: $answer" >&2; exit 1; }
}

case "${1:-}" in
  --put-back)
    [[ "${2:-}" =~ ^[0-9a-f]{40}$ ]] || { echo "Give the full commit id of a version that passed." >&2; exit 2; }
    echo "⏪ Putting ${2:0:7} back on Staging..."
    show "passed-$2" "$2"
    exit 0
    ;;
  "") ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac

SHA="$(git rev-parse HEAD)"
echo "🧪 Deploying ${SHA:0:7} to Staging..."
docker build --quiet --platform linux/amd64 --tag "$IMAGE:$SHA" .
docker push --quiet "$IMAGE:$SHA"
show "$SHA" "$SHA"

echo "🎮 Playing every game on Staging..."
python3 scripts/validate_gameplay.py --base-url "$STAGING_URL"

docker tag "$IMAGE:$SHA" "$IMAGE:passed-$SHA"
docker push --quiet "$IMAGE:passed-$SHA"
echo "✅ ${SHA:0:7} passed on Staging."
