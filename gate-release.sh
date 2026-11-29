#!/usr/bin/env bash
# Release sweep: run before `dev` goes into `main`. Budget "coderstanding-release" (5x full).
# Runs everything: pytest, viewer JS tests, and the e2e checks, each in full. `--dry-run` prints the plan only.
# Rules: ~/AI/Rules/coding/tests.md ("Major and minor projects").
set -o pipefail
cd "$(dirname "$0")" || exit 2
if [ "${1:-}" = "--dry-run" ]; then
  echo "gate-release.sh would run: test-budget coderstanding-release -- ./check.sh (the full suite; no extra slow tier exists yet)"
  exit 0
fi
command -v test-budget >/dev/null || { echo "RELEASE SWEEP: FAIL (test-budget is not installed)"; exit 2; }
if TEST_BUDGET_ACTIVE=coderstanding-release test-budget coderstanding-release -- ./check.sh >/dev/null 2>&1; then
  echo "RELEASE SWEEP: PASS"
else
  echo "RELEASE SWEEP: FAIL (run ./check.sh to see why)"; exit 1
fi
