#!/usr/bin/env bash
# root.sh - start the root application of each KIND cluster (spec 005).
#
# Applies, per cluster and in this order: the locked-down `default` project, the `root` project and the root Application (argocd/root/),
# which renders root-app/ for THAT cluster's environment and creates the layer projects and the children. Waits until the root is Synced
# and Healthy and every child is Synced and Healthy, within an explicit timeout; on failure it prints what is not ready and why.
# Idempotent: a second run reconciles. The default kubeconfig (~/.kube/config) is never read, written or switched; a cluster whose API
# server is not loopback is refused; the environment is bound to its cluster by the name of the control-plane node; no Secret is read.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

ROOT_TIMEOUT="${ROOT_TIMEOUT:-600}"
REVISION="main"
VALUES=""

usage() {
  cat <<EOF2
Usage: $0 [--revision REV] [--values FILE] [--timeout SECONDS] [dev|qa|prod ...]

  --revision REV   branch or tag every Application follows (default main). HEAD and anything that is not a plain branch or tag name is refused.
  --values FILE    an extra Helm values file of root-app/, for example ci/order-values.yaml (it must be in the pushed revision)
  --timeout N      seconds to wait for the root and its children (default ${ROOT_TIMEOUT})
  (no env)         all three environments

Environment: KIND_KUBECONFIG_DIR (default .kube), ROOT_TIMEOUT
Exit codes: 0 ok | 1 apply failure or not converged in time | 2 usage or pre-flight failure (nothing was changed)
Output (on success): "READY <env>-cluster <application> <n>s" per child, in the order they became ready, and "RESULT <env>-cluster root synced children=<n> revision=<rev> elapsed=<n>s".
EOF2
}

args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --revision) [ -n "${2:-}" ] || die 2 "--revision needs a branch or tag name"; REVISION="$2"; shift 2 ;;
    --values) [ -n "${2:-}" ] || die 2 "--values needs a file of root-app/"; VALUES="$2"; shift 2 ;;
    --timeout) [[ "${2:-}" =~ ^[0-9]+$ ]] || die 2 "--timeout needs a number of seconds"; ROOT_TIMEOUT="$2"; shift 2 ;;
    -h | --help) usage; exit 0 ;;
    -*) usage >&2; die 2 "unknown option $1" ;;
    *) args+=("$1"); shift ;;
  esac
done

