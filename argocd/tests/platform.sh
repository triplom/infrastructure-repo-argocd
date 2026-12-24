#!/usr/bin/env bash
# Live test of the platform and monitoring layers of the root application (spec 008, user stories 1, 2, 5 and 6) on real KIND clusters, ONE AT A TIME.
#
#   argocd/tests/platform.sh [--all] [--revision BRANCH] [--control] [--evidence DIR] [--keep] [--use-existing] [--other DIR]
#     default: dev-cluster only; --all: dev, then qa, then prod (each cluster is removed before the next is created: the host holds one environment at a time)
#     --revision B     the branch ArgoCD follows (default: the current branch). ArgoCD reads GitHub, so the branch must be pushed and equal HEAD.
#     --control        also, on the first cluster: an HTTPRoute whose Gateway does not exist (what the health check of the pinned ArgoCD says, and what the old
#                      override of argocd-cm said), then the override is removed again (decision D7)
#     --evidence DIR   also write thesis evidence into DIR (docs/evidence.md): transcript, checks, raw kubectl output, tables, terminal screenshots, SHA256SUMS
#     --keep           leave the last cluster, ArgoCD and the root in place (for screenshots); the caller tears down with kind/teardown-kind.sh
#     --use-existing   use clusters that already exist (they must hold no argocd namespace); never deletes a cluster it did not create
#
# Flow per environment: cluster (spec 002) -> ArgoCD (spec 004) -> argocd/root.sh with the REAL values of root-app/ (Grafana Secret, projects, platform, monitoring, apps) -> every child
# Synced and Healthy, the charts equal to the pins of versions.env, the order of the waves -> the platform works (GatewayClass, Gateway, certificate, HTTPS and the redirect for each
# application, with the local CA only) -> the monitoring works (targets, rules, Grafana with the generated Secret, kubectl top) -> the projects refuse a kind, a repository and a namespace
# they do not list -> a second root.sh changes nothing (the password is not regenerated) -> [control of the HTTPRoute health] -> the cluster is removed.
#
# Safety (constitution IX): sandbox HOME with a seeded fake kubeconfig, KUBECONFIG unset, explicit kubeconfig files; the user's real ~/.kube/config must be byte-identical afterwards.
# The Grafana password is read only to prove that the Secret is what Grafana uses: it goes to curl through standard input and is in no file and in no line of this log.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
# shellcheck source=argocd/tests/diagnose.sh
. "${HERE}/diagnose.sh"
# shellcheck source=/dev/null
. "${REPO}/argocd/versions.env"
# shellcheck source=/dev/null
. "${REPO}/versions.env"
export ARGOCD_IMAGE ARGOCD_IMAGE_DIGEST DEX_IMAGE DEX_IMAGE_DIGEST REDIS_IMAGE REDIS_IMAGE_DIGEST
export PATH="${REPO}/.tools/bin:${PATH}"
REPO_URL="https://github.com/triplom/infrastructure-repo-argocd.git"
PROBE="${HERE}/platform_probe.py"
ROOT_PROBE="${HERE}/root_probe.py"

ENVS=(dev)
EVID=""
KEEP=0
USE_EXISTING=0
CONTROL=0
OTHER=""
REVISION=""
while [ $# -gt 0 ]; do
  case "$1" in
    --all) ENVS=(dev qa prod); shift ;;
    --revision) [ -n "${2:-}" ] || { echo "usage: --revision BRANCH" >&2; exit 2; }; REVISION="$2"; shift 2 ;;
    --control) CONTROL=1; shift ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --use-existing) USE_EXISTING=1; shift ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 [--all] [--revision BRANCH] [--control] [--evidence DIR] [--keep] [--use-existing] [--other DIR]" >&2; exit 2 ;;
  esac
