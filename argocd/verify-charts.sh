#!/usr/bin/env bash
# verify-charts.sh - download the four pinned Helm charts and refuse any whose SHA-256 differs from the pin of versions.env (spec 008, decision D2).
#
#   argocd/verify-charts.sh [--versions FILE] [--dest DIR]
#
# The push scenario checks the digest of each chart at deploy time (scripts/cd/lib.sh verify_chart). ArgoCD fetches a chart by its version and cannot check a digest, so the pull
# scenario checks it here, in CI and in the static checks, against the SAME pins: the bytes that ArgoCD is told to install by version are the bytes the push scenario verifies.
# Every chart is checked even if one fails; the verified files are kept in DEST (default .tools/cache/charts) for the checks that render them. Helm keeps its cache, config and data in
# a private temporary directory (no `helm repo add`, nothing in the home directory); only `helm pull` is called; nothing touches a cluster.
# Exit codes: 0 every chart equals its pin | 1 a chart cannot be downloaded or differs from its pin | 2 usage, missing tool or missing pin (before any download).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/.." && pwd)"
VERSIONS="${REPO}/versions.env"
DEST="${REPO}/.tools/cache/charts"

log() { printf '%s\n' "$*" >&2; }
die() { local rc="$1"; shift; printf 'ERROR: %s\n' "$*" >&2; exit "${rc}"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --versions) [ -n "${2:-}" ] || die 2 "--versions needs a file"; VERSIONS="$2"; shift 2 ;;
    --dest) [ -n "${2:-}" ] || die 2 "--dest needs a directory"; DEST="$2"; shift 2 ;;
    *) die 2 "usage: $0 [--versions FILE] [--dest DIR]" ;;
  esac
done
[ -r "${VERSIONS}" ] || die 2 "${VERSIONS} is not readable"
command -v helm >/dev/null || die 2 "helm not found (scripts/ci/install-tools.sh gates)"
command -v sha256sum >/dev/null || die 2 "sha256sum not found"
# shellcheck source=/dev/null
. "${VERSIONS}"

for P in CERT_MANAGER TRAEFIK KUBE_PROMETHEUS_STACK METRICS_SERVER; do
  for S in CHART_VERSION CHART_REPO CHART_SHA256; do
    var="${P}_${S}"
    [ -n "${!var:-}" ] || die 2 "${var} is not set in ${VERSIONS}: every chart must be pinned"
  done
done

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT
export HELM_CACHE_HOME="${WORK}/helm/cache"
export HELM_CONFIG_HOME="${WORK}/helm/config"
export HELM_DATA_HOME="${WORK}/helm/data"
mkdir -p "${HELM_CACHE_HOME}" "${HELM_CONFIG_HOME}" "${HELM_DATA_HOME}" "${DEST}"

FAILED=0
CHECKED=0
for NAME in cert-manager traefik kube-prometheus-stack metrics-server; do
  PREFIX="$(printf '%s' "${NAME}" | tr 'a-z-' 'A-Z_')"
  VERSION="${PREFIX}_CHART_VERSION"; VERSION="${!VERSION}"
  CHART_REPO="${PREFIX}_CHART_REPO"; CHART_REPO="${!CHART_REPO}"
  EXPECTED="${PREFIX}_CHART_SHA256"; EXPECTED="${!EXPECTED}"
  rm -f "${DEST}/${NAME}-${VERSION}.tgz"
  if ! helm pull "${NAME}" --repo "${CHART_REPO}" --version "${VERSION}" --destination "${DEST}" >/dev/null 2>"${WORK}/pull.err"; then
    log "ERROR: the chart ${NAME} ${VERSION} cannot be downloaded from ${CHART_REPO}: $(head -c 200 "${WORK}/pull.err")"
    FAILED=$((FAILED + 1))
    continue
  fi
  ACTUAL="$(sha256sum "${DEST}/${NAME}-${VERSION}.tgz" | cut -d' ' -f1)"
  if [ "${ACTUAL}" != "${EXPECTED}" ]; then
    log "ERROR: the chart ${NAME} ${VERSION} downloaded from ${CHART_REPO} has SHA-256 ${ACTUAL}, the pin in versions.env is ${EXPECTED}"
    rm -f "${DEST}/${NAME}-${VERSION}.tgz"
    FAILED=$((FAILED + 1))
    continue
  fi
  CHECKED=$((CHECKED + 1))
  printf 'CHART %s %s sha256=%s (matches the pin)\n' "${NAME}" "${VERSION}" "${ACTUAL}"
done

if [ "${FAILED}" -ne 0 ]; then
  die 1 "${FAILED} chart(s) failed; ${CHECKED} matched their pins"
fi
printf 'RESULT ok charts=%s\n' "${CHECKED}"
