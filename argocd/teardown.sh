#!/usr/bin/env bash
# teardown.sh - remove ArgoCD from the KIND clusters (spec 004): Applications first (so their finalizers resolve while the controller
# still runs), then the namespace and every cluster-scoped object labelled app.kubernetes.io/part-of=argocd (CRDs, roles, bindings).
# To reset a whole cluster for an experiment, delete the cluster instead (kind/teardown-kind.sh).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  echo "Usage: $0 [dev|qa|prod ...]   (no env: all three). Exit: 0 ok | 1 removal failed | 2 usage or pre-flight failure"
  exit 0
fi
parse_envs "$@"
command -v kubectl >/dev/null || die 2 "kubectl not found (scripts/ci/install-tools.sh all)"
for e in "${ENVS[@]}"; do require_kubeconfig "${e}"; done

for e in "${ENVS[@]}"; do
  start="$(date +%s)"
  if kctl "${e}" get crd applications.argoproj.io >/dev/null 2>&1; then
    kctl "${e}" delete applications.argoproj.io --all --all-namespaces --wait=true --timeout=120s >/dev/null || die 1 "${e}-cluster: the Applications could not be deleted within 120s"
  fi
  kctl "${e}" delete namespace argocd --ignore-not-found --wait=true --timeout=180s >/dev/null || die 1 "${e}-cluster: namespace argocd was not removed within 180s"
  kctl "${e}" delete clusterrole,clusterrolebinding,customresourcedefinition -l app.kubernetes.io/part-of=argocd --ignore-not-found --wait=true --timeout=120s >/dev/null || die 1 "${e}-cluster: the cluster-scoped ArgoCD objects were not removed within 120s"
  log "RESULT ${e}-cluster argocd removed elapsed=$(($(date +%s) - start))s"
done
