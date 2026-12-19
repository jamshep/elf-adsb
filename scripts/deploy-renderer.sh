#!/usr/bin/env bash
# Copy the renderer (and compose.yaml) from this checkout to the Pi, rebuild it there,
# and wait until it's healthy. ultrafeeder and piaware aren't touched: --no-deps
# stops compose from recreating a dependency whose config changed (an image pin,
# say) just because the renderer depends on it. Apply those with a plain
# `docker compose up -d` on the Pi when a short feeder restart suits you.
#
#   scripts/deploy-renderer.sh <hostname>
#
# The Pi's copy lives in ~/plane-ticker and isn't a git checkout: this script is
# how changes get there. Its .env and data/ stay as they are.
set -euo pipefail

HOST=${1:?usage: scripts/deploy-renderer.sh <pi hostname>}
REPO=$(cd "$(dirname "$0")/.." && pwd)

echo "==> Copying renderer/ and compose.yaml to $HOST"
rsync -a --delete --exclude .venv --exclude .cache --exclude preview --exclude __pycache__ \
  --exclude .pytest_cache --exclude .DS_Store "$REPO/renderer/" "$HOST:plane-ticker/renderer/"
rsync -a "$REPO/compose.yaml" "$HOST:plane-ticker/compose.yaml"

echo "==> Rebuilding and restarting the renderer"
ssh "$HOST" 'cd ~/plane-ticker && docker compose up -d --build --no-deps renderer'

echo "==> Waiting for it to answer"
for _ in $(seq 1 30); do
  if ssh "$HOST" 'curl -sf localhost:8090/healthz' >/dev/null 2>&1; then
    echo "Healthy: http://$HOST:8090/"
    exit 0
  fi
  sleep 2
done
echo "The renderer didn't become healthy. Logs: ssh $HOST 'docker logs renderer --tail 50'" >&2
exit 1
