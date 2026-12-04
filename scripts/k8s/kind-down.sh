#!/usr/bin/env bash
# Removes the kind cluster of scripts/k8s/kind-up.sh (P105-S56), with every
# release and volume in it. The images tagged for the chart stay in Docker.
set -euo pipefail
export PATH="${DMS_K8S_TOOLS:-$HOME/.local/bin}:$PATH"
kind delete cluster --name og-doc
