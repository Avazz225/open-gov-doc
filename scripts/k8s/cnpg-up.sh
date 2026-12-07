#!/usr/bin/env bash
# CloudNativePG on the kind cluster (P105-S60, ADR 0289 Decision 4): the
# operator, and the Barman Cloud plugin for continuous backup and
# point-in-time recovery to S3 (with cert-manager, which the plugin needs).
#
#   scripts/k8s/cnpg-up.sh                     # cert-manager, CNPG, barman plugin
#   DMS_K8S_HA_DB=1 scripts/k8s/kind-up.sh     # the same, plus the release with
#                                              # postgresql.mode=cloudnativepg
#
# The chart only renders the `Cluster`, its roles and backup objects
# (`postgresql.mode: cloudnativepg`); the operator is the platform's, as an
# operator would install it. Every manifest is pinned and checked against
# its SHA-256 (taken when the version was chosen).

set -euo pipefail

bin="${DMS_K8S_TOOLS:-$HOME/.local/bin}"
export PATH="$bin:$PATH"

CERT_MANAGER_VERSION="v1.21.3"
CERT_MANAGER_SHA256="c04a51295adda2b1a775146751f973e787190778c7f35180861d9678876e5c74"
CNPG_VERSION="1.30.2"
CNPG_SHA256="ea4cc355b394e10661d30c6b409cefb19029dd973bccb76b1ed8c789985bc68c"
BARMAN_PLUGIN_VERSION="v0.16.0"
BARMAN_PLUGIN_SHA256="aee614683892dd4b44ff9f7afaca55254f1c28de17abbaa0552bf2e1228f7155"

apply_pinned() {  # url sha256 [extra kubectl args]
    local url="$1" sum="$2" tmp
    shift 2
    tmp="$(mktemp)"
    curl -fsSL -o "$tmp" "$url"
    echo "$sum  $tmp" | sha256sum -c --quiet - || { echo "checksum mismatch: $url" >&2; exit 1; }
    kubectl apply "$@" -f "$tmp" >/dev/null
    rm -f "$tmp"
}

if ! kubectl get namespace cert-manager >/dev/null 2>&1; then
    echo "installing cert-manager $CERT_MANAGER_VERSION"
    apply_pinned "https://github.com/cert-manager/cert-manager/releases/download/$CERT_MANAGER_VERSION/cert-manager.yaml" \
        "$CERT_MANAGER_SHA256"
fi
kubectl -n cert-manager rollout status deploy/cert-manager-webhook --timeout=5m >/dev/null
echo "cert-manager ready"

if ! kubectl get namespace cnpg-system >/dev/null 2>&1; then
    echo "installing CloudNativePG $CNPG_VERSION"
    # Server-side: the CRDs are larger than a client-side apply annotation allows.
    apply_pinned "https://github.com/cloudnative-pg/cloudnative-pg/releases/download/v$CNPG_VERSION/cnpg-$CNPG_VERSION.yaml" \
        "$CNPG_SHA256" --server-side
fi
kubectl -n cnpg-system rollout status deploy/cnpg-controller-manager --timeout=5m >/dev/null
echo "CloudNativePG ready"

if ! kubectl -n cnpg-system get deploy barman-cloud >/dev/null 2>&1; then
    echo "installing the Barman Cloud plugin $BARMAN_PLUGIN_VERSION"
    apply_pinned "https://github.com/cloudnative-pg/plugin-barman-cloud/releases/download/$BARMAN_PLUGIN_VERSION/manifest.yaml" \
        "$BARMAN_PLUGIN_SHA256"
fi
kubectl -n cnpg-system rollout status deploy/barman-cloud --timeout=5m >/dev/null
echo "Barman Cloud plugin ready"
