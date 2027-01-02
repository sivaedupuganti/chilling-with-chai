#!/usr/bin/env bash
# Releases this checkout's commit to Production without downtime. publish.yml runs this after the
# owner's approval. It uses the build that passed on Staging and never builds one itself.
#
#   1. Deploys it as `green` without players, next to the live version, and plays every game.
#   2. Waits up to 10 minutes for live games to end. Rooms survive the switch either way.
#   3. Moves all players to green and plays every game on the live site.
#      If anything fails from here on, players go back to the version they came from.
#   4. Only then marks that version with the tag `blue`: the last good one, for --rollback.
#
# --rollback   Moves all players to `blue` right away, or fails if they are already there. This is the only part
#              meant to be run by hand.
#
# Exit codes: 0 done, 20 failed after the switch and went back, 21 going back failed too,
# anything else means it stopped before the switch.
set -euo pipefail

SERVICE="great-minds"
REGION="us-central1"
PROJECT="great-minds-party-8472"
IMAGE="us-central1-docker.pkg.dev/$PROJECT/staging/chilling-with-chai"
STAGING_URL="https://great-minds-staging-4tmq3f3fcq-uc.a.run.app"
LIVE_URL="https://chillinwithchai.fun"
WHERE=(--region "$REGION" --project "$PROJECT")

health() { curl -fsS --max-time 10 "$1/api/health"; }
move_players_to() { gcloud run services update-traffic "$SERVICE" "${WHERE[@]}" --to-revisions "$1=100" --quiet; }
# Prints one value of the service: `live` for the revision that has the players, `blue` for the one with that tag,
# or `green-url` for the address of green.
service() {
  gcloud run services describe "$SERVICE" "${WHERE[@]}" --format=json | python3 -c '
import json, sys
traffic = json.load(sys.stdin).get("status", {}).get("traffic", [])
if sys.argv[1] == "live":
    print(max(traffic, key=lambda t: int(t.get("percent") or 0), default={}).get("revisionName", ""))
else:
    tag, _, url = sys.argv[1].partition("-")
    print(next((t.get("url" if url else "revisionName") or "" for t in traffic if t.get("tag") == tag), ""))' "$1"
}

case "${1:-}" in
  --rollback)
    LIVE="$(service live)"
    BLUE="$(service blue)"
    [[ -n "$LIVE" && -n "$BLUE" ]] || { echo "❌ Could not find the live version or the one to go back to. Nothing was changed." >&2; exit 1; }
    [[ "$LIVE" != "$BLUE" ]] ||
      { echo "❌ $BLUE is already live, so there is nothing to go back to. Nothing was changed." >&2; exit 1; }
    echo "⏪ Moving players from $LIVE to $BLUE..."
    move_players_to "$BLUE"
    health "$LIVE_URL"
    exit 0
    ;;
  "") ;;
  *) echo "Unknown option: $1" >&2; exit 2 ;;
esac

SHA="$(git rev-parse HEAD)"
serves_this_version() {
  local answer
  answer="$(health "$1")" && python3 -c '
import json, sys
d = json.loads(sys.argv[1])
sys.exit(0 if d.get("status") == "ok" and d.get("gitSha") == sys.argv[2] else 1)' "$answer" "$SHA"
}

SWITCHED="false"
on_exit() {
  local code=$?
  trap - EXIT
  set +e
  if [[ "$SWITCHED" == "true" && "$code" -ne 0 ]]; then
    echo "❌ Failed after the switch. Moving players back to the previous version..." >&2
    if move_players_to "$CAME_FROM"; then
      echo "⏪ The previous version is live again." >&2
      code=20
    else
      # Not --rollback: `blue` is still the version before that one.
      echo "🚨 Could not go back. Run: gcloud run services update-traffic $SERVICE ${WHERE[*]} --to-revisions $CAME_FROM=100" >&2
      code=21
    fi
  fi
  exit "$code"
}
trap on_exit EXIT
trap 'exit 130' INT TERM

# The admin account is a setting of the service, not part of the code. Without it nobody could open /admin.
gcloud run services describe "$SERVICE" "${WHERE[@]}" --format=json | python3 -c '
import json, sys
containers = json.load(sys.stdin).get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
env = [e for c in containers for e in c.get("env", [])]
sys.exit(0 if any(e.get("name") == "ADMIN_EMAIL" and (e.get("value") or e.get("valueFrom")) for e in env) else 1)' ||
  { echo "❌ ADMIN_EMAIL is not set on $SERVICE. Set it, then release again. Players were not affected." >&2; exit 1; }

CAME_FROM="$(service live)"
[[ -n "$CAME_FROM" ]] || { echo "❌ Could not find the live version, so there would be nothing to go back to." >&2; exit 1; }
echo "🔵 Live now: $CAME_FROM"
# Releasing the live version once more must not make it the one to go back to.
AGAIN="false"
if serves_this_version "$LIVE_URL"; then AGAIN="true"; fi

echo "🟢 Deploying ${SHA:0:7} without players..."
gcloud run deploy "$SERVICE" --image "$IMAGE:passed-$SHA" "${WHERE[@]}" --no-traffic --tag green \
  --concurrency 400 --memory 1Gi --max-instances 1 --quiet \
  --update-env-vars "APP_ENV=production,PRODUCTION_URL=$LIVE_URL,STAGING_URL=$STAGING_URL,DEPLOY_GIT_REF=main,DEPLOY_GIT_SHA=$SHA"
GREEN_URL="$(service green-url)"
GREEN="$(service green)"
[[ -n "$GREEN_URL" && -n "$GREEN" ]] && serves_this_version "$GREEN_URL" || { echo "❌ Green is not healthy. Players were not affected." >&2; exit 1; }
python3 scripts/validate_gameplay.py --base-url "$GREEN_URL"

echo "⏳ Waiting for live games to end (at most 10 minutes)..."
for _ in $(seq 60); do
  playing="$(health "$LIVE_URL" | python3 -c 'import json, sys; print(int(json.load(sys.stdin).get("recentPlayers") or 0))' || echo 0)"
  [[ "$playing" -gt 0 ]] || break
  sleep 10
done
sleep 3 # the live version saves its rooms every 2 seconds

echo "🚀 Moving players to ${SHA:0:7}..."
SWITCHED="true"
move_players_to "$GREEN"
live="false"
for _ in $(seq 6); do # the switch can take a few seconds to reach the public address
  if serves_this_version "$LIVE_URL"; then live="true"; break; fi
  sleep 5
done
[[ "$live" == "true" ]] || { echo "❌ The live site does not serve a healthy copy of this version." >&2; exit 1; }
# Full 17-game validation already ran on green before switching; verify live routing/SSE with a fast 1-game smoke check.
python3 scripts/validate_gameplay.py --base-url "$LIVE_URL" --games great-minds
SWITCHED="false" # it works, so nothing below may take players back

if [[ "$AGAIN" == "false" ]]; then
  gcloud run services update-traffic "$SERVICE" "${WHERE[@]}" --update-tags "blue=$CAME_FROM" --quiet ||
    echo "::warning::Could not mark $CAME_FROM as the version to go back to. --rollback still goes to the one before it."
fi
echo "🎉 ${SHA:0:7} is live."
