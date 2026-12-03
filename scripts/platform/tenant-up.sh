#!/usr/bin/env bash
# Runs a tenant installation as its own Compose project on the development
# platform (P105-S41, ADR 0288). The platform is the main project (`dms`),
# whose Postgres is shared; create the tenant's database first with
# scripts/platform/tenant-postgres.sh.
#
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env          # build and start
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env --no-build  # start with the built images
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env ps       # any compose command
#   scripts/platform/tenant-up.sh infra/platform/tenants/t2.env down -v  # stop and remove
#
# Started without a command, it brings up the tenant's services without the
# ones that run once per platform (fleet-management, observability) and
# without the UIs (their build-time addresses; later sessions).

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
# Only the tenant's own settings (P105-S43): the platform's infra/.env holds
# the platform's passwords (Keycloak master, MinIO root, Postgres superuser),
# which must never reach a tenant.
compose+=(--env-file "$env_file")

build=(--build)
if [[ "${1:-}" == "--no-build" ]]; then
    build=()
    shift
fi
if [[ $# -gt 0 ]]; then
    exec "${compose[@]}" "$@"
fi

platform_only=" fleet-management-service federation-hub-service prometheus cadvisor otel-collector tempo loki alloy grafana "
uis=" user-ui admin-ui process-designer reviewer-ui migration-console office-addin "
services=()
while read -r service; do
    [[ "$platform_only$uis" == *" $service "* ]] && continue
    services+=("$service")
done < <("${compose[@]}" config --services)

"${compose[@]}" up -d "${build[@]}" --remove-orphans --wait "${services[@]}"