done
E1="${ENVS[0]}"
if [ -z "${REVISION}" ]; then REVISION="$(git -C "${REPO}" rev-parse --abbrev-ref HEAD)"; fi
if [ "${REVISION}" = "HEAD" ]; then echo "ERROR: detached HEAD: pass --revision BRANCH" >&2; exit 2; fi
[[ "${REVISION}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || { echo "ERROR: revision '${REVISION}' is not a plain branch name" >&2; exit 2; }
LOCAL_SHA="$(git -C "${REPO}" rev-parse HEAD)"
REMOTE_SHA="$(git ls-remote "${REPO_URL}" "refs/heads/${REVISION}" | cut -f1)"
if [ "${REMOTE_SHA}" != "${LOCAL_SHA}" ]; then
  echo "ERROR: ArgoCD reads ${REPO_URL}, where ${REVISION} is '${REMOTE_SHA:-missing}' but HEAD is ${LOCAL_SHA}. Push first." >&2
  exit 2
fi

# One cluster with ArgoCD, the platform, the monitoring stack and the applications needs about 3 GB and the CPUs of the host. On a host that something else is using, the run does not fail in a
# way that says anything about the charts (spec 007: swap full, load average 200, etcd timeouts), so it is refused before it creates anything. Override: PLATFORM_ALLOW_BUSY_HOST=1.
if [ -z "${PLATFORM_ALLOW_BUSY_HOST:-}" ]; then
  AVAIL_MIB="$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)"
  LOAD1="$(cut -d' ' -f1 /proc/loadavg)"
  if [ "${AVAIL_MIB}" -lt 5500 ] || [ "${LOAD1%%.*}" -ge 4 ]; then
    echo "REFUSING to run on a busy host: ${AVAIL_MIB} MiB available (5500 needed) and a one-minute load of ${LOAD1} (below 4 needed). Stop what else is running (IDE, other agents, containers) and retry." >&2
    exit 2
  fi
fi

if [ -n "${EVID}" ] && [ -z "${PLATFORM_TEST_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -rf "${EVID}"/{platform.log,checks.tsv,converge.csv,applications.csv,charts.csv,order.csv,https.csv,observe.csv,footprint.csv,host.csv,routes.csv,httproutes.csv,negative.csv,idempotence.csv,gateway.csv,tables.md,SHA256SUMS,raw,rendered}
  rm -f "${EVID}"/screenshots/platform-*.png
  # the offline evidence (E2, E8, E10) on the same committed tree: kept as raw output; a failure stops the run before any cluster exists
  mkdir -p "${EVID}/raw"
  offline() { # NAME COMMAND...
    local name="$1" rc=0
    shift
    "$@" >"${EVID}/raw/${name}.tmp" 2>&1 || rc=$?
    sed -e "s#${REPO}#<repo>#g" -e "s#${HOME}#~#g" "${EVID}/raw/${name}.tmp" >"${EVID}/raw/${name}.log"
    rm -f "${EVID}/raw/${name}.tmp"
    if [ "${rc}" -ne 0 ]; then
      echo "REFUSING to continue: ${name} failed (raw/${name}.log)" >&2
      exit 2
    fi
  }
  offline static-checks bash "${HERE}/static-checks.sh"
  offline static-selftest bash "${HERE}/static-checks.sh" --self-test
  offline verify-charts-test python3 "${HERE}/verify_charts_test.py"
  offline verify-charts-selftest python3 "${HERE}/verify_charts_test.py" --self-test
  offline verify-charts bash "${REPO}/argocd/verify-charts.sh"
  offline quality-gates python3 "${REPO}/scripts/ci/quality_gates.py"
  if [ -n "${OTHER}" ]; then offline parity bash "${REPO}/scripts/parity-check.sh" --other "${OTHER}"; fi
  git -C "${REPO}" fetch -q origin main
  BASE="$(git -C "${REPO}" merge-base origin/main HEAD)"
  echo "${BASE}" >"${EVID}/raw/base-commit.txt"
  git -C "${REPO}" diff --name-status --no-renames "${BASE}" HEAD >"${EVID}/raw/changed-files.tsv"
  git -C "${REPO}" show "${BASE}:.quality-gates/known-failures.txt" >"${EVID}/raw/known-failures-before.txt"
  cp "${REPO}/.quality-gates/known-failures.txt" "${EVID}/raw/known-failures-after.txt"
  # the offline checks above load the host (the self-test takes minutes on all CPUs): wait until it is quiet again before the first cluster, the child checks it too
  if [ -z "${PLATFORM_ALLOW_BUSY_HOST:-}" ]; then
    for _ in $(seq 1 90); do
      if [ "$(cut -d' ' -f1 /proc/loadavg | cut -d. -f1)" -lt 3 ] && [ "$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)" -ge 5500 ]; then break; fi
      sleep 10
    done
  fi
  args=(--revision "${REVISION}" --evidence "${EVID}")
  if [ "${#ENVS[@]}" -gt 1 ]; then args+=(--all); fi
  if [ "${CONTROL}" = 1 ]; then args+=(--control); fi
  if [ "${KEEP}" = 1 ]; then args+=(--keep); fi
  if [ "${USE_EXISTING}" = 1 ]; then args+=(--use-existing); fi
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  PLATFORM_TEST_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/platform.log"
  rc="${PIPESTATUS[0]}"
  set -e
  python3 "${HERE}/platform_evidence_tables.py" "${EVID}"
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/platform.log" "${EVID}/screenshots/platform" --title "argocd/tests/platform.sh (${REPO##*/}, ${ENVS[*]})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS ! -path './real/*' | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

BOOTSTRAP="${REPO}/argocd/bootstrap.sh"
ROOT="${REPO}/argocd/root.sh"
for t in kind kubectl kustomize helm docker python3 curl git jq; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }
done
if ! SAFETY="$(bash "${HERE}/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: argocd/tests/static-checks.sh fails:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -15 >&2
  exit 2
fi
cluster_exists() { local list; list="$(kind get clusters 2>/dev/null)" || list=""; grep -qx "$1" <<<"${list}"; }

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/platform-test.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
DATA="${EVID:-${TMP}/data}"
mkdir -p "${DATA}/raw" "${DATA}/rendered" "${KIND_KUBECONFIG_DIR}"
STEP=""
CHECKS=0
FAILED=0
OWNED=()
SAMPLERS=()

REAL_KUBECONFIG="${HOME}/.kube/config"
real_sha() { if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi; }
REAL_SHA_BEFORE="$(real_sha)"
REAL_HOME="${HOME}"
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
RC=0
OUT=""
RUNN=0
run() { # CMD...: sets RC and OUT (the log of the run)
  RUNN=$((RUNN + 1))
  OUT="${TMP}/run-${RUNN}.log"
  RC=0
  "$@" >"${OUT}" 2>&1 || RC=$?
}
rc_and_out() { [ "${RC}" = "$1" ] && grep -q -- "$2" "${OUT}"; } # the last run exited with $1 and printed $2
now_ms() { date +%s%3N; }
secs_since() { awk -v a="$1" -v b="$(now_ms)" 'BEGIN {printf "%.1f", (b - a) / 1000}'; }
# wait_until TIMEOUT_S CMD...: polls every second; returns 0 as soon as CMD succeeds, 1 on timeout
wait_until() {
  local limit="$1" t0 spent
  shift
  t0="$(date +%s)"
  while ! "$@" >/dev/null 2>&1; do
    spent=$(($(date +%s) - t0))
    if [ "${spent}" -ge "${limit}" ]; then return 1; fi
    sleep 1
  done
}
probe() { python3 "${PROBE}" "$@"; }
rprobe() { python3 "${ROOT_PROBE}" "$@"; }
redact() { sed -e "s#${REPO}#<repo>#g" -e "s#${REAL_HOME}#~#g" -e "s#${TMP}#<tmp>#g"; }
real_sha_now() { HOME="$(getent passwd "$(id -un)" | cut -d: -f6)" bash -c 'if [ -f "${HOME}/.kube/config" ]; then sha256sum "${HOME}/.kube/config" | cut -d" " -f1; else echo absent; fi'; }
gw_ports() { case "$1" in dev) echo "8080 8443" ;; qa) echo "9080 9443" ;; prod) echo "10080 10443" ;; esac; } # HTTP and HTTPS host ports (docs/kind-clusters.md)
app_host() { if [ "$1" = prod ]; then echo "$2.gitops.local"; else echo "$2-$1.gitops.local"; fi; }

printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
echo 'environment,label,seconds,children' >"${DATA}/converge.csv"
echo 'environment,component,object,condition,status' >"${DATA}/gateway.csv"
echo 'environment,app,host,https_port,status,tls_verify_result,issuer,redirect_status,redirect_location' >"${DATA}/https.csv"
echo 'environment,targets_expected,targets_up,app_series,requests_total,rules_ok,grafana_health,grafana_login,grafana_wrong_login,dashboards,datasources,top_nodes' >"${DATA}/observe.csv"
echo 'environment,pod,cpu_millicores,memory_mib' >"${DATA}/footprint.csv"
echo 'epoch,environment,mem_used_mib,mem_available_mib,swap_used_mib,load1' >"${DATA}/host.csv"
echo 'environment,case,expected,observed' >"${DATA}/negative.csv"
echo 'environment,case,route,application_state' >"${DATA}/routes.csv"
echo 'environment,namespace,route,accepted,resolved_refs,application,application_health' >"${DATA}/httproutes.csv"
echo 'environment,state_before,state_after,seconds' >"${DATA}/idempotence.csv"

snap() { # ENV LABEL: raw kubectl output of the cluster; the evidence tables are built from these files
  local e="$1" l="$2"
  kc "${e}" -n argocd get applications.argoproj.io -o json >"${DATA}/raw/${e}-${l}-applications.json"
  kc "${e}" -n argocd get appprojects.argoproj.io -o json >"${DATA}/raw/${e}-${l}-appprojects.json"
  kc "${e}" -n argocd get configmap argocd-cm -o jsonpath='{.data}' >"${DATA}/raw/${e}-${l}-argocd-cm.json"
}

sample_apps() { # ENV FILE: epoch, name, sync, health of every Application every 2 seconds (the first Healthy sample is the time to Healthy)
  local e="$1" f="$2" rows
  while :; do
    if rows="$(kc "${e}" -n argocd get applications.argoproj.io -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.status.sync.status}{"\t"}{.status.health.status}{"\n"}{end}' 2>/dev/null)"; then
      printf '%s\n' "${rows}" | awk -v t="$(date +%s)" -F'\t' 'NF == 3 {print t "\t" $1 "\t" $2 "\t" $3}' >>"${f}"
    fi
    sleep 2
  done
}
sample_host() { # ENV: the load of the host every 15 s: memory used and available (MiB), swap used (MiB), one-minute load: numbers only (the capacity finding of spec 007)
  local e="$1"
  while :; do
    printf '%s,%s,%s,%s\n' "$(date +%s)" "${e}" "$(free -m | awk '/^Mem:/ {print $3 "," $7} /^Swap:/ {s = $3} END {print s}' | paste -sd, -)" "$(cut -d' ' -f1 /proc/loadavg)"
    sleep 15
  done
}
stop_samplers() {
  local p
  for p in "${SAMPLERS[@]:-}"; do
    [ -n "${p}" ] || continue
    if kill "${p}" 2>/dev/null; then wait "${p}" 2>/dev/null || echo "note: sampler ${p} stopped" >&2; fi
  done
  SAMPLERS=()
}

cleanup() {
  local rc=$? e
  stop_samplers
  if [ "${KEEP}" = 0 ] && [ "${#OWNED[@]}" -gt 0 ]; then
    for e in "${OWNED[@]}"; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  fi
  if [ "${rc}" -eq 0 ] && [ "${FAILED}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP#"${REPO}"/}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

# observation helpers, the same questions as scripts/cd/tests/acceptance.sh of the push scenario: HTTPS through the Gateway with the local CA only, Prometheus through the service proxy of the API
# server, Grafana through the Gateway with the password of the generated Secret (standard input only)
ca_of() { kc "$1" -n traefik get secret gitops-gateway-tls -o jsonpath='{.data.ca\.crt}' | base64 -d >"${TMP}/ca-$1.crt"; }
probe_route() { # ENV APP: HTTPS through the Gateway (name resolved to loopback, certificate verified against the CA of the cluster), the redirect on the plain port; one row of https.csv
  local e="$1" a="$2" hp sp host ca code="000" verify="-" issuer="-" rcode="000" rloc="-"
  read -r hp sp <<<"$(gw_ports "${e}")"
  host="$(app_host "${e}" "${a}")"
  ca="${TMP}/ca-${e}.crt"
  for _ in $(seq 1 30); do
    if curl -sv --max-time 10 --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/body-${e}-${a}" -w '%{http_code} %{ssl_verify_result}\n' "https://${host}:${sp}/health" >"${TMP}/curl-out" 2>"${TMP}/curl-err"; then
      read -r code verify <"${TMP}/curl-out"
      [ "${code}" = 200 ] && break
    fi
    sleep 2
  done
  issuer="$(sed -n 's/^\*[[:space:]]*issuer:[[:space:]]*//p' "${TMP}/curl-err" | head -1)"
  read -r rcode rloc <<<"$(curl -s --max-time 10 --resolve "${host}:${hp}:127.0.0.1" -o /dev/null -w '%{http_code} %{redirect_url}' "http://${host}:${hp}/")"
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${a}" "${host}" "${sp}" "${code}" "${verify}" "${issuer:-none}" "${rcode}" "${rloc}" >>"${DATA}/https.csv"
  check "${e}/${a}: https://${host}:${sp}/health answers 200 'ok', the certificate verifies against the CA of the cluster (status ${code}, verify result ${verify}, issuer ${issuer:-none}); http://${host}:${hp}/ answers 301 to https (status ${rcode})" \
    bash -c "[ '${code}' = 200 ] && [ '${verify}' = 0 ] && [ '${issuer}' = 'CN=gitops-local-ca' ] && grep -q ok '${TMP}/body-${e}-${a}' && [ '${rcode}' = 301 ] && [ '${rloc}' = 'https://${host}:${sp}/' ]"
}
PROM_PROXY="/api/v1/namespaces/monitoring/services/kube-prometheus-stack-prometheus:http-web/proxy"
prom() { kc "$1" get --raw "${PROM_PROXY}$2"; }
prom_value() { # ENV EXPRESSION: the first value of an instant query, or 0
  local e="$1" q out
  q="$(jq -rn --arg q "$2" '$q | @uri')"
  out="$(prom "${e}" "/api/v1/query?query=${q}" | jq -r '.data.result[0].value[1] // "0"')" || out=0
  printf '%s' "${out%%.*}"
}
grafana_curl() { # ENV CREDENTIALS(yes|wrong|none) PATH: HTTP status and body of Grafana through the Gateway, certificate verified against the CA of the cluster
  local e="$1" cred="$2" path="$3" host sp ca
  host="$(app_host "${e}" grafana)"
  read -r _ sp <<<"$(gw_ports "${e}")"
  ca="${TMP}/ca-${e}.crt"
  case "${cred}" in
    yes) kc "${e}" -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d | { IFS= read -r PWV || [ -n "${PWV}" ]; printf 'user = "admin:%s"\n' "${PWV}"; } | curl -s --max-time 20 -K - --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
    wrong) printf 'user = "admin:not-the-password"\n' | curl -s --max-time 20 -K - --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
    *) curl -s --max-time 20 --resolve "${host}:${sp}:127.0.0.1" --cacert "${ca}" -o "${TMP}/grafana-body" -w '%{http_code}' "https://${host}:${sp}${path}" ;;
  esac
}
pw_absent() { # ENV: the Grafana password is in no file of the repository (the checkout holds the evidence) and in no log of this run
  local pw
  pw="$(kc "$1" -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d)"
  [ -n "${pw}" ] || return 1
  if grep -rqF -f <(printf '%s\n' "${pw}") --exclude-dir=.git --exclude-dir=.tools "${REPO}" 2>/dev/null; then return 1; fi
  if grep -rqF -f <(printf '%s\n' "${pw}") "${TMP}" 2>/dev/null; then return 1; fi
  return 0
}
observe_env() { # ENV: what Prometheus and Grafana show, and the footprint of the platform and the stack
  local e="$1" a SPT WANT TUP SER REQ RULES GH GL GW GD DS DASH TOPN ARGOUP
  WANT="$(kc "${e}" get deployments -A -o json | jq -r '[.items[] | select(.metadata.namespace | test("^(app1|app2)-")) | .spec.replicas] | add')"
  read -r _ SPT <<<"$(gw_ports "${e}")"
  for a in app1 app2; do
    for _ in 1 2 3 4 5 6 7 8; do curl -s --max-time 10 --resolve "$(app_host "${e}" "${a}"):${SPT}:127.0.0.1" --cacert "${TMP}/ca-${e}.crt" -o /dev/null "https://$(app_host "${e}" "${a}"):${SPT}/" || echo "note: a request for traffic failed"; done
  done
  TUP=0 SER=0 REQ=0 RULES=0 ARGOUP=0
  for _ in $(seq 1 40); do
    TUP="$(prom_value "${e}" 'count(up{job=~"app1|app2"} == 1)')"
    SER="$(prom_value "${e}" 'count(app_request_count_total)')"
    REQ="$(prom_value "${e}" 'sum(app_request_count_total)')"
    ARGOUP="$(prom_value "${e}" 'count(up{namespace="argocd"} == 1)')"
    RULES="$(prom "${e}" '/api/v1/rules' | jq -r '[.data.groups[] | select(.name == "gitops-apps") | .rules[] | select(.health == "ok")] | length' 2>/dev/null)" || RULES=0
    [ "${TUP}" = "${WANT}" ] && [ "${SER}" -gt 0 ] && [ "${RULES}" = 5 ] && [ "${ARGOUP}" -ge 3 ] && break
    sleep 4
  done
  GH="000"
  for _ in $(seq 1 20); do GH="$(grafana_curl "${e}" none /api/health)" || GH=000; [ "${GH}" = 200 ] && break; sleep 3; done
  GL="$(grafana_curl "${e}" yes '/api/search?type=dash-db')" || GL=000
  DASH="$(jq -r '[.[] | .uid] | sort | join("+")' "${TMP}/grafana-body" 2>/dev/null)" || DASH=none
  GW="$(grafana_curl "${e}" wrong /api/search)" || GW=000
  GD="$(grafana_curl "${e}" yes /api/datasources)" || GD=000
  DS="$(jq -r '[.[] | .name] | sort | join("+")' "${TMP}/grafana-body" 2>/dev/null)" || DS=none
  TOPN=no
  if kc "${e}" top nodes >/dev/null 2>&1 && kc "${e}" top pods -A >/dev/null 2>&1; then TOPN=yes; fi
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "${e}" "${WANT}" "${TUP}" "${SER}" "${REQ}" "${RULES}" "${GH}" "${GL}" "${GW}" "${DASH}" "${DS}" "${TOPN}" >>"${DATA}/observe.csv"
  check "${e}: Prometheus scrapes app1 and app2 through their ServiceMonitors (${TUP} of ${WANT} targets up, one per replica) and holds the application metrics (${SER} series, ${REQ} requests counted)" bash -c "[ '${TUP}' = '${WANT}' ] && [ '${WANT}' -gt 0 ] && [ '${SER}' -gt 0 ] && [ '${REQ}' -gt 0 ]"
  check "${e}: Prometheus scrapes ArgoCD through the ServiceMonitors of infrastructure/argocd/monitoring (${ARGOUP} targets of the namespace argocd up, three expected)" bash -c "[ '${ARGOUP}' -ge 3 ]"
  check "${e}: the rule group gitops-apps holds its five rules, all healthy (${RULES})" same "${RULES}" 5
  check "${e}: Grafana over HTTPS through the Gateway: health ${GH}; the Secret's password is accepted (${GL}) and another is refused (${GW})" bash -c "[ '${GH}' = 200 ] && [ '${GL}' = 200 ] && [ '${GW}' = 401 ]"
  check "${e}: the dashboards of Git are loaded (${DASH}) and the only datasource is Prometheus (${DS}, status ${GD}): none for the Alertmanager that is not installed" bash -c "[ '${DASH}' = 'gitops-apps+gitops-resources' ] && [ '${DS}' = Prometheus ] && [ '${GD}' = 200 ]"
  check "${e}: kubectl top nodes and kubectl top pods work (metrics-server)" same "${TOPN}" yes
  check "${e}: the Grafana password is in no file of the repository checkout and in no log of this run" pw_absent "${e}"
  kc "${e}" top pods -A --no-headers 2>/dev/null | awk -v e="${e}" '$1 ~ /^(argocd|cert-manager|traefik|monitoring)$/ {gsub(/m/, "", $3); gsub(/Mi/, "", $4); printf "%s,%s/%s,%s,%s\n", e, $1, $2, $3, $4}' >>"${DATA}/footprint.csv"
}

