#!/usr/bin/env bash
# Template: OG Doc's OData endpoint with curl (P105-S38). Sign-in with the
# Fachverfahren-Anbindung's client id and secret as HTTP Basic.
#
#   OGDOC_URL=http://localhost:8009 OGDOC_CLIENT_ID=fv-… OGDOC_CLIENT_SECRET=… ./odata.sh
set -euo pipefail
BASE="${OGDOC_URL:?}/api/integration-service/odata"
AUTH="${OGDOC_CLIENT_ID:?}:${OGDOC_CLIENT_SECRET:?}"

echo "# Entitätsmengen"
curl -fsS -u "$AUTH" "$BASE/" | python3 -c 'import json,sys; print([v["name"] for v in json.load(sys.stdin)["value"]][:10])'

echo "# Die ersten fünf Akten, nach Name"
curl -fsS -u "$AUTH" -G "$BASE/Akten" \
  --data-urlencode '$select=Id,Name,ErstelltAm' --data-urlencode '$orderby=Name' --data-urlencode '$top=5'
echo

echo "# Dokumente dieses Jahres, gezählt"
curl -fsS -u "$AUTH" -G "$BASE/Dokumente/\$count" --data-urlencode '$filter=year(ErstelltAm) eq 2026'
echo
