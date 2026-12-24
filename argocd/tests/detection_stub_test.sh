#!/usr/bin/env bash
# Stub test of argocd/set-detection.sh (spec 006, user story 3, FR-005): the script runs against fake kubectl, gh, curl and kustomize that log every argument
# and all standard input. It must exit 0 for both variants, send the webhook secret through standard input to kubectl and gh, and never let it appear in an
# argument, in a file, in the output of the script, or in the temporary directory. No cluster, no network, no credential.
#
#   argocd/tests/detection_stub_test.sh [--evidence DIR]     DIR receives stub-test.log (the transcript)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
EVID=""
if [ "${1:-}" = "--evidence" ]; then mkdir -p "${2:?--evidence DIR}"; EVID="$(cd "$2" && pwd)"; fi
[ -f "${REPO}/argocd/set-detection.sh" ] || { echo "FAIL argocd/set-detection.sh does not exist" >&2; exit 1; }

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/detection-stub.XXXXXX")"
trap 'rm -rf "${TMP}"' EXIT
# The script runs from a COPY of the tree: kind/lib/common.sh puts <tree>/.tools/bin first on PATH, so only in a copy can the stubs be the tools it finds;
# the real kubectl, gh and curl are never reachable from this test.
COPY="${TMP}/repo"
mkdir -p "${COPY}/infrastructure/argocd/detection" "${COPY}/kind" "${COPY}/.tools"
cp -R "${REPO}/argocd" "${COPY}/argocd"
cp -R "${REPO}/kind/lib" "${COPY}/kind/lib"
cp -R "${REPO}/infrastructure/argocd/detection/relay" "${COPY}/infrastructure/argocd/detection/relay"
cp "${REPO}/versions.env" "${COPY}/versions.env"
SCRIPT="${COPY}/argocd/set-detection.sh"
BIN="${COPY}/.tools/bin"
LOGDIR="${TMP}/stublog"
SCRATCH="${TMP}/scratch"
KUBEDIR="${TMP}/kube"
mkdir -p "${BIN}" "${LOGDIR}" "${SCRATCH}" "${KUBEDIR}"

# one stub for every tool: logs the arguments (one per line, NUL-free) and the standard input, answers what the script asks
cat >"${BIN}/stub" <<'STUB'
#!/usr/bin/env bash
tool="$(basename "$0")"
# one capture file per call, unique also when calls run at once (both sides of a pipe): a shared counter gave two calls the same name and lost an input (issue #74)
capture=""
{ printf '%s' "${tool}"; for a in "$@"; do printf '\t%s' "${a}"; done; printf '\n'; } >>"${STUB_LOG}/argv.log"
if [ ! -t 0 ]; then capture="$(mktemp "${STUB_LOG}/stdin-XXXXXXXX-${tool}.txt")"; cat >"${capture}"; fi
args=" $* "
case "${tool}" in
  kubectl)
    case "${args}" in
      *" config view "*) echo https://127.0.0.1:6443 ;;
      *" exec "*) if [ "${STUB_INTERVAL}" = unset ]; then exit 1; fi; case "${args}" in *ARGOCD_RECONCILIATION_JITTER*) echo 60s ;; *) echo "${STUB_INTERVAL}" ;; esac ;;
      *" get deployment webhook-relay "*) [ "${STUB_RELAY}" = 1 ] || exit 1 ;;
      *" patch "*"/data/webhook.github.secret"*) touch "${STUB_LOG}/secret-removed" ;;
      *" patch "*) if grep -q stringData "${capture:-/dev/null}" 2>/dev/null; then touch "${STUB_LOG}/secret-set"; fi ;;
      *" logs "*) echo "INF |  https://stub-relay-test.trycloudflare.com  |"; if [ "${STUB_NO_REGISTER:-0}" != 1 ]; then echo "INF Registered tunnel connection connIndex=0 location=stub protocol=quic"; fi ;;
      *" get configmap argocd-cm "*go-template*) printf 'timeout.reconciliation\ntimeout.reconciliation.jitter\n' ;;
      *go-template*) printf 'admin.password\n'; if [ -e "${STUB_LOG}/secret-set" ] || { [ "${STUB_SECRET_PRESENT}" = 1 ] && [ ! -e "${STUB_LOG}/secret-removed" ]; }; then printf 'webhook.github.secret\n'; fi ;;
      *" get configmap detection "* | *" get cm detection "*) echo "${STUB_HOOK_ID}" ;;
    esac ;;
  gh)
    case "${args}" in
      *" api user "*) [ "${STUB_GH_FAIL:-0}" = 0 ] || exit 1 ;;
      *" -X POST "*"/hooks "* | *" -X PATCH "*) echo 4242 ;;
      *"/deliveries"*) echo "ping 200" ;;
    esac ;;
  curl) echo 404 ;;
  kustomize) printf 'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: stub\n' ;;
esac
exit 0
STUB
chmod +x "${BIN}/stub"

