#!/usr/bin/env bash
# bootstrap.sh - install the pinned ArgoCD into the KIND clusters (spec 004).
#
# Verifies the SHA-256 of the pinned upstream manifest, renders infrastructure/argocd/install with the pinned kustomize, checks that every
# image of the rendered output is pinned by digest and equals argocd/versions.env, applies it with server-side apply and waits for every
# workload with an explicit timeout. Idempotent: a second run reconciles. The default kubeconfig (~/.kube/config) is never read, written or
# switched; a cluster whose API server is not loopback is refused; no Secret is read.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

usage() {
  cat <<EOF2
Usage: $0 [--timeout SECONDS] [dev|qa|prod ...]

  --timeout N  seconds to wait for EACH workload to become Ready (default ${ARGOCD_TIMEOUT})
  (no env)     all three environments

Environment: KIND_KUBECONFIG_DIR (default .kube), ARGOCD_TIMEOUT
Exit codes: 0 ok | 1 checksum, digest, apply or readiness failure | 2 usage or pre-flight failure (nothing was changed)
Output: "READY <env>-cluster <workload> <n>s" per workload and "RESULT <env>-cluster argocd installed|reconciled elapsed=<n>s version=v<x>".
EOF2
}

args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --timeout) [[ "${2:-}" =~ ^[0-9]+$ ]] || die 2 "--timeout needs a number of seconds"; ARGOCD_TIMEOUT="$2"; shift 2 ;;
    -h | --help) usage; exit 0 ;;
    -*) usage >&2; die 2 "unknown option $1" ;;
    *) args+=("$1"); shift ;;
  esac
done
parse_envs "${args[@]}"

for t in kubectl kustomize curl sha256sum; do
  command -v "${t}" >/dev/null || die 2 "${t} not found (scripts/ci/install-tools.sh all)"
done
for e in "${ENVS[@]}"; do require_kubeconfig "${e}"; done

# 1. the pinned manifest: download by commit, compare the SHA-256 with argocd/versions.env
fetch_manifest() {
  local dest="${CACHE_DIR}/install-${ARGOCD_COMMIT}.yaml" got
  mkdir -p "${CACHE_DIR}"
  if [ -f "${dest}" ] && [ "$(sha256sum "${dest}" | cut -d' ' -f1)" = "${ARGOCD_INSTALL_SHA256}" ]; then
    return 0
  fi
  rm -f "${dest}" "${dest}.tmp"
  curl -fsSL --retry 3 --max-time 180 -o "${dest}.tmp" "${ARGOCD_INSTALL_URL}" || die 1 "cannot download ${ARGOCD_INSTALL_URL}"
  got="$(sha256sum "${dest}.tmp" | cut -d' ' -f1)"
  if [ "${got}" != "${ARGOCD_INSTALL_SHA256}" ]; then
    rm -f "${dest}.tmp"
    die 1 "checksum of the upstream manifest (${got}) differs from argocd/versions.env (${ARGOCD_INSTALL_SHA256}); refusing to install"
  fi
  mv "${dest}.tmp" "${dest}"
}
fetch_manifest
log "manifest of ArgoCD v${ARGOCD_VERSION} (commit ${ARGOCD_COMMIT:0:12}) verified: sha256 ${ARGOCD_INSTALL_SHA256:0:12}..."

# 2. render, and prove that what will be applied is exactly what is recorded
RENDERED="$(mktemp)"
trap 'rm -f "${RENDERED}"' EXIT
kustomize build "${INSTALL_DIR}" >"${RENDERED}" || die 1 "kustomize build of ${INSTALL_DIR} failed"
check_images() {
  local want img bad=0
  want="$(printf '%s\n' "${ARGOCD_IMAGE%:*}@${ARGOCD_IMAGE_DIGEST}" "${DEX_IMAGE%:*}@${DEX_IMAGE_DIGEST}" "${REDIS_IMAGE%:*}@${REDIS_IMAGE_DIGEST}")"
  while IFS= read -r img; do
    [ -n "${img}" ] || continue
    if ! grep -qxF "${img}" <<<"${want}"; then
      fail "rendered image '${img}' is not pinned by a digest that equals argocd/versions.env"
      bad=1
    fi
  done < <(sed -n 's/^[[:space:]]*image:[[:space:]]*//p' "${RENDERED}" | sort -u)
  [ "${bad}" -eq 0 ] || die 1 "image digest check failed: the kustomization and argocd/versions.env disagree"
}
check_images
log "rendered output: every image is pinned by a digest that equals argocd/versions.env"

# 3. apply and wait, cluster by cluster
WORKLOADS=(statefulset/argocd-application-controller deployment/argocd-repo-server deployment/argocd-redis deployment/argocd-server deployment/argocd-applicationset-controller deployment/argocd-notifications-controller)
for e in "${ENVS[@]}"; do
  start="$(date +%s)"
  mode=installed
  if kctl "${e}" -n argocd get statefulset argocd-application-controller >/dev/null 2>&1; then mode=reconciled; fi
  kctl "${e}" apply --server-side --force-conflicts --field-manager argocd-bootstrap -f "${RENDERED}" >/dev/null || die 1 "${e}-cluster: kubectl apply failed"
  kctl "${e}" wait --for=condition=Established --timeout=60s crd/applications.argoproj.io crd/applicationsets.argoproj.io crd/appprojects.argoproj.io >/dev/null || die 1 "${e}-cluster: the ArgoCD CRDs were not established within 60s"
  for w in "${WORKLOADS[@]}"; do
    kctl "${e}" -n argocd rollout status "${w}" --timeout="${ARGOCD_TIMEOUT}s" >/dev/null 2>&1 || die 1 "${e}-cluster: ${w} did not become Ready within ${ARGOCD_TIMEOUT}s"
    log "READY ${e}-cluster ${w} $(($(date +%s) - start))s"
  done
  log "RESULT ${e}-cluster argocd ${mode} elapsed=$(($(date +%s) - start))s version=v${ARGOCD_VERSION}"
done
