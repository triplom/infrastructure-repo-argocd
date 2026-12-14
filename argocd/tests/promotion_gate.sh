#!/usr/bin/env bash
# Live test of the REAL promotion workflow and of the review gate (spec 007, user stories 2 and 3). GitHub only: no cluster is created or touched.
#
#   argocd/tests/promotion_gate.sh --github --evidence DIR --phase gate      # steps 1 to 5; ends waiting for the owner's approval of the production pull request
#   argocd/tests/promotion_gate.sh --github --evidence DIR --phase finish    # after the approval: steps 6 and 7, tables, screenshots
#   argocd/tests/promotion_gate.sh --github --evidence DIR --phase abort     # best-effort revert and cleanup after a broken run
#
# Needs `gh` logged in with administration rights, the workflow promote.yaml on the default branch and the owner's go-ahead: it changes the settings of the
# public repository for the duration of the run (the setting "workflows may create pull requests" ON, branch protection on a THROW-AWAY branch) and reverts them.
# `main` is never protected and never promoted into. The owner approves the production pull request in the GitHub UI between the two phases: this script never
# approves anything and never merges with administrator privileges (`--admin`).
# Flow: throw-away base branch promo-gate-<time> (copy of main, qa and prod at an older real release) -> 1. the real workflow dispatched while the setting is OFF
# fails loudly and leaves nothing behind -> 2. scripts/promote/protect.sh --apply on the throw-away branch -> 3. the real workflow promotes dev to qa: the pull
# request is opened by the workflow token and is mergeable at once -> 4. the real workflow promotes qa to prod: the pull request is blocked (review required) and a
# normal merge is refused -> (owner approves) -> 5. the pull request merges, the three overlays agree -> 6. protect.sh --revert, branch, labels removed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
GITHUB_REPO="triplom/infrastructure-repo-argocd"
URL="https://github.com/${GITHUB_REPO}.git"
WORKFLOW="promote.yaml"
APP="app2"
OLD_TAG="sha-9422a87"
PROTECT="${REPO}/scripts/promote/protect.sh"
COLLECT="${REPO}/scripts/evidence/collect-ci-run.sh"

PHASE=""
EVID=""
GITHUB=0
OTHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --github) GITHUB=1; shift ;;
    --phase) PHASE="${2:-}"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; EVID="$2"; shift 2 ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 --github --evidence DIR --phase gate|finish|abort [--other DIR]" >&2; exit 2 ;;
  esac
done
[ "${GITHUB}" = 1 ] || { echo "REFUSING to run without --github: this test changes settings of ${GITHUB_REPO} and opens pull requests there (the owner's go-ahead is needed)" >&2; exit 2; }
case "${PHASE}" in gate | finish | abort) ;; *) echo "usage: --phase gate|finish|abort" >&2; exit 2 ;; esac
[ -n "${EVID}" ] || { echo "usage: --evidence DIR is required (the two phases share their state there)" >&2; exit 2; }
mkdir -p "${EVID}"
EVID="$(cd "${EVID}" && pwd)"

