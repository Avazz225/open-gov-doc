#!/usr/bin/env bash
# Runs a tenant installation as its own Compose project on the development
# platform (P105-S41, ADR 0288). The platform is the main project (`dms`),
# whose Postgres is shared; create the tenant's database first with
# scripts/platform/tenant-postgres.sh.
#
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env          # build and start
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env --no-build  # start with the built images
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env --with-ui   # also user-ui and admin-ui
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env ps       # any compose command
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env down -v  # stop and remove
#
# A tenant whose env file says KEYCLOAK_DEDICATED=true gets a Keycloak of its
# own (infra/platform/docker-compose.tenant-keycloak.yml) instead of the relay
# to the platform's shared one (P105-S50).
#
# Started without a command, it brings up the tenant's services without the
# ones that run once per platform (fleet-management, observability) and
# without the UIs (unless --with-ui: they need the tenant's addresses at build time).

set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
env_file="${1:?usage: tenant-up.sh <tenant.env> [compose command…]}"
shift
[[ -f "$env_file" ]] || { echo "no such env file: $env_file" >&2; exit 2; }
tenant="$(grep -E '^DMS_TENANT_ID=' "$env_file" | tail -1 | cut -d= -f2)"
[[ "$tenant" =~ ^[a-z0-9-]+$ ]] || { echo "$env_file needs DMS_TENANT_ID (a-z, 0-9, -)" >&2; exit 2; }

compose=(
    docker compose -p "dms-$tenant"
    -f "$root/infra/docker-compose.yml"
    -f "$root/infra/platform/docker-compose.tenant.yml"
)
# A Keycloak of its own (P105-S50): the env file says KEYCLOAK_DEDICATED=true.
if grep -qE '^KEYCLOAK_DEDICATED=true' "$env_file"; then
    compose+=(-f "$root/infra/platform/docker-compose.tenant-keycloak.yml")
fi
# Only the tenant's own settings (P105-S43): the platform's infra/.env holds
# the platform's passwords (Keycloak master, MinIO root, Postgres superuser),
# which must never reach a tenant.
compose+=(--env-file "$env_file")

build=(--build)
with_ui=0
while [[ "${1:-}" == --no-build || "${1:-}" == --with-ui ]]; do
    [[ "$1" == --no-build ]] && build=()
    # P105-S47: user-ui and admin-ui too, built with the tenant's gateway
    # address (its env file's *_GATEWAY_BASE_URL).
    [[ "$1" == --with-ui ]] && with_ui=1
    shift
done
if [[ $# -gt 0 ]]; then
    exec "${compose[@]}" "$@"
fi

platform_only=" fleet-management-service federation-hub-service prometheus cadvisor otel-collector tempo loki alloy grafana "
uis=" user-ui admin-ui process-designer reviewer-ui migration-console office-addin "
[[ $with_ui == 1 ]] && uis=" process-designer reviewer-ui migration-console office-addin "
services=()
while read -r service; do
    [[ "$platform_only$uis" == *" $service "* ]] && continue
    services+=("$service")
done < <("${compose[@]}" config --services)

"${compose[@]}" up -d "${build[@]}" --remove-orphans --wait "${services[@]}"
