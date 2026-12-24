#!/usr/bin/env bash
# The timing events of a REAL pull run (spec 009, evidence E4 to E6), polling or webhook variant (spec 006): one source change of app1 pushed to `main`, the REAL ci-pipeline workflow (build and verification on
# GitHub-hosted runners, the tag commit of the pipeline's bot), a throw-away dev-cluster with ArgoCD and the root application that follows `main`, and the events of that run collected
# (GitHub's records, the watch of the Application objects, the pods), validated and tabulated; then the change is REVERTED (a second real run: the old image exists, nothing is built) so
# that `main` holds the sources and the dev tags it held before and ArgoCD follows it back. Changes the public repository for the duration of the run (a source change, its revert, and
# the two tag commits of the pipeline's own bot) and the host (one cluster); needs the owner's go-ahead. The webhook variant also creates, for the duration of the run, one GitHub webhook that
# points at the quick tunnel of the relay in the cluster (docs/detection.md); it needs a quick-tunnel name that resolves (cloudflare/cloudflared#1835) and is removed again at the end.
#
#   argocd/tests/real-events-run.sh --github --evidence DIR [--variant poll|webhook] [--keep]    # the whole run, cleanup included (about 30 minutes); --keep leaves the cluster for screenshots of the ArgoCD UI
#   argocd/tests/real-events-run.sh --github --evidence DIR --phase abort   # best effort: revert the change if it is still on main, remove the webhook and the cluster
#
# Safety (principle IX): explicit kubeconfig files in a directory of this checkout, ~/.kube/config asserted unchanged, loopback clusters only, main restored by a revert (git revert), never a force push.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
# shellcheck source=argocd/tests/diagnose.sh
. "${HERE}/diagnose.sh"
export PATH="${REPO}/.tools/bin:${PATH}"
GITHUB_REPO="triplom/infrastructure-repo-argocd"
URL="https://github.com/${GITHUB_REPO}.git"
STATE="${REPO}/.tools/real-events-state.env"
WORKROOT="${REPO}/.tools/real-events"
WF="ci-pipeline.yaml"
BUILD_JOB="Build images / build-images"
EV="${REPO}/scripts/events/events.py"
ARGOEV="${REPO}/scripts/events/argocd_events.py"
SCENARIO="incremental-change"
VARIANT="poll"
APPS=(app1 app2 php-web-app)
export KIND_KUBECONFIG_DIR="${WORKROOT}/kube"

PHASE="run" EVID="" GITHUB=0 KEEP=0
while [ $# -gt 0 ]; do
  case "$1" in
    --github) GITHUB=1; shift ;;
    --keep) KEEP=1; shift ;;
    --variant) VARIANT="${2:-}"; shift 2 ;;
    --phase) PHASE="${2:-}"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; EVID="$2"; shift 2 ;;
    *) echo "usage: $0 --github --evidence DIR [--variant poll|webhook] [--keep] [--phase run|abort]" >&2; exit 2 ;;
  esac
done
case "${VARIANT}" in poll) TREATMENT="pull-polling" ;; webhook) TREATMENT="pull-webhook" ;; *) echo "usage: --variant poll|webhook" >&2; exit 2 ;; esac
[ "${GITHUB}" = 1 ] || { echo "REFUSING to run without --github: this test commits to ${GITHUB_REPO} and runs its ci-pipeline workflow (the owner's go-ahead is needed)" >&2; exit 2; }
case "${PHASE}" in run | abort) ;; *) echo "usage: --phase run|abort" >&2; exit 2 ;; esac
[ -n "${EVID}" ] || { echo "usage: --evidence DIR is required" >&2; exit 2; }
mkdir -p "${EVID}"
EVID="$(cd "${EVID}" && pwd)"
DATA="${EVID}"

