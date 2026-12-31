#!/usr/bin/env bash
# Installs the only dev dependency (Playwright) and Chromium if this machine lacks the pinned build.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
npm ci --no-audit --no-fund
if ! node -e "process.exit(require('fs').existsSync(require('playwright').chromium.executablePath())?0:1)"; then
  npx playwright install --with-deps chromium
fi
