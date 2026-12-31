#!/usr/bin/env bash
# Rebuild web/js/core-wasm.js from core/*.blood. Needs Blood 0.0.19 + clang 20+ + wasm-ld 20+ (clang 18 rejects its IR).
# The generated module is committed, so playing, testing and deploying never need the compiler.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
WANT=0.0.19
export BLOOD_CC="${BLOOD_CC:-clang-20}" BLOOD_WASM_LD="${BLOOD_WASM_LD:-wasm-ld-20}"
command -v blood >/dev/null || { echo "blood $WANT is not on PATH (github.com/anomalyco/blood)"; exit 1; }
blood --version | grep -q "blood $WANT " || { echo "need blood $WANT, have: $(blood --version)"; exit 1; }
OUT="$(mktemp -d)"; trap 'rm -rf "$OUT"' EXIT
# Build from a copy so Blood's store never lands in the repository.
cp core/*.blood "$OUT/"
(cd "$OUT" && blood check && blood test && blood build core.root --target wasm32-unknown-unknown --emit cdylib -o core.wasm)
node scripts/embed_wasm.mjs "$OUT/core.wasm"
