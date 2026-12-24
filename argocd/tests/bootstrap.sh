#!/usr/bin/env bash
# Acceptance test for argocd/bootstrap.sh and argocd/teardown.sh (spec 004, user stories 1 to 4) on real KIND clusters.
#
#   argocd/tests/bootstrap.sh [--all] [--evidence DIR] [--settle SECONDS] [--keep] [--use-existing] [--other DIR]
#     default: dev-cluster only (CI); --all: dev, qa and prod
#     --evidence DIR   also write thesis evidence into DIR (transcript, checks, timings, components, settings, metrics, repo access,
#                      resources, host memory, environment manifest, generated tables, terminal screenshots, SHA256SUMS); docs/evidence.md
#     --settle N       wait N seconds after the install and sample resources again (idle footprint)
#     --keep           leave the clusters and ArgoCD in place (for screenshots); the caller tears down with kind/teardown-kind.sh
#     --use-existing   use clusters that already exist (they must hold no argocd namespace); never deletes a cluster it did not create
#
# Flow per run: (clusters created from zero by kind/setup-kind.sh) -> negative tests on the first cluster (non-loopback API server, wrong
# checksum, digest drift, workload not Ready within the timeout) -> teardown -> install from zero in every cluster -> checks (pods run the
# pinned digests, live settings, version through the API, metrics endpoints, the repo-server reads the public repository without credentials)
# -> idempotent re-run -> teardown.
#
# Safety (constitution IX): the scripts run with a SANDBOX HOME that holds a seeded fake kubeconfig and with KUBECONFIG unset; the test asserts
# that the sandbox kubeconfig and the user's real ~/.kube/config are byte-identical afterwards. It refuses to start unless
# argocd/tests/static-checks.sh passes, and it never reads the data of any Secret.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
# shellcheck source=argocd/tests/diagnose.sh
. "${HERE}/diagnose.sh"
# shellcheck source=/dev/null
. "${REPO}/argocd/versions.env"
export ARGOCD_IMAGE ARGOCD_IMAGE_DIGEST DEX_IMAGE DEX_IMAGE_DIGEST REDIS_IMAGE REDIS_IMAGE_DIGEST
export PATH="${REPO}/.tools/bin:${PATH}"
REPO_URL="https://github.com/triplom/infrastructure-repo-argocd.git"
PROBE_PATH="docs"

ENVS=(dev)
EVID=""
SETTLE=0
KEEP=0
USE_EXISTING=0
OTHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --all) ENVS=(dev qa prod); shift ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --settle) [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "usage: --settle SECONDS" >&2; exit 2; }; SETTLE="$2"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --use-existing) USE_EXISTING=1; shift ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 [--all] [--evidence DIR] [--settle SECONDS] [--keep] [--use-existing] [--other DIR]" >&2; exit 2 ;;
  esac
done
E1="${ENVS[0]}"