# The stub itself (issue #74): calls that run at the same time, as the two sides of a pipe do, must each keep their own input. Forty at once; a capture name that two calls can share loses inputs.
concurrent_captures() {
  local i pids=() dir="${TMP}/concurrent"
  mkdir -p "${dir}"
  ln -sf "${BIN}/stub" "${TMP}/concurrent-tool"
  for i in $(seq 40); do
    printf 'input-%s\n' "${i}" | env STUB_LOG="${dir}" "${TMP}/concurrent-tool" call "${i}" >/dev/null 2>&1 &
    pids+=("$!")
  done
  for i in "${pids[@]}"; do wait "${i}"; done
  [ "$(cat "${dir}"/stdin-*-concurrent-tool.txt | LC_ALL=C sort -u | grep -c '^input-')" = 40 ]
}
for t in kubectl gh curl kustomize; do ln -s stub "${BIN}/${t}"; done
cat >"${KUBEDIR}/dev-cluster.kubeconfig" <<'KC'
apiVersion: v1
kind: Config
clusters:
- name: stub
  cluster:
    server: https://127.0.0.1:6443
contexts:
- name: stub
  context: {cluster: stub, user: stub}
current-context: stub
users:
- name: stub
  user: {}
KC

SECRET="$(openssl rand -hex 32)"
CHECKS=0
FAILED=0
LOG="${TMP}/stub-test.log"
check() { # DESC CMD...
  local desc="$1"
  shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}" | tee -a "${LOG}"; else echo "FAIL ${desc}" | tee -a "${LOG}"; FAILED=$((FAILED + 1)); fi
}
check "the stub keeps the input of each call when forty calls run at once (a shared capture name loses input, issue #74)" concurrent_captures
run_script() { # NAME INTERVAL SECRET_PRESENT HOOK_ID ARGS...
  local name="$1" interval="$2" present="$3" hook="$4"
  shift 4
  rm -rf "${LOGDIR}"
  mkdir -p "${LOGDIR}"
  RC=0
  # kubectl never sees the real kubeconfig: KIND_KUBECONFIG_DIR holds the stub one; HOME is the scratch directory
  local relay=1
  if [ "${interval}" = unset ]; then relay=0; fi
  env PATH="${BIN}:/usr/bin:/bin" STUB_LOG="${LOGDIR}" STUB_INTERVAL="${interval}" STUB_SECRET_PRESENT="${present}" STUB_HOOK_ID="${hook}" STUB_RELAY="${relay}" \
    STUB_GH_FAIL="${STUB_GH_FAIL:-0}" STUB_NO_REGISTER="${STUB_NO_REGISTER:-0}" HOME="${SCRATCH}" TMPDIR="${SCRATCH}" KIND_KUBECONFIG_DIR="${KUBEDIR}" DETECTION_WEBHOOK_SECRET="${SECRET}" DETECTION_RELAY_WAIT=5 DETECTION_DNS_WAIT=5 \
    bash "${SCRIPT}" "$@" >"${TMP}/${name}.out" 2>&1 </dev/null || RC=$?
  cp "${LOGDIR}/argv.log" "${TMP}/${name}.argv" 2>/dev/null || : >"${TMP}/${name}.argv"
  if [ "${RC}" != 0 ] && [ "${name}" != bad ]; then echo "     (${name}: exit ${RC}) $(tail -3 "${TMP}/${name}.out" | tr '\n' '|' | cut -c1-300)" | tee -a "${LOG}"; fi
}
secret_in() { grep -rqF -- "${SECRET}" "$@"; }

