#!/usr/bin/env bash
# Per-service Postgres roles + schema ownership (Konzept 3.1, P68-S1), and
# since P105-S41 (ADR 0288) the bootstrap of a tenant on a shared cluster.
#
# Each service connects with its OWN role instead of the shared superuser
# (see infra/docker-compose.yml's per-service DMS_POSTGRES_DSN), and each
# role OWNS exactly its own schema, pre-created here.
#
# Two ways to run it:
# - as a docker-entrypoint-initdb.d script of a dedicated Postgres (fresh
#   data volume only), with POSTGRES_USER/POSTGRES_DB from the container;
# - standalone against a shared cluster, once per tenant
#   (scripts/platform/tenant-postgres.sh), with PGHOST/PGPORT/PGPASSWORD and:
#     POSTGRES_CREATE_DATABASE=1  create POSTGRES_DB first (connecting to
#                                 POSTGRES_ADMIN_DB, default "postgres");
#     POSTGRES_ROLE_PREFIX=t2_    role names <prefix>svc_<schema>; role names
#                                 are cluster-wide, so two tenants on one
#                                 cluster need different prefixes;
#     POSTGRES_SECURE_OTHER_DATABASES=1  take CONNECT away from PUBLIC on every
#                                 other database of the cluster too (roles
#                                 holding rights there get it explicitly);
#     POSTGRES_TENANT_ROLES=1     also <prefix>owner (owns the database, for
#                                 the services without a schema and for
#                                 backups) and <prefix>keycloak (owns schema
#                                 keycloak, for a Keycloak per tenant).
# Re-running it is safe: existing roles get the given password again,
# existing schemas are re-owned by their role.
#
# Each role gets CONNECT and CREATE on its own database only - CREATE because
# every service runs "CREATE SCHEMA IF NOT EXISTS <own>" at startup and
# Postgres checks CREATE-ON-DATABASE before it sees the schema exists (P68-S1,
# ADR 0199). PUBLIC loses CONNECT on the database, so the roles of other
# tenants on the same cluster can't even connect to it.
#
# Passwords come from POSTGRES_PASSWORD_<SCHEMA> (dev defaults <schema>_dev_only),
# the tenant roles' from POSTGRES_PASSWORD_OWNER / POSTGRES_PASSWORD_KEYCLOAK.

set -euo pipefail

DB="${POSTGRES_DB:?POSTGRES_DB is required}"
PREFIX="${POSTGRES_ROLE_PREFIX:-}"
ADMIN_USER="${POSTGRES_USER:-${PGUSER:-postgres}}"

if [[ ! "$PREFIX" =~ ^[a-z0-9_]*$ ]]; then
    echo "POSTGRES_ROLE_PREFIX may only contain a-z, 0-9 and _" >&2
    exit 2
fi

# The schemas with their own role. Keep in sync with the services'
# CREATE SCHEMA and with the Helm chart's dms.postgresServiceSchema map.
SCHEMAS=(
    archival audit auth case contact document favorite federation fleet import
    integration folder license mail_connector migration monitoring
    notification object_type ocr permission orchestration query registry reorg
    rendering reporting search signature storage teamspace virus_scan workflow
)

run_psql() {
    # $1 = database; SQL on stdin; variables after it.
    local database="$1"
    shift
    PGOPTIONS="-c client_min_messages=warning" psql -v ON_ERROR_STOP=1 -q --username "$ADMIN_USER" --dbname "$database" "$@"
}

password_for() {
    local name="$1" upper
    upper="$(echo "$name" | tr '[:lower:]' '[:upper:]')"
    local var="POSTGRES_PASSWORD_${upper}"
    echo "${!var:-${name}_dev_only}"
}

ensure_role() {
    # Creates the login role or sets its password again (idempotent).
    local role="$1" password="$2"
    run_psql "$CONNECT_DB" -v role="$role" -v pw="$password" <<-'EOSQL'
        SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'role', :'pw')
        WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'role') \gexec
        SELECT format('ALTER ROLE %I LOGIN PASSWORD %L', :'role', :'pw') \gexec
EOSQL
}

if [[ "${POSTGRES_CREATE_DATABASE:-0}" == "1" ]]; then
    run_psql "${POSTGRES_ADMIN_DB:-postgres}" -v db="$DB" <<-'EOSQL'
        SELECT format('CREATE DATABASE %I', :'db')
        WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
EOSQL
fi
CONNECT_DB="$DB"

run_psql "$DB" -v db="$DB" <<-'EOSQL'
    SELECT format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', :'db') \gexec
EOSQL

if [[ "${POSTGRES_SECURE_OTHER_DATABASES:-0}" == "1" ]]; then
    # A shared cluster may hold databases created before this script (e.g. the
    # platform's own), where PUBLIC still has CONNECT and a new tenant's roles
    # could connect. Every role that already holds a right on such a database
    # keeps its access through an explicit CONNECT; then PUBLIC loses it.
    # `postgres` and the templates stay as they are (no tenant data).
    run_psql "$DB" <<-'EOSQL'
        SELECT format('GRANT CONNECT ON DATABASE %I TO %I', d.datname, pg_get_userbyid(a.grantee))
        FROM pg_database d, aclexplode(d.datacl) a
        WHERE d.datname NOT IN ('postgres', 'template0', 'template1') AND a.grantee <> 0
        GROUP BY d.datname, a.grantee \gexec
        SELECT format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', datname)
        FROM pg_database WHERE datname NOT IN ('postgres', 'template0', 'template1') \gexec
EOSQL
fi

if [[ "${POSTGRES_TENANT_ROLES:-0}" == "1" ]]; then
    ensure_role "${PREFIX}owner" "$(password_for owner)"
    ensure_role "${PREFIX}keycloak" "$(password_for keycloak)"
    run_psql "$DB" -v db="$DB" -v owner="${PREFIX}owner" -v kc="${PREFIX}keycloak" <<-'EOSQL'
        SELECT format('ALTER DATABASE %I OWNER TO %I', :'db', :'owner') \gexec
        SELECT format('GRANT CONNECT ON DATABASE %I TO %I', :'db', :'owner') \gexec
        SELECT format('GRANT CONNECT ON DATABASE %I TO %I', :'db', :'kc') \gexec
        SELECT format('CREATE SCHEMA IF NOT EXISTS keycloak AUTHORIZATION %I', :'kc') \gexec
        SELECT format('ALTER SCHEMA keycloak OWNER TO %I', :'kc') \gexec
EOSQL
fi

for schema in "${SCHEMAS[@]}"; do
    role="${PREFIX}svc_${schema}"
    ensure_role "$role" "$(password_for "$schema")"
    run_psql "$DB" -v db="$DB" -v role="$role" -v schema="$schema" <<-'EOSQL'
        SELECT format('GRANT CONNECT, CREATE ON DATABASE %I TO %I', :'db', :'role') \gexec
        SELECT format('CREATE SCHEMA IF NOT EXISTS %I AUTHORIZATION %I', :'schema', :'role') \gexec
        SELECT format('ALTER SCHEMA %I OWNER TO %I', :'schema', :'role') \gexec
EOSQL
done

echo "service roles ready: database ${DB}, prefix '${PREFIX}', ${#SCHEMAS[@]} schemas"