if [ -z "${PROMOTION_GATE_CHILD:-}" ]; then
  if [ "${PHASE}" = gate ]; then
    if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
      echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
      exit 2
    fi
    manifest_args=(--out "${EVID}/env-manifest.json")
    if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
    python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
    rm -rf "${EVID}"/{gate-1.log,gate-2.log,gate.log,checks.tsv,tables.md,SHA256SUMS,raw,ci,prs}
    rm -f "${EVID}"/screenshots/gate-*.png
    mkdir -p "${EVID}/raw" "${EVID}/ci" "${EVID}/prs"
  fi
  mkdir -p "${EVID}/raw"
  case "${PHASE}" in gate) log="${EVID}/gate-1.log" ;; finish) log="${EVID}/gate-2.log" ;; *) log="${EVID}/gate-abort.log" ;; esac
  rc=0
  set +e
  PROMOTION_GATE_CHILD=1 bash "${BASH_SOURCE[0]}" --github --evidence "${EVID}" --phase "${PHASE}" 2>&1 | tee "${log}"
  rc="${PIPESTATUS[0]}"
  set -e
  if [ "${PHASE}" = finish ] && [ "${rc}" -eq 0 ]; then
    cat "${EVID}/gate-1.log" "${EVID}/gate-2.log" >"${EVID}/gate.log"
    python3 "${HERE}/promotion_gate_tables.py" "${EVID}"
    if python3 -c 'import PIL' 2>/dev/null; then
      mkdir -p "${EVID}/screenshots"
      python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/gate.log" "${EVID}/screenshots/gate" --title "argocd/tests/promotion_gate.sh (${REPO##*/})"
    else
      echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
    fi
    (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  fi
  exit "${rc}"
fi

for t in gh git python3 jq; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found" >&2; exit 2; }; done
GH_TOKEN="$(gh auth token 2>/dev/null)" || { echo "ERROR: gh is not logged in (gh auth login)" >&2; exit 2; }
export GH_TOKEN
gh api user --jq .login >/dev/null 2>&1 || { echo "ERROR: the GitHub token of gh does not work" >&2; exit 2; }
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0='!gh auth git-credential'

DATA="${EVID}"
STATE="${REPO}/.tools/promotion-gate-state.env" # outside the evidence: it holds a local path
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
ghr() { # a READ-ONLY gh call, retried: a transient network error must not abort a run that has changed settings (mutating calls are never retried)
  for _ in 1 2 3 4; do
    if gh "$@"; then return 0; fi
    sleep 5
  done
  return 1
}
export -f ghr
labels_now() { ghr label list --repo "${GITHUB_REPO}" --limit 200 --json name --jq '.[].name'; }
branches_left() { git ls-remote "${URL}" 'refs/heads/promote/*' | wc -l; }
setting_on() { ghr api "repos/${GITHUB_REPO}/actions/permissions/workflow" --jq .can_approve_pull_request_reviews; }
overlay_tag() { git -C "${VIEW}" fetch -q origin "${BASE}" && git -C "${VIEW}" show "origin/${BASE}:apps/${APP}/overlays/$1/kustomization.yaml" | sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' | head -1; }
real_sha() { local f; f="$(getent passwd "$(id -un)" | cut -d: -f6)/.kube/config"; if [ -f "${f}" ]; then sha256sum "${f}" | cut -d' ' -f1; else echo absent; fi; }

wait_state() { # PR: wait until GitHub has settled the merge state of a pull request (a fresh one is UNKNOWN, then sometimes UNSTABLE for a moment)
  local s
  for _ in $(seq 1 40); do
    s="$(ghr pr view "$1" --repo "${GITHUB_REPO}" --json mergeStateStatus --jq .mergeStateStatus)"
    case "${s}" in CLEAN | BLOCKED | BEHIND | DIRTY | HAS_HOOKS) return 0 ;; *) ;; esac
    sleep 4
  done
  return 0
}
dispatch() { # SOURCE TARGET: dispatches the real workflow and sets RUN_ID
  local before
  before="$(ghr run list --repo "${GITHUB_REPO}" --workflow "${WORKFLOW}" --event workflow_dispatch --limit 20 --json databaseId --jq '[.[].databaseId] | max // 0')"
  gh workflow run "${WORKFLOW}" --repo "${GITHUB_REPO}" --ref main -f source="$1" -f target="$2" -f applications="${APP}" -f base_branch="${BASE}" >/dev/null
  RUN_ID=""
  for _ in $(seq 1 30); do
    RUN_ID="$(ghr run list --repo "${GITHUB_REPO}" --workflow "${WORKFLOW}" --event workflow_dispatch --limit 20 --json databaseId --jq "[.[].databaseId | select(. > ${before})] | min // empty")"
    if [ -n "${RUN_ID}" ]; then break; fi
    sleep 4
  done
  [ -n "${RUN_ID}" ] || return 1
  if ! timeout 900 gh run watch "${RUN_ID}" --repo "${GITHUB_REPO}" --interval 10 >/dev/null 2>&1; then echo "note: gh run watch ended with an error; the conclusion is read below"; fi
  CONCLUSION="$(ghr run view "${RUN_ID}" --repo "${GITHUB_REPO}" --json conclusion --jq .conclusion)"
}
collect() { # LABEL: the run RUN_ID as CI evidence, with the job log
  "${COLLECT}" "${GITHUB_REPO}" "${RUN_ID}" "$1" "${DATA}/ci" --log "Promote ${APP} $2 to $3" >/dev/null
}
record_pr() { # LABEL TARGET PR: what GitHub says about the pull request (no person's name)
  ghr pr view "$3" --repo "${GITHUB_REPO}" --json number,state,baseRefName,headRefName,reviewDecision,mergeStateStatus,labels,author,files,reviews |
    jq --arg target "$2" '{number, target: $target, state, base: .baseRefName, head: .headRefName, review_decision: .reviewDecision, merge_state: .mergeStateStatus, labels: [.labels[].name], opened_by_bot: (.author.is_bot // false), files: [.files[].path], reviews: [.reviews[].state]}' >"${DATA}/prs/pr-$1.json"
}

cleanup_all() { # revert the settings, delete the throw-away branch and the promotion branches, remove the labels this test caused to be created
  local b l v="${VIEW:-}"
  if [ -z "${v}" ] || [ ! -d "${v}/.git" ]; then v="$(mktemp -d)"; git clone -q "${URL}" "${v}"; fi
  if [ -n "${BASE:-}" ] && git ls-remote --exit-code "${URL}" "refs/heads/${BASE}" >/dev/null 2>&1; then
    bash "${PROTECT}" --repo "${GITHUB_REPO}" --branch "${BASE}" --revert --yes --out "${DATA}/raw/settings-revert" >/dev/null || echo "WARNING: protect.sh --revert failed: switch the setting off by hand" >&2
    git -C "${v}" push -q origin --delete "${BASE}" || echo "WARNING: could not delete ${BASE}" >&2
  else
    printf '%s' '{"default_workflow_permissions":"read","can_approve_pull_request_reviews":false}' | gh api -X PUT "repos/${GITHUB_REPO}/actions/permissions/workflow" --input - >/dev/null || echo "WARNING: could not switch the workflow setting off" >&2
  fi
  for b in $(git ls-remote --heads "${URL}" 'refs/heads/promote/*' | sed 's#.*refs/heads/##'); do git -C "${v}" push -q origin --delete "${b}" || echo "WARNING: could not delete ${b}" >&2; done
  for l in promotion env:qa env:prod; do
    if ! grep -qxF -- "${l}" <<<"${LABELS_BEFORE:-promotion env:qa env:prod}" && grep -qxF -- "${l}" <<<"$(labels_now)"; then gh label delete "${l}" --repo "${GITHUB_REPO}" --yes >/dev/null || echo "WARNING: could not delete the label ${l}" >&2; fi
  done
}

if [ "${PHASE}" = abort ]; then
  # shellcheck source=/dev/null
  if [ -f "${STATE}" ]; then . "${STATE}"; fi
  DATA="${EVID}"
  cleanup_all
  if [ -n "${VIEW:-}" ]; then rm -rf "${VIEW}"; fi
  echo "abort: settings reverted, branches and test labels removed"
  exit 0
fi

KUBE_BEFORE="$(real_sha)"
if [ "${PHASE}" = gate ]; then
  mkdir -p "${REPO}/.tools"
  rm -f "${DATA}/checks.tsv"
  printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
  [ "$(git ls-remote "${URL}" 'refs/heads/promo-gate-*' 'refs/heads/promote/*' | wc -l)" = 0 ] || { echo "ERROR: promo-gate-* or promote/* branches exist already; remove them first" >&2; exit 2; }
  [ "$(setting_on)" = false ] || { echo "ERROR: the setting 'workflows may create pull requests' is already on; the first step needs it off" >&2; exit 2; }
  [ "$(ghr api "repos/${GITHUB_REPO}/actions/workflows/${WORKFLOW}" --jq .state)" = active ] || { echo "ERROR: ${WORKFLOW} is not an active workflow of the default branch (merge spec 007 first)" >&2; exit 2; }
  if ! SAFETY="$(bash "${HERE}/static-checks.sh" 2>&1)"; then echo "REFUSING to run: argocd/tests/static-checks.sh fails" >&2; grep '^FAIL' <<<"${SAFETY}" | head -10 >&2; exit 2; fi
  mkdir -p "${REPO}/.tools"
  VIEW="$(mktemp -d "${REPO}/.tools/promotion-gate.XXXXXX")"
  BASE="promo-gate-$(date -u +%H%M%S)"
  LABELS_BEFORE="$(labels_now)"
  MAIN_SHA="$(git ls-remote "${URL}" refs/heads/main | cut -f1)"
  {
    printf 'VIEW=%q\nBASE=%q\nLABELS_BEFORE=%q\nMAIN_SHA=%q\nKUBE_BEFORE=%q\n' "${VIEW}" "${BASE}" "${LABELS_BEFORE}" "${MAIN_SHA}" "${KUBE_BEFORE}"
  } >"${STATE}"
  # a broken run must not leave the settings changed: revert unless the run ended waiting for the owner on purpose
  cleanup_on_failure() { local rc=$?; if [ "${rc}" -ne 0 ] || [ "${FAILED}" -ne 0 ]; then echo "the run failed: reverting the settings and removing everything it created" >&2; cleanup_all; fi; exit "${rc}"; }
  trap cleanup_on_failure EXIT
  trap 'exit 1' INT TERM HUP PIPE
  echo "== promotion gate test, application ${APP}, base branch ${BASE}, workflow ${WORKFLOW} ($(git -C "${REPO}" rev-parse --short HEAD), $(date -u +%Y-%m-%dT%H:%MZ))"

  step "1. a throw-away base branch (a copy of main) with a baseline: qa and prod run an older real release of ${APP} (${OLD_TAG})"
  git clone -q "${URL}" "${VIEW}"
  git -C "${VIEW}" checkout -q -b "${BASE}" origin/main
  NEW_TAG="$(sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' "${VIEW}/apps/${APP}/overlays/dev/kustomization.yaml" | head -1)"
  for e in qa prod; do sed -i "s/^\( *newTag: *\)\"\{0,1\}[^\" #]*\"\{0,1\}/\1${OLD_TAG}/" "${VIEW}/apps/${APP}/overlays/${e}/kustomization.yaml"; done
  git -C "${VIEW}" -c user.name=promotion-gate -c user.email=promotion-gate@users.noreply.github.com -c commit.gpgsign=false commit -q -am "test(007): baseline: qa and prod run an older release of ${APP}"
  git -C "${VIEW}" push -q origin "${BASE}"
  printf 'NEW_TAG=%q\n' "${NEW_TAG}" >>"${STATE}"
  check "the base branch ${BASE} exists on GitHub: dev ${NEW_TAG}, qa and prod ${OLD_TAG}" bash -c "[ \"\$(git ls-remote '${URL}' 'refs/heads/${BASE}' | wc -l)\" = 1 ] && [ '${NEW_TAG}' != '${OLD_TAG}' ]"
  check "${WORKFLOW} is an active workflow of main and the setting 'workflows may create pull requests' is off" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/permissions/workflow --jq .can_approve_pull_request_reviews)\" = false ]"
  bash "${PROTECT}" --repo "${GITHUB_REPO}" --branch "${BASE}" --status --out "${DATA}/raw/settings-start" >/dev/null

  step "2. the real workflow while the setting is OFF: it fails loudly and leaves nothing behind"
  dispatch dev qa
  collect run-setting-off dev qa
  check "the run was found and ended with the conclusion failure" same "${CONCLUSION}" failure
  check "its log says that the pull request could not be created and that the branch was removed again" bash -c "grep -q 'could not be created' '${DATA}/ci/run-setting-off/job.log' && grep -q 'removed again' '${DATA}/ci/run-setting-off/job.log'"
  check "no promotion branch and no pull request is left" bash -c "[ \"\$(git ls-remote '${URL}' 'refs/heads/promote/*' | wc -l)\" = 0 ] && [ \"\$(ghr pr list --repo ${GITHUB_REPO} --base ${BASE} --state all --json number --jq length)\" = 0 ]"
  check "the base branch did not move" same "$(git ls-remote "${URL}" "refs/heads/${BASE}" | cut -f1)" "$(git -C "${VIEW}" rev-parse HEAD)"

  step "3. scripts/promote/protect.sh --apply on the throw-away branch (protection with code-owner review, the setting ON)"
  rc=0
  bash "${PROTECT}" --repo "${GITHUB_REPO}" --branch "${BASE}" --apply --yes --out "${DATA}/raw/settings-apply" >"${DATA}/raw/protect-apply.json" || rc=$?
  check "protect.sh --apply exits 0" same "${rc}" 0
  check "the branch ${BASE} now requires a code-owner review" bash -c "[ \"\$(jq -r .branch_protection.require_code_owner_reviews '${DATA}/raw/settings-apply/settings-after.json')\" = true ]"
  check "the setting 'workflows may create pull requests' is on" bash -c "[ \"\$(jq -r .workflows_may_create_pull_requests '${DATA}/raw/settings-apply/settings-after.json')\" = true ]"
  check "main is still unprotected (the owner's decision)" bash -c "! gh api repos/${GITHUB_REPO}/branches/main/protection >/dev/null 2>&1"

  step "4. the real workflow promotes dev to qa: its pull request is opened by the workflow token and is not blocked"
  dispatch dev qa
  collect run-qa dev qa
  check "the run ended with the conclusion success" same "${CONCLUSION}" success
  QA_PR="$(ghr pr list --repo "${GITHUB_REPO}" --base "${BASE}" --state open --json number,headRefName --jq '[.[] | select(.headRefName | startswith("promote/qa-"))] | .[0].number')"
  check "exactly one pull request was opened against ${BASE}" bash -c "[ -n '${QA_PR}' ] && [ \"\$(ghr pr list --repo ${GITHUB_REPO} --base ${BASE} --state open --json number --jq length)\" = 1 ]"
  wait_state "${QA_PR}"
  record_pr qa qa "${QA_PR}"
  ghr pr diff "${QA_PR}" --repo "${GITHUB_REPO}" >"${DATA}/prs/pr-qa.diff"
  check "the pull request was opened by a bot (the workflow token), not by a person" bash -c "[ \"\$(jq -r .opened_by_bot '${DATA}/prs/pr-qa.json')\" = true ]"
  check "it is labelled promotion and env:qa" bash -c "[ \"\$(jq -r '.labels | sort | join(\",\")' '${DATA}/prs/pr-qa.json')\" = 'env:qa,promotion' ]"
  check "it changes exactly the qa overlay of ${APP}, one line" bash -c "[ \"\$(jq -r '.files | join(\",\")' '${DATA}/prs/pr-qa.json')\" = 'apps/${APP}/overlays/qa/kustomization.yaml' ] && [ \"\$(grep -c '^+ ' '${DATA}/prs/pr-qa.diff')\" = 1 ] && [ \"\$(grep -c '^- ' '${DATA}/prs/pr-qa.diff')\" = 1 ]"
  check "GitHub does not block it: no review is required for a pull request that touches no code-owner path" bash -c "[ \"\$(jq -r .review_decision '${DATA}/prs/pr-qa.json')\" != REVIEW_REQUIRED ] && [ \"\$(jq -r .merge_state '${DATA}/prs/pr-qa.json')\" != BLOCKED ]"
  rc=0
  gh pr merge "${QA_PR}" --repo "${GITHUB_REPO}" --squash --delete-branch --subject "promote(${APP}): dev -> qa (#${QA_PR})" --body "Throw-away gate test (spec 007) on the branch ${BASE}." >"${DATA}/raw/merge-qa.txt" 2>&1 || rc=$?
  ghr pr view "${QA_PR}" --repo "${GITHUB_REPO}" --json state --jq .state >"${DATA}/raw/state-qa.txt"
  check "a normal merge (no --admin) of the qa pull request succeeds" bash -c "[ ${rc} = 0 ] && [ \"\$(cat '${DATA}/raw/state-qa.txt')\" = MERGED ]"
  check "the qa overlay on ${BASE} now has the tag of dev" same "$(overlay_tag qa)" "${NEW_TAG}"

  step "5. the real workflow promotes qa to prod: its pull request is blocked until the owner approves"
  dispatch qa prod
  collect run-prod qa prod
  check "the run ended with the conclusion success" same "${CONCLUSION}" success
  PROD_PR="$(ghr pr list --repo "${GITHUB_REPO}" --base "${BASE}" --state open --json number,headRefName --jq '[.[] | select(.headRefName | startswith("promote/prod-"))] | .[0].number')"
  check "exactly one pull request was opened against ${BASE}" bash -c "[ -n '${PROD_PR}' ] && [ \"\$(ghr pr list --repo ${GITHUB_REPO} --base ${BASE} --state open --json number --jq length)\" = 1 ]"
  wait_state "${PROD_PR}"
  record_pr prod prod "${PROD_PR}"
  ghr pr diff "${PROD_PR}" --repo "${GITHUB_REPO}" >"${DATA}/prs/pr-prod.diff"
  check "the pull request was opened by a bot (the workflow token), so the owner can approve it" bash -c "[ \"\$(jq -r .opened_by_bot '${DATA}/prs/pr-prod.json')\" = true ]"
  check "it is labelled promotion and env:prod" bash -c "[ \"\$(jq -r '.labels | sort | join(\",\")' '${DATA}/prs/pr-prod.json')\" = 'env:prod,promotion' ]"
  check "it changes exactly the prod overlay of ${APP}, one line" bash -c "[ \"\$(jq -r '.files | join(\",\")' '${DATA}/prs/pr-prod.json')\" = 'apps/${APP}/overlays/prod/kustomization.yaml' ] && [ \"\$(grep -c '^+ ' '${DATA}/prs/pr-prod.diff')\" = 1 ] && [ \"\$(grep -c '^- ' '${DATA}/prs/pr-prod.diff')\" = 1 ]"
  check "GitHub reports the merge as BLOCKED (the code-owner rule: the branch requires no approving review by count, so the review decision stays empty)" bash -c "[ \"\$(jq -r .merge_state '${DATA}/prs/pr-prod.json')\" = BLOCKED ]"
  rc=0
  gh pr merge "${PROD_PR}" --repo "${GITHUB_REPO}" --squash --subject "must not merge" >"${DATA}/raw/merge-prod-refused.txt" 2>&1 || rc=$?
  check "a normal merge (no --admin) of the production pull request is refused" bash -c "[ ${rc} -ne 0 ] && [ \"\$(ghr pr view ${PROD_PR} --repo ${GITHUB_REPO} --json state --jq .state)\" = OPEN ]"
  check "the prod overlay on ${BASE} is unchanged" same "$(overlay_tag prod)" "${OLD_TAG}"
  printf 'QA_PR=%q\nPROD_PR=%q\n' "${QA_PR}" "${PROD_PR}" >>"${STATE}"

  PR_URL="https://github.com/${GITHUB_REPO}/pull/${PROD_PR}"
  echo "== gate phase: ${CHECKS} checks, ${FAILED} failed"
  if [ "${FAILED}" -eq 0 ]; then
    echo "AWAITING THE OWNER: approve the production pull request in the GitHub UI: ${PR_URL}"
    echo "then run: argocd/tests/promotion_gate.sh --github --evidence ${EVID#"${REPO}"/} --phase finish"
  fi
  [ "${FAILED}" -eq 0 ]
  exit 0
fi

# phase finish
# shellcheck source=/dev/null
. "${STATE}"
DATA="${EVID}"
[ -d "${VIEW}/.git" ] || { echo "ERROR: ${VIEW} is gone: run --phase abort" >&2; exit 2; }
APPROVED="$(ghr pr view "${PROD_PR}" --repo "${GITHUB_REPO}" --json reviews --jq '[.reviews[].state] | index("APPROVED") != null')"
if [ "${APPROVED}" != true ]; then
  echo "NOT APPROVED YET: ${PROD_PR} has no code-owner approval. Approve it in the GitHub UI, then run this phase again (nothing was changed)." >&2
  exit 3
fi
CHECKS=0
FAILED=0
step "6. the owner approved the production pull request: it merges, and the three overlays agree"
wait_state "${PROD_PR}"
record_pr prod-approved prod "${PROD_PR}"
check "after the approval of the code owner GitHub no longer reports the merge as blocked" bash -c "[ \"\$(jq -r .merge_state '${DATA}/prs/pr-prod-approved.json')\" != BLOCKED ]"
check "the pull request was opened by a bot and carries an APPROVED review of the code owner" bash -c "[ \"\$(jq -r .opened_by_bot '${DATA}/prs/pr-prod-approved.json')\" = true ] && jq -e '.reviews | index(\"APPROVED\")' '${DATA}/prs/pr-prod-approved.json'"
rc=0
gh pr merge "${PROD_PR}" --repo "${GITHUB_REPO}" --squash --delete-branch --subject "promote(${APP}): qa -> prod (#${PROD_PR})" --body "Throw-away gate test (spec 007) on the branch ${BASE}." >"${DATA}/raw/merge-prod.txt" 2>&1 || rc=$?
check "a normal merge (no --admin) of the production pull request now succeeds" same "${rc}" 0
check "after both promotions dev, qa and prod carry the same tag (${NEW_TAG}) on ${BASE}" bash -c "[ '$(overlay_tag dev)' = '${NEW_TAG}' ] && [ '$(overlay_tag qa)' = '${NEW_TAG}' ] && [ '$(overlay_tag prod)' = '${NEW_TAG}' ]"
ghr pr view "${PROD_PR}" --repo "${GITHUB_REPO}" --json state,mergedAt --jq '{state, merged: (.mergedAt != null)}' >"${DATA}/raw/prod-final.json"
check "the production pull request is merged" bash -c "[ \"\$(jq -r .state '${DATA}/raw/prod-final.json')\" = MERGED ]"

python3 "${HERE}/promotion_pr_runs.py" "${DATA}" "${GITHUB_REPO}" >/dev/null

step "7. everything the test changed is reverted and removed"
cleanup_all
check "the setting 'workflows may create pull requests' is off again" bash -c "[ \"\$(gh api repos/${GITHUB_REPO}/actions/permissions/workflow --jq .can_approve_pull_request_reviews)\" = false ]"
check "the throw-away base branch is deleted (with its protection)" bash -c "[ \"\$(git ls-remote '${URL}' 'refs/heads/${BASE}' | wc -l)\" = 0 ]"
check "no promote/* branch is left" same "$(branches_left)" 0
check "the labels that the workflow caused to be created are removed again" bash -c "for l in promotion env:qa env:prod; do if ! grep -qxF -- \"\$l\" <<<'${LABELS_BEFORE}' && ghr label list --repo ${GITHUB_REPO} --limit 200 --json name --jq '.[].name' | grep -qxF -- \"\$l\"; then exit 1; fi; done"
check "main is untouched by the test" same "$(git ls-remote "${URL}" refs/heads/main | cut -f1)" "${MAIN_SHA}"
check "main is still unprotected" bash -c "! gh api repos/${GITHUB_REPO}/branches/main/protection >/dev/null 2>&1"
check "the user's real ~/.kube/config is byte-identical (no cluster was used)" same "$(real_sha)" "${KUBE_BEFORE}"
rm -rf "${VIEW}"
echo "== gate finish: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
