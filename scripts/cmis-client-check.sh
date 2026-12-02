#!/usr/bin/env bash
# A real CMIS client (Apache Chemistry cmislib) against the running
# cmis-connector (P105-S32, ADR 0287): see
# services/cmis-connector/client-check/cmislib_check.py.
#
#   scripts/cmis-client-check.sh [URL] [USER] [PASSWORD]
#
# Defaults: http://localhost:8030/browser and the a11y-demo account
# demo.sachbearbeitung. cmislib is installed into a throwaway virtualenv,
# never into the workspace.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
URL="${1:-http://localhost:8030/browser}"
USER_NAME="${2:-demo.sachbearbeitung}"
PASSWORD="${3:-Demo-1234!}"
VENV="$(mktemp -d)/cmislib"
trap 'rm -rf "$(dirname "$VENV")"' EXIT
uv venv -q "$VENV" --python 3.12
uv pip install -q --python "$VENV/bin/python" "cmislib==0.7.0"
"$VENV/bin/python" -I "$ROOT/services/cmis-connector/client-check/cmislib_check.py" "$URL" "$USER_NAME" "$PASSWORD"
