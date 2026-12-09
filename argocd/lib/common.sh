#!/usr/bin/env bash
# Shared helpers for argocd/bootstrap.sh, argocd/teardown.sh and argocd/repo-credentials.sh (spec 004). Sourced, never executed.
#
# Safety (constitution principle IX): builds on kind/lib/common.sh, which points KUBECONFIG at /dev/null, so a call that forgets
# --kubeconfig fails loudly instead of reaching ~/.kube/config. Every cluster call goes through kctl, which names the kubeconfig
# file of the environment explicitly; a cluster whose API server is not loopback is refused (require_loopback). No Secret is read.

if [ -n "${ARGOCD_COMMON_LOADED:-}" ]; then
  return 0
fi
ARGOCD_COMMON_LOADED=1

ARGOCD_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_ROOT="$(cd "${ARGOCD_DIR}/.." && pwd)"
# shellcheck source=/dev/null
. "${REPO_ROOT}/kind/lib/common.sh"
# ARGOCD_VERSIONS_FILE exists for the acceptance test (it simulates a drifted pin); normal use never sets it.
ARGOCD_VERSIONS_FILE="${ARGOCD_VERSIONS_FILE:-${ARGOCD_DIR}/versions.env}"
# shellcheck source=/dev/null
. "${ARGOCD_VERSIONS_FILE}"
# shellcheck disable=SC2034  # INSTALL_DIR and CACHE_DIR are used by the scripts that source this file
INSTALL_DIR="${REPO_ROOT}/infrastructure/argocd/install"
# shellcheck disable=SC2034
CACHE_DIR="${REPO_ROOT}/.tools/argocd"
ARGOCD_TIMEOUT="${ARGOCD_TIMEOUT:-300}"

# kctl ENV ARGS...: kubectl against the cluster of ENV, by its kubeconfig file only
kctl() {
  local e="$1"
  shift
  kubectl --kubeconfig "$(kubeconfig_file "${e}")" "$@"
}

# require_kubeconfig ENV: the file exists (exit 2 otherwise) and its API server is loopback (exit 2 otherwise)
require_kubeconfig() {
  local e="$1" kc server
  kc="$(kubeconfig_file "${e}")"
  [ -f "${kc}" ] || die 2 "no kubeconfig for ${e}-cluster at ${kc} (run kind/setup-kind.sh ${e})"
  server="$(kubectl --kubeconfig "${kc}" config view --minify -o jsonpath='{.clusters[0].cluster.server}' 2>/dev/null)" || die 2 "cannot read the kubeconfig of ${e}-cluster"
  case "${server}" in
    https://127.0.0.1:* | https://localhost:*) ;;
    *) die 2 "${e}-cluster: API server '${server}' is not loopback (https://127.0.0.1:<port>); refusing to touch it (constitution IX)" ;;
  esac
}

# parse_envs ARGS...: sets ENVS to the named environments, or all three; exit 2 on an unknown name
parse_envs() {
  ENVS=()
  local a
  for a in "$@"; do
    valid_env "${a}" || die 2 "unknown environment '${a}' (dev, qa or prod)"
    ENVS+=("${a}")
  done
  if [ "${#ENVS[@]}" -eq 0 ]; then ENVS=("${ALL_ENVS[@]}"); fi
}
