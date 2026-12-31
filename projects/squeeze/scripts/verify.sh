#!/usr/bin/env bash
# The shipped folder is self-contained, small, and matches its sources.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
python3 scripts/plan_lint.py --self-test
python3 scripts/plan_lint.py
node --input-type=module -e "
import { SOURCE_SHA256 } from './web/js/core-wasm.js'; import { sourceDigest } from './scripts/source_digest.mjs';
if (SOURCE_SHA256 !== sourceDigest()) { console.error('core-wasm.js is stale: run scripts/build_core.sh'); process.exit(1); }"
for f in $(grep -ohE "(from|src=|href=) ?[\"'][^\"':]+\.(js|css)[\"']" web/index.html web/js/*.js | sed -E "s/.*[\"']([^\"']+)[\"']/\1/" | sort -u); do
  [ -f "web/$f" ] || [ -f "web/js/$f" ] || { echo "missing file: $f"; exit 1; }
done
KB=$(du -sk web | cut -f1); echo "web/: ${KB} KB"; [ "$KB" -lt 2048 ] || { echo "web/ is over the 2 MB budget"; exit 1; }
echo "verify OK"
