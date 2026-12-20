#!/usr/bin/env bash
# The two stimuli of spec 013c checked BEFORE any real run (evidence E3). Needs docker and a throw-away KIND cluster; no GitHub, no registry.
#
#   experiments/tests/stimuli_check.sh [--evidence DIR]
#
# (a) the bad release: the image built from the `src/app1` that `Work.commit_change(defect=True)` produces passes scripts/images/smoke.sh, a pod WITHOUT LOG_LEVEL becomes Ready (what the
#     pipeline's cluster pull requires), and a pod with LOG_LEVEL=debug (the setting of the dev overlay) exits at start with the reason on stderr and ends in CrashLoopBackOff.
# (b) the invalid commit: `kustomize build` of the dev overlay renders it and the client dry run accepts it; the server-side dry run of the cluster refuses it with the reason; the cluster is
#     unchanged; the same dry run accepts the manifest of the baseline (the refusal is the line, not the setup).
#
# Both stimuli are made by the code of the runner (experiments/xp/gitops.py) on a clone of a LOCAL origin of this checkout's HEAD: nothing is pushed anywhere.
# Safety (constitution IX): a sandbox HOME with a fake kubeconfig, KUBECONFIG unset, `--kubeconfig` everywhere, a cluster of our own that is removed, and the real ~/.kube/config compared by checksum.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"

EVID=""
while [ $# -gt 0 ]; do
  case "$1" in
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 [--evidence DIR]" >&2; exit 2 ;;
  esac
done

for t in docker kind kubectl kustomize git python3 curl; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }; done
if ! SAFETY="$(bash "${REPO}/kind/tests/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: kind/tests/static-checks.sh fails, so the cluster scripts could touch ~/.kube/config:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -10 >&2
  exit 2
fi
existing="$(kind get clusters 2>/dev/null)" || existing=""
if grep -qx "dev-cluster" <<<"${existing}"; then echo "ERROR: dev-cluster already exists; this check would delete it. Run kind/teardown-kind.sh first." >&2; exit 2; fi

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/stimuli.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
REAL_KUBECONFIG="${HOME}/.kube/config"
REAL_HOME="${HOME}"
real_sha() { if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi; }
REAL_SHA_BEFORE="$(real_sha)"
export DOCKER_CONFIG="${DOCKER_CONFIG:-${HOME}/.docker}"
export HOME="${TMP}/home"
unset KUBECONFIG
mkdir -p "${HOME}/.kube"
cat >"${HOME}/.kube/config" <<'EOF'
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
EOF
chmod 600 "${HOME}/.kube/config"

OWNED=0
CHECKS=0
FAILED=0
RAW="${TMP}/raw"
mkdir -p "${RAW}"
TABLE="${TMP}/stimuli.csv"
echo 'stimulus,check,result,detail' >"${TABLE}"
IMAGE="stimuli-check/app1"

clean() { # stdin -> stdout: no path of this machine in the evidence
  sed -e "s#${TMP}#<tmp>#g" -e "s#${REPO}#<repo>#g" -e "s#${REAL_HOME}#~#g"
}

