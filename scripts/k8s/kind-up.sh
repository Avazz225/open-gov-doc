#!/usr/bin/env bash
# OG Doc's first real Kubernetes run (P105-S56, ADR 0289 Decision 5): a kind
# cluster on this machine with Calico (NetworkPolicies enforced), the locally
# built images, and a release from the chart.
#
#   scripts/k8s/kind-up.sh              # tools, cluster, images, release
#   scripts/k8s/kind-up.sh --no-images  # skip tagging and loading the images
#   DMS_K8S_HARDENED=1 scripts/k8s/kind-up.sh  # plus Linkerd, and mesh and TLS on
#                                             # (P105-S57, kind/values-hardened.yaml)
#   DMS_K8S_HA_DB=1 scripts/k8s/kind-up.sh     # plus CloudNativePG as the database
#                                             # (P105-S60, kind/values-ha-db.yaml)
#   DMS_K8S_MULTI_NODE=1 scripts/k8s/kind-up.sh  # a control plane and two workers,
#                                             # replicas spread (P106-S5,
#                                             # kind/cluster-multi.yaml, values-multi.yaml;
#                                             # needs fs.inotify.max_user_instances >= 512)
#   scripts/k8s/kind-down.sh            # remove the cluster
#
# Builds nothing: the images come from `docker compose -f infra/docker-compose.yml
# build` (named `dms-<service>:latest`); they are tagged as the chart names them
# (`dms/<service>:<version>`, from infra/k8s/dms/values.yaml) and loaded into the
# nodes. kind, kubectl and helm are fetched into ~/.local/bin (checksums
# verified) when missing.

set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
bin="${DMS_K8S_TOOLS:-$HOME/.local/bin}"
cluster="og-doc"
namespace="${DMS_K8S_NAMESPACE:-og-doc}"
release="${DMS_K8S_RELEASE:-og}"
KIND_VERSION="v0.24.0"
KUBECTL_VERSION="v1.31.2"
HELM_VERSION="v3.16.4"
CALICO_VERSION="v3.28.2"
export PATH="$bin:$PATH"

load_images=1
[[ "${1:-}" == "--no-images" ]] && load_images=0

fetch() {  # url target sha256-url
    local url="$1" target="$2" sum_url="$3" tmp
    tmp="$(mktemp)"
    curl -fsSL -o "$tmp" "$url"
    local expected
    expected="$(curl -fsSL "$sum_url" | awk '{print $1}')"
    echo "$expected  $tmp" | sha256sum -c --quiet - || { echo "checksum mismatch: $url" >&2; exit 1; }
    install -m 0755 "$tmp" "$target"
    rm -f "$tmp"
}

mkdir -p "$bin"
if ! command -v kind >/dev/null; then
    echo "fetching kind $KIND_VERSION"
    fetch "https://github.com/kubernetes-sigs/kind/releases/download/$KIND_VERSION/kind-linux-amd64" \
        "$bin/kind" "https://github.com/kubernetes-sigs/kind/releases/download/$KIND_VERSION/kind-linux-amd64.sha256sum"
fi
if ! command -v kubectl >/dev/null; then
    echo "fetching kubectl $KUBECTL_VERSION"
    fetch "https://dl.k8s.io/release/$KUBECTL_VERSION/bin/linux/amd64/kubectl" "$bin/kubectl" \
        "https://dl.k8s.io/release/$KUBECTL_VERSION/bin/linux/amd64/kubectl.sha256"
fi
if ! command -v helm >/dev/null; then
    echo "fetching helm $HELM_VERSION"
    tmp="$(mktemp -d)"
    curl -fsSL -o "$tmp/helm.tgz" "https://get.helm.sh/helm-$HELM_VERSION-linux-amd64.tar.gz"
    expected="$(curl -fsSL "https://get.helm.sh/helm-$HELM_VERSION-linux-amd64.tar.gz.sha256sum" | awk '{print $1}')"
    echo "$expected  $tmp/helm.tgz" | sha256sum -c --quiet -
    tar -xzf "$tmp/helm.tgz" -C "$tmp"
    install -m 0755 "$tmp/linux-amd64/helm" "$bin/helm"
    rm -rf "$tmp"
fi

multi=()
if [[ "${DMS_K8S_MULTI_NODE:-0}" == "1" ]]; then
    # P106-S5: every kubelet holds inotify instances; at the default 128 the
    # workers fail to join, so stop before creating anything.
    limit="$(cat /proc/sys/fs/inotify/max_user_instances)"
    if (( limit < 512 )); then
        echo "fs.inotify.max_user_instances is $limit - run: sudo sysctl fs.inotify.max_user_instances=512" >&2
        exit 1
    fi
    DMS_KIND_CONFIG="${DMS_KIND_CONFIG:-$root/infra/k8s/kind/cluster-multi.yaml}"
    multi=(-f "$root/infra/k8s/kind/values-multi.yaml")