if [ -n "${EVID}" ] && [ -z "${ARGOCD_TEST_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -f "${EVID}"/{bootstrap.log,checks.tsv,timings.csv,components.csv,settings.csv,metrics.csv,repo-access.csv,resources.csv,host.csv,tables.md,SHA256SUMS}
  rm -f "${EVID}"/screenshots/bootstrap-*.png
  args=()
  if [ "${#ENVS[@]}" -gt 1 ]; then args+=(--all); fi
  args+=(--evidence "${EVID}" --settle "${SETTLE}")
  if [ "${KEEP}" = 1 ]; then args+=(--keep); fi
  if [ "${USE_EXISTING}" = 1 ]; then args+=(--use-existing); fi
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  ARGOCD_TEST_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/bootstrap.log"
  rc="${PIPESTATUS[0]}"
  set -e
  python3 "${REPO}/argocd/tests/evidence_tables.py" "${EVID}"
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/bootstrap.log" "${EVID}/screenshots/bootstrap" --title "argocd/tests/bootstrap.sh (${REPO##*/}, ${ENVS[*]})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

BOOTSTRAP="${REPO}/argocd/bootstrap.sh"
TEARDOWN="${REPO}/argocd/teardown.sh"
for t in kind kubectl kustomize docker python3 curl; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }
done
if ! SAFETY="$(bash "${HERE}/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: the scripts do not pass argocd/tests/static-checks.sh:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -15 >&2
  exit 2
fi
cluster_exists() { local list; list="$(kind get clusters 2>/dev/null)" || list=""; grep -qx "$1" <<<"${list}"; }

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/argocd-test.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
DATA="${EVID:-${TMP}/data}"
mkdir -p "${DATA}" "${KIND_KUBECONFIG_DIR}"
STEP=""
CHECKS=0
FAILED=0
OWNED=()
PF_PID=""

REAL_KUBECONFIG="${HOME}/.kube/config"
real_sha() { if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi; }
REAL_SHA_BEFORE="$(real_sha)"
export DOCKER_CONFIG="${DOCKER_CONFIG:-${HOME}/.docker}"
export HOME="${TMP}/home"
unset KUBECONFIG
mkdir -p "${HOME}/.kube"
cat >"${HOME}/.kube/config" <<'KCEOF'
apiVersion: v1
kind: Config
current-context: fake-aks-prod
clusters:
- name: fake-aks-prod
  cluster:
    server: https://fake-aks-prod.invalid:443
contexts:
- name: fake-aks-prod
  context:
    cluster: fake-aks-prod
    user: fake-user
users:
- name: fake-user
  user: {}
KCEOF
chmod 600 "${HOME}/.kube/config"
SANDBOX_SHA_BEFORE="$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)"

step() { STEP="$1"; echo "-- $1"; }
check() {
  local desc="$1" result=ok; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else result=FAIL; echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
  printf '%s\t%s\t%s\n' "${STEP}" "${desc}" "${result}" >>"${DATA}/checks.tsv"
}
kc() { local e="$1"; shift; kubectl --kubeconfig "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig" "$@"; }
same() { [ "$1" = "$2" ]; }
out_has() { grep -qE "$1" "${OUT}"; }
out_lacks() { ! grep -qE "$1" "${OUT}"; }
RC=0
OUT=""
RUNN=0
run() { # CMD...: sets RC and OUT (the log of the run)
  RUNN=$((RUNN + 1))
  OUT="${TMP}/run-${RUNN}.log"
  RC=0
  "$@" >"${OUT}" 2>&1 || RC=$?
}

printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
echo 'environment,workload,seconds' >"${DATA}/timings.csv"
echo 'environment,pod,container,image,pinned_by_digest,matches_versions_env' >"${DATA}/components.csv"
echo 'environment,setting,expected,actual,ok' >"${DATA}/settings.csv"
echo 'environment,component,endpoint,ok,series' >"${DATA}/metrics.csv"
echo 'environment,application,repository,revision,path,seconds_to_status,sync_status,error_condition,credentials_used' >"${DATA}/repo-access.csv"
echo 'sample,environment,node,cpu_percent,mem_mib,pids' >"${DATA}/resources.csv"
echo 'phase,mem_available_mib,load1' >"${DATA}/host.csv"

host_sample() { printf '%s,%s,%s\n' "$1" "$(awk '/^MemAvailable/ {printf "%d", $2 / 1024}' /proc/meminfo)" "$(cut -d' ' -f1 /proc/loadavg)" >>"${DATA}/host.csv"; }
resource_sample() { # SAMPLE ENV: CPU and memory of the three node containers, from docker
  local line name cpu mem pids
  while IFS=, read -r name cpu mem pids; do
    mem="$(sed -E 's/^([0-9.]+)([KMG]i?B).*/\1 \2/' <<<"${mem}")"
    printf '%s,%s,%s,%s,%s,%s\n' "$1" "$2" "${name#"${2}"-cluster-}" "${cpu%\%}" "$(awk '{u=$2; v=$1; if (u ~ /^G/) v*=1024; else if (u ~ /^K/) v/=1024; printf "%.0f", v}' <<<"${mem}")" "${pids}" >>"${DATA}/resources.csv"
  done < <(docker stats --no-stream --format '{{.Name}},{{.CPUPerc}},{{.MemUsage}},{{.PIDs}}' "${2}-cluster-control-plane" "${2}-cluster-worker" "${2}-cluster-worker2")
}

# ns_count ENV: how many namespaces named argocd exist (0 or 1); no output and exit 2 when the API server cannot be asked
ns_count() {
  local names
  names="$(kc "$1" get namespaces -o name)" || return 2
  awk '$0 == "namespace/argocd" {n++} END {print n + 0}' <<<"${names}"
}
# crd_count ENV: how many *.argoproj.io CRDs exist; no output and exit 2 when the API server cannot be asked
crd_count() {
  local names
  names="$(kc "$1" get customresourcedefinitions -o name)" || return 2
  awk '/\.argoproj\.io$/ {n++} END {print n + 0}' <<<"${names}"
}

# pf_fetch ENV SERVICE REMOTE_PORT URLPATH OUTFILE: GET through a loopback port-forward to the service. The API server proxy is not used for metrics:
# the upstream NetworkPolicies admit pods of any namespace (Prometheus) but not the host-network traffic of the API server proxy.
pf_fetch() {
  local e="$1" svc="$2" rport="$3" upath="$4" outfile="$5" pflog port="" rc=0 _
  pflog="${TMP}/pf-${e}-${svc}-${rport}.log"
  kc "${e}" -n argocd port-forward --address 127.0.0.1 "svc/${svc}" ":${rport}" >"${pflog}" 2>&1 &
  PF_PID=$!
  for _ in $(seq 1 30); do
    port="$(sed -n 's/^Forwarding from 127\.0\.0\.1:\([0-9]*\) -> .*$/\1/p' "${pflog}" | head -1)"
    [ -z "${port}" ] || break
    sleep 1
  done
  if [ -n "${port}" ]; then curl -fsS --max-time 30 -o "${outfile}" "http://127.0.0.1:${port}${upath}" 2>>"${pflog}" || rc=$?; else rc=1; fi
  if kill -0 "${PF_PID}" 2>/dev/null; then kill "${PF_PID}"; fi
  if wait "${PF_PID}" 2>/dev/null; then :; fi
  PF_PID=""
  return "${rc}"
}

cleanup() {
  local rc=$? e
  if [ -n "${PF_PID}" ] && kill -0 "${PF_PID}" 2>/dev/null; then kill "${PF_PID}"; fi
  if [ "${KEEP}" = 0 ] && [ "${#OWNED[@]}" -gt 0 ]; then
    for e in "${OWNED[@]}"; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  fi
  if [ "${rc}" -eq 0 ] && [ "${FAILED}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP#"${REPO}"/}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

echo "== ArgoCD bootstrap test (${ENVS[*]}), ArgoCD v${ARGOCD_VERSION} ($(git -C "${REPO}" rev-parse --short HEAD), $(date -u +%Y-%m-%dT%H:%MZ))"
host_sample start

step "0. clusters from spec 002 (created from zero unless --use-existing)"
for e in "${ENVS[@]}"; do
  if cluster_exists "${e}-cluster"; then
    if [ "${USE_EXISTING}" = 0 ]; then
      echo "ERROR: ${e}-cluster already exists; this test starts from zero. Use --use-existing or run kind/teardown-kind.sh ${e} first." >&2
      exit 2
    fi
    kind get kubeconfig --name "${e}-cluster" >"${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
    chmod 600 "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
    if kc "${e}" get namespace argocd >/dev/null 2>&1; then
      echo "ERROR: ${e}-cluster already has a namespace argocd; run argocd/teardown.sh ${e} first (this test never removes what it did not create)." >&2
      exit 2
    fi
  else
    run bash "${REPO}/kind/setup-kind.sh" --timeout 420 "${e}"
    check "${e}: kind/setup-kind.sh creates the cluster (exit 0)" same "${RC}" 0
    OWNED+=("${e}")
  fi
done
for e in "${ENVS[@]}"; do
  host_sample "before-${e}"
  resource_sample before "${e}"
done

step "1. negative tests on ${E1}-cluster: nothing is applied and nothing is reported as installed"
FAKEDIR="${TMP}/fakekc"
mkdir -p "${FAKEDIR}"
sed -e 's#server: https://fake-aks-prod.invalid:443#server: https://10.255.255.1:6443#' "${HOME}/.kube/config" >"${FAKEDIR}/${E1}-cluster.kubeconfig"
run env KIND_KUBECONFIG_DIR="${FAKEDIR}" bash "${BOOTSTRAP}" "${E1}"
check "non-loopback API server: exit 2" same "${RC}" 2
check "non-loopback API server: the message says not loopback" out_has "not loopback"
check "non-loopback API server: no RESULT line" out_lacks "^RESULT"
BAD_SHA="${TMP}/versions-badsha.env"
sed -e 's/^ARGOCD_INSTALL_SHA256=.*/ARGOCD_INSTALL_SHA256=0000000000000000000000000000000000000000000000000000000000000000/' "${REPO}/argocd/versions.env" >"${BAD_SHA}"
run env ARGOCD_VERSIONS_FILE="${BAD_SHA}" bash "${BOOTSTRAP}" "${E1}"
check "wrong checksum: exit 1" same "${RC}" 1
check "wrong checksum: the message names the checksum" out_has "checksum"
check "wrong checksum: the namespace argocd was not created" same "$(ns_count "${E1}")" 0
BAD_DIGEST="${TMP}/versions-baddigest.env"
sed -e 's/^REDIS_IMAGE_DIGEST=.*/REDIS_IMAGE_DIGEST=sha256:1111111111111111111111111111111111111111111111111111111111111111/' "${REPO}/argocd/versions.env" >"${BAD_DIGEST}"
run env ARGOCD_VERSIONS_FILE="${BAD_DIGEST}" bash "${BOOTSTRAP}" "${E1}"
check "digest drift (kustomization differs from versions.env): exit 1" same "${RC}" 1
check "digest drift: the message names the digest" out_has "digest"
check "digest drift: the namespace argocd was not created" same "$(ns_count "${E1}")" 0
run bash "${BOOTSTRAP}" --timeout 5 "${E1}"
check "workloads not Ready within 5 s: exit 1" same "${RC}" 1
check "workloads not Ready within 5 s: the message names the timeout" out_has "not (become )?Ready|timed out"
check "workloads not Ready within 5 s: no RESULT line" out_lacks "^RESULT"
run bash "${TEARDOWN}" "${E1}"
check "teardown after the failed install: exit 0" same "${RC}" 0
check "teardown: the namespace argocd is gone" same "$(ns_count "${E1}")" 0
check "teardown: the ArgoCD CRDs are gone" same "$(crd_count "${E1}")" 0

install_checks() { # ENV: everything the install must satisfy
  local e="$1" pods svc l start now secs
  step "3. ${e}-cluster: pinned images, live settings, version, metrics, repository access"
  pods="${TMP}/pods-${e}.json"
  kc "${e}" -n argocd get pods -o json >"${pods}"
  python3 - "${e}" "${pods}" "${DATA}/components.csv" <<'PYEOF'
import csv, json, os, sys
env, path, out = sys.argv[1:4]
want = {f"{os.environ[k + '_IMAGE'].rsplit(':', 1)[0]}@{os.environ[k + '_IMAGE_DIGEST']}" for k in ("ARGOCD", "DEX", "REDIS")}
with open(out, "a", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    for pod in json.load(open(path))["items"]:
        for c in pod["spec"]["containers"] + pod["spec"].get("initContainers", []):
            img = c["image"]
            w.writerow([env, pod["metadata"]["name"], c["name"], img, "yes" if "@sha256:" in img else "no", "yes" if img in want else "no"])
PYEOF
  check "${e}: every container of every pod is pinned by digest" bash -c "! awk -F, -v e=${e} '\$1==e && \$5!=\"yes\"' '${DATA}/components.csv' | grep -q ."
  check "${e}: every container image equals the digest in argocd/versions.env" bash -c "! awk -F, -v e=${e} '\$1==e && \$6!=\"yes\"' '${DATA}/components.csv' | grep -q ."
  check "${e}: all ArgoCD pods are Running and Ready" bash -c "[ -z \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get pods --no-headers | awk '{split(\$2,a,\"/\"); if (a[1]!=a[2] || \$3!=\"Running\") print}')\" ]"
  local want_rec actual_rec insecure dex lim_missing
  want_rec="unset"
  actual_rec="$(kc "${e}" -n argocd get configmap argocd-cm -o jsonpath='{.data.timeout\.reconciliation}')"
  actual_rec="${actual_rec:-unset}"
  insecure="$(kc "${e}" -n argocd get configmap argocd-cmd-params-cm -o jsonpath='{.data.server\.insecure}')"
  dex="$(kc "${e}" -n argocd get deployment argocd-dex-server -o jsonpath='{.spec.replicas}')"
  lim_missing="$(python3 - "${pods}" <<'PYEOF'
import json, sys
n = 0
for pod in json.load(open(sys.argv[1]))["items"]:
    for c in pod["spec"]["containers"]:
        r = c.get("resources", {})
        if not (r.get("limits", {}).get("memory") and r.get("requests", {}).get("memory")):
            n += 1
print(n)
PYEOF
)"
  printf '%s,timeout.reconciliation (argocd-cm),%s,%s,%s\n' "${e}" "${want_rec}" "${actual_rec}" "$([ "${want_rec}" = "${actual_rec}" ] && echo yes || echo no)" >>"${DATA}/settings.csv"
  printf '%s,server.insecure (argocd-cmd-params-cm),true,%s,%s\n' "${e}" "${insecure}" "$([ "${insecure}" = true ] && echo yes || echo no)" >>"${DATA}/settings.csv"
  printf '%s,argocd-dex-server replicas,0,%s,%s\n' "${e}" "${dex}" "$([ "${dex}" = 0 ] && echo yes || echo no)" >>"${DATA}/settings.csv"
  printf '%s,containers without memory requests and limits,0,%s,%s\n' "${e}" "${lim_missing}" "$([ "${lim_missing}" = 0 ] && echo yes || echo no)" >>"${DATA}/settings.csv"
  check "${e}: timeout.reconciliation is not set in argocd-cm (ArgoCD's own defaults apply: variant A of spec 006)" same "${actual_rec}" "${want_rec}"
  check "${e}: server.insecure is true (UI through loopback port-forward)" same "${insecure}" true
  check "${e}: Dex runs at zero replicas" same "${dex}" 0
  check "${e}: every container has memory requests and limits" same "${lim_missing}" 0
  check "${e}: the initial admin Secret exists (its data is never read)" kc "${e}" -n argocd get secret argocd-initial-admin-secret -o name
  # version through the API (unauthenticated endpoint), via a loopback port-forward
  local ver="" vbody="${TMP}/version-${e}.json"
  if pf_fetch "${e}" argocd-server 80 /api/version "${vbody}"; then ver="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("Version",""))' "${vbody}")"; fi
  printf '%s,argocd-server /api/version,v%s,%s,%s\n' "${e}" "${ARGOCD_VERSION}" "${ver:-none}" "$([[ "${ver}" == "v${ARGOCD_VERSION}"* ]] && echo yes || echo no)" >>"${DATA}/settings.csv"
  check "${e}: /api/version reports v${ARGOCD_VERSION}" bash -c "[[ '${ver}' == 'v${ARGOCD_VERSION}'* ]]"
  # metrics through a loopback port-forward to each metrics service
  for svc in "controller:argocd-metrics:8082" "server:argocd-server-metrics:8083" "repo-server:argocd-repo-server:8084"; do
    IFS=: read -r comp name p <<<"${svc}"
    local body="${TMP}/metrics-${e}-${comp}.txt" ok=no series=0
    if pf_fetch "${e}" "${name}" "${p}" /metrics "${body}" && grep -q '^go_goroutines' "${body}"; then ok=yes; series="$(grep -vc '^#' "${body}")"; fi
    printf '%s,%s,%s:%s/metrics,%s,%s\n' "${e}" "${comp}" "${name}" "${p}" "${ok}" "${series}" >>"${DATA}/metrics.csv"
    check "${e}: ${comp} metrics endpoint answers with Prometheus text" same "${ok}" yes
  done
  # the repo-server reads the public repository without credentials: a throw-away Application with manual sync
  local rev
  rev="$(git ls-remote "${REPO_URL}" refs/heads/main | cut -f1)"
  check "${e}: the probe revision is a full commit SHA (main resolved now, then pinned)" bash -c "[[ '${rev}' =~ ^[0-9a-f]{40}\$ ]]"
  kc "${e}" apply -f - >/dev/null <<APPEOF
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: repo-access-probe
  namespace: argocd
spec:
  project: default
  source:
    repoURL: ${REPO_URL}
    targetRevision: ${rev}
    path: ${PROBE_PATH}
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
APPEOF
  start="$(date +%s)"
  local sync="" errc=""
  for _ in $(seq 1 60); do
    sync="$(kc "${e}" -n argocd get application repo-access-probe -o jsonpath='{.status.sync.status}' 2>/dev/null)" || sync=""
    errc="$(kc "${e}" -n argocd get application repo-access-probe -o jsonpath='{range .status.conditions[*]}{.type}{" "}{end}' 2>/dev/null)" || errc=""
    if [ -n "${sync}" ] && [ "${sync}" != Unknown ]; then break; fi
    if grep -q 'ComparisonError' <<<"${errc}"; then break; fi
    sleep 2
  done
  now="$(date +%s)"
  secs=$((now - start))
  printf '%s,repo-access-probe,%s,%s,%s,%s,%s,%s,no\n' "${e}" "${REPO_URL}" "${rev}" "${PROBE_PATH}" "${secs}" "${sync:-none}" "$(grep -q 'ComparisonError' <<<"${errc}" && echo ComparisonError || echo none)" >>"${DATA}/repo-access.csv"
  check "${e}: the repo-server reads the public repository without credentials (sync status ${sync:-none})" bash -c "[ -n '${sync}' ] && [ '${sync}' != Unknown ] && ! grep -q ComparisonError <<<'${errc}'"
  kc "${e}" -n argocd delete application repo-access-probe --wait=true --timeout=60s >/dev/null 2>&1 || echo "WARNING: could not delete the probe Application in ${e}-cluster" >&2
  check "${e}: the probe Application is deleted (manual sync: nothing was applied)" bash -c "! kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get application repo-access-probe"
  l="$(kc "${e}" -n argocd get applications -o name | wc -l)"
  check "${e}: no Application is left" same "${l}" 0
}

for e in "${ENVS[@]}"; do
  step "2. ${e}-cluster: install from zero, idempotent re-run"
  run bash "${BOOTSTRAP}" "${e}"
  [ "${RC}" -eq 0 ] || diagnose_install "${e}" "${OUT}" "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
  check "${e}: bootstrap exits 0" same "${RC}" 0
  check "${e}: result line says installed with the pinned version" out_has "^RESULT ${e}-cluster argocd installed elapsed=[0-9]+s version=v${ARGOCD_VERSION}\$"
  while read -r line; do
    printf '%s,%s,%s\n' "${e}" "$(awk '{print $3}' <<<"${line}")" "$(awk '{gsub(/s$/, "", $4); print $4}' <<<"${line}")" >>"${DATA}/timings.csv"
  done < <(grep "^READY ${e}-cluster " "${OUT}")
  printf '%s,total (RESULT line),%s\n' "${e}" "$(sed -n "s/^RESULT ${e}-cluster argocd installed elapsed=\([0-9]*\)s.*/\1/p" "${OUT}")" >>"${DATA}/timings.csv"
  check "${e}: the READY lines name the six workloads" bash -c "[ \$(grep -c '^READY ${e}-cluster ' '${OUT}') -ge 6 ]"
  run bash "${BOOTSTRAP}" "${e}"
  [ "${RC}" -eq 0 ] || diagnose_install "${e}" "${OUT}" "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
  check "${e}: re-run exits 0 and reports reconciled" bash -c "[ ${RC} = 0 ] && grep -qE '^RESULT ${e}-cluster argocd reconciled' '${OUT}'"
  if [ "${SETTLE}" -gt 0 ]; then echo "settling for ${SETTLE}s to sample the idle footprint"; sleep "${SETTLE}"; fi
  host_sample "after-${e}"
  resource_sample after "${e}"
  install_checks "${e}"
done

step "4. optional credentials: refused without the variables"
run env -u ARGOCD_REPO_USERNAME -u ARGOCD_REPO_TOKEN bash "${REPO}/argocd/repo-credentials.sh" "${E1}"
check "repo-credentials.sh without the variables: exit 2" same "${RC}" 2
check "repo-credentials.sh without the variables: no Secret was created" bash -c "[ -z \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${E1}-cluster.kubeconfig' -n argocd get secrets -l argocd.argoproj.io/secret-type=repository -o name)\" ]"

step "5. teardown and the user's kubeconfig"
for e in "${ENVS[@]}"; do
  if [ "${KEEP}" = 1 ]; then break; fi
  run bash "${TEARDOWN}" "${e}"
  check "${e}: teardown exits 0 and reports removed" bash -c "[ ${RC} = 0 ] && grep -qE '^RESULT ${e}-cluster argocd removed' '${OUT}'"
  check "${e}: the namespace argocd is gone" same "$(ns_count "${e}")" 0
done
host_sample end
check "the sandbox kubeconfig is byte-identical" same "$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)" "${SANDBOX_SHA_BEFORE}"
check "the user's real ~/.kube/config is byte-identical" same "$(HOME="$(getent passwd "$(id -un)" | cut -d: -f6)" bash -c 'if [ -f "${HOME}/.kube/config" ]; then sha256sum "${HOME}/.kube/config" | cut -d" " -f1; else echo absent; fi')" "${REAL_SHA_BEFORE}"

echo "== ArgoCD bootstrap test: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
