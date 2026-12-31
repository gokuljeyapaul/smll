#!/usr/bin/env bash
# Physics, geometry, pack beatability and three browser suites, side by side.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
python3 scripts/plan_lint.py || exit 1
LOGS="$(mktemp -d)"; trap 'rm -rf "$LOGS"' EXIT
pids=(); names=(core spectacle packs e2e effects layout); fail=0
for n in "${names[@]}"; do node --test --test-reporter=spec "tests/$n.test.mjs" >"$LOGS/$n" 2>&1 & pids+=($!); done
for i in "${!names[@]}"; do wait "${pids[$i]}"; rc=$?; cat "$LOGS/${names[$i]}"; echo "== ${names[$i]}: exit $rc"; [ $rc = 0 ] || fail=1; done
exit $fail
