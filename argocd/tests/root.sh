#!/usr/bin/env bash
# Acceptance test for argocd/root.sh and the root-app chart (spec 005, user stories 1 to 4) on real KIND clusters.
#
#   argocd/tests/root.sh [--all] [--revision BRANCH] [--control] [--evidence DIR] [--keep] [--use-existing] [--other DIR]
#     default: dev-cluster only (CI); --all: dev, qa and prod
#     --revision B     the branch ArgoCD follows (default: the current branch). ArgoCD reads GitHub, so the branch must be pushed and equal HEAD.
#     --control        also run the root on the first cluster WITHOUT the health assessment of Application resources (argocd-cm), to show what the
#                      sync waves do without it; then restore it
#     --evidence DIR   also write thesis evidence into DIR (transcript, checks, raw kubectl output, measurements, rendered manifests, tables,
#                      terminal screenshots, SHA256SUMS); docs/evidence.md
#     --keep           leave the clusters, ArgoCD and the root in place (for screenshots); the caller tears down with kind/teardown-kind.sh
#     --use-existing   use clusters that already exist (they must hold no argocd namespace); never deletes a cluster it did not create
#
# Flow: clusters (spec 002) -> ArgoCD (spec 004) -> negative tests -> [control] -> root.sh per cluster with the order fixture (ci/order-values.yaml) ->
# what runs where, projects, order of the layers -> healing (deleted Deployment, drifted replicas, deleted child Application) -> idempotent re-run,
# the locked `default` project, a revision that does not exist (fails, and removes nothing), recovery -> teardown.
#
# Safety (constitution IX): sandbox HOME with a seeded fake kubeconfig, KUBECONFIG unset; the user's real ~/.kube/config must be byte-identical
# afterwards. The test refuses to start unless argocd/tests/static-checks.sh passes and never reads the data of any Secret.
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
FIXTURE="ci/order-values.yaml"
PROBE="${HERE}/root_probe.py"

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

