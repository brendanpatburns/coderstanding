#!/usr/bin/env bash
# The one check command: pytest, viewer JS tests, then the browser checks (two runs side by side).
# Runs inside the time budget (`.test-budget`, name "full") when the `test-budget` tool is installed;
# without it (other clones) the checks run unwrapped, with no time limit.
set -u
cd "$(dirname "$0")"

if [ -z "${TEST_BUDGET_ACTIVE:-}" ]; then
  if command -v test-budget >/dev/null; then
    exec test-budget full -- "$0" "$@"
  fi
  echo "check.sh: test-budget is not installed; running without a time budget" >&2
fi

low_priority() { nice -n 19 ionice -c 3 "$@"; }
failed=0

# a git worktree without its own .venv uses the main checkout's
python="$PWD/.venv/bin/python"
[ -x "$python" ] || python="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)/.venv/bin/python"

PYTHONPATH="$PWD/scanner" low_priority "$python" -m pytest -q -x || failed=1
low_priority node --test tests/js/*.mjs || failed=1

e2e_runs=2  # at most 2 browsers at once
logs="$(mktemp -d)"
pids=()
for run in $(seq 1 "$e2e_runs"); do
  low_priority node tests/e2e/run.mjs --shard "$run/$e2e_runs" > "$logs/e2e-$run.log" 2>&1 &
  pids+=($!)
done
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
cat "$logs"/e2e-*.log  # also shows the failures
rm -rf "$logs"
exit "$failed"
