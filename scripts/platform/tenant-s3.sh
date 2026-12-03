#!/usr/bin/env bash
# A tenant's bucket and S3 user on the platform's object store (P105-S42,
# ADR 0288). Runs the MinIO client in a throwaway container on the platform
# network.
#
#   PLATFORM_S3_ROOT_PASSWORD=… scripts/platform/tenant-s3.sh infra/platform/tenants/t2.env
#   PLATFORM_S3_ROOT_PASSWORD=… scripts/platform/tenant-s3.sh infra/platform/tenants/t2.env --drop
#
# From the tenant's env file: S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY. The bucket
# is created with object lock (it can't be enabled later, and storage-service's
# governance mode needs it). The user's policy allows everything on that one
# bucket and its objects and nothing else - no other bucket, no listing of the
# others. Safe to run again.
#
# Environment (the root login never goes into the tenant's env file):
#   PLATFORM_S3_ENDPOINT       default http://platform-minio:9000
#   PLATFORM_S3_ROOT_USER      default dms_minio
#   PLATFORM_S3_ROOT_PASSWORD  required
#   DMS_PLATFORM_NETWORK       default dms-platform

set -euo pipefail

env_file="${1:?usage: tenant-s3.sh <tenant.env> [--drop]}"
action="${2:-create}"
[[ -f "$env_file" ]] || { echo "no such env file: $env_file" >&2; exit 2; }
: "${PLATFORM_S3_ROOT_PASSWORD:?PLATFORM_S3_ROOT_PASSWORD is required}"

value() { grep -E "^$1=" "$env_file" | tail -1 | cut -d= -f2-; }
bucket="$(value S3_BUCKET)"
access_key="$(value S3_ACCESS_KEY)"
secret_key="$(value S3_SECRET_KEY)"
[[ "$bucket" =~ ^[a-z0-9][a-z0-9.-]{2,62}$ ]] || { echo "$env_file: S3_BUCKET missing or invalid" >&2; exit 2; }
[[ -n "$access_key" && ${#secret_key} -ge 8 ]] || {
    echo "$env_file: S3_ACCESS_KEY and S3_SECRET_KEY (8+ characters) required" >&2
    exit 2
}

mc() {
    docker run --rm -i --network "${DMS_PLATFORM_NETWORK:-dms-platform}" \
        -e MC_HOST_platform="$(endpoint_with_credentials)" \
        minio/mc:latest "$@"
}

endpoint_with_credentials() {
    local endpoint="${PLATFORM_S3_ENDPOINT:-http://platform-minio:9000}"
    local scheme="${endpoint%%://*}" host="${endpoint#*://}"
    printf '%s://%s:%s@%s' "$scheme" "${PLATFORM_S3_ROOT_USER:-dms_minio}" "$PLATFORM_S3_ROOT_PASSWORD" "$host"
}

policy="tenant-${access_key}"

if [[ "$action" == "--drop" ]]; then
    read -r -p "Delete bucket '$bucket' with all objects and user '$access_key'? Type the bucket name: " answer
    [[ "$answer" == "$bucket" ]] || { echo "aborted"; exit 1; }
    mc admin user rm platform "$access_key" >/dev/null 2>&1 || true
    mc admin policy rm platform "$policy" >/dev/null 2>&1 || true
    # Objects under object lock (governance) need the bypass to be removed.
    mc rb --force --dangerous platform/"$bucket" >/dev/null 2>&1 || true
    echo "dropped bucket $bucket and user $access_key"
    exit 0
fi

mc mb --ignore-existing --with-lock platform/"$bucket" >/dev/null
cat <<EOF | mc admin policy create platform "$policy" /dev/stdin >/dev/null
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:*"],
      "Resource": ["arn:aws:s3:::${bucket}", "arn:aws:s3:::${bucket}/*"]
    }
  ]
}
EOF
mc admin user add platform "$access_key" "$secret_key" >/dev/null
mc admin policy attach platform "$policy" --user "$access_key" >/dev/null 2>&1 || true
echo "bucket $bucket (object lock) and user $access_key with policy $policy"