echo "== set-detection stub test ($(date -u +%Y-%m-%dT%H:%MZ))" | tee "${LOG}"
for variant in poll webhook; do
  if [ "${variant}" = webhook ]; then interval=3600s; present=0; else interval="unset"; present=1; fi
  run_script "${variant}" "${interval}" "${present}" 4242 "${variant}" dev
  check "${variant}: exits 0" test "${RC}" = 0
  check "${variant}: the secret is not in any argument of any tool" bash -c "! grep -qF -- '${SECRET}' '${TMP}/${variant}.argv'"
  check "${variant}: the secret is not in the output of the script" bash -c "! grep -qF -- '${SECRET}' '${TMP}/${variant}.out'"
  check "${variant}: the secret is not in a file of the scratch (HOME and TMPDIR) directory" bash -c "! grep -rqF -- '${SECRET}' '${SCRATCH}'"
  check "${variant}: every kubectl call names the kubeconfig file" bash -c "! awk -F'\t' '\$1==\"kubectl\" && !/--kubeconfig/' '${TMP}/${variant}.argv' | grep -q ."
  if [ "${variant}" = webhook ]; then
    check "webhook: the secret reached kubectl through standard input" bash -c "grep -lF -- '${SECRET}' '${LOGDIR}'/stdin-*-kubectl.txt"
    check "webhook: the secret reached gh through standard input" bash -c "grep -lF -- '${SECRET}' '${LOGDIR}'/stdin-*-gh.txt"
    check "webhook: the polling interval is set to the fallback and the jitter kept at the default (applied through standard input)" bash -c "grep -lF -- 'timeout.reconciliation: 3600s' '${LOGDIR}'/stdin-*-kubectl.txt && grep -hF -- 'timeout.reconciliation.jitter: 60s' '${LOGDIR}'/stdin-*-kubectl.txt"
    check "webhook: the hook is created with TLS verification on and the push event only" bash -c "grep -hF -- 'insecure_ssl' '${LOGDIR}'/stdin-*-gh.txt | grep -q '\"insecure_ssl\":\"0\"' && grep -hF -- '\"events\":[\"push\"]' '${LOGDIR}'/stdin-*-gh.txt"
    check "webhook: the tunnel URL found in the log is the one given to GitHub" bash -c "grep -hF -- 'stub-relay-test.trycloudflare.com/api/webhook' '${LOGDIR}'/stdin-*-gh.txt"
  else
    check "poll: the polling settings are removed from argocd-cm (ArgoCD's defaults apply again)" bash -c "grep -F -- 'timeout.reconciliation' '${TMP}/poll.argv' | grep -F -- 'remove' | grep -q 'timeout.reconciliation.jitter'"
    check "poll: the webhook secret key is removed from argocd-secret" bash -c "grep -F -- 'webhook.github.secret' '${TMP}/poll.argv' | grep -q remove"
    check "poll: the GitHub hook of the record is deleted" bash -c "grep -F -- 'DELETE' '${TMP}/poll.argv' | grep -q hooks/4242"
  fi
done
STUB_NO_REGISTER=1 run_script noreg 3600s 0 "" --no-github-hook webhook dev
check "webhook: a tunnel that has a URL but never registered a connection is not probed (exit 1, says so)" bash -c "[ ${RC} = 1 ] && grep -q 'never registered a connection' '${TMP}/noreg.out'"
run_script nohook 3600s 0 "" --no-github-hook webhook dev
check "webhook --no-github-hook: exits 0 and never calls gh" bash -c "[ ${RC} = 0 ] && ! grep -q \$'^gh\t' '${TMP}/nohook.argv'"
run_script bad 3600s 0 "" --fallback 12x webhook dev
STUB_GH_FAIL=1 run_script badlogin 3600s 0 "" webhook dev
check "a GitHub login that does not work is refused with exit 2 before any cluster call (gh api user fails)" bash -c "[ ${RC} = 2 ] && ! grep -q \$'^kubectl\t' '${TMP}/badlogin.argv'"
check "an invalid fallback is refused with exit 2 and no tool is called" bash -c "[ ${RC} = 2 ] && [ ! -s '${TMP}/bad.argv' ]"
check "the secret was never written below the repository's .tools directory outside the stub's own stdin captures" bash -c "! grep -rlF -- '${SECRET}' '${TMP}' | grep -v -E '/stublog/stdin-|/\\.{0}stub-test\\.log' | grep -q ."

# Self-test: the detectors above must FAIL when the script leaks the secret. Three deliberate leaks are inserted into the COPY of the script, one at a time.
inject() { # LINE: put LINE right after the line that sets WEBHOOK_SECRET in the copy
  cp "${REPO}/argocd/set-detection.sh" "${SCRIPT}"
  python3 - "${SCRIPT}" "$1" <<'PYEOF2'
import sys
p, line = sys.argv[1:3]
out = []
for l in open(p).read().splitlines(True):
    out.append(l)
    if l.strip().startswith("WEBHOOK_SECRET=\"${DETECTION_WEBHOOK_SECRET"):
        out.append(line + "\n")
open(p, "w").write("".join(out))
PYEOF2
}
leak_detected() { # NAME LINE WHERE
  local name="$1" line="$2" where="$3"
  inject "${line}"
  run_script "leak-${name}" 3600s 0 4242 webhook dev
  case "${where}" in
    argv) secret_in "${TMP}/leak-${name}.argv" ;;
    output) secret_in "${TMP}/leak-${name}.out" ;;
    file) secret_in "${SCRATCH}" ;;
  esac
}
check "self-test: a secret in an argument is detected" leak_detected arg 'kctl "${e}" get configmap "${WEBHOOK_SECRET}" >/dev/null' argv
check "self-test: a secret in the output is detected" leak_detected out 'echo "${WEBHOOK_SECRET}"' output
check "self-test: a secret in a file is detected" leak_detected file 'printf "%s" "${WEBHOOK_SECRET}" >"${TMPDIR}/leak"' file

echo "== set-detection stub test: ${CHECKS} checks, ${FAILED} failed" | tee -a "${LOG}"
if [ -n "${EVID}" ]; then cp "${LOG}" "${EVID}/stub-test.log"; fi
[ "${FAILED}" -eq 0 ]