[ "${REVISION}" != "HEAD" ] || die 2 "revision HEAD is refused: a floating reference cannot be reproduced (use a branch or tag name)"
[[ "${REVISION}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || die 2 "revision '${REVISION}' is not a plain branch or tag name"
if [ -n "${VALUES}" ]; then
  [[ "${VALUES}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*\.ya?ml$ ]] && [[ "${VALUES}" != *..* ]] || die 2 "--values '${VALUES}' is not a plain relative YAML path inside root-app/"
  [ -f "${REPO_ROOT}/root-app/${VALUES}" ] || die 2 "--values: root-app/${VALUES} does not exist"
fi
parse_envs "${args[@]}"
command -v kubectl >/dev/null || die 2 "kubectl not found (scripts/ci/install-tools.sh all)"
for e in "${ENVS[@]}"; do require_kubeconfig "${e}"; done
for e in "${ENVS[@]}"; do
  kctl "${e}" get node "${e}-cluster-control-plane" >/dev/null 2>&1 || die 2 "the kubeconfig of ${e} does not belong to ${e}-cluster (no node ${e}-cluster-control-plane)"
  kctl "${e}" -n argocd rollout status statefulset/argocd-application-controller --timeout=20s >/dev/null 2>&1 || die 2 "${e}-cluster: ArgoCD is not running (argocd/bootstrap.sh ${e})"
done

render_root() { # ENV: the root Application with its values filled in
  sed -e "s|@ENVIRONMENT@|$1|g" -e "s|@REVISION@|${REVISION}|g" "${SCRIPT_DIR}/root/application.yaml" |
    if [ -n "${VALUES}" ]; then awk -v f="${VALUES}" '{print} /^    helm:$/ {print "      valueFiles:"; print "        - " f}'; else cat; fi
}

app_table() { # ENV: name, sync, health of every Application, one per line
  kctl "$1" -n argocd get applications.argoproj.io -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.sync.status}{"\t"}{.status.health.status}{"\n"}{end}' 2>/dev/null
}

for e in "${ENVS[@]}"; do
  start="$(date +%s)"
  kctl "${e}" apply --server-side --force-conflicts --field-manager argocd-root -f "${SCRIPT_DIR}/root/default-project.yaml" -f "${SCRIPT_DIR}/root/project.yaml" >/dev/null || die 1 "${e}-cluster: the projects could not be applied"
  render_root "${e}" | kctl "${e}" apply --server-side --force-conflicts --field-manager argocd-root -f - >/dev/null || die 1 "${e}-cluster: the root application could not be applied"
  declare -A seen=()
  ready=0
  while [ "$(($(date +%s) - start))" -lt "${ROOT_TIMEOUT}" ]; do
    table="$(app_table "${e}")"
    children="$(kctl "${e}" -n argocd get application root -o jsonpath='{range .status.resources[?(@.kind=="Application")]}{.name}{"\n"}{end}' 2>/dev/null)" || children=""
    all=1
    n=0
    while IFS= read -r c; do
      [ -n "${c}" ] || continue
      n=$((n + 1))
      state="$(awk -F'\t' -v c="${c}" '$1 == c {print $2 "/" $3}' <<<"${table}")"
      if [ "${state}" = "Synced/Healthy" ]; then
        if [ -z "${seen[${c}]:-}" ]; then seen[${c}]="$(($(date +%s) - start))"; fi
      else
        all=0
      fi
    done <<<"${children}"
    root_state="$(awk -F'\t' '$1 == "root" {print $2 "/" $3}' <<<"${table}")"
    phase="$(kctl "${e}" -n argocd get application root -o jsonpath='{.status.operationState.phase}' 2>/dev/null)" || phase=""
    # the status must belong to the spec that was just applied: right after a change the controller still reports the previous comparison
    spec_src="$(kctl "${e}" -n argocd get application root -o jsonpath='{.spec.source}' 2>/dev/null)" || spec_src=""
    cmp_src="$(kctl "${e}" -n argocd get application root -o jsonpath='{.status.sync.comparedTo.source}' 2>/dev/null)" || cmp_src=""
    if [ "${n}" -gt 0 ] && [ "${all}" -eq 1 ] && [ "${root_state}" = "Synced/Healthy" ] && [ "${phase}" = "Succeeded" ] && [ -n "${spec_src}" ] && [ "${spec_src}" = "${cmp_src}" ]; then
      ready=1
      break
    fi
    sleep 3
  done
  if [ "${ready}" -ne 1 ]; then
    fail "${e}-cluster: the root application did not converge within ${ROOT_TIMEOUT}s (revision ${REVISION}); state of each Application (name, sync, health):"
    if ! app_table "${e}" >&2; then echo "(the state could not be read)" >&2; fi
    if ! kctl "${e}" -n argocd get applications.argoproj.io -o jsonpath='{range .items[*]}{.metadata.name}{": "}{range .status.conditions[*]}{.type}{" "}{.message}{" | "}{end}{.status.operationState.message}{"\n"}{end}' 2>/dev/null | cut -c1-400 >&2; then echo "(the conditions could not be read)" >&2; fi
    die 1 "${e}-cluster: not converged"
  fi
  for c in "${!seen[@]}"; do printf '%s %s\n' "${seen[${c}]}" "${c}"; done | sort -n -k1,1 -k2,2 | while read -r secs c; do log "READY ${e}-cluster ${c} ${secs}s"; done
  unset seen
  log "RESULT ${e}-cluster root synced children=${n} revision=${REVISION} elapsed=$(($(date +%s) - start))s"
done