fi

if ! kind get clusters 2>/dev/null | grep -qx "$cluster"; then
    echo "creating cluster $cluster"
    kind create cluster --config "${DMS_KIND_CONFIG:-$root/infra/k8s/kind/cluster.yaml}" --wait 0s
    echo "installing Calico $CALICO_VERSION"
    kubectl apply -f "https://raw.githubusercontent.com/projectcalico/calico/$CALICO_VERSION/manifests/calico.yaml" >/dev/null
fi
kubectl wait --for=condition=Ready nodes --all --timeout=600s
kubectl -n kube-system rollout status daemonset/calico-node --timeout=600s

if [[ $load_images == 1 ]]; then
    # repository and tag of every OG Doc service the chart deploys
    mapfile -t images < <("$root/.venv/bin/python" - "$root" <<'PY'
import sys, yaml
values = yaml.safe_load(open(f"{sys.argv[1]}/infra/k8s/dms/values.yaml"))
kind = yaml.safe_load(open(f"{sys.argv[1]}/infra/k8s/kind/values.yaml"))
off = {n for n, s in (kind.get("services") or {}).items() if s.get("enabled") is False}
for name, svc in values["services"].items():
    if svc.get("enabled", True) and name not in off:
        print(f"{name} {svc['image']['repository']}:{svc['image']['tag']}")
PY
)
    for entry in "${images[@]}"; do
        name="${entry%% *}"
        target="${entry#* }"
        if ! docker image inspect "dms-$name:latest" >/dev/null 2>&1; then
            echo "missing image dms-$name:latest - build it with docker compose first" >&2
            exit 1
        fi
        docker tag "dms-$name:latest" "$target"
    done
    echo "loading ${#images[@]} images into the nodes"
    kind load docker-image --name "$cluster" $(printf '%s\n' "${images[@]}" | cut -d' ' -f2) >/dev/null
    # Third-party images the chart uses (Postgres, Keycloak, MinIO, NATS,
    # Redis): from the local Docker cache when present - the pinned MinIO
    # release, for one, is no longer on Docker Hub - otherwise the nodes pull
    # them.
    mapfile -t third_party < <(helm template "$release" "$root/infra/k8s/dms" \
        -f "$root/infra/k8s/kind/values.yaml" | grep -oE 'image: "?[^" ]+' | awk '{print $2}' \
        | tr -d '"' | grep -v '^dms/' | sort -u)
    for image in "${third_party[@]}"; do
        if docker image inspect "$image" >/dev/null 2>&1; then
            kind load docker-image --name "$cluster" "$image" >/dev/null
        fi
    done
fi

hardened=()
if [[ "${DMS_K8S_HARDENED:-0}" == "1" ]]; then
    "$root/scripts/k8s/mesh-up.sh"
    hardened=(-f "$root/infra/k8s/kind/values-hardened.yaml")
fi
if [[ "${DMS_K8S_HA_DB:-0}" == "1" ]]; then
    "$root/scripts/k8s/cnpg-up.sh"
    hardened+=(-f "$root/infra/k8s/kind/values-ha-db.yaml")
fi

kubectl create namespace "$namespace" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
existed=0
helm status "$release" -n "$namespace" >/dev/null 2>&1 && existed=1
helm upgrade --install "$release" "$root/infra/k8s/dms" -n "$namespace" \
    -f "$root/infra/k8s/kind/values.yaml" "${hardened[@]}" "${multi[@]}" \
    ${DMS_K8S_EXTRA_VALUES:+-f "$DMS_K8S_EXTRA_VALUES"} \
    --wait --timeout 20m
# Rebuilt images keep their tag (the chart's version), so an upgrade leaves
# running pods on the old image (found in P105-S62): restart every OG Doc
# deployment of an existing release after loading images.
if [[ "$load_images" == "1" && "$existed" == "1" ]]; then
    for deploy in $(kubectl -n "$namespace" get deploy -l "app.kubernetes.io/instance=$release" \
        -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.spec.template.spec.containers[0].image}{"\n"}{end}' \
        | awk '$2 ~ /(^|\/)dms\// {print $1}'); do
        kubectl -n "$namespace" rollout restart "deploy/$deploy" >/dev/null
    done
    kubectl -n "$namespace" rollout status deploy -l "app.kubernetes.io/instance=$release" --timeout=20m >/dev/null
fi
kubectl -n "$namespace" get pods -o wide
