#!/usr/bin/env bash
# The shipped folder is self-contained, small, and matches its sources.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
python3 scripts/plan_lint.py --self-test
python3 scripts/plan_lint.py
node --input-type=module -e "
import { SOURCE_SHA256 } from './web/js/core-wasm.js'; import { sourceDigest } from './scripts/source_digest.mjs';
if (SOURCE_SHA256 !== sourceDigest()) { console.error('core-wasm.js is stale: run scripts/build_core.sh'); process.exit(1); }"
for f in $(grep -ohE "(from|src=|href=) ?[\"'][^\"':]+\.(js|css)[\"']" web/index.html web/credits.html web/js/*.js | sed -E "s/.*[\"']([^\"']+)[\"']/\1/" | sort -u); do
  [ -f "web/$f" ] || [ -f "web/js/$f" ] || { echo "missing file: $f"; exit 1; }
done
KB=$(du -sk web | cut -f1); echo "web/: ${KB} KB"; [ "$KB" -lt 20480 ] || { echo "web/ is over the 20 MB budget"; exit 1; }
for m in web/models/*.glb; do [ "$(stat -c%s "$m")" -lt 1500000 ] || { echo "$m is over 1.5 MB"; exit 1; }; done
for w in "Andrew Duong" NNXST DJMaesen "Poly Haven"; do grep -q "$w" web/credits.html || { echo "credits are missing $w"; exit 1; }; done
echo "verify OK"