if [ -z "${REAL_RUNS_CHILD:-}" ]; then
  if [ "${PHASE}" = run ]; then
    if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
    python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${DATA}/env-manifest.json"
    rm -rf "${DATA}"/{real.log,checks.tsv,events.jsonl,watch.jsonl,watch.err,intervals.csv,clock.csv,validate.txt,state.csv,host.csv,detection-status.json,applications-before.json,applications-after.json,tables.md,SHA256SUMS,ci}
    rm -f "${DATA}"/screenshots/real-*.png
    mkdir -p "${DATA}/ci"
  fi
  case "${PHASE}" in run) log="${DATA}/real.log" ;; *) log="${DATA}/real-abort.log" ;; esac
  keep_arg=()
  if [ "${KEEP}" = 1 ]; then keep_arg=(--keep); fi
  rc=0
  set +e
  REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase "${PHASE}" --variant "${VARIANT}" "${keep_arg[@]}" 2>&1 | sed -u -e "s#${REPO}#<repo>#g" -e "s#${HOME}#~#g" | tee "${log}"
  rc="${PIPESTATUS[0]}"
  set -e
  if [ "${PHASE}" = run ] && [ "${rc}" -eq 0 ]; then
    python3 "${HERE}/events_tables.py" "${DATA}"
    if python3 -c 'import PIL' 2>/dev/null; then
      mkdir -p "${DATA}/screenshots"
      python3 "${REPO}/scripts/evidence/term_shot.py" "${DATA}/real.log" "${DATA}/screenshots/real" --title "argocd/tests/real-events-run.sh (${REPO##*/})"
    fi
    leaks="$(grep -rIl -e "$(id -un)" -e "$(hostname)" "${DATA}" || echo "")"
    if [ -n "${leaks}" ]; then echo "ERROR: the evidence names the user or the host: ${leaks}" >&2; rc=1; fi
    (cd "${DATA}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  fi
  exit "${rc}"
fi

for t in gh git python3 jq kind kubectl kustomize helm; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found" >&2; exit 2; }; done
GH_TOKEN="$(gh auth token 2>/dev/null)" || { echo "ERROR: gh is not logged in (gh auth login)" >&2; exit 2; }
export GH_TOKEN
gh api user --jq .login >/dev/null 2>&1 || { echo "ERROR: the GitHub token of gh does not work" >&2; exit 2; }
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0='!gh auth git-credential'
ghr() { local _; for _ in 1 2 3 4; do if gh "$@"; then return 0; fi; sleep 5; done; return 1; }
export -f ghr

CHECKS=0
FAILED=0
STEP=""
step() { STEP="$1"; echo "-- $1"; }
check() {
  local desc="$1" result=ok; shift
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then echo "ok   ${desc}"; else result=FAIL; echo "FAIL ${desc}"; FAILED=$((FAILED + 1)); fi
  printf '%s\t%s\t%s\n' "${STEP}" "${desc}" "${result}" >>"${DATA}/checks.tsv"
}
same() { [ "$1" = "$2" ]; }
real_sha() { local f; f="$(getent passwd "$(id -un)" | cut -d: -f6)/.kube/config"; if [ -f "${f}" ]; then sha256sum "${f}" | cut -d' ' -f1; else echo absent; fi; }
KUBECONFIG_DEV="${KIND_KUBECONFIG_DIR}/dev-cluster.kubeconfig"
kk() { kubectl --kubeconfig "${KUBECONFIG_DEV}" "$@"; }
CLONE="${WORKROOT}/clone"
WATCH_PID=""
gitc() { git -C "${CLONE}" -c user.name=real-events-run -c user.email=real-events-run@users.noreply.github.com -c commit.gpgsign=false "$@"; }
overlay_tag() { git -C "${CLONE}" fetch -q origin main && git -C "${CLONE}" show "origin/main:apps/$1/overlays/dev/kustomization.yaml" | sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' | head -1; }
dep_tag() { kk -n "$1-dev" get deployment "$1" -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://'; }
pod_uids() { kk -n "$1-dev" get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' | sort | paste -sd, -; }
clock_agrees() { # the samples of the Date header of GitHub have a common interval: the host's clock has no step and no drift while they are taken
  local f rc=0
  f="$(mktemp)"
  python3 "${EV}" clock-offset --file "${f}" --run-id preflight --scenario "${SCENARIO}" --treatment "${TREATMENT}" >/dev/null 2>&1 || rc=$?
  rm -f "${f}"
  return "${rc}"
}
host_quiet() { [ "$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)" -ge 5500 ] && [ "$(cut -d' ' -f1 /proc/loadavg | cut -d. -f1)" -lt 4 ]; }
host_row() { printf '%s,%s,%s,%s\n' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)" "$(cut -d' ' -f1 /proc/loadavg)" >>"${DATA}/host.csv"; }
wait_until() { # SECONDS COMMAND...: the command succeeds before the time is up
  local limit="$1" t0 now
  shift
  t0="$(date +%s)"
  while ! "$@" >/dev/null 2>&1; do
    now="$(date +%s)"
    [ $((now - t0)) -lt "${limit}" ] || return 1
    sleep 5
  done
}
converged() { # APPLICATION REVISION: Synced and Healthy at that revision, its operation Succeeded and no operation pending
  kk -n argocd get application "$1" -o json | jq -e --arg rev "$2" '.status.sync.status == "Synced" and .status.health.status == "Healthy" and .status.sync.revision == $rev and .status.operationState.phase == "Succeeded" and (.operation == null)'
}
find_push_run() { # SHA: the run of ci-pipeline that the push of the commit started; sets RUN_ID
  RUN_ID=""
  for _ in $(seq 1 60); do
    RUN_ID="$(ghr run list --repo "${GITHUB_REPO}" --workflow "${WF}" --event push --commit "$1" --limit 5 --json databaseId --jq '.[0].databaseId // empty')"
    [ -z "${RUN_ID}" ] || break
    sleep 5
  done
  [ -n "${RUN_ID}" ]
}
wait_run() { # RUN_ID: until it completes (at most 45 minutes); sets CONCLUSION
  if ! timeout 2700 gh run watch "$1" --repo "${GITHUB_REPO}" --interval 10 >/dev/null 2>&1; then echo "note: gh run watch ended with an error; the conclusion is read below"; fi
  CONCLUSION="$(ghr run view "$1" --repo "${GITHUB_REPO}" --json conclusion --jq .conclusion)"
}
collect() { # LABEL [--images]: the run RUN_ID as CI evidence with the log of the build job
  "${REPO}/scripts/evidence/collect-ci-run.sh" "${GITHUB_REPO}" "${RUN_ID}" "$1" "${DATA}/ci" --log "${BUILD_JOB}" "${@:2}" >/dev/null
}
stop_watch() {
  if [ -n "${WATCH_PID}" ]; then
    kill -TERM "${WATCH_PID}" 2>/dev/null || echo "note: the watch had ended already"
    wait "${WATCH_PID}" 2>/dev/null || echo "note: the watch ended with a non-zero status"
    WATCH_PID=""
  fi
}
remove_hooks() { # the webhooks of this repository that point at a quick tunnel: the relay's own is the only one that can exist (the pre-flight made sure none did)
  bash "${REPO}/argocd/set-detection.sh" --cleanup-hooks --yes >/dev/null 2>&1 || echo "WARNING: could not remove the webhook of the quick tunnel (argocd/set-detection.sh --cleanup-hooks --yes)" >&2
}
cleanup_cluster() {
  stop_watch
  bash "${REPO}/kind/teardown-kind.sh" dev >/dev/null 2>&1 || echo "WARNING: could not remove dev-cluster" >&2
  rm -rf "${WORKROOT}/kube"
}
revert_change() { # the change commit CHANGE_SHA is reverted on top of origin/main (a revert commit, never a force push); sets REVERT_SHA
  local i
  gitc fetch -q origin main
  gitc checkout -q -B main origin/main
  gitc revert --no-edit "${CHANGE_SHA}" >/dev/null
  for i in 1 2 3; do
    if gitc push -q origin main; then break; fi
    gitc pull -q --rebase origin main
    [ "${i}" -lt 3 ] || { echo "ERROR: the revert could not be pushed" >&2; return 1; }
  done
  REVERT_SHA="$(gitc rev-parse HEAD)"
  printf 'REVERT_SHA=%q\n' "${REVERT_SHA}" >>"${STATE}"
}

if [ "${PHASE}" = abort ]; then
  if [ -f "${STATE}" ]; then
    # shellcheck source=/dev/null
    . "${STATE}"
    if [ -n "${CHANGE_SHA:-}" ] && [ -z "${REVERT_SHA:-}" ] && [ -d "${CLONE}/.git" ]; then
      echo "abort: the change ${CHANGE_SHA} is reverted so that main holds what it held before"
      if revert_change && find_push_run "${REVERT_SHA}"; then wait_run "${RUN_ID}"; echo "abort: the run of the revert ended: ${CONCLUSION}"; fi
    fi
  fi
  remove_hooks
  cleanup_cluster
  rm -f "${STATE}"
  echo "abort: the webhook and the cluster are removed"
  exit 0
fi

mkdir -p "${DATA}" "${WORKROOT}/kube"
printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
echo 'phase,time_utc,mem_available_mib,load1' >"${DATA}/host.csv"
KUBE_BEFORE="$(real_sha)"
RID="e2e-009-$(date -u +%Y%m%dT%H%M%SZ)"
EVF="${DATA}/events.jsonl"
WATCHF="${DATA}/watch.jsonl"
ARGS=(--file "${EVF}" --run-id "${RID}" --scenario "${SCENARIO}" --treatment "${TREATMENT}")

step "0. pre-flight: the workflow is active and idle, no webhook points at a quick tunnel yet, nothing of ours exists yet, the host is quiet, its clock is steady"
check "the workflow ci-pipeline is active on main and none of its runs is in progress or queued" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/workflows --jq '[.workflows[] | select((.path | test(\"ci-pipeline\")) and .state == \"active\")] | length')\" = 1 ] && [ \"\$(gh run list --repo ${GITHUB_REPO} --workflow ${WF} --limit 20 --json status --jq '[.[] | select(.status != \"completed\")] | length')\" = 0 ]"
check "no webhook of the repository points at a quick tunnel yet (the polling variant needs none, the webhook variant creates its own)" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/hooks --jq '[.[] | select(.config.url | test(\"trycloudflare.com\"))] | length')\" = 0 ]"
check "no KIND cluster dev-cluster, qa-cluster or prod-cluster exists" bash -c "! kind get clusters 2>/dev/null | grep -qE '^(dev|qa|prod)-cluster\$'"
check "this checkout is clean: the evidence comes from a committed tree" bash -c "[ -z \"\$(git -C '${REPO}' status --porcelain --untracked-files=no)\" ]"
check "the host is quiet (5500 MiB available, load below 4): one cluster with ArgoCD and the applications needs about 3 GB" host_quiet
check "the host's clock agrees with GitHub's: the samples of the Date header have a common interval (a clock that steps or drifts makes every timing worthless)" clock_agrees
[ "${FAILED}" -eq 0 ] || { echo "pre-flight failed: nothing was changed" >&2; exit 1; }
host_row before

rm -rf "${CLONE}"
git clone -q "${URL}" "${CLONE}"
BASE_SHA="$(git -C "${CLONE}" rev-parse HEAD)"
printf 'BASE_SHA=%q\nKUBE_BEFORE=%q\nRID=%q\n' "${BASE_SHA}" "${KUBE_BEFORE}" "${RID}" >"${STATE}"
trap 'rc=$?; if [ "${rc}" -ne 0 ] || [ "${FAILED}" -ne 0 ]; then echo "the run failed: reverting the change, removing the cluster" >&2; REAL_RUNS_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase abort; fi; exit "${rc}"' EXIT
trap 'exit 1' INT TERM HUP PIPE

step "1. a throw-away dev-cluster (spec 002), ArgoCD (spec 004), the Gateway API CRDs (spec 008, no platform) and the root application (spec 005); ArgoCD follows main as it is"
rc=0
(cd "${REPO}" && kind/setup-kind.sh --timeout 420 dev) >"${WORKROOT}/setup-dev.log" 2>&1 || rc=$?
check "kind/setup-kind.sh creates the cluster (exit 0)" same "${rc}" 0
rc=0
bash "${REPO}/argocd/bootstrap.sh" dev >"${WORKROOT}/bootstrap.log" 2>&1 || rc=$?
[ "${rc}" -eq 0 ] || diagnose_install dev "${WORKROOT}/bootstrap.log" "${KUBECONFIG_DEV}"
check "argocd/bootstrap.sh installs ArgoCD (exit 0)" same "${rc}" 0
rc=0
bash "${HERE}/fixtures/no-platform.sh" --kubeconfig "${KUBECONFIG_DEV}" >"${WORKROOT}/no-platform.log" 2>&1 || rc=$?
check "the no-platform fixture installs the pinned Gateway API CRDs and the test-only HTTPRoute health (exit 0)" same "${rc}" 0
[ "${FAILED}" -eq 0 ] || exit 1
rc=0
bash "${REPO}/argocd/root.sh" --revision main --values ci/order-values.yaml --no-grafana-secret --timeout 900 dev >"${WORKROOT}/root.log" 2>&1 || rc=$?
check "argocd/root.sh starts the root application and every child is Synced and Healthy (exit 0)" same "${rc}" 0
[ "${FAILED}" -eq 0 ] || { tail -n 30 "${WORKROOT}/root.log" >&2; exit 1; }
rc=0
if [ "${VARIANT}" = webhook ]; then
  DETECTION_DNS_WAIT=720 bash "${REPO}/argocd/set-detection.sh" webhook dev >"${WORKROOT}/set-detection.log" 2>&1 || rc=$?
  check "argocd/set-detection.sh webhook deploys the relay and creates the GitHub webhook of its quick tunnel (exit 0)" same "${rc}" 0
else
  bash "${REPO}/argocd/set-detection.sh" poll dev >"${WORKROOT}/set-detection.log" 2>&1 || rc=$?
  check "argocd/set-detection.sh poll records the variant: ArgoCD as installed, no webhook (exit 0)" same "${rc}" 0
fi
[ "${FAILED}" -eq 0 ] || { tail -n 20 "${WORKROOT}/set-detection.log" >&2; exit 1; }
bash "${REPO}/argocd/set-detection.sh" --status dev >"${DATA}/detection-status.json" || echo "note: set-detection.sh --status reports a problem (it is checked below)"
check "the recorded variant is ${VARIANT} and agrees with the live settings (--status exit 0)" bash -c "jq -e --arg v '${VARIANT}' '.recorded_variant == \$v and .consistent' '${DATA}/detection-status.json'"
if [ "${VARIANT}" = webhook ]; then
  check "the GitHub webhook of the relay is active and points at the tunnel of this cluster" bash -c "jq -e '.github_hook_state | startswith(\"active=true url_matches=true\")' '${DATA}/detection-status.json'"
fi
for a in "${APPS[@]}"; do
  check "${a}-dev follows ${BASE_SHA:0:7} (main as it is): Synced, Healthy, operation Succeeded" converged "${a}-dev" "${BASE_SHA}"
done
BASE_TAG="$(overlay_tag app1)"
check "dev runs the tag the overlay of main names: app1 ${BASE_TAG}" same "$(dep_tag app1)" "${BASE_TAG}"
UIDS_APP2="$(pod_uids app2)"
UIDS_PHP="$(pod_uids php-web-app)"
kk -n argocd get application app1-dev -o json | jq 'del(.metadata.managedFields)' >"${DATA}/applications-before.json"
printf 'what,value\nvariant,%s\nbase_commit,%s\nbase_tag_app1,%s\nbase_tree_app1,%s\n' "${VARIANT}" "${BASE_SHA}" "${BASE_TAG}" "$(git -C "${CLONE}" rev-parse HEAD:src/app1)" >"${DATA}/state.csv"
[ "${FAILED}" -eq 0 ] || exit 1
host_row after-bootstrap

step "2. the watch of the Application objects is started BEFORE the change, and the clocks: GitHub's minus the host's, measured before the change"
python3 "${ARGOEV}" watch --kubeconfig "${KUBECONFIG_DEV}" --env dev --out "${WATCHF}" >"${DATA}/watch.err" 2>&1 &
WATCH_PID=$!
watched() { local a; for a in "${APPS[@]}"; do jq -e --arg n "${a}-dev" 'select(.app == $n)' "${WATCHF}" >/dev/null 2>&1 || return 1; done; }
check "the watch has a first record of every application before anything is changed" wait_until 60 watched
rc=0
python3 "${EV}" clock-offset "${ARGS[@]}" --raw "${DATA}/clock.csv" || rc=$?
check "events.py clock-offset: a non-empty interval from the samples of the Date header" same "${rc}" 0
[ "${FAILED}" -eq 0 ] || { echo "the watch or the clock is not usable: nothing is pushed" >&2; exit 1; }

step "3. the change: a source change of app1 is pushed to main; the harness records the time git push returns"
printf '\n# spec 009: the source change of the timing run %s (reverted by the same run)\n' "${RID}" >>"${CLONE}/src/app1/app.py"
gitc commit -q -am "test(009): a source change of app1 for the timing events of the pull pipeline (the same run reverts it)"
gitc push -q origin main
TS_PUSH="$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)"
CHANGE_SHA="$(gitc rev-parse HEAD)"
printf 'CHANGE_SHA=%q\n' "${CHANGE_SHA}" >>"${STATE}"
python3 "${EV}" emit "${ARGS[@]}" --event change_pushed --source harness --env dev --ts "${TS_PUSH}" --detail "{\"commit\":\"${CHANGE_SHA}\"}"
echo "pushed ${CHANGE_SHA}"

step "4. the real ci-pipeline run: build and verification (hosted), then the tag commit of the pipeline's bot"
check "the push started a run of ci-pipeline" find_push_run "${CHANGE_SHA}"
CHANGE_RUN="${RUN_ID}"
wait_run "${CHANGE_RUN}"
collect run-change --images
host_row after-run
check "the run ended with the conclusion success" same "${CONCLUSION}" success
check "the build made a new image of app1 (state built, not an existing tag)" bash -c "jq -e 'map(select(.name==\"app1\"))[0].state == \"built\"' '${DATA}/ci/run-change/images.json'"
NEW_TAG="$(overlay_tag app1)"
check "main holds a new dev tag for app1 (${BASE_TAG} -> ${NEW_TAG}) written by the pipeline" bash -c "[ '${NEW_TAG}' != '${BASE_TAG}' ] && [ '${NEW_TAG}' = \"\$(jq -r 'map(select(.name==\"app1\"))[0].tag' '${DATA}/ci/run-change/images.json')\" ]"
[ "${FAILED}" -eq 0 ] || exit 1

step "5. ArgoCD notices the tag commit (polling: up to about 3 minutes; webhook: the delivery of GitHub) and syncs app1-dev; the events of the run: GitHub's records, the watch, the pods, the clocks again"
rc=0
python3 "${ARGOEV}" github --repo "${GITHUB_REPO}" --commit "${CHANGE_SHA}" "${ARGS[@]}" --workflow-run "${CHANGE_RUN}" >"${WORKROOT}/github.out" || rc=$?
cat "${WORKROOT}/github.out"
check "argocd_events.py github reads build_started, image_pushed and manifest_committed from the run and finds the tag commit" same "${rc}" 0
C2="$(sed -n 's/.*tag_commit=\([0-9a-f]\{40\}\).*/\1/p' "${WORKROOT}/github.out")"
printf 'tag_commit,%s\n' "${C2}" >>"${DATA}/state.csv"
check "the tag commit is a 40-character sha and the head of main" bash -c "[ -n '${C2}' ] && [ \"\$(git -C '${CLONE}' rev-parse origin/main)\" = '${C2}' ]"
[ "${FAILED}" -eq 0 ] || exit 1
check "app1-dev follows the tag commit ${C2:0:7}: Synced, Healthy, operation Succeeded (within 15 minutes)" wait_until 900 converged app1-dev "${C2}"
cluster_events() { python3 "${EV}" cluster "${ARGS[@]}" --kubeconfig "${KUBECONFIG_DEV}" --env dev --app app1 --expect-image "ghcr.io/triplom/app1:${NEW_TAG}"; }
check "the pods of app1 run the new image and the rollout is complete: ready and all_ready are written (events.py cluster, within 2 minutes)" wait_until 120 cluster_events
sleep 5
stop_watch
kk -n argocd get application app1-dev -o json | jq 'del(.metadata.managedFields)' >"${DATA}/applications-after.json"
rc=0
python3 "${ARGOEV}" events --watch "${WATCHF}" --revision "${C2}" --since "${TS_PUSH}" "${ARGS[@]}" --app app1 || rc=$?
check "argocd_events.py events: change_detected (the first record that names the revision), apply_started and apply_finished" same "${rc}" 0
rc=0
python3 "${EV}" clock-offset "${ARGS[@]}" --raw "${DATA}/clock.csv" || rc=$?
check "events.py clock-offset after the run: a non-empty interval" same "${rc}" 0
rc=0
(cd "${DATA}" && python3 "${EV}" validate events.jsonl --complete) >"${DATA}/validate.txt" 2>&1 || rc=$?
cat "${DATA}/validate.txt"
check "events.py validate --complete: every event of the chain, ordered (no event provably before its cause)" same "${rc}" 0
python3 "${EV}" intervals "${EVF}" >"${DATA}/intervals.csv"
check "the intervals are tabulated with their uncertainty (nine rows)" bash -c "[ \"\$(wc -l < '${DATA}/intervals.csv')\" = 10 ]"
check "the watch has no gap" bash -c "! jq -e 'select(.gap == true)' '${WATCHF}'"
check "the applications that did not change were not restarted (the pods of app2 and php-web-app are the same)" bash -c "[ '$(pod_uids app2)' = '${UIDS_APP2}' ] && [ '$(pod_uids php-web-app)' = '${UIDS_PHP}' ]"
printf 'changed_commit,%s\nnew_tag_app1,%s\n' "${CHANGE_SHA}" "${NEW_TAG}" >>"${DATA}/state.csv"
host_row after-sync
[ "${FAILED}" -eq 0 ] || exit 1

step "6. the change is reverted (git revert): the second real run goes back to the old image, which exists, so nothing is built; ArgoCD follows main back"
revert_change
printf 'revert_commit,%s\n' "${REVERT_SHA}" >>"${DATA}/state.csv"
check "the revert started a run of ci-pipeline" find_push_run "${REVERT_SHA}"
REVERT_RUN="${RUN_ID}"
wait_run "${REVERT_RUN}"
collect run-revert --images
check "the run of the revert ended with the conclusion success" same "${CONCLUSION}" success
check "the run of the revert built nothing: the image of app1 is reused (state reused)" bash -c "jq -e 'map(select(.name==\"app1\"))[0].state == \"reused\"' '${DATA}/ci/run-revert/images.json'"
check "main holds the sources of the baseline again (git diff of src/ is empty)" bash -c "git -C '${CLONE}' fetch -q origin main && git -C '${CLONE}' diff --quiet '${BASE_SHA}' origin/main -- src"
check "main names the baseline dev tag of app1 again (${BASE_TAG})" same "$(overlay_tag app1)" "${BASE_TAG}"
check "main moved by exactly four commits: the change, the pipeline's tag commit, the revert, the pipeline's tag commit" same "$(git -C "${CLONE}" rev-list --count "${BASE_SHA}..origin/main")" 4
FINAL_SHA="$(git -C "${CLONE}" rev-parse origin/main)"
check "app1-dev follows the head of main again (${FINAL_SHA:0:7}): Synced, Healthy, operation Succeeded (within 15 minutes)" wait_until 900 converged app1-dev "${FINAL_SHA}"
check "dev runs the baseline image of app1 again" same "$(dep_tag app1)" "${BASE_TAG}"
printf 'final_tag_app1,%s\nfinal_commit,%s\n' "$(overlay_tag app1)" "${FINAL_SHA}" >>"${DATA}/state.csv"
host_row after-revert

step "7. everything the run created is removed (the cluster unless --keep); the user's kubeconfig is unchanged"
if [ "${VARIANT}" = webhook ]; then
  remove_hooks
  check "no webhook of the repository points at a quick tunnel any more" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/hooks --jq '[.[] | select(.config.url | test(\"trycloudflare.com\"))] | length')\" = 0 ]"
fi
if [ "${KEEP}" = 1 ]; then
  echo "note: --keep: the cluster stays for the screenshots; remove it with argocd/tests/real-events-run.sh --github --evidence DIR --phase abort"
else
  cleanup_cluster
  check "no KIND cluster dev-cluster is left" bash -c "! kind get clusters 2>/dev/null | grep -q '^dev-cluster\$'"
fi
check "the user's real ~/.kube/config is byte-identical (the cluster used its own kubeconfig file)" same "$(real_sha)" "${KUBE_BEFORE}"
trap - EXIT
rm -f "${STATE}"
echo "== real events run: ${CHECKS} checks, ${FAILED} failed"
exit "$([ "${FAILED}" -eq 0 ] && echo 0 || echo 1)"
