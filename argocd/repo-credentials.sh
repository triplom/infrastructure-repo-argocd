#!/usr/bin/env bash
# repo-credentials.sh - give ArgoCD credentials for a PRIVATE repository (spec 004). Optional: the public repository needs none.
#
#   ARGOCD_REPO_USERNAME=<user> ARGOCD_REPO_TOKEN=<fine-grained token, read-only> [ARGOCD_REPO_URL=<url>] argocd/repo-credentials.sh [env]
#
# The token travels only through the environment and a pipe to kubectl: never a file, an argument list or a log line. Exit 2 when a variable
# is missing or malformed. The Secret lives in the cluster only; nothing is written to the repository.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

if [ "${1:-}" = "-h" ] || [ "${1:-}" = "--help" ]; then
  sed -n '2,8p' "$0"
  exit 0
fi
parse_envs "$@"
command -v kubectl >/dev/null || die 2 "kubectl not found (scripts/ci/install-tools.sh all)"
[ -n "${ARGOCD_REPO_USERNAME:-}" ] || die 2 "ARGOCD_REPO_USERNAME is not set (the public repository needs no credentials)"
[ -n "${ARGOCD_REPO_TOKEN:-}" ] || die 2 "ARGOCD_REPO_TOKEN is not set"
[[ "${ARGOCD_REPO_USERNAME}" =~ ^[A-Za-z0-9._-]+$ ]] || die 2 "ARGOCD_REPO_USERNAME has characters that are not allowed"
[[ "${ARGOCD_REPO_TOKEN}" =~ ^[A-Za-z0-9_.~+/=-]+$ ]] || die 2 "ARGOCD_REPO_TOKEN has characters that are not allowed (it is never printed)"
url="${ARGOCD_REPO_URL:-https://github.com/triplom/infrastructure-repo-argocd.git}"
[[ "${url}" =~ ^https://[A-Za-z0-9./_-]+$ ]] || die 2 "ARGOCD_REPO_URL must be an https URL"
for e in "${ENVS[@]}"; do require_kubeconfig "${e}"; done

for e in "${ENVS[@]}"; do
  printf 'apiVersion: v1\nkind: Secret\nmetadata:\n  name: repo-credentials\n  namespace: argocd\n  labels:\n    argocd.argoproj.io/secret-type: repository\ntype: Opaque\nstringData:\n  type: git\n  url: "%s"\n  username: "%s"\n  password: "%s"\n' \
    "${url}" "${ARGOCD_REPO_USERNAME}" "${ARGOCD_REPO_TOKEN}" | kctl "${e}" apply -f - >/dev/null || die 1 "${e}-cluster: could not create the repository Secret"
  log "RESULT ${e}-cluster repository credentials applied (url ${url})"
done
