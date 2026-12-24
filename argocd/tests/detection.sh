#!/usr/bin/env bash
# Acceptance test for argocd/set-detection.sh and the relay (spec 006, user stories 1 to 4) on real KIND clusters.
#
#   argocd/tests/detection.sh [--github] [--all] [--rounds N] [--count K] [--gap S] [--evidence DIR] [--keep] [--use-existing] [--other DIR]
#     default (CI): dev only, NO GitHub: the relay is deployed with --no-github-hook and the test sends a signed push to the PUBLIC tunnel URL itself
#     --github      the real thing: one GitHub webhook per cluster, K probe branches `detect/*` (temporary), T_detect measured under both variants. Needs `gh`
#                   logged in with the repo scope and the owner's go-ahead (public effects on the repository: see docs/detection.md). Implies --all unless
#                   clusters are named by --use-existing.
#     --dev-only    with --github: only dev-cluster (a small rehearsal)
#     --all         dev, qa and prod       --rounds N  rounds of variant A (default 2)   --rounds-b N  rounds of variant B (default: as --rounds; they take seconds)   --count K  probe Applications per cluster (default 10)
#     --gap S       maximum random pause between rounds of variant A, so rounds do not share the phase of the polling cycles (default 45)
#     --evidence DIR  write thesis evidence into DIR (docs/evidence.md)   --keep  leave the clusters   --use-existing  never deletes a cluster it did not create
#
# Safety (constitution IX): sandbox HOME with a seeded fake kubeconfig, KUBECONFIG unset; the user's real ~/.kube/config must be byte-identical afterwards.
# The webhook secret is made by this test, travels in the environment of the child processes only, and the evidence is scanned for it at the end.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
# shellcheck source=argocd/tests/diagnose.sh
. "${HERE}/diagnose.sh"
# shellcheck source=/dev/null
. "${REPO}/argocd/versions.env"
export ARGOCD_IMAGE ARGOCD_IMAGE_DIGEST DEX_IMAGE DEX_IMAGE_DIGEST REDIS_IMAGE REDIS_IMAGE_DIGEST
export PATH="${REPO}/.tools/bin:${PATH}"
GITHUB_REPO="triplom/infrastructure-repo-argocd"
PROBE="${HERE}/detection_probe.py"
SETD="${REPO}/argocd/set-detection.sh"

ENVS=(dev)
EVID=""
KEEP=0
USE_EXISTING=0
GITHUB=0
DEV_ONLY=0
ROUNDS=2
ROUNDS_B=""
COUNT=10
GAP=45
OTHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --github) GITHUB=1; ENVS=(dev qa prod); shift ;;
    --all) ENVS=(dev qa prod); shift ;;
    --dev-only) DEV_ONLY=1; shift ;;
    --rounds) [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "usage: --rounds N" >&2; exit 2; }; ROUNDS="$2"; shift 2 ;;
    --rounds-b) [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "usage: --rounds-b N" >&2; exit 2; }; ROUNDS_B="$2"; shift 2 ;;
    --count) [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "usage: --count K" >&2; exit 2; }; COUNT="$2"; shift 2 ;;
    --gap) [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "usage: --gap SECONDS" >&2; exit 2; }; GAP="$2"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --use-existing) USE_EXISTING=1; shift ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 [--github] [--dev-only] [--all] [--rounds N] [--rounds-b N] [--count K] [--gap S] [--evidence DIR] [--keep] [--use-existing] [--other DIR]" >&2; exit 2 ;;
  esac
done
if [ "${DEV_ONLY}" = 1 ]; then ENVS=(dev); fi
if [ -z "${ROUNDS_B}" ]; then ROUNDS_B="${ROUNDS}"; fi
E1="${ENVS[0]}"

