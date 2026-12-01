#!/bin/sh
# Crow OS full local check: unit tests + every self-contained probe harness.
# Usage: scripts/check.sh [python]
set -e
PY="${1:-python3}"
cd "$(dirname "$0")/.."
echo "== unit tests"
$PY -m unittest discover -s tests
for h in probes/edge_harness.py probes/edge_harness2.py probes/edge_harness3.py probes/edge_harness4.py probes/edge_harness5.py probes/edge_harness6.py probes/edge_harness7.py probes/edge_harness8.py probes/edge_harness9.py probes/edge_harness10.py probes/edge_harness11.py probes/edge_harness12.py probes/edge_harness13.py probes/edge_harness14.py probes/edge_harness15.py probes/edge_harness16.py probes/edge_harness17.py probes/edge_harness18.py probes/edge_harness19.py probes/edge_harness20.py probes/edge_harness21.py probes/edge_harness22.py probes/edge_harness23.py probes/edge_harness24.py probes/edge_harness25.py probes/edge_harness26.py probes/edge_harness27.py probes/edge_harness28.py probes/edge_harness29.py probes/edge_harness30.py probes/stub_harness.py; do
  echo "== $h"
  if ! output=$($PY "$h" 2>&1); then
    printf '%s\n' "$output"
    exit 1
  fi
  summary=$(printf '%s\n' "$output" | tail -1)
  # Legacy probes print failures but some exit zero. Require the final
  # reported count to be a nonzero, complete pass, and no FAIL line.
  if ! printf '%s\n' "$summary" | awk '{ split($1,n,"/"); if ($1 !~ /^[0-9]+\/[0-9]+$/ || n[2]+0 <= 0 || n[1]+0 != n[2]+0 || $0 !~ /passed/) exit 1 }'; then
    printf '%s\n' "$output"
    exit 1
  fi
  if printf '%s\n' "$output" | grep -Eq '^FAIL([[:space:]]|:)' ; then
    printf '%s\n' "$output"
    exit 1
  fi
  printf '%s\n' "$summary"
done
echo "ALL CHECKS DONE"