cleanup() {
  local rc=$?
  if [ "${OWNED}" = 1 ]; then
    bash "${REPO}/kind/teardown-kind.sh" dev >"${TMP}/teardown.log" 2>&1 || { echo "WARNING: teardown failed, see ${TMP}/teardown.log" >&2; rc=1; }
  fi
  docker rmi -f "${IMAGE}:bad" "${IMAGE}:good" >/dev/null 2>&1 || echo "note: no image ${IMAGE} to remove" >&2
  if [ -n "${EVID}" ]; then
    mkdir -p "${EVID}/raw"
    cp "${TABLE}" "${EVID}/stimuli.csv" || rc=1
    cp "${RAW}"/* "${EVID}/raw/" || rc=1
  fi
  if [ "${rc}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

check() { # STIMULUS DESCRIPTION DETAIL CMD...
  local stim="$1" desc="$2" detail="$3"
  shift 3
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then
    echo "ok   ${stim}: ${desc}"
    printf '%s,%s,ok,%s\n' "${stim}" "${desc}" "${detail}" >>"${TABLE}"
  else
    echo "FAIL ${stim}: ${desc}"
    printf '%s,%s,FAIL,%s\n' "${stim}" "${desc}" "${detail}" >>"${TABLE}"
    FAILED=$((FAILED + 1))
  fi
}
kc() { echo "${KIND_KUBECONFIG_DIR}/dev-cluster.kubeconfig"; }
k() { kubectl --kubeconfig "$(kc)" "$@"; }

echo "== stimuli check (spec 013c, E3)"
echo "-- 1. the stimuli, made by the runner's own code on a local origin of this checkout's HEAD"
git init -q --bare -b main "${TMP}/origin.git"
git -C "${REPO}" push -q "${TMP}/origin.git" HEAD:refs/heads/main
python3 - "${REPO}" "${TMP}" <<'PY'
import os, sys
repo, tmp = sys.argv[1:3]
sys.path.insert(0, os.path.join(repo, "experiments"))
from xp import core, gitops  # noqa: E402
origin = os.path.join(tmp, "origin.git")
env = {"GIT_CONFIG_GLOBAL": "/dev/null"}
for name, make in (("good", None), ("bad", lambda w: w.commit_change("app1", "stimuli-check", "test(013c): the bad release of the stimuli check", defect=True)),
                   ("invalid", lambda w: w.commit_invalid("app1", "stimuli-check", "test(013c): the invalid commit of the stimuli check"))):
    work = gitops.Work(core.Sh(), origin, os.path.join(tmp, name), env)
    work.clone()
    if make:
        sha = make(work)
        files, lines = work.numstat(sha)
        print(f"{name}: commit {sha[:7]}, files touched {files}, lines changed {lines}")
    else:
        print(f"{name}: the baseline, {work.head()[:7]}")
PY
(cd "${TMP}/bad" && git diff HEAD~1 HEAD -- src/app1/app.py) | clean >"${RAW}/bad-release.diff"
(cd "${TMP}/invalid" && git diff HEAD~1 HEAD) | clean >"${RAW}/invalid-commit.diff"
check bad-release "the commit changes one file, five lines" "$(grep -c '^[+-][^+-]' "${RAW}/bad-release.diff") changed lines" test "$(grep -c '^[+-][^+-]' "${RAW}/bad-release.diff")" = 5
check invalid-commit "the commit changes one file, one line" "$(grep -c '^[+-][^+-]' "${RAW}/invalid-commit.diff") changed lines" test "$(grep -c '^[+-][^+-]' "${RAW}/invalid-commit.diff")" = 1

echo "-- 2. (a) the bad release: built from the changed source, smoke test, docker run"
docker build -q -t "${IMAGE}:bad" "${TMP}/bad/src/app1" >"${RAW}/build-bad.txt" 2>&1
docker build -q -t "${IMAGE}:good" "${TMP}/good/src/app1" >"${RAW}/build-good.txt" 2>&1
smoke_rc=0
bash "${REPO}/scripts/images/smoke.sh" app app1 "${IMAGE}:bad" >"${TMP}/smoke.txt" 2>&1 || smoke_rc=$?
clean <"${TMP}/smoke.txt" >"${RAW}/smoke-bad.txt"
check bad-release "scripts/images/smoke.sh passes for the image built from the changed source (it does not set LOG_LEVEL)" "exit ${smoke_rc}" test "${smoke_rc}" = 0
debug_rc=0
docker run --rm -e LOG_LEVEL=debug "${IMAGE}:bad" >"${TMP}/run-debug.out" 2>"${TMP}/run-debug.err" || debug_rc=$?
{ echo "docker run -e LOG_LEVEL=debug ${IMAGE}:bad -> exit ${debug_rc}"; echo "== stderr (last 5 lines)"; tail -n 5 "${TMP}/run-debug.err"; } | clean >"${RAW}/run-debug.txt"
check bad-release "a container with LOG_LEVEL=debug exits at start with a non-zero code" "exit ${debug_rc}" test "${debug_rc}" -ne 0
check bad-release "the reason is on stderr: it names the defect of spec 013c" "stderr" grep -q "spec 013c, deliberate defect" "${TMP}/run-debug.err"
good_rc=0
docker run --rm -e LOG_LEVEL=debug "${IMAGE}:good" >"${TMP}/good-debug.out" 2>&1 &
GOOD_PID=$!
sleep 6
if kill -0 "${GOOD_PID}" 2>/dev/null; then good_rc=still-running; kill "${GOOD_PID}" 2>/dev/null || echo "note: the baseline container ended before it was stopped" >&2; fi
if wait "${GOOD_PID}" 2>/dev/null; then :; fi
echo "docker run -e LOG_LEVEL=debug ${IMAGE}:good (the baseline) after 6 s: ${good_rc}" >"${RAW}/run-debug-baseline.txt"
check bad-release "the baseline image keeps running with LOG_LEVEL=debug (the defect, not the level, ends the process)" "${good_rc}" test "${good_rc}" = still-running

echo "-- 3. a throw-away cluster (spec 002 scripts); the images are loaded into it"
OWNED=1
if bash "${REPO}/kind/setup-kind.sh" dev >"${TMP}/setup.log" 2>&1; then echo "ok   cluster created"; else echo "FAIL cluster created"; tail -20 "${TMP}/setup.log"; exit 1; fi
kind load docker-image "${IMAGE}:bad" --name dev-cluster >"${TMP}/load.log" 2>&1
k create namespace stimuli-check >/dev/null
pod() { # NAME [ENV_YAML]
  k -n stimuli-check apply -f - >/dev/null <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $1
spec:
  restartPolicy: Always
  securityContext: {runAsNonRoot: true, seccompProfile: {type: RuntimeDefault}}
  containers:
  - name: main
    image: ${IMAGE}:bad
    imagePullPolicy: Never
    ${2:-}
    readinessProbe: {httpGet: {path: /health, port: 8080}, periodSeconds: 2}
    ports: [{containerPort: 8080}]
    securityContext: {allowPrivilegeEscalation: false, capabilities: {drop: [ALL]}}
EOF
}
echo "-- 4. (a) a pod without LOG_LEVEL becomes Ready; a pod with LOG_LEVEL=debug crash-loops"
pod without-log-level 'env: [{name: ENVIRONMENT, value: smoke}]'
pod with-log-level-debug 'env: [{name: ENVIRONMENT, value: development}, {name: LOG_LEVEL, value: debug}]'
ready=FAIL
if k -n stimuli-check wait --for=condition=Ready pod/without-log-level --timeout=120s >/dev/null 2>&1; then ready=ok; fi
check bad-release "a pod without LOG_LEVEL becomes Ready: the pipeline's cluster pull accepts the release" "${ready}" test "${ready}" = ok
reason=""
start="${SECONDS}"
while [ $((SECONDS - start)) -lt 150 ]; do
  reason="$(k -n stimuli-check get pod with-log-level-debug -o jsonpath='{.status.containerStatuses[0].state.waiting.reason}' 2>/dev/null)" || reason=""
  if [ "${reason}" = CrashLoopBackOff ]; then break; fi
  sleep 2
done
restarts="$(k -n stimuli-check get pod with-log-level-debug -o jsonpath='{.status.containerStatuses[0].restartCount}')"
exit_code="$(k -n stimuli-check get pod with-log-level-debug -o jsonpath='{.status.containerStatuses[0].lastState.terminated.exitCode}')"
podready="$(k -n stimuli-check get pod with-log-level-debug -o jsonpath='{.status.conditions[?(@.type=="Ready")].status}')"
k -n stimuli-check logs with-log-level-debug --previous >"${TMP}/debug-previous.log" 2>&1 || echo "note: no previous log of the crash-looping pod yet" >&2
{
  echo "pod with-log-level-debug: waiting reason ${reason}, restarts ${restarts}, last exit code ${exit_code}, Ready ${podready}"
  echo "== previous log (last 5 lines)"
  tail -n 5 "${TMP}/debug-previous.log"
  echo "== pod without-log-level"
  k -n stimuli-check get pod without-log-level -o jsonpath='Ready {.status.conditions[?(@.type=="Ready")].status}, restarts {.status.containerStatuses[0].restartCount}{"\n"}'
} | clean >"${RAW}/pods.txt"
check bad-release "a pod with LOG_LEVEL=debug ends in CrashLoopBackOff" "reason ${reason}, ${restarts} restarts" test "${reason}" = CrashLoopBackOff
never_ready=no
if [ "${podready:-False}" != True ] && [ "${exit_code:-0}" -ne 0 ]; then never_ready=yes; fi
check bad-release "it never became Ready and its last exit code is not 0" "ready ${podready:-False}, exit ${exit_code}" test "${never_ready}" = yes
check bad-release "the reason of the crash is in its log" "log" grep -q "spec 013c, deliberate defect" "${TMP}/debug-previous.log"

echo "-- 5. (b) the invalid commit: render and client dry run accept it, the API server refuses it, the cluster is unchanged"
render() { kustomize build "${TMP}/$1/apps/app1/overlays/dev"; }
deployment_of() { python3 -c '
import sys
docs = sys.stdin.read().split("\n---\n")
print(next(d for d in docs if "\nkind: Deployment" in "\n" + d).strip("\n-"))'; }
k create namespace app1-dev >/dev/null
before="$(k get all,configmaps,httproutes.gateway.networking.k8s.io -A -o name 2>/dev/null | grep -c 'app1-dev' )" || before=0
render invalid >"${TMP}/invalid-render.yaml"
check invalid-commit "kustomize build of the dev overlay renders the invalid line" "imagePullPolicy: Sometimes" grep -q "imagePullPolicy: Sometimes" "${TMP}/invalid-render.yaml"
deployment_of <"${TMP}/invalid-render.yaml" >"${TMP}/invalid-deployment.yaml"
render good | deployment_of >"${TMP}/good-deployment.yaml"
client_rc=0
k apply --dry-run=client -f "${TMP}/invalid-deployment.yaml" >"${TMP}/client.out" 2>&1 || client_rc=$?
clean <"${TMP}/client.out" >"${RAW}/dry-run-client-invalid.txt"
check invalid-commit "the client dry run accepts the manifest" "exit ${client_rc}" test "${client_rc}" = 0
server_rc=0
k apply --dry-run=server -f "${TMP}/invalid-deployment.yaml" >"${TMP}/server.out" 2>&1 || server_rc=$?
clean <"${TMP}/server.out" >"${RAW}/dry-run-server-invalid.txt"
check invalid-commit "the server-side dry run refuses the manifest" "exit ${server_rc}" test "${server_rc}" -ne 0
check invalid-commit "the reason names the field and the value" "stderr" grep -q 'imagePullPolicy: Unsupported value: "Sometimes"' "${TMP}/server.out"
good_server_rc=0
k apply --dry-run=server -f "${TMP}/good-deployment.yaml" >"${TMP}/server-good.out" 2>&1 || good_server_rc=$?
clean <"${TMP}/server-good.out" >"${RAW}/dry-run-server-baseline.txt"
check invalid-commit "the server-side dry run accepts the manifest of the baseline: the refusal is the line, not the setup" "exit ${good_server_rc}" test "${good_server_rc}" = 0
after="$(k get all,configmaps,httproutes.gateway.networking.k8s.io -A -o name 2>/dev/null | grep -c 'app1-dev')" || after=0
echo "objects of app1-dev before ${before}, after ${after}" >"${RAW}/unchanged.txt"
unchanged=no
if [ "${before}" = "${after}" ] && [ "${after}" = 0 ]; then unchanged=yes; fi
check invalid-commit "the cluster is unchanged: no object of app1-dev exists before or after" "before ${before}, after ${after}" test "${unchanged}" = yes

echo "-- 6. tear down and check the user's kubeconfig"
bash "${REPO}/kind/teardown-kind.sh" dev >"${TMP}/teardown.log" 2>&1 && OWNED=0
check cleanup "the cluster is deleted" "dev-cluster" test "${OWNED}" = 0
check cleanup "the real ~/.kube/config is byte-identical" "sha256" test "${REAL_SHA_BEFORE}" = "$(
  if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi
)"

echo "== stimuli check: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
