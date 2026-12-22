#!/usr/bin/env bash
# What the pause of the control plane does (spec 013c, evidence E3b), measured BEFORE any real run of `api-outage`. Needs docker and a throw-away KIND cluster; no GitHub, no registry of ours.
#
#   experiments/tests/pause_check.sh [--evidence DIR]
#
# `docker pause` of the control-plane node container of the throw-away dev cluster (1 control plane + 2 workers, kind/clusters/dev-cluster-config.yaml): the API server does not answer; a pod on a
# WORKER node goes on (a ticking pod writes one line a second and its log has no gap longer than two seconds); the worker containers are not paused; after the unpause the API answers again and the pod
# is Running with no restart. The first real cell of api-outage showed a pod becoming ready during the pause, which the design (everything frozen) did not allow; this check is what the design now rests on.
#
# Safety (constitution IX): a sandbox HOME with a fake kubeconfig, KUBECONFIG unset, `--kubeconfig` everywhere, a cluster of our own that is removed, the real ~/.kube/config compared by checksum.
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

if [ -n "${EVID}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
  rm -rf "${EVID}/raw" "${EVID}/screenshots" "${EVID}/pause.tsv" "${EVID}/pause.log" "${EVID}/env-manifest.json"
  python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${EVID}/env-manifest.json"
fi

for t in docker kind kubectl kustomize git python3 curl; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }; done
if ! SAFETY="$(bash "${REPO}/kind/tests/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: kind/tests/static-checks.sh fails, so the cluster scripts could touch ~/.kube/config:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -10 >&2
  exit 2
fi
existing="$(kind get clusters 2>/dev/null)" || existing=""
if grep -qx "dev-cluster" <<<"${existing}"; then echo "ERROR: dev-cluster already exists; this check would delete it. Run kind/teardown-kind.sh first." >&2; exit 2; fi

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/pause.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
REAL_KUBECONFIG="${HOME}/.kube/config"
REAL_HOME="${HOME}"
real_sha() { if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi; }
REAL_SHA_BEFORE="$(real_sha)"
HAVE_PIL=no
if python3 -c 'import PIL' 2>/dev/null; then HAVE_PIL=yes; fi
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
PAUSED=""
PAUSE_SECONDS=30
CHECKS=0
FAILED=0
RAW="${TMP}/raw"
mkdir -p "${RAW}"
TABLE="${TMP}/pause.tsv"
TRANSCRIPT="${TMP}/pause.log"
printf 'subject\tcheck\tresult\tdetail\n' >"${TABLE}"
say() { echo "$*"; echo "$*" >>"${TRANSCRIPT}"; }

