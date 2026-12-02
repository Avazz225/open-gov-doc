#!/usr/bin/env bash
# Accessibility check against the running compose stack (P105-S18, ADR 0286):
# axe-core in Chromium (themes, 1400/320 px), keyboard walk, reflow, zoom and
# text-spacing probes for every web app. Report: .test-results/a11y/.
#
#   scripts/a11y-check.sh                 # all apps, full
#   scripts/a11y-check.sh --app admin-ui  # one app (repeatable)
#   scripts/a11y-check.sh --quick         # light theme at 1400 px only
#
# Needs the stack running (docker compose up) and Node via nvm. Exit code 1
# when a failure was found; probes ("Hinweise") are for a person to judge.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TOOL="$ROOT/tools/a11y-check"
if ! command -v node >/dev/null 2>&1; then
  export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
  # shellcheck disable=SC1091
  . "$NVM_DIR/nvm.sh" >/dev/null
fi
cd "$TOOL"
if [ ! -d node_modules ]; then
  npm ci --no-audit --no-fund >/dev/null
  npx playwright install chromium >/dev/null
fi
exec node check.mjs --out "$ROOT/.test-results/a11y" "$@"