# the state a repeated root.sh must not change: the pods of the platform and the monitoring (UIDs) and the Grafana Secret
plat_state() {
  local e="$1" ns
  { for ns in cert-manager traefik monitoring; do kc "${e}" -n "${ns}" get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' 2>/dev/null; done
    kc "${e}" -n monitoring get secret grafana-admin -o jsonpath='{.metadata.uid}' 2>/dev/null; } | sort | sha256sum | cut -d' ' -f1
}
cond() { kc "$1" get "$2" -o jsonpath="{.status.conditions[?(@.type==\"$3\")].status}" 2>/dev/null; }
cond_ns() { kc "$1" -n "$2" get "$3" -o jsonpath="{.status.conditions[?(@.type==\"$4\")].status}" 2>/dev/null; }

negative_apps() { # ENV: three Applications that the projects must refuse, each with its reason in the status of the Application
  local e="$1" st
  kc "${e}" apply -f - >/dev/null <<EOF
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: neg-kind, namespace: argocd}
spec:
  project: platform
  source: {repoURL: ${REPO_URL}, targetRevision: ${REVISION}, path: argocd/tests/fixtures/forbidden-kind}
  destination: {server: https://kubernetes.default.svc, namespace: traefik}
  syncPolicy: {automated: {prune: true}}
---
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: neg-repo, namespace: argocd}
spec:
  project: platform
  source: {repoURL: https://example.invalid/forbidden.git, targetRevision: main, path: x}
  destination: {server: https://kubernetes.default.svc, namespace: traefik}
---
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: neg-namespace, namespace: argocd}
spec:
  project: monitoring
  source: {repoURL: ${REPO_URL}, targetRevision: ${REVISION}, path: argocd/tests/fixtures/forbidden-kind}
  destination: {server: https://kubernetes.default.svc, namespace: kube-public}
EOF
  wait_until 120 bash -c "kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get application neg-kind -o jsonpath='{.status.operationState.syncResult.resources[*].message}' | grep -q 'is not permitted in project'" || echo "note: neg-kind has no refusal to show after 120 s"
  wait_until 60 bash -c "kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get application neg-repo -o jsonpath='{.status.conditions[*].type}' | grep -q InvalidSpecError" || echo "note: neg-repo has no InvalidSpecError after 60 s"
  wait_until 60 bash -c "kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get application neg-namespace -o jsonpath='{.status.conditions[*].type}' | grep -q InvalidSpecError" || echo "note: neg-namespace has no InvalidSpecError after 60 s"
  snap "${e}" negative
  kc "${e}" -n argocd get application neg-kind -o jsonpath='{.status.operationState.message}{"\n"}{.status.operationState.syncResult.resources[*].message}{"\n"}' | redact >"${DATA}/raw/${e}-negative-neg-kind.txt"
  st="$(probe app-state "${DATA}/raw/${e}-negative-applications.json" neg-kind)"
  printf '%s,%s,%s,"%s"\n' "${e}" "a kind outside the whitelist of the project platform (StatefulSet)" "not permitted in project platform" "${st//\"/\'} -- $(sed -n 2p "${DATA}/raw/${e}-negative-neg-kind.txt" | tr '"' "'")" >>"${DATA}/negative.csv"
  check "${e}: a StatefulSet is refused by the project platform, visibly (${st:0:150})" grep -qiE 'is not permitted in project' "${DATA}/raw/${e}-negative-neg-kind.txt"
  check "${e}: the StatefulSet was not created" bash -c "! kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n traefik get statefulset forbidden-kind-test"
  probe app-state "${DATA}/raw/${e}-negative-applications.json" neg-repo >"${DATA}/raw/${e}-negative-neg-repo.txt"
  printf '%s,%s,%s,"%s"\n' "${e}" "a repository outside the sourceRepos of the project platform" "InvalidSpecError (repository not permitted)" "$(tr '"' "'" <"${DATA}/raw/${e}-negative-neg-repo.txt")" >>"${DATA}/negative.csv"
  check "${e}: a repository that is not in the sourceRepos of the project is refused ($(cut -c1-150 "${DATA}/raw/${e}-negative-neg-repo.txt"))" bash -c "grep -q 'InvalidSpecError' '${DATA}/raw/${e}-negative-neg-repo.txt' && grep -q 'not permitted in project' '${DATA}/raw/${e}-negative-neg-repo.txt'"
  probe app-state "${DATA}/raw/${e}-negative-applications.json" neg-namespace >"${DATA}/raw/${e}-negative-neg-namespace.txt"
  printf '%s,%s,%s,"%s"\n' "${e}" "a namespace outside the destinations of the project monitoring" "InvalidSpecError (destination not permitted)" "$(tr '"' "'" <"${DATA}/raw/${e}-negative-neg-namespace.txt")" >>"${DATA}/negative.csv"
  check "${e}: a namespace that is not a destination of the project is refused ($(cut -c1-150 "${DATA}/raw/${e}-negative-neg-namespace.txt"))" bash -c "grep -q 'InvalidSpecError' '${DATA}/raw/${e}-negative-neg-namespace.txt' && grep -q 'do not match any of the allowed destinations' '${DATA}/raw/${e}-negative-neg-namespace.txt'"
  kc "${e}" -n argocd delete application neg-kind neg-repo neg-namespace --ignore-not-found --wait=true --timeout=120s >/dev/null
}

control_route() { # ENV: the health of an HTTPRoute whose Gateway does not exist, with the health check of the pinned ArgoCD and with the old override
  local e="$1" t0
  kc "${e}" apply -f - >/dev/null <<EOF
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata: {name: route-control, namespace: argocd}
spec:
  sourceRepos: [${REPO_URL}]
  destinations: [{server: https://kubernetes.default.svc, namespace: route-control}]
  clusterResourceWhitelist: [{group: "", kind: Namespace}]
  namespaceResourceWhitelist: [{group: gateway.networking.k8s.io, kind: HTTPRoute}]
---
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: route-control, namespace: argocd}
spec:
  project: route-control
  source: {repoURL: ${REPO_URL}, targetRevision: ${REVISION}, path: argocd/tests/fixtures/route-control}
  destination: {server: https://kubernetes.default.svc, namespace: route-control}
  syncPolicy: {automated: {prune: true}, syncOptions: [CreateNamespace=true]}
EOF
  wait_until 120 bash -c "[ \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get application route-control -o jsonpath='{.status.sync.status}')\" = Synced ]" || echo "note: route-control is not Synced after 120 s"
  sleep 20
  local s1 s2 s3 appstate
  s1="$(kc "${e}" -n argocd get application route-control -o jsonpath='{.status.health.status}')"
  echo "${e},the health check of the pinned ArgoCD (no override),orphan,${s1}" >>"${DATA}/routes.csv"
  check "${e} control: with the health check of the pinned ArgoCD an HTTPRoute whose Gateway does not exist is not Healthy (${s1})" bash -c "[ '${s1}' = Progressing ]"
  snap "${e}" control-upstream
  kc "${e}" apply --server-side --force-conflicts --field-manager test-fixture -f "${HERE}/fixtures/argocd-cm-httproute-healthy.yaml" >/dev/null
  # a change of argocd-cm is not applied to the health already computed: the controller reassesses it at the next refresh of the Application, so ask for one
  kc "${e}" -n argocd annotate application route-control argocd.argoproj.io/refresh=hard --overwrite >/dev/null
  t0="$(date +%s)"
  wait_until 120 bash -c "[ \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get application route-control -o jsonpath='{.status.health.status}')\" = Healthy ]" || echo "note: route-control is not Healthy after 120 s"
  s2="$(kc "${e}" -n argocd get application route-control -o jsonpath='{.status.health.status}')"
  echo "${e},the old override (Healthy once it exists),orphan,${s2}" >>"${DATA}/routes.csv"
  check "${e} control: with the old override the same route counts as Healthy (${s2}, after $(($(date +%s) - t0)) s): it hid a route that nothing accepts" bash -c "[ '${s2}' = Healthy ]"
  kc "${e}" -n argocd patch configmap argocd-cm --type=json -p '[{"op":"remove","path":"/data/resource.customizations.health.gateway.networking.k8s.io_HTTPRoute"}]' >/dev/null
  kc "${e}" -n argocd annotate application route-control argocd.argoproj.io/refresh=hard --overwrite >/dev/null
  wait_until 120 bash -c "[ \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get application route-control -o jsonpath='{.status.health.status}')\" = Progressing ]" || echo "note: route-control is not Progressing after 120 s"
  s3="$(kc "${e}" -n argocd get application route-control -o jsonpath='{.status.health.status}')"
  echo "${e},the override removed again,orphan,${s3}" >>"${DATA}/routes.csv"
  check "${e} control: with the override removed the route is ${s3} again, and no override remains in argocd-cm" bash -c "[ '${s3}' = Progressing ] && [ -z \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get configmap argocd-cm -o jsonpath='{.data.resource\\.customizations\\.health\\.gateway\\.networking\\.k8s\\.io_HTTPRoute}')\" ]"
  appstate="$(kc "${e}" -n argocd get application "app2-${e}" -o jsonpath='{.status.health.status}')"
  check "${e} control: the application route of app2 stays Healthy throughout (${appstate}): the Gateway accepts it" bash -c "[ '${appstate}' = Healthy ]"
  kc "${e}" -n argocd delete application route-control --ignore-not-found --wait=true --timeout=120s >/dev/null
  kc "${e}" -n argocd delete appproject route-control --ignore-not-found >/dev/null
  kc "${e}" delete namespace route-control --ignore-not-found --wait=true --timeout=120s >/dev/null
}

do_env() { # ENV: one environment from nothing to measured, then (unless --keep or the cluster pre-existed) back to nothing
  local e="$1" t0 t0ms before after secs hostpid samplepid app n
  step "${e}. cluster (spec 002) and ArgoCD (spec 004)"
  if cluster_exists "${e}-cluster"; then
    if [ "${USE_EXISTING}" = 0 ]; then
      echo "ERROR: ${e}-cluster already exists; this test starts from zero. Use --use-existing or run kind/teardown-kind.sh ${e} first." >&2
      exit 2
    fi
    kind get kubeconfig --name "${e}-cluster" >"${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
    chmod 600 "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
    if kc "${e}" get namespace argocd >/dev/null 2>&1; then
      echo "ERROR: ${e}-cluster already has a namespace argocd; run argocd/teardown.sh ${e} first." >&2
      exit 2
    fi
  else
    run bash "${REPO}/kind/setup-kind.sh" --timeout 420 "${e}"
    check "${e}: kind/setup-kind.sh creates the cluster (exit 0)" same "${RC}" 0
    OWNED+=("${e}")
  fi
  run bash "${BOOTSTRAP}" "${e}"
  [ "${RC}" -eq 0 ] || diagnose_install "${e}" "${OUT}" "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
  check "${e}: argocd/bootstrap.sh installs ArgoCD v${ARGOCD_VERSION} (exit 0)" same "${RC}" 0
  check "${e}: nothing of the platform exists yet (no namespace cert-manager, traefik or monitoring)" bash -c "[ -z \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' get namespace cert-manager traefik monitoring --ignore-not-found -o name)\" ]"

  step "${e}. argocd/root.sh with the real values of root-app/ on ${REVISION} @ ${LOCAL_SHA:0:7}: the Grafana Secret, the projects, the platform, the monitoring, the applications"
  : >"${DATA}/raw/${e}-samples.tsv"
  sample_host "${e}" >>"${DATA}/host.csv" &
  hostpid=$!
  sample_apps "${e}" "${DATA}/raw/${e}-samples.tsv" &
  samplepid=$!
  SAMPLERS=("${hostpid}" "${samplepid}")
  t0="$(date +%s)"
  t0ms="$(now_ms)"
  run bash "${ROOT}" --revision "${REVISION}" --timeout 1200 "${e}"
  secs="$(secs_since "${t0ms}")"
  redact <"${OUT}" >"${DATA}/raw/${e}-root.log"
  check "${e}: argocd/root.sh converges (exit 0) in ${secs} s" same "${RC}" 0
  if [ "${RC}" -ne 0 ]; then
    snap "${e}" final
    tail -n 12 "${DATA}/raw/${e}-root.log" | cut -c1-600
    echo "the root did not converge: the checks that follow need it, the run stops here (the cluster is removed)"
    exit 1
  fi
  n="$(sed -n "s/^RESULT ${e}-cluster root synced children=\([0-9]*\) .*/\1/p" "${OUT}")"
  printf '%s,%s,%s,%s\n' "${e}" "root" "${secs}" "${n:-0}" >>"${DATA}/converge.csv"
  sleep 6
  snap "${e}" final
  kill "${samplepid}" 2>/dev/null || echo "note: the Application sampler had stopped"
  wait "${samplepid}" 2>/dev/null || echo "note: the Application sampler stopped"
  SAMPLERS=("${hostpid}")

  step "${e}. every child is Synced and Healthy, from the pinned charts, in the order of the waves"
  check "${e}: the root and every child are Synced and Healthy" same "$(probe not-ready "${DATA}/raw/${e}-final-applications.json")" ""
  check "${e}: the live children are exactly the ones the chart renders for ${e} (${n:-0})" same "$(rprobe live "${DATA}/raw/${e}-final-applications.json")" "$(cd "${REPO}" && rprobe expected "${e}" "${REVISION}" values.yaml)"
  probe children "${e}" "${DATA}/raw/${e}-final-applications.json" "${DATA}/raw/${e}-samples.tsv" "${t0}" >"${DATA}/raw/${e}-children.csv"
  { if [ "${e}" = "${E1}" ]; then cat "${DATA}/raw/${e}-children.csv"; else tail -n +2 "${DATA}/raw/${e}-children.csv"; fi; } >>"${DATA}/applications.csv"
  probe charts "${e}" "${DATA}/raw/${e}-final-applications.json" "${REPO}/versions.env" >"${DATA}/raw/${e}-charts.csv"
  { if [ "${e}" = "${E1}" ]; then cat "${DATA}/raw/${e}-charts.csv"; else tail -n +2 "${DATA}/raw/${e}-charts.csv"; fi; } >>"${DATA}/charts.csv"
  check "${e}: the four chart children name the chart, repository and version of versions.env, the release name of the push scenario and the shared values files, no inline values" same "$(awk -F, 'NR > 1 && $10 == "yes" {n++} END {print n + 0}' "${DATA}/raw/${e}-charts.csv")" 4
  check "${e}: no child was created before a child of a lower wave was Healthy (the order of the waves)" same "$(probe order-ok "${DATA}/raw/${e}-final-applications.json" "${DATA}/raw/${e}-samples.tsv")" ok
  check "${e}: the projects hold no wildcard" same "$(probe wildcards "${DATA}/raw/${e}-final-appprojects.json")" 0
  check "${e}: the namespaces of the platform and the monitoring exist" bash -c "[ \"\$(kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' get namespace cert-manager traefik monitoring -o name | wc -l)\" = 3 ]"

  step "${e}. the platform works"
  {
    printf '%s,GatewayClass,traefik,Accepted,%s\n' "${e}" "$(cond "${e}" gatewayclass/traefik Accepted)"
    printf '%s,Gateway,traefik/gitops-gateway,Programmed,%s\n' "${e}" "$(cond_ns "${e}" traefik gateway/gitops-gateway Programmed)"
    printf '%s,Certificate,traefik/gitops-gateway-tls,Ready,%s\n' "${e}" "$(cond_ns "${e}" traefik certificate/gitops-gateway-tls Ready)"
    printf '%s,ClusterIssuer,selfsigned-bootstrap,Ready,%s\n' "${e}" "$(cond "${e}" clusterissuer/selfsigned-bootstrap Ready)"
    printf '%s,ClusterIssuer,gitops-local-ca,Ready,%s\n' "${e}" "$(cond "${e}" clusterissuer/gitops-local-ca Ready)"
  } >>"${DATA}/gateway.csv"
  check "${e}: the GatewayClass traefik is Accepted, the Gateway gitops-gateway is Programmed, the certificate is Ready and both issuers are Ready" bash -c "[ \"\$(awk -F, -v e='${e}' '\$1 == e && NR > 1 && \$5 == \"True\" {n++} END {print n + 0}' '${DATA}/gateway.csv')\" = 5 ]"
  kc "${e}" get httproutes.gateway.networking.k8s.io -A -o json >"${DATA}/raw/${e}-httproutes.json"
  probe routes "${e}" "${DATA}/raw/${e}-final-applications.json" "${DATA}/raw/${e}-httproutes.json" >"${DATA}/raw/${e}-httproutes.csv"
  tail -n +2 "${DATA}/raw/${e}-httproutes.csv" >>"${DATA}/httproutes.csv"
  check "${e}: the Gateway accepted every HTTPRoute and resolved its references, and the Application that holds it is Healthy (no override of the health): $(tail -n +2 "${DATA}/raw/${e}-httproutes.csv" | cut -d, -f3,4,5,7 | paste -sd' ' -)" \
    bash -c "[ \"\$(tail -n +2 '${DATA}/raw/${e}-httproutes.csv' | wc -l)\" -ge 5 ] && [ -z \"\$(tail -n +2 '${DATA}/raw/${e}-httproutes.csv' | awk -F, '\$4 != \"True\" || \$5 != \"True\" || \$7 != \"Healthy\"')\" ]"
  ca_of "${e}"
  for app in app1 app2 php-web-app; do probe_route "${e}" "${app}"; done

  step "${e}. the monitoring works"
  observe_env "${e}"

  step "${e}. the projects refuse what they do not list"
  negative_apps "${e}"

  step "${e}. a second argocd/root.sh changes nothing: the pods are the same and the Grafana password is not regenerated"
  before="$(plat_state "${e}")"
  t0ms="$(now_ms)"
  run bash "${ROOT}" --revision "${REVISION}" --timeout 300 "${e}"
  secs="$(secs_since "${t0ms}")"
  after="$(plat_state "${e}")"
  printf '%s,%s,%s,%s\n' "${e}" "${before:0:12}" "${after:0:12}" "${secs}" >>"${DATA}/idempotence.csv"
  check "${e}: the repeat exits 0 and the pods of cert-manager, traefik and monitoring and the Grafana Secret are the same objects" bash -c "[ '${RC}' = 0 ] && [ '${before}' = '${after}' ]"

  if [ "${CONTROL}" = 1 ] && [ "${e}" = "${E1}" ]; then
    step "${e}. control (decision D7): an HTTPRoute whose Gateway does not exist"
    control_route "${e}"
  fi

  stop_samplers
  if [ "${KEEP}" = 0 ] && [[ " ${OWNED[*]:-} " == *" ${e} "* ]]; then
    step "${e}. the cluster is removed before the next one is created"
    run bash "${REPO}/kind/teardown-kind.sh" "${e}"
    check "${e}: kind/teardown-kind.sh removes the cluster (exit 0)" same "${RC}" 0
    OWNED=()
  fi
}

echo "== platform test (${ENVS[*]}), revision ${REVISION} @ ${LOCAL_SHA:0:7}, ArgoCD v${ARGOCD_VERSION}, Kubernetes ${KUBERNETES_VERSION} ($(date -u +%Y-%m-%dT%H:%MZ))"
echo "host: $(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo) MiB available, load $(cut -d' ' -f1 /proc/loadavg) at the start"
for e in "${ENVS[@]}"; do do_env "${e}"; done

step "the user's kubeconfig was not touched"
check "the sandbox kubeconfig is unchanged" same "$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)" "${SANDBOX_SHA_BEFORE}"
check "the real ~/.kube/config is byte-identical to its state at the start" same "$(real_sha_now)" "${REAL_SHA_BEFORE}"
echo "== ${CHECKS} checks, ${FAILED} failed"
if [ "${FAILED}" -ne 0 ]; then exit 1; fi
