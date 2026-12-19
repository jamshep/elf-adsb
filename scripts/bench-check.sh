#!/usr/bin/env bash
# Phase 1 exit check: is the station decoding real traffic?
# Usage: scripts/bench-check.sh [base-url] [sample-seconds]
#   e.g., scripts/bench-check.sh http://<hostname>:8080 30
# Needs curl and jq. Exits non-zero if any check fails.
set -euo pipefail

BASE_URL=${1:-http://localhost:8080}
SAMPLE_SECONDS=${2:-15}
MAX_AGE_SECONDS=30
failures=0

pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; failures=$((failures + 1)); }
info() { echo "INFO  $1"; }
fetch() { curl -fsS -m 5 "$BASE_URL/data/$1"; }

if ! first=$(fetch aircraft.json); then
  fail "no aircraft.json at $BASE_URL/data/ (is ultrafeeder running?)"
  exit 1
fi
pass "aircraft.json reachable at $BASE_URL"

age=$(jq -n --argjson now "$(date +%s)" --argjson generated "$(jq '.now' <<<"$first")" \
  '($now - $generated) | floor')
if ((age <= MAX_AGE_SECONDS)); then
  pass "feed is fresh (${age}s old)"
else
  fail "feed is stale (${age}s old)"
fi

if fetch receiver.json | jq -e '.lat != null and .lon != null' >/dev/null; then
  pass "receiver location is set"
else
  fail "receiver location missing (set FEEDER_LAT and FEEDER_LONG in .env)"
fi

info "sampling messages for ${SAMPLE_SECONDS}s"
sleep "$SAMPLE_SECONDS"
last=$(fetch aircraft.json)

rate=$(jq -n --argjson a "$(jq '.messages' <<<"$first")" --argjson b "$(jq '.messages' <<<"$last")" \
  --argjson s "$SAMPLE_SECONDS" '($b - $a) / $s | floor')
if ((rate > 0)); then
  pass "decoding ${rate} messages/s"
else
  fail "no new messages in ${SAMPLE_SECONDS}s (check the antenna, and see the troubleshooting table in docs/phase-1-bench-test.md)"
fi

seen=$(jq '[.aircraft[] | select(.seen < 60)] | length' <<<"$last")
located=$(jq '[.aircraft[] | select(.seen_pos != null and .seen_pos < 60)] | length' <<<"$last")
if ((seen > 0)); then
  pass "${seen} aircraft seen in the last 60s"
else
  fail "no aircraft seen in the last 60s"
fi
if ((located > 0)); then
  pass "${located} aircraft with a position"
else
  fail "no aircraft with a position"
fi

info "strongest signal: $(jq '[.aircraft[].rssi // empty] | max // "n/a"' <<<"$last") dBFS"
info "farthest aircraft: $(jq '[.aircraft[].r_dst // empty] | max // "n/a"' <<<"$last") nm"

if ((failures > 0)); then
  echo "$failures check(s) failed"
  exit 1
fi
echo "All checks passed"