if [ -n "${EVID}" ] && [ -z "${DETECTION_TEST_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -rf "${EVID}"/{detection.log,checks.tsv,switch.csv,exposure.csv,detect-poll.csv,detect-webhook.csv,tables.md,SHA256SUMS,raw,detection-ecdf.png}
  rm -f "${EVID}"/screenshots/detection-*.png
  mkdir -p "${EVID}/raw"
  bash "${HERE}/detection_stub_test.sh" --evidence "${EVID}/raw" || { echo "REFUSING to continue: the stub test of the secret handling failed" >&2; exit 2; }
  args=(--rounds "${ROUNDS}" --rounds-b "${ROUNDS_B}" --count "${COUNT}" --gap "${GAP}" --evidence "${EVID}")
  if [ "${GITHUB}" = 1 ]; then args+=(--github); elif [ "${#ENVS[@]}" -gt 1 ]; then args+=(--all); fi
  if [ "${DEV_ONLY}" = 1 ]; then args+=(--dev-only); fi
  if [ "${KEEP}" = 1 ]; then args+=(--keep); fi
  if [ "${USE_EXISTING}" = 1 ]; then args+=(--use-existing); fi
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  DETECTION_TEST_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/detection.log"
  rc="${PIPESTATUS[0]}"
  set -e
  python3 "${HERE}/detection_evidence_tables.py" "${EVID}"
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/detection.log" "${EVID}/screenshots/detection" --title "argocd/tests/detection.sh (${REPO##*/}, ${ENVS[*]})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

BOOTSTRAP="${REPO}/argocd/bootstrap.sh"
TEARDOWN="${REPO}/argocd/teardown.sh"
for t in kind kubectl kustomize docker python3 curl git openssl; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }
done
if [ "${GITHUB}" = 1 ]; then
  command -v gh >/dev/null || { echo "ERROR: gh not found" >&2; exit 2; }
  GH_TOKEN="$(gh auth token 2>/dev/null)" || { echo "ERROR: gh is not logged in (gh auth login)" >&2; exit 2; }
  export GH_TOKEN
  gh api user --jq .login >/dev/null 2>&1 || { echo "ERROR: the GitHub token of gh does not work (gh auth login)" >&2; exit 2; }
  [ "$(git ls-remote "https://github.com/${GITHUB_REPO}.git" 'refs/heads/detect/*' | wc -l)" = 0 ] || { echo "ERROR: branches detect/* exist on GitHub already; remove them first" >&2; exit 2; }
  [ "$(gh api "repos/${GITHUB_REPO}/hooks" --jq '[.[] | select(.config.url | test("trycloudflare.com"))] | length')" = 0 ] || { echo "ERROR: webhooks to a quick tunnel exist already; argocd/set-detection.sh --cleanup-hooks --yes" >&2; exit 2; }
fi
if ! SAFETY="$(bash "${HERE}/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: argocd/tests/static-checks.sh fails:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -15 >&2
  exit 2
fi
cluster_exists() { local list; list="$(kind get clusters 2>/dev/null)" || list=""; grep -qx "$1" <<<"${list}"; }

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/detection-test.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
DATA="${EVID:-${TMP}/data}"
mkdir -p "${DATA}/raw" "${KIND_KUBECONFIG_DIR}"
STEP=""
CHECKS=0
FAILED=0
OWNED=()

REAL_KUBECONFIG="${HOME}/.kube/config"
real_sha() { if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi; }
REAL_SHA_BEFORE="$(real_sha)"
export DOCKER_CONFIG="${DOCKER_CONFIG:-${HOME}/.docker}"
export HOME="${TMP}/home"
export GIT_CONFIG_GLOBAL=/dev/null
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
DETECTION_WEBHOOK_SECRET="$(openssl rand -hex 32)"
export DETECTION_WEBHOOK_SECRET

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
  "$@" >"${OUT}" 2>&1 </dev/null || RC=$?
}
rc_and_out() { [ "${RC}" = "$1" ] && grep -q -- "$2" "${OUT}"; }
now_ms() { date +%s%3N; }
secs_since() { awk -v a="$1" -v b="$(now_ms)" 'BEGIN {printf "%.1f", (b - a) / 1000}'; }
jget() { python3 -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else (str(v).lower() if isinstance(v,bool) else v))' "$1" "$2"; }
CLUSTER_ARGS=()
for e in "${ENVS[@]}"; do CLUSTER_ARGS+=(--cluster "${e}=${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"); done
live_interval() { kc "$1" -n argocd exec statefulset/argocd-application-controller -- printenv ARGOCD_RECONCILIATION_TIMEOUT 2>/dev/null || echo unset; }
no_record() { ! kc "$1" -n argocd get configmap detection; }
tunnel_hooks() { gh api "repos/${GITHUB_REPO}/hooks" --jq '[.[] | select(.config.url | test("trycloudflare.com"))] | length'; }
real_sha_now() { HOME="$(getent passwd "$(id -un)" | cut -d: -f6)" bash -c 'if [ -f "${HOME}/.kube/config" ]; then sha256sum "${HOME}/.kube/config" | cut -d" " -f1; else echo absent; fi'; }

printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
echo 'sequence,variant,environment,seconds' >"${DATA}/switch.csv"
echo 'method,path,signature,expected,actual' >"${DATA}/exposure.csv"
SEQ=0
switch() { # VARIANT [options...]: set-detection.sh on every cluster, one row per cluster in switch.csv, status JSON saved
  local v="$1" e
  shift
  SEQ=$((SEQ + 1))
  run bash "${SETD}" "$@" "${v}" "${ENVS[@]}"
  if [ "${RC}" -ne 0 ]; then echo "set-detection.sh ${v} (sequence ${SEQ}) exited ${RC}" >&2; diagnose; fi
  for e in "${ENVS[@]}"; do
    printf '%s,%s,%s,%s\n' "${SEQ}" "${v}" "${e}" "$(sed -n "s/^RESULT ${e}-cluster detection ${v} .* elapsed=\([0-9]*\)s.*/\1/p" "${OUT}")" >>"${DATA}/switch.csv"
  done
}
status_all() { # LABEL: --status JSON per cluster into raw/
  local e
  for e in "${ENVS[@]}"; do
    RC=0
    bash "${SETD}" --status "${e}" >"${DATA}/raw/status-${e}-$1.json" 2>"${TMP}/status.err" </dev/null || RC=$?
    [ -s "${DATA}/raw/status-${e}-$1.json" ] || echo "{}" >"${DATA}/raw/status-${e}-$1.json"
    STATUS_RC[${e}]="${RC}"
  done
}
declare -A STATUS_RC=()
consistent() { [ "${STATUS_RC[$1]}" = 0 ] && [ "$(jget "${DATA}/raw/status-$1-$2.json" consistent)" = true ]; }

# What a person needs to see when the hosted run fails and the cluster is gone afterwards: the log of the last run of the script under test (it holds the reason it died) and, for the relay,
# the pods, the events and the logs of both containers (a quick tunnel that never gets its URL is the failure that is not in the test's own output).
# A failed switch is diagnosed at once, while its log is the last one and the relay is still there: the later switches overwrite both (the second switch to webhook failed in hosted CI and the end-of-run
# diagnosis showed the final removal instead).
diagnose() {
  local e host
  echo "--- the log of the last run of the script under test (${OUT##*/}) ---" >&2
  if [ -n "${OUT}" ] && [ -r "${OUT}" ]; then tail -n 30 "${OUT}" >&2; fi
  host="$(grep -oE '[a-z0-9-]+\.trycloudflare\.com' "${OUT}" 2>/dev/null | head -1)" || host=""
  if [ -n "${host}" ]; then
    echo "--- name resolution of ${host} from this runner (the tunnel is still up) ---" >&2
    grep -E '^nameserver' /etc/resolv.conf >&2 || echo "(no nameserver line)" >&2
    if getent hosts "${host}" >&2; then echo "system resolver: resolves" >&2; else echo "system resolver: does NOT resolve" >&2; fi
    if getent hosts api.trycloudflare.com >&2; then echo "system resolver: api.trycloudflare.com resolves" >&2; else echo "system resolver: api.trycloudflare.com does NOT resolve" >&2; fi
    for doh in https://1.1.1.1/dns-query https://8.8.8.8/dns-query; do
      echo "DNS over HTTPS ${doh}: HTTP $(curl -sS --max-time 15 --doh-url "${doh}" -o /dev/null -w '%{http_code}' "https://${host}/" 2>&1 | tr '\n' ' ')" >&2
    done
  fi
  for e in "${ENVS[@]}"; do
    echo "--- ${e}-cluster: the pods of argocd, the events and the logs of the relay's two containers ---" >&2
    if ! kc "${e}" -n argocd get pods -o wide >&2; then echo "(the cluster could not be asked)" >&2; fi
    if ! kc "${e}" -n argocd get events --sort-by=.lastTimestamp >&2; then echo "(the events could not be read)" >&2; fi
    if ! kc "${e}" -n argocd logs deployment/webhook-relay --all-containers --prefix --tail=40 >&2; then echo "(no relay logs: the relay is not deployed)" >&2; fi
  done
}

cleanup() {
  local rc=$? e
  if [ "${rc}" -ne 0 ] || [ "${FAILED}" -ne 0 ]; then diagnose; fi
  if [ "${GITHUB}" = 1 ]; then
    python3 "${PROBE}" teardown --repo-dir "${TMP}/probe-repo" --repo "${GITHUB_REPO}" --count "${COUNT}" "${CLUSTER_ARGS[@]}" >/dev/null 2>&1 || echo "WARNING: probe teardown reported a problem" >&2
    bash "${SETD}" --cleanup-hooks --yes >/dev/null 2>&1 || echo "WARNING: could not clean webhooks" >&2
  fi
  if [ "${KEEP}" = 0 ] && [ "${#OWNED[@]}" -gt 0 ]; then
    for e in "${OWNED[@]}"; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  fi
  if [ "${rc}" -eq 0 ] && [ "${FAILED}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP#"${REPO}"/}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

echo "== change-detection test (${ENVS[*]}), mode $([ "${GITHUB}" = 1 ] && echo github || echo ci-without-github), ArgoCD v${ARGOCD_VERSION}, $(git -C "${REPO}" rev-parse --short HEAD) ($(date -u +%Y-%m-%dT%H:%MZ))"

step "0. clusters (spec 002) and ArgoCD (spec 004)"
for e in "${ENVS[@]}"; do
  if cluster_exists "${e}-cluster"; then
    if [ "${USE_EXISTING}" = 0 ]; then echo "ERROR: ${e}-cluster already exists; use --use-existing or kind/teardown-kind.sh ${e}" >&2; exit 2; fi
    kind get kubeconfig --name "${e}-cluster" >"${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
    chmod 600 "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
    if kc "${e}" get namespace argocd >/dev/null 2>&1; then echo "ERROR: ${e}-cluster has a namespace argocd already" >&2; exit 2; fi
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
done

step "1. refusals on ${E1}-cluster: nothing is changed"
FAKEDIR="${TMP}/fakekc"
mkdir -p "${FAKEDIR}"
sed -e 's#server: https://fake-aks-prod.invalid:443#server: https://10.255.255.1:6443#' "${HOME}/.kube/config" >"${FAKEDIR}/${E1}-cluster.kubeconfig"
run env KIND_KUBECONFIG_DIR="${FAKEDIR}" bash "${SETD}" poll "${E1}"
check "non-loopback API server: exit 2 (not loopback)" rc_and_out 2 "not loopback"
OTHERENV=qa
if [ "${E1}" = qa ]; then OTHERENV=prod; fi
cp "${KIND_KUBECONFIG_DIR}/${E1}-cluster.kubeconfig" "${FAKEDIR}/${OTHERENV}-cluster.kubeconfig"
run env KIND_KUBECONFIG_DIR="${FAKEDIR}" bash "${SETD}" poll "${OTHERENV}"
check "the kubeconfig of ${E1}-cluster given as ${OTHERENV}-cluster: exit 2 (does not belong)" rc_and_out 2 "does not belong"
run env GH_TOKEN=invalid-token-for-the-test bash "${SETD}" webhook "${E1}"
check "variant webhook without a working GitHub login: exit 2" rc_and_out 2 "not logged in"
run bash "${SETD}" --status "${E1}"
check "--status before any switch: exit 1 and says there is no record" rc_and_out 1 "no record"
check "${E1}: no refused run left a record or a relay" bash -c "! kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${E1}-cluster.kubeconfig' -n argocd get configmap detection && ! kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${E1}-cluster.kubeconfig' -n argocd get deployment webhook-relay"
check "${E1}: the polling is still at ArgoCD's defaults (not set) after the refusals" same "$(live_interval "${E1}")" unset

step "2. variant A (poll): ArgoCD as installed, proved from the running pods"
switch poll
check "set-detection.sh poll exits 0 in every cluster" same "${RC}" 0
status_all poll
for e in "${ENVS[@]}"; do
  check "${e}: --status is consistent: poll, no polling variable in the controller or the repo-server, no secret, no relay" consistent "${e}" poll
  check "${e}: the running controller and repo-server have no ARGOCD_RECONCILIATION_TIMEOUT or _JITTER (the upstream defaults ${ARGOCD_DEFAULT_RECONCILIATION} + ${ARGOCD_DEFAULT_RECONCILIATION_JITTER}, cache ${ARGOCD_DEFAULT_REVISION_CACHE} apply)" bash -c "[ '$(jget "${DATA}/raw/status-${e}-poll.json" live_controller_interval)' = '-' ] && [ '$(jget "${DATA}/raw/status-${e}-poll.json" live_controller_jitter)' = '-' ] && [ '$(jget "${DATA}/raw/status-${e}-poll.json" live_repo_server_interval)' = '-' ]"
done
run bash "${SETD}" poll "${ENVS[@]}"
check "re-running poll is idempotent (exit 0, still consistent)" same "${RC}" 0
if [ "${GITHUB}" = 1 ]; then
  check "no webhook of the repository points at a quick tunnel under variant A" same "$(tunnel_hooks)" 0
  run python3 "${PROBE}" setup --repo-dir "${TMP}/probe-repo" --repo "${GITHUB_REPO}" --count "${COUNT}" "${CLUSTER_ARGS[@]}"
  check "probe: ${COUNT} branches and ${COUNT} Applications per cluster, every Application at its branch tip" same "${RC}" 0
  for r in $(seq 1 "${ROUNDS}"); do
    run python3 "${PROBE}" round --repo-dir "${TMP}/probe-repo" --count "${COUNT}" --variant poll --round "${r}" --out "${DATA}/detect-poll.csv" --timeout 600 --diag "${DATA}/raw/diag-poll-r${r}.json" "${CLUSTER_ARGS[@]}"
    cat "${OUT}"
    check "variant A round ${r}: every probe Application in every cluster saw the new commit" same "${RC}" 0
    if [ "${r}" -lt "${ROUNDS}" ]; then sleep "$((RANDOM % (GAP + 1)))"; fi
  done
fi

step "3. variant B (webhook): relay, secret, GitHub webhook, exposure"
if [ "${GITHUB}" = 1 ]; then switch webhook; else switch webhook --no-github-hook; fi
check "set-detection.sh webhook exits 0 in every cluster" same "${RC}" 0
status_all webhook
for e in "${ENVS[@]}"; do
  check "${e}: --status is consistent: webhook, fallback ${WEBHOOK_FALLBACK}, secret present, relay Ready" consistent "${e}" webhook
  check "${e}: the live interval is the fallback ${WEBHOOK_FALLBACK} (controller and repo-server)" same "$(jget "${DATA}/raw/status-${e}-webhook.json" live_controller_interval)" "${WEBHOOK_FALLBACK}"
  check "${e}: the relay is Ready and has a quick-tunnel URL" bash -c "[ '$(jget "${DATA}/raw/status-${e}-webhook.json" relay_ready)' = true ] && [[ '$(jget "${DATA}/raw/status-${e}-webhook.json" tunnel_url)' == https://*.trycloudflare.com ]]"
done
URL="$(jget "${DATA}/raw/status-${E1}-webhook.json" tunnel_url)"
expose() { # METHOD PATH SIGNATURE EXPECTED
  local got
  got="$(python3 "${PROBE}" send --url "${URL}" --method "$1" --path "$2" --signature "$3" 2>/dev/null)" || got="error"
  printf '%s,%s,%s,%s,%s\n' "$1" "$2" "$3" "$4" "${got}" >>"${DATA}/exposure.csv"
  [ "${got}" = "$4" ]
}
check "through the public URL: GET / is answered 404 by the gate" expose GET / none 404
check "through the public URL: GET /api/version (ArgoCD) is answered 404 by the gate" expose GET /api/version none 404
check "through the public URL: GET /api/v1/applications is answered 404 by the gate" expose GET /api/v1/applications none 404
check "through the public URL: POST /api/v1/session (login) is answered 404 by the gate" expose POST /api/v1/session good 404
check "through the public URL: GET /api/webhook is refused (403) by the gate" expose GET /api/webhook none 403
check "through the public URL: POST /api/webhook without a signature is rejected by ArgoCD (400)" expose POST /api/webhook none 400
check "through the public URL: POST /api/webhook with a wrong signature is rejected by ArgoCD (400)" expose POST /api/webhook bad 400
check "through the public URL: POST /api/webhook with a valid signature is accepted by ArgoCD (200)" expose POST /api/webhook good 200

if [ "${GITHUB}" = 1 ]; then
  for e in "${ENVS[@]}"; do
    check "${e}: GitHub's ping of the webhook was answered with 200" bash -c "[ \"\$(gh api 'repos/${GITHUB_REPO}/hooks/$(jget "${DATA}/raw/status-${e}-webhook.json" github_hook)/deliveries' --jq '[.[] | select(.event==\"ping\")][0].status_code')\" = 200 ]"
  done
  check "one GitHub webhook per cluster exists" same "$(tunnel_hooks)" "${#ENVS[@]}"
  for r in $(seq 1 "${ROUNDS_B}"); do
    run python3 "${PROBE}" round --repo-dir "${TMP}/probe-repo" --count "${COUNT}" --variant webhook --round "${r}" --out "${DATA}/detect-webhook.csv" --timeout 120 --diag "${DATA}/raw/diag-webhook-r${r}.json" "${CLUSTER_ARGS[@]}"
    cat "${OUT}"
    check "variant B round ${r}: every probe Application in every cluster saw the new commit within 120 s (the fallback is ${WEBHOOK_FALLBACK})" same "${RC}" 0
    sleep 5
  done
  for e in "${ENVS[@]}"; do
    gh api "repos/${GITHUB_REPO}/hooks/$(jget "${DATA}/raw/status-${e}-webhook.json" github_hook)/deliveries" --jq '[.[] | {event: .event, status_code: .status_code, duration: .duration, delivered_at: .delivered_at}]' >"${DATA}/raw/deliveries-${e}.json"
  done
  for e in "${ENVS[@]}"; do
    kc "${e}" -n argocd logs deployment/argocd-server --since=90m | grep -E 'Received push event|refreshing app' >"${DATA}/raw/${e}-webhook-server.log" || echo "no webhook lines" >"${DATA}/raw/${e}-webhook-server.log"
    kc "${e}" -n argocd logs statefulset/argocd-application-controller --since=90m | grep -E 'detect-probe' | tail -400 >"${DATA}/raw/${e}-webhook-controller.log" || echo "no lines" >"${DATA}/raw/${e}-webhook-controller.log"
    kc "${e}" -n argocd logs deployment/argocd-repo-server --since=90m | grep -E '"level":"(error|warning)"' | tail -200 >"${DATA}/raw/${e}-webhook-reposerver-errors.log" || echo "no lines" >"${DATA}/raw/${e}-webhook-reposerver-errors.log"
    check "${e}: ArgoCD's log shows the webhook as the cause of the refreshes" bash -c "grep -q 'refreshing app .detect-probe-' '${DATA}/raw/${e}-webhook-server.log'"
  done
  check "no detection in variant B was by the fallback: every sample is far below the fallback interval" bash -c "python3 - '${DATA}/detect-webhook.csv' <<'PYEOF'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
sys.exit(0 if rows and all(r['detected'] == 'yes' and float(r['seconds']) < 120 for r in rows) else 1)
PYEOF"
else
  # without GitHub: a signed push for main, sent to the PUBLIC URL, must refresh an Application that follows main although the fallback is an hour
  kc "${E1}" apply -f - >/dev/null <<APPEOF
apiVersion: argoproj.io/v1alpha1
kind: AppProject
metadata:
  name: detection-probe
  namespace: argocd
spec:
  sourceRepos: ["https://github.com/${GITHUB_REPO}.git"]
  destinations: [{server: "https://kubernetes.default.svc", namespace: detection-probe}]
  clusterResourceWhitelist: []
  namespaceResourceWhitelist: [{group: "", kind: ConfigMap}]
---
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: detect-probe-ci
  namespace: argocd
spec:
  project: detection-probe
  source: {repoURL: "https://github.com/${GITHUB_REPO}.git", targetRevision: main, path: docs}
  destination: {server: "https://kubernetes.default.svc", namespace: detection-probe}
APPEOF
  reconciled() { kc "${E1}" -n argocd get application detect-probe-ci -o jsonpath='{.status.reconciledAt}'; }
  until [ -n "$(reconciled)" ]; do sleep 2; done
  before="$(reconciled)"
  sleep 3
  t0="$(now_ms)"
  python3 "${PROBE}" send --url "${URL}" --signature good --ref refs/heads/main >"${DATA}/raw/synthetic-push.status" 2>&1
  check "a signed push for main sent to the public URL is accepted (200)" same "$(cat "${DATA}/raw/synthetic-push.status")" 200
  refreshed() { [ "$(reconciled)" != "${before}" ]; }
  waited=0
  until refreshed || [ "${waited}" -ge 60 ]; do sleep 1; waited=$((waited + 1)); done
  check "the Application that follows main was refreshed by the webhook within 60 s (the fallback interval is ${WEBHOOK_FALLBACK})" refreshed
  echo "synthetic push to refresh: $(secs_since "${t0}")s" >"${DATA}/raw/synthetic-push.timing"
  kc "${E1}" -n argocd logs deployment/argocd-server --since=10m | grep -E 'Received push event|refreshing app' >"${DATA}/raw/${E1}-webhook-server.log" || echo "no webhook lines" >"${DATA}/raw/${E1}-webhook-server.log"
  check "${E1}: ArgoCD's log names the webhook as the cause" bash -c "grep -q \"refreshing app 'detect-probe-ci' from webhook\" '${DATA}/raw/${E1}-webhook-server.log'"
  kc "${E1}" -n argocd delete application detect-probe-ci --wait=true --timeout=60s >/dev/null
  kc "${E1}" -n argocd delete appproject detection-probe >/dev/null
fi

step "4. back to variant A: the relay, the secret and the webhook are gone"
switch poll
check "set-detection.sh poll exits 0 again" same "${RC}" 0
status_all poll2
for e in "${ENVS[@]}"; do
  check "${e}: --status is consistent again (poll, no secret, no relay)" consistent "${e}" poll2
  check "${e}: the relay Deployment is gone" bash -c "! kubectl --kubeconfig '${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig' -n argocd get deployment webhook-relay"
done
if [ "${GITHUB}" = 1 ]; then check "no webhook of the repository points at a quick tunnel any more" same "$(tunnel_hooks)" 0; fi
check "the old tunnel URL no longer reaches the gate (not 404 within 60 s)" bash -c "for _ in \$(seq 1 20); do c=\$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 '${URL}/' || echo 000); [ \"\$c\" != 404 ] && exit 0; sleep 3; done; exit 1"

step "5. the sequence again, and idempotence of webhook"
if [ "${GITHUB}" = 1 ]; then switch webhook; else switch webhook --no-github-hook; fi
check "second switch to webhook exits 0" same "${RC}" 0
status_all webhook2
hook_before="$(jget "${DATA}/raw/status-${E1}-webhook2.json" github_hook)"
if [ "${GITHUB}" = 1 ]; then run bash "${SETD}" webhook "${ENVS[@]}"; else run bash "${SETD}" --no-github-hook webhook "${ENVS[@]}"; fi
check "re-running webhook is idempotent (exit 0)" same "${RC}" 0
status_all webhook3
for e in "${ENVS[@]}"; do check "${e}: still consistent as webhook after the re-run" consistent "${e}" webhook3; done
if [ "${GITHUB}" = 1 ]; then
  check "${E1}: the re-run reused the GitHub webhook (same id) and created no second one" bash -c "[ '${hook_before}' = '$(jget "${DATA}/raw/status-${E1}-webhook3.json" github_hook)' ] && [ \"\$(gh api 'repos/${GITHUB_REPO}/hooks' --jq 'length')\" = ${#ENVS[@]} ]"
fi
switch poll
check "the final switch to poll exits 0" same "${RC}" 0
status_all poll3
for e in "${ENVS[@]}"; do check "${e}: ends as poll, consistent" consistent "${e}" poll3; done

step "6. nothing is left behind, no secret in the evidence"
if [ "${GITHUB}" = 1 ]; then
  if ! python3 "${PROBE}" teardown --repo-dir "${TMP}/probe-repo" --repo "${GITHUB_REPO}" --count "${COUNT}" "${CLUSTER_ARGS[@]}" >"${DATA}/raw/teardown.txt" 2>&1; then echo "WARNING: probe teardown reported a problem (see raw/teardown.txt)" >&2; fi
  check "no detect/* branch is left on GitHub" same "$(git ls-remote "https://github.com/${GITHUB_REPO}.git" 'refs/heads/detect/*' | wc -l)" 0
  check "no webhook of the repository is left" same "$(gh api "repos/${GITHUB_REPO}/hooks" --jq length)" 0
  printf '{"detect_branches_left": %s, "webhooks_left": %s}\n' "$(git ls-remote "https://github.com/${GITHUB_REPO}.git" 'refs/heads/detect/*' | wc -l)" "$(gh api "repos/${GITHUB_REPO}/hooks" --jq length)" >"${DATA}/raw/cleanup.json"
fi
check "the webhook secret of this test appears nowhere in the evidence" bash -c "! grep -rqF -- '${DETECTION_WEBHOOK_SECRET}' '${DATA}'"

step "7. teardown and the user's kubeconfig"
for e in "${ENVS[@]}"; do
  if [ "${KEEP}" = 1 ]; then break; fi
  run bash "${TEARDOWN}" "${e}"
  check "${e}: argocd/teardown.sh exits 0" same "${RC}" 0
done
check "the sandbox kubeconfig is byte-identical" same "$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)" "${SANDBOX_SHA_BEFORE}"
check "the user's real ~/.kube/config is byte-identical" same "$(real_sha_now)" "${REAL_SHA_BEFORE}"

echo "== change-detection test: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
