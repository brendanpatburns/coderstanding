#!/usr/bin/env bash
# Merge gate: run before a feature branch goes into `experimental`.
# The normal suite (./check.sh, budget "full") with one PASS / FAIL line. `--dry-run` prints the plan only.
# Rules: ~/AI/Rules/coding/tests.md ("Major and minor projects").
set -o pipefail
cd "$(dirname "$0")" || exit 2
if [ "${1:-}" = "--dry-run" ]; then
  echo "gate-merge.sh would run: ./check.sh (it wraps itself in test-budget full)"
  exit 0
fi
if ./check.sh >/dev/null 2>&1; then echo "MERGE GATE: PASS"; else echo "MERGE GATE: FAIL (run ./check.sh to see why)"; exit 1; fi
