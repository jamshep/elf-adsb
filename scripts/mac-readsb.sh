#!/usr/bin/env bash
# Mac bench test: run readsb natively on the Pro Stick and serve Beast on
# localhost:30005 for the ultrafeeder container (see compose.mac.yaml).
#
# Usage: scripts/mac-readsb.sh [extra readsb args]
#   e.g., scripts/mac-readsb.sh --interactive    # also show the live table
# Needs: brew install readsb. Quit SDR++ first; only one app can hold the stick.
set -euo pipefail

cd "$(dirname "$0")/.."

env_value() { grep -E "^$1=" .env 2>/dev/null | tail -n1 | cut -d= -f2- || true; }

lat=$(env_value FEEDER_LAT)
lon=$(env_value FEEDER_LONG)
location=()
if [[ -n "$lat" && -n "$lon" ]]; then
  location=(--lat="$lat" --lon="$lon")
else
  echo "note: FEEDER_LAT/FEEDER_LONG not set in .env; decoding without a receiver location" >&2
fi

# Without --quiet, readsb dumps every decoded message to stdout.
output=(--quiet)
for arg in "$@"; do
  [[ "$arg" == --interactive ]] && output=()
done

# Beast out on loopback only. Docker Desktop's host.docker.internal reaches it.
exec readsb \
  --device-type rtlsdr \
  --gain auto \
  --net \
  --net-bind-address 127.0.0.1 \
  --net-bo-port 30005 \
  "${location[@]}" \
  "${output[@]}" \
  "$@"