if [ -n "${EVID}" ] && [ -z "${ROOT_TEST_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -rf "${EVID}"/{root.log,checks.tsv,converge.csv,heal.csv,tables.md,SHA256SUMS,raw,rendered}
  rm -f "${EVID}"/screenshots/root-*.png
  args=(--revision "${REVISION}" --evidence "${EVID}")
  if [ "${#ENVS[@]}" -gt 1 ]; then args+=(--all); fi
  if [ "${CONTROL}" = 1 ]; then args+=(--control); fi
  if [ "${KEEP}" = 1 ]; then args+=(--keep); fi
  if [ "${USE_EXISTING}" = 1 ]; then args+=(--use-existing); fi
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  ROOT_TEST_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/root.log"
  rc="${PIPESTATUS[0]}"
  set -e
  python3 "${HERE}/root_evidence_tables.py" "${EVID}"
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/root.log" "${EVID}/screenshots/root" --title "argocd/tests/root.sh (${REPO##*/}, ${ENVS[*]})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

BOOTSTRAP="${REPO}/argocd/bootstrap.sh"
TEARDOWN="${REPO}/argocd/teardown.sh"
ROOT="${REPO}/argocd/root.sh"
for t in kind kubectl kustomize helm docker python3 curl git; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }
done
if ! SAFETY="$(bash "${HERE}/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: argocd/tests/static-checks.sh fails:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -15 >&2
  exit 2
fi
cluster_exists() { local list; list="$(kind get clusters 2>/dev/null)" || list=""; grep -qx "$1" <<<"${list}"; }

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/root-test.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
DATA="${EVID:-${TMP}/data}"
mkdir -p "${DATA}/raw" "${DATA}/rendered" "${KIND_KUBECONFIG_DIR}"
STEP=""
CHECKS=0
FAILED=0
OWNED=()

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
numeric() { [[ "$1" =~ ^[0-9.]+$ ]]; }
both_numeric() { numeric "$1" && numeric "$2"; }

cm_health() { kc "$1" -n argocd get configmap argocd-cm -o jsonpath='{.data.resource\.customizations\.health\.argoproj\.io_Application}'; }
health_on() { [ -n "$(cm_health "$1")" ]; }
health_off() { [ -z "$(cm_health "$1")" ]; }
no_root() { ! kc "$1" -n argocd get application root; }
child_state() { kc "$1" -n argocd get application "$2" -o jsonpath='{.status.sync.status}/{.status.health.status}'; }
settle() { # ENV LABEL: snapshot until every Application is Synced and Healthy, for at most 120 s; the last snapshot stays. A re-created child makes the root and its siblings pass through OutOfSync or Progressing for a moment: the check that follows must not race it.
  local e="$1" l="$2"
  for _ in $(seq 1 24); do
    snap "${e}" "${l}"
    if [ -z "$(probe not-ready "${DATA}/raw/${e}-${l}-applications.json")" ]; then return 0; fi
    sleep 5
  done
}
is_synced_healthy() { [ "$(child_state "$1" "$2")" = Synced/Healthy ]; }
replicas_of() { kc "$1" -n "$2" get deployment "$3" -o jsonpath='{.spec.replicas}'; }
has_condition() { local types; types="$(kc "$1" -n argocd get application "$2" -o jsonpath='{.status.conditions[*].type}')"; grep -q "$3" <<<"${types}"; }
specs_digest() { kc "$1" -n argocd get applications.argoproj.io -o jsonpath='{range .items[*]}{.metadata.name}{"="}{.spec}{"\n"}{end}' | sha256sum | cut -d' ' -f1; }
count_children() { kc "$1" -n argocd get applications.argoproj.io -o name | awk '$0 != "application.argoproj.io/root" {n++} END {print n + 0}'; }
probe() { python3 "${PROBE}" "$@"; }
real_sha_now() { HOME="$(getent passwd "$(id -un)" | cut -d: -f6)" bash -c 'if [ -f "${HOME}/.kube/config" ]; then sha256sum "${HOME}/.kube/config" | cut -d" " -f1; else echo absent; fi'; }

printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
echo 'environment,label,revision,seconds_to_converge,children' >"${DATA}/converge.csv"
echo 'environment,case,seconds_to_restored,seconds_to_ready' >"${DATA}/heal.csv"

snap() { # ENV LABEL: raw kubectl output of the cluster; the evidence tables are built from these files
  local e="$1" l="$2"
  kc "${e}" -n argocd get applications.argoproj.io -o json >"${DATA}/raw/${e}-${l}-applications.json"
  kc "${e}" -n argocd get appprojects.argoproj.io -o json >"${DATA}/raw/${e}-${l}-appprojects.json"
  kc "${e}" get namespaces -o json >"${DATA}/raw/${e}-${l}-namespaces.json"
  kc "${e}" -n argocd get configmap argocd-cm -o jsonpath='{.data}' >"${DATA}/raw/${e}-${l}-argocd-cm.json"
}

cleanup() {
  local rc=$? e
  if [ "${KEEP}" = 0 ] && [ "${#OWNED[@]}" -gt 0 ]; then
    for e in "${OWNED[@]}"; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  fi
  if [ "${rc}" -eq 0 ] && [ "${FAILED}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP#"${REPO}"/}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

echo "== root application test (${ENVS[*]}), revision ${REVISION} @ ${LOCAL_SHA:0:7}, ArgoCD v${ARGOCD_VERSION} ($(date -u +%Y-%m-%dT%H:%MZ))"

step "0. clusters (spec 002), ArgoCD (spec 004) and the no-platform fixture (spec 008: the Gateway API CRDs that the applications render HTTPRoutes against, and the test-only HTTPRoute health)"
for e in "${ENVS[@]}"; do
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
done
for e in "${ENVS[@]}"; do
  run bash "${BOOTSTRAP}" "${e}"
  [ "${RC}" -eq 0 ] || diagnose_install "${e}" "${OUT}" "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
  check "${e}: argocd/bootstrap.sh installs ArgoCD v${ARGOCD_VERSION} (exit 0)" same "${RC}" 0
  check "${e}: argocd-cm assesses the health of child Applications" health_on "${e}"
  run bash "${HERE}/fixtures/no-platform.sh" --kubeconfig "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
  check "${e}: the no-platform fixture installs the pinned, verified Gateway API bundle and the test-only HTTPRoute health (exit 0)" same "${RC}" 0
done

step "1. negative tests on ${E1}-cluster: refused before any change"
run bash "${ROOT}" --revision HEAD "${E1}"
check "revision HEAD: exit 2 and the message says why" rc_and_out 2 HEAD
run bash "${ROOT}" --revision 'release-*' "${E1}"
check "revision with a wildcard: exit 2" same "${RC}" 2
run bash "${ROOT}" staging
check "environment outside dev, qa, prod: exit 2 and the message names it" rc_and_out 2 staging
run bash "${ROOT}" --values ../secrets.yaml "${E1}"
check "values file outside root-app/: exit 2" same "${RC}" 2
FAKEDIR="${TMP}/fakekc"
mkdir -p "${FAKEDIR}"
sed -e 's#server: https://fake-aks-prod.invalid:443#server: https://10.255.255.1:6443#' "${HOME}/.kube/config" >"${FAKEDIR}/${E1}-cluster.kubeconfig"
run env KIND_KUBECONFIG_DIR="${FAKEDIR}" bash "${ROOT}" "${E1}"
check "non-loopback API server: exit 2 (not loopback)" rc_and_out 2 "not loopback"
OTHERENV=qa
if [ "${E1}" = qa ]; then OTHERENV=prod; fi
cp "${KIND_KUBECONFIG_DIR}/${E1}-cluster.kubeconfig" "${FAKEDIR}/${OTHERENV}-cluster.kubeconfig"
run env KIND_KUBECONFIG_DIR="${FAKEDIR}" bash "${ROOT}" "${OTHERENV}"
check "the kubeconfig of ${E1}-cluster given as ${OTHERENV}-cluster: exit 2 (does not belong)" rc_and_out 2 "does not belong"
check "nothing was applied by any refused run (no root Application)" no_root "${E1}"

dispose_root() { # ENV: delete the root (its children and their resources go with it) and what the children created
  local e="$1" ns
  kc "${e}" -n argocd delete application root --ignore-not-found --wait=true --timeout=300s >/dev/null
  for ns in "app1-${e}" "app2-${e}" "php-web-app-${e}" order-platform order-monitoring; do kc "${e}" delete namespace "${ns}" --ignore-not-found --wait=true --timeout=120s >/dev/null; done
  kc "${e}" delete crd servicemonitors.monitoring.coreos.com --ignore-not-found --wait=true --timeout=60s >/dev/null
}

converge() { # ENV LABEL: root.sh with the fixture, raw snapshot, convergence row
  local e="$1" l="$2" t0
  t0="$(now_ms)"
  run bash "${ROOT}" --revision "${REVISION}" --values "${FIXTURE}" --no-grafana-secret --timeout 600 "${e}"
  snap "${e}" "${l}"
  printf '%s,%s,%s,%s,%s\n' "${e}" "${l}" "${REVISION}" "$(secs_since "${t0}")" "$(sed -n "s/^RESULT ${e}-cluster root synced children=\([0-9]*\) .*/\1/p" "${OUT}")" >>"${DATA}/converge.csv"
}

if [ "${CONTROL}" = 1 ]; then
  step "2. control on ${E1}-cluster: WITHOUT the health assessment of Application resources"
  kc "${E1}" -n argocd patch configmap argocd-cm --type=json -p '[{"op":"remove","path":"/data/resource.customizations.health.argoproj.io_Application"}]' >/dev/null
  check "${E1}: the health assessment is removed from argocd-cm" health_off "${E1}"
  sleep 15
  converge "${E1}" control
  check "${E1} control: the root still converges (the layers are created, only unordered)" same "${RC}" 0
  check "${E1} control: some child was created before the previous layer was Healthy" same "$(probe order-violated "${DATA}/raw/${E1}-control-applications.json")" yes
  dispose_root "${E1}"
  run bash "${BOOTSTRAP}" "${E1}"
  [ "${RC}" -eq 0 ] || diagnose_install "${E1}" "${OUT}" "${KIND_KUBECONFIG_DIR}/${E1}-cluster.kubeconfig"
  check "${E1}: argocd/bootstrap.sh restores the health assessment (exit 0)" same "${RC}" 0
  check "${E1}: argocd-cm assesses the health of child Applications again" health_on "${E1}"
  sleep 15
fi

for env in dev qa prod; do
  helm template root "${REPO}/root-app" -f "${REPO}/root-app/${FIXTURE}" --set-string "environment=${env}" --set-string "targetRevision=${REVISION}" >"${DATA}/rendered/${env}.yaml"
done
for e in "${ENVS[@]}"; do
  step "3. ${e}-cluster: the root converges and only ${e} runs"
  converge "${e}" main
  check "${e}: root.sh exits 0 and reports the children" rc_and_out 0 "^RESULT ${e}-cluster root synced children="
  F="${DATA}/raw/${e}-main-applications.json"
  check "${e}: the live children are exactly the ones the chart renders for ${e}" same "$(probe live "${F}")" "$(probe expected "${e}" "${REVISION}" "${FIXTURE}")"
  check "${e}: every Application is Synced and Healthy" same "$(probe not-ready "${F}")" ""
  check "${e}: no Application uses the default project" same "$(probe projects-used "${F}" | awk '$0 == "default" {n++} END {print n + 0}')" 0
  check "${e}: no Application follows HEAD or an empty revision" same "$(probe floating "${F}")" 0
  check "${e}: no AppProject contains a wildcard" same "$(probe wildcards "${DATA}/raw/${e}-main-appprojects.json")" 0
  other_ns="$(probe namespaces "${DATA}/raw/${e}-main-namespaces.json" | awk -v e="${e}" '/-(dev|qa|prod)$/ && $0 !~ ("-" e "$") {printf "%s ", $0}')"
  check "${e}: no namespace of another environment exists (found: ${other_ns:-none})" same "${other_ns}" ""
  for ns in "app1-${e}" "app2-${e}" "php-web-app-${e}"; do check "${e}: namespace ${ns} exists" kc "${e}" get namespace "${ns}"; done
  check "${e}: order of the layers: every child was created after the previous layer was Healthy" same "$(probe order-ok "${F}")" ok
  probe order "${F}" >"${DATA}/raw/${e}-main-order.csv"
  check "${e}: the page of php-web-app shows ENVIRONMENT=${e}" same "$(kc "${e}" -n "php-web-app-${e}" get deployment php-fpm-deployment -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="ENVIRONMENT")].value}')" "${e}"
done

for e in "${ENVS[@]}"; do
  step "4. ${e}-cluster: healing"
  desired="$(replicas_of "${e}" "php-web-app-${e}" php-fpm-deployment)"
  t0="$(now_ms)"
  kc "${e}" -n "app1-${e}" delete deployment app1 --wait=true >/dev/null
  if wait_until 180 kc "${e}" -n "app1-${e}" get deployment app1; then back="$(secs_since "${t0}")"; else back="timeout"; fi
  if wait_until 180 kc "${e}" -n "app1-${e}" wait --for=condition=Available deployment/app1 --timeout=2s; then ready="$(secs_since "${t0}")"; else ready="timeout"; fi
  echo "${e},deleted Deployment app1,${back},${ready}" >>"${DATA}/heal.csv"
  check "${e}: a deleted Deployment is created again (${back}s) and Available (${ready}s)" both_numeric "${back}" "${ready}"
  t0="$(now_ms)"
  kc "${e}" -n "php-web-app-${e}" scale deployment php-fpm-deployment --replicas=5 >/dev/null
  reverted() { [ "$(replicas_of "${e}" "php-web-app-${e}" php-fpm-deployment)" = "${desired}" ]; }
  if wait_until 120 reverted; then back="$(secs_since "${t0}")"; else back="timeout"; fi
  echo "${e},replicas drifted to 5 (desired ${desired}),${back}," >>"${DATA}/heal.csv"
  check "${e}: a drifted replica count is reverted to ${desired} (${back}s)" numeric "${back}"
  t0="$(now_ms)"
  kc "${e}" -n argocd delete application "app2-${e}" --wait=true --timeout=300s >/dev/null
  gone="$(secs_since "${t0}")"
  if wait_until 300 is_synced_healthy "${e}" "app2-${e}"; then ready="$(secs_since "${t0}")"; else ready="timeout"; fi
  echo "${e},deleted child Application app2-${e} (its resources go with it),${gone},${ready}" >>"${DATA}/heal.csv"
  check "${e}: a deleted child Application is created again by the root and Synced/Healthy (${ready}s)" numeric "${ready}"
  settle "${e}" healed
  check "${e}: after healing every Application is Synced and Healthy" same "$(probe not-ready "${DATA}/raw/${e}-healed-applications.json")" ""
done

step "5. ${E1}-cluster: idempotence, the locked default project, a revision that does not exist"
specs_before="$(specs_digest "${E1}")"
run bash "${ROOT}" --revision "${REVISION}" --values "${FIXTURE}" --no-grafana-secret "${E1}"
check "re-run exits 0 and reports the same result" rc_and_out 0 "^RESULT ${E1}-cluster root synced"
check "re-run changes no Application (the specs are byte-identical)" same "$(specs_digest "${E1}")" "${specs_before}"
kc "${E1}" apply -f - >/dev/null <<APPEOF
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: probe-in-default
  namespace: argocd
spec:
  project: default
  source:
    repoURL: ${REPO_URL}
    targetRevision: ${REVISION}
    path: docs
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
APPEOF
check "an Application in the locked default project is refused by ArgoCD (InvalidSpecError)" wait_until 90 has_condition "${E1}" probe-in-default InvalidSpecError
kc "${E1}" -n argocd get application probe-in-default -o jsonpath='{.status.conditions[*].message}' >"${DATA}/raw/${E1}-default-project-refusal.txt"
kc "${E1}" -n argocd delete application probe-in-default --wait=true --timeout=60s >/dev/null
run bash "${ROOT}" --revision no-such-branch-xyz --values "${FIXTURE}" --no-grafana-secret --timeout 45 "${E1}"
cp "${OUT}" "${DATA}/raw/${E1}-bad-revision.log"
check "a revision that does not exist: exit 1 and the message says it did not converge" rc_and_out 1 "did not converge"
check "a revision that does not exist: ArgoCD reports why (ComparisonError)" has_condition "${E1}" root ComparisonError
check "a revision that does not exist: the running children are not removed" same "$(count_children "${E1}")" "$(probe live "${DATA}/raw/${E1}-healed-applications.json" | wc -l)"
run bash "${ROOT}" --revision "${REVISION}" --values "${FIXTURE}" --no-grafana-secret --timeout 300 "${E1}"
check "recovery: root.sh with the right revision exits 0" same "${RC}" 0
snap "${E1}" final
check "recovery: every Application is Synced and Healthy again" same "$(probe not-ready "${DATA}/raw/${E1}-final-applications.json")" ""

step "6. teardown and the user's kubeconfig"
for e in "${ENVS[@]}"; do
  if [ "${KEEP}" = 1 ]; then break; fi
  run bash "${TEARDOWN}" "${e}"
  check "${e}: argocd/teardown.sh exits 0 (the root and its children are deleted first)" same "${RC}" 0
done
check "the sandbox kubeconfig is byte-identical" same "$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)" "${SANDBOX_SHA_BEFORE}"
check "the user's real ~/.kube/config is byte-identical" same "$(real_sha_now)" "${REAL_SHA_BEFORE}"

echo "== root application test: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
