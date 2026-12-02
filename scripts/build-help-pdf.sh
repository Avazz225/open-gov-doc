#!/usr/bin/env bash
# Builds the tagged help PDFs (P105-S25, ADR 0286 Decision 5): every app's
# libs/dms-a11y/help-html/<app>.html (generated from docs/help/<app>.md by
# tools/a11y-check/generate.mjs) is converted by the running rendering-service
# container's LibreOffice with tagged PDF on, then given language, title and
# /MarkInfo (rendering_service.tagged_pdf). The result goes to
# apps/<app>/public/hilfe.pdf, which the static export serves as /hilfe.pdf.
#
#   scripts/build-help-pdf.sh              # all apps
#   scripts/build-help-pdf.sh user-ui ...  # selected apps
#
# Needs the compose stack's rendering-service running. Run it again after
# changing docs/help/*.md and `npm run generate`; exits 1 when a PDF fails
# the PDF/UA rules export_pdf.pdf_accessibility_issues checks.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONTAINER="${RENDERING_CONTAINER:-dms-rendering-service-1}"
APPS=("$@")
if [ ${#APPS[@]} -eq 0 ]; then
  APPS=(user-ui admin-ui reviewer-ui migration-console process-designer office-addin)
fi

for app in "${APPS[@]}"; do
  src="$ROOT/libs/dms-a11y/help-html/$app.html"
  [ -f "$src" ] || { echo "fehlt: $src (npm run generate in tools/a11y-check)"; exit 1; }
  docker cp "$src" "$CONTAINER:/tmp/help-$app.html" >/dev/null
  docker exec -i "$CONTAINER" /app/.venv/bin/python - "$app" <<'PY'
import asyncio
import re
import sys

from rendering_service.export_pdf import is_tagged_pdf, pdf_accessibility_issues
from rendering_service.tagged_pdf import html_to_tagged_pdf

app = sys.argv[1]
page = open(f"/tmp/help-{app}.html", encoding="utf-8").read()
title = re.search(r"<title>(.*?)</title>", page).group(1)
pdf = asyncio.run(html_to_tagged_pdf(page, title=title))
issues = pdf_accessibility_issues(pdf) if is_tagged_pdf(pdf) else ["nicht getaggt"]
if issues:
    sys.exit(f"{app}: " + "; ".join(issues))
open(f"/tmp/help-{app}.pdf", "wb").write(pdf)
PY
  mkdir -p "$ROOT/apps/$app/public"
  docker cp "$CONTAINER:/tmp/help-$app.pdf" "$ROOT/apps/$app/public/hilfe.pdf" >/dev/null
  docker exec "$CONTAINER" rm -f "/tmp/help-$app.html" "/tmp/help-$app.pdf"
  echo "geschrieben: apps/$app/public/hilfe.pdf"
done
