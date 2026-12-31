#!/usr/bin/env bash
# Demo: works one shift of every job, then drives every street from start to finish on the real physics and prints the result.
# To play it yourself: node scripts/serve.mjs, then open the printed address.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
for j in taxi lorry commuter courier bus ambulance; do JOB=$j node --test --test-reporter=spec tests/shifts.test.mjs | grep -E 'stops,' & done; wait
node --test --test-reporter=spec tests/packs.test.mjs | grep -E "beaten in|^ℹ (pass|fail)"
