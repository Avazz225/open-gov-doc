#!/usr/bin/env bash
# Creates a tenant's database and roles on the shared platform Postgres
# (P105-S41, ADR 0288). Runs infra/postgres-init/002-service-roles.sh in a
# throwaway postgres container on the platform network, with the tenant's env
# file (database, role prefix, passwords) and the platform's admin login.
#
#   PLATFORM_POSTGRES_PASSWORD=… scripts/platform/tenant-postgres.sh infra/platform/tenants/t2.env
#
# Environment (the admin login never goes into the tenant's env file):
#   PLATFORM_POSTGRES_HOST      default platform-postgres
#   PLATFORM_POSTGRES_PORT      default 5432
#   PLATFORM_POSTGRES_USER      default dms (a role with CREATEDB and CREATEROLE)
#   PLATFORM_POSTGRES_PASSWORD  required
#   DMS_PLATFORM_NETWORK        default dms-platform
#
# Safe to run again: existing roles get their passwords again, nothing is
# dropped. Removing a tenant is `--drop` (asks for the database name).

set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
env_file="${1:?usage: tenant-postgres.sh <tenant.env> [--drop]}"
action="${2:-create}"
[[ -f "$env_file" ]] || { echo "no such env file: $env_file" >&2; exit 2; }
: "${PLATFORM_POSTGRES_PASSWORD:?PLATFORM_POSTGRES_PASSWORD is required}"

value() { grep -E "^$1=" "$env_file" | tail -1 | cut -d= -f2-; }
db="$(value POSTGRES_DB)"
prefix="$(value POSTGRES_ROLE_PREFIX)"
[[ -n "$db" && -n "$prefix" ]] || { echo "$env_file needs POSTGRES_DB and POSTGRES_ROLE_PREFIX" >&2; exit 2; }

docker_args=(
    run --rm -i
    --network "${DMS_PLATFORM_NETWORK:-dms-platform}"
    -e PGHOST="${PLATFORM_POSTGRES_HOST:-platform-postgres}"
    -e PGPORT="${PLATFORM_POSTGRES_PORT:-5432}"
    -e PGPASSWORD="$PLATFORM_POSTGRES_PASSWORD"
    -e POSTGRES_USER="${PLATFORM_POSTGRES_USER:-dms}"
)

if [[ "$action" == "--drop" ]]; then
    read -r -p "Drop database '$db' and all roles '${prefix}*'? Type the database name: " answer
    [[ "$answer" == "$db" ]] || { echo "aborted"; exit 1; }
    docker "${docker_args[@]}" postgres:16-alpine sh -c '
        psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d postgres -v db="$0" -v prefix="$1" <<-"EOSQL"
            SELECT format($$DROP DATABASE IF EXISTS %I WITH (FORCE)$$, :'"'"'db'"'"') \gexec
            SELECT format($$DROP ROLE %I$$, rolname) FROM pg_roles
            WHERE left(rolname, length(:'"'"'prefix'"'"')) = :'"'"'prefix'"'"' \gexec
EOSQL' "$db" "$prefix"
    echo "dropped $db and roles ${prefix}*"
    exit 0
fi

# Only the database settings and passwords of the env file reach the container.
mapfile -t tenant_env < <(grep -E '^(POSTGRES_DB|POSTGRES_ROLE_PREFIX|POSTGRES_PASSWORD_[A-Z_]+)=' "$env_file")
for line in "${tenant_env[@]}"; do docker_args+=(-e "$line"); done

docker "${docker_args[@]}" \
    -e POSTGRES_CREATE_DATABASE=1 \
    -e POSTGRES_TENANT_ROLES=1 \
    -e POSTGRES_SECURE_OTHER_DATABASES=1 \
    -v "$root/infra/postgres-init:/init:ro" \
    postgres:16-alpine bash /init/002-service-roles.sh