cleanup() {
  local rc=$?
  if [ "${OWNED}" = 1 ]; then
    bash "${REPO}/kind/teardown-kind.sh" dev >"${TMP}/teardown.log" 2>&1 || { echo "WARNING: teardown failed, see ${TMP}/teardown.log" >&2; rc=1; }
  fi
  if [ -n "${PAUSED:-}" ]; then docker unpause "${PAUSED}" >/dev/null 2>&1 || echo "note: ${PAUSED} was not paused" >&2; fi
  if [ -n "${EVID}" ]; then
    mkdir -p "${EVID}/raw"
    cp "${TABLE}" "${EVID}/pause.tsv" || rc=1
    cp "${TRANSCRIPT}" "${EVID}/pause.log" || rc=1
    if [ "${HAVE_PIL}" = yes ]; then
      HOME="${REAL_HOME}" python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/pause.log" "${EVID}/screenshots/pause" --title "experiments/tests/pause_check.sh (${REPO##*/})" || rc=1
    fi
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
    say "ok   ${stim}: ${desc}"
    printf '%s\t%s\tok\t%s\n' "${stim}" "${desc}" "${detail}" >>"${TABLE}"
  else
    say "FAIL ${stim}: ${desc}"
    printf '%s\t%s\tFAIL\t%s\n' "${stim}" "${desc}" "${detail}" >>"${TABLE}"
    FAILED=$((FAILED + 1))
  fi
}
kc() { echo "${KIND_KUBECONFIG_DIR}/dev-cluster.kubeconfig"; }
k() { kubectl --kubeconfig "$(kc)" "$@"; }

say "== pause check (spec 013c, E3b)"
say "-- 1. a throw-away dev-cluster (spec 002 scripts): one control plane, two workers"
OWNED=1
if bash "${REPO}/kind/setup-kind.sh" dev >"${TMP}/setup.log" 2>&1; then say "ok   cluster created"; else say "FAIL cluster created"; tail -20 "${TMP}/setup.log"; exit 1; fi
CONTROL="dev-cluster-control-plane"
k get nodes -o name >"${RAW}/nodes.txt"
check cluster "one control-plane node and two workers" "$(wc -l <"${RAW}/nodes.txt") nodes" test "$(wc -l <"${RAW}/nodes.txt")" = 3
check cluster "the control-plane container is ${CONTROL} (the name the runner derives from the kubeconfig)" "${CONTROL}" docker inspect "${CONTROL}"

say "-- 2. a ticking pod on a worker"
k apply -f - >/dev/null <<'EOP'
apiVersion: v1
kind: Pod
metadata: {name: ticker, namespace: default}
spec:
  containers:
  - name: t
    image: busybox:1.36
    command: ["sh", "-c", "while true; do date +%s; sleep 1; done"]
EOP
ready=FAIL
if k wait --for=condition=Ready pod/ticker --timeout=240s >/dev/null 2>&1; then ready=ok; fi
check ticker "the pod becomes Ready" "${ready}" test "${ready}" = ok
node_of="$(k get pod ticker -o jsonpath='{.spec.nodeName}')"
echo "ticker runs on ${node_of}; image $(k get pod ticker -o jsonpath='{.status.containerStatuses[0].imageID}')" >"${RAW}/ticker.txt"
check ticker "it runs on a worker node, not on the control plane" "${node_of}" test "${node_of}" != "${CONTROL}"
sleep 8

say "-- 3. docker pause of the control-plane container for ${PAUSE_SECONDS} s"
published="$(docker port "${CONTROL}" 6443/tcp | head -n 1)"
check pause "the API server of the cluster is published on the loopback only" "${published}" test "${published%%:*}" = 127.0.0.1
date +%s >"${TMP}/pause-start"
PAUSED="${CONTROL}"
docker pause "${CONTROL}" >/dev/null
sleep 3
early=ok
if k --request-timeout=5s get --raw /readyz >"${RAW}/readyz-during-early.txt" 2>&1; then early=answered; fi
check pause "the API server does not answer 3 s into the pause" "${early}" test "${early}" = ok
nodes_paused="$(docker inspect --format '{{.Name}} paused={{.State.Paused}}' "${CONTROL}" dev-cluster-worker dev-cluster-worker2 | sed 's#^/##')"
echo "${nodes_paused}" >"${RAW}/containers-during.txt"
check pause "the control-plane container is paused" "$(sed -n 1p "${RAW}/containers-during.txt")" test "$(sed -n 1p "${RAW}/containers-during.txt")" = "${CONTROL} paused=true"
check pause "neither worker container is paused" "$(sed -n 2,3p "${RAW}/containers-during.txt" | tr '\n' ' ')" test "$(grep -c 'paused=false' "${RAW}/containers-during.txt")" = 2
sleep $((PAUSE_SECONDS - 6))
late=ok
if k --request-timeout=5s get --raw /readyz >"${RAW}/readyz-during-late.txt" 2>&1; then late=answered; fi
check pause "the API server still does not answer at the end of the pause" "${late}" test "${late}" = ok
date +%s >"${TMP}/pause-end"
docker unpause "${CONTROL}" >/dev/null
PAUSED=""

say "-- 4. after the unpause"
back=FAIL
start="${SECONDS}"
while [ $((SECONDS - start)) -lt 120 ]; do
  if k --request-timeout=5s get --raw /readyz >/dev/null 2>&1; then back=ok; break; fi
  sleep 2
done
echo "the API answered readyz $((SECONDS - start)) s after the unpause returned" >"${RAW}/api-back.txt"
check unpause "the API server answers again within 120 s" "$(cat "${RAW}/api-back.txt")" test "${back}" = ok
k logs ticker >"${RAW}/ticker-log.txt"
python3 - "${TMP}" "${RAW}" <<'PY' | while IFS= read -r line; do say "${line}"; done
import sys
tmp, raw = sys.argv[1:3]
a = int(open(tmp + "/pause-start").read()); b = int(open(tmp + "/pause-end").read())
ticks = [int(x) for x in open(raw + "/ticker-log.txt").read().split()]
inside = [t for t in ticks if a < t < b]
gaps = [(x - a, y - x) for x, y in zip(ticks, ticks[1:]) if y - x > 2]
with open(raw + "/ticker-ticks.txt", "w") as f:
    f.write(f"pause window {b - a} s; ticks {len(ticks)}; ticks inside the pause {len(inside)}; gaps longer than 2 s: {gaps}\n")
print(f"ticker: {len(inside)} ticks inside a pause of {b - a} s, gaps longer than 2 s: {gaps}")
PY
inside="$(sed -n 's/.*ticks inside the pause \([0-9]*\);.*/\1/p' "${RAW}/ticker-ticks.txt")"
gaps="$(sed -n 's/.*gaps longer than 2 s: \(.*\)$/\1/p' "${RAW}/ticker-ticks.txt")"
check ticker "the pod on the worker went on ticking during the pause (at least 90 % of the seconds)" "${inside} ticks in $(( $(cat "${TMP}/pause-end") - $(cat "${TMP}/pause-start") )) s" test "${inside}" -ge $(( (PAUSE_SECONDS * 9) / 10 ))
check ticker "its log has no gap longer than 2 s" "gaps ${gaps}" test "${gaps}" = "[]"
phase="$(k get pod ticker -o jsonpath='{.status.phase} restarts={.status.containerStatuses[0].restartCount}')"
echo "${phase}" >"${RAW}/ticker-state.txt"
check ticker "the pod is Running and was never restarted" "${phase}" test "${phase}" = "Running restarts=0"

say "-- 5. tear down and check the user's kubeconfig"
bash "${REPO}/kind/teardown-kind.sh" dev >"${TMP}/teardown.log" 2>&1 && OWNED=0
check cleanup "the cluster is deleted" "dev-cluster" test "${OWNED}" = 0
check cleanup "the real ~/.kube/config is byte-identical" "sha256" test "${REAL_SHA_BEFORE}" = "$(
  if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi
)"

say "== pause check: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
