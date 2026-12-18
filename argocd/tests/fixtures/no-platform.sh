#!/usr/bin/env bash
# no-platform.sh - prepare a KIND cluster with ArgoCD but WITHOUT the platform for the acceptance tests that run the root with ci/order-values.yaml (specs 005 and 007).
#
#   argocd/tests/fixtures/no-platform.sh --kubeconfig FILE
#
# Installs the pinned, verified Gateway API CRDs (the applications render HTTPRoutes) and applies the test-only health override of HTTPRoute objects
# (argocd-cm-httproute-healthy.yaml) under its own field manager. Explicit kubeconfig, loopback API servers only (constitution IX); no Secret is read.
# Exit codes: 0 ok | 1 a step failed | 2 usage or a non-loopback or unreadable kubeconfig.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../../.." && pwd)"
KUBECONFIG_FILE=""

die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --kubeconfig) [ -n "${2:-}" ] || die 2 "--kubeconfig needs a file"; KUBECONFIG_FILE="$2"; shift 2 ;;
    *) die 2 "usage: $0 --kubeconfig FILE" ;;
  esac
done
[ -n "${KUBECONFIG_FILE}" ] || die 2 "usage: $0 --kubeconfig FILE"
[ -r "${KUBECONFIG_FILE}" ] || die 2 "the kubeconfig ${KUBECONFIG_FILE} is not readable"
server="$(kubectl --kubeconfig "${KUBECONFIG_FILE}" config view --minify -o jsonpath='{.clusters[0].cluster.server}')" || die 2 "the kubeconfig ${KUBECONFIG_FILE} cannot be read by kubectl"
case "${server}" in
  https://127.0.0.1:* | https://localhost:* | https://\[::1\]:*) ;;
  *) die 2 "the API server '${server}' is not loopback (the experiment clusters listen on loopback only): not touching it" ;;
esac

bash "${REPO}/scripts/platform/gateway-api-crds.sh" --apply "${KUBECONFIG_FILE}" >/dev/null || die 1 "the Gateway API CRDs could not be installed"
kubectl --kubeconfig "${KUBECONFIG_FILE}" apply --server-side --force-conflicts --field-manager test-fixture -f "${HERE}/argocd-cm-httproute-healthy.yaml" >/dev/null || die 1 "the test-only HTTPRoute health could not be applied"
echo "no-platform fixture ready: Gateway API CRDs installed, HTTPRoute health is the test-only override"
