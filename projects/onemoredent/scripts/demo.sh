#!/usr/bin/env bash
# Demo: drives every street from start to finish on the real physics and prints the result.
# To play it yourself: node scripts/serve.mjs, then open the printed address.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
node --test --test-reporter=spec tests/packs.test.mjs | grep -E "beaten in|^ℹ (pass|fail)"
