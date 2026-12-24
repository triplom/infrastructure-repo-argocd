#!/usr/bin/env bash
# Live test of the promotion by pull request (spec 007, user story 4) on real KIND clusters and real GitHub pull requests.
#
#   argocd/tests/promotion.sh --github [--app app2] [--old-tag sha-9422a87] [--timeout 900] [--evidence DIR] [--keep] [--use-existing] [--other DIR]
#
# Needs `gh` logged in (the token travels in the environment of the child processes only) and the owner's go-ahead: it creates a THROW-AWAY base branch
# `promo-test-<time>` of the repository, opens two real pull requests against it (promote/qa-..., promote/prod-...), merges them into it and deletes everything
# at the end; `main` is never touched. The ArgoCD roots of the three clusters follow that branch; ArgoCD notices the merges by its own polling (nothing is
# nudged), so each wait can take several minutes.
# Flow: throw-away base branch with a baseline (dev runs the current tag of the application, qa and prod an older real release) -> three clusters, ArgoCD,
# roots -> refusals -> promote dev to qa (PR, merge, ArgoCD converges in qa only) -> promote qa to prod (the same in prod) -> a repeat finds nothing to promote ->
# nothing left behind.
# Safety (constitution IX): sandbox HOME with a seeded fake kubeconfig, KUBECONFIG unset; the user's real ~/.kube/config must be byte-identical afterwards.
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
ENVS=(dev qa prod)

APP="app2"
OLD_TAG="sha-9422a87"
TIMEOUT=900
EVID=""
KEEP=0
USE_EXISTING=0
GITHUB=0
OTHER=""
while [ $# -gt 0 ]; do
  case "$1" in
    --github) GITHUB=1; shift ;;
    --app) APP="${2:-}"; shift 2 ;;
    --old-tag) OLD_TAG="${2:-}"; shift 2 ;;
    --timeout) [[ "${2:-}" =~ ^[0-9]+$ ]] || { echo "usage: --timeout SECONDS" >&2; exit 2; }; TIMEOUT="$2"; shift 2 ;;
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --keep) KEEP=1; shift ;;
    --use-existing) USE_EXISTING=1; shift ;;
    --other) [ -d "${2:-}" ] || { echo "usage: --other DIR (a directory)" >&2; exit 2; }; OTHER="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 --github [--app NAME] [--old-tag TAG] [--timeout S] [--evidence DIR] [--keep] [--use-existing] [--other DIR]" >&2; exit 2 ;;
  esac
done
[ "${GITHUB}" = 1 ] || { echo "REFUSING to run without --github: this test opens real pull requests on ${GITHUB_REPO} (against a throw-away branch) and needs the owner's go-ahead" >&2; exit 2; }
[[ "${APP}" =~ ^[a-z0-9][a-z0-9-]*$ ]] || { echo "ERROR: --app '${APP}' is not an application name" >&2; exit 2; }
[[ "${OLD_TAG}" =~ ^sha-[0-9a-f]{7}$ ]] || { echo "ERROR: --old-tag must be sha-<7 hex>" >&2; exit 2; }

if [ -n "${EVID}" ] && [ -z "${PROMOTION_TEST_CHILD:-}" ]; then
  if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2
    exit 2
  fi
  manifest_args=(--out "${EVID}/env-manifest.json")
  if [ -n "${OTHER}" ]; then manifest_args+=(--other "${OTHER}"); fi
  python3 "${REPO}/scripts/evidence/env_manifest.py" "${manifest_args[@]}"
  rm -rf "${EVID}"/{promotion.log,checks.tsv,sequence.csv,running.csv,tables.md,SHA256SUMS,raw,prs}
  rm -f "${EVID}"/screenshots/promotion-*.png
  mkdir -p "${EVID}/raw" "${EVID}/prs"
  python3 "${REPO}/scripts/promote/tests/test_promote.py" --report "${EVID}/raw/unit-report.json" >"${EVID}/raw/unit-tests.log" 2>&1 || { echo "REFUSING to continue: the unit tests of promote.py failed (raw/unit-tests.log)" >&2; exit 2; }
  python3 "${REPO}/scripts/promote/tests/test_promote.py" --self-test >"${EVID}/raw/unit-selftest.log" 2>&1 || { echo "REFUSING to continue: the self-test of the unit tests failed (raw/unit-selftest.log)" >&2; exit 2; }
  python3 "${HERE}/promotion_stub_test.py" >"${EVID}/raw/stub-test.log" 2>&1 || { echo "REFUSING to continue: the stub test of open-pr.sh failed (raw/stub-test.log)" >&2; exit 2; }
  python3 "${HERE}/promotion_stub_test.py" --self-test >"${EVID}/raw/stub-selftest.log" 2>&1 || { echo "REFUSING to continue: the self-test of the stub test failed (raw/stub-selftest.log)" >&2; exit 2; }
  args=(--github --app "${APP}" --old-tag "${OLD_TAG}" --timeout "${TIMEOUT}" --evidence "${EVID}")
  if [ "${KEEP}" = 1 ]; then args+=(--keep); fi
  if [ "${USE_EXISTING}" = 1 ]; then args+=(--use-existing); fi
  if [ -n "${OTHER}" ]; then args+=(--other "${OTHER}"); fi
  rc=0
  set +e
  PROMOTION_TEST_CHILD=1 bash "${BASH_SOURCE[0]}" "${args[@]}" 2>&1 | tee "${EVID}/promotion.log"
  rc="${PIPESTATUS[0]}"
  set -e
  python3 "${HERE}/promotion_evidence_tables.py" "${EVID}"
  if python3 -c 'import PIL' 2>/dev/null; then
    mkdir -p "${EVID}/screenshots"
    python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/promotion.log" "${EVID}/screenshots/promotion" --title "argocd/tests/promotion.sh (${REPO##*/}, ${ENVS[*]})"
  else
    echo "WARNING: Pillow is not installed; terminal screenshots were not rendered (the log is the evidence)" >&2
  fi
  (cd "${EVID}" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
  exit "${rc}"
fi

BOOTSTRAP="${REPO}/argocd/bootstrap.sh"
TEARDOWN="${REPO}/argocd/teardown.sh"
ROOT="${REPO}/argocd/root.sh"
OPENPR="${REPO}/scripts/promote/open-pr.sh"
for t in kind kubectl kustomize helm docker python3 curl git gh; do
  command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }
done
GH_TOKEN="$(gh auth token 2>/dev/null)" || { echo "ERROR: gh is not logged in (gh auth login)" >&2; exit 2; }
export GH_TOKEN
gh api user --jq .login >/dev/null 2>&1 || { echo "ERROR: the GitHub token of gh does not work" >&2; exit 2; }
[ "$(git ls-remote "https://github.com/${GITHUB_REPO}.git" 'refs/heads/promo-test-*' 'refs/heads/promote/*' | wc -l)" = 0 ] || { echo "ERROR: promo-test-* or promote/* branches exist already; remove them first" >&2; exit 2; }
if ! SAFETY="$(bash "${HERE}/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: argocd/tests/static-checks.sh fails:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -15 >&2
  exit 2
fi
cluster_exists() { local list; list="$(kind get clusters 2>/dev/null)" || list=""; grep -qx "$1" <<<"${list}"; }

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/promotion-test.XXXXXX")"
export KIND_KUBECONFIG_DIR="${TMP}/kube"
DATA="${EVID:-${TMP}/data}"
mkdir -p "${DATA}/raw" "${DATA}/prs" "${KIND_KUBECONFIG_DIR}"
printf '%s\n' "${SAFETY}" >"${DATA}/raw/static-checks.log"
BASE="promo-test-$(date -u +%H%M%S)"
STEP=""
CHECKS=0
FAILED=0
OWNED=()
export GIT_TERMINAL_PROMPT=0 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0='!gh auth git-credential'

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
run() { # CMD...: sets RC and OUT
  RUNN=$((RUNN + 1))
  OUT="${TMP}/run-${RUNN}.log"
  RC=0
  "$@" >"${OUT}" 2>&1 </dev/null || RC=$?
}
rc_and_out() { [ "${RC}" = "$1" ] && grep -q -- "$2" "${OUT}"; }
real_sha_now() { HOME="$(getent passwd "$(id -un)" | cut -d: -f6)" bash -c 'if [ -f "${HOME}/.kube/config" ]; then sha256sum "${HOME}/.kube/config" | cut -d" " -f1; else echo absent; fi'; }

URL="https://github.com/${GITHUB_REPO}.git"
overlay_tag() { # ENV: the tag of APP's image in the overlay of ENV on the base branch (as GitHub has it)
  git -C "${TMP}/view" fetch -q origin "${BASE}"
  git -C "${TMP}/view" show "origin/${BASE}:apps/${APP}/overlays/$1/kustomization.yaml" | sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' | head -1
}
running() { # ENV FIELD: tag | digest | revision | sync | health of APP in the cluster of ENV
  case "$2" in
    tag) kc "$1" -n "${APP}-$1" get deployment "${APP}" -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://' ;;
    digest) kc "$1" -n "${APP}-$1" get pods -l "app=${APP}" -o jsonpath='{.items[0].status.containerStatuses[0].imageID}' | sed 's/.*@//' ;;
    revision) kc "$1" -n argocd get application "${APP}-$1" -o jsonpath='{.status.sync.revision}' ;;
    sync) kc "$1" -n argocd get application "${APP}-$1" -o jsonpath='{.status.sync.status}' ;;
    health) kc "$1" -n argocd get application "${APP}-$1" -o jsonpath='{.status.health.status}' ;;
  esac
}
record() { # PHASE: running.csv rows for the three clusters
  local e
  for e in "${ENVS[@]}"; do
    printf '%s,%s,%s,%s,%s,%s,%s\n' "$1" "${e}" "$(overlay_tag "${e}")" "$(running "${e}" tag)" "$(running "${e}" digest | cut -c1-19)" "$(running "${e}" sync)" "$(running "${e}" health)" >>"${DATA}/running.csv"
  done
}
tags_equal() { [ "$(overlay_tag dev)" = "$(overlay_tag qa)" ] && [ "$(overlay_tag qa)" = "$(overlay_tag prod)" ]; }
converged_to() { # ENV TAG: the application of ENV runs TAG, Synced and Healthy
  [ "$(running "$1" tag)" = "$2" ] && [ "$(running "$1" sync)" = Synced ] && [ "$(running "$1" health)" = Healthy ] && [ "$(kc "$1" -n "${APP}-$1" get deployment "${APP}" -o jsonpath='{.status.readyReplicas}')" = "$(kc "$1" -n "${APP}-$1" get deployment "${APP}" -o jsonpath='{.spec.replicas}')" ]
}
DETECT_AT=""
wait_converged() { # ENV TAG SHA T0: until ENV runs TAG, Synced and Healthy; sets DETECT_AT (when the Application first compared the merge commit SHA, seconds after T0, 5 s resolution); return 1 on timeout
  local spent
  DETECT_AT=""
  while ! converged_to "$1" "$2" >/dev/null 2>&1; do
    spent=$(($(date +%s) - $4))
    if [ -z "${DETECT_AT}" ] && [ "$(running "$1" revision 2>/dev/null)" = "$3" ]; then DETECT_AT="${spent}"; fi
    if [ "${spent}" -ge "${TIMEOUT}" ]; then return 1; fi
    sleep 5
  done
  if [ -z "${DETECT_AT}" ] && [ "$(running "$1" revision 2>/dev/null)" = "$3" ]; then DETECT_AT="$(($(date +%s) - $4))"; fi
}
fresh_clone() { # DIR: a clean checkout of the base branch
  rm -rf "$1"
  git clone -q --branch "${BASE}" "${URL}" "$1"
}
branches_left() { git ls-remote "${URL}" 'refs/heads/promote/*' | wc -l; }
PROMO_LABELS=(promotion env:qa env:prod)
labels_now() { gh label list --repo "${GITHUB_REPO}" --limit 200 --json name --jq '.[].name'; }
LABELS_BEFORE="$(labels_now)"
label_created_by_test() { local l="$1"; ! grep -qxF -- "${l}" <<<"${LABELS_BEFORE}"; }
remove_test_labels() { local l; for l in "${PROMO_LABELS[@]}"; do if label_created_by_test "${l}" && grep -qxF -- "${l}" <<<"$(labels_now)"; then gh label delete "${l}" --repo "${GITHUB_REPO}" --yes >/dev/null || echo "WARNING: could not delete the label ${l}" >&2; fi; done; }
no_test_label_left() { local l; for l in "${PROMO_LABELS[@]}"; do if label_created_by_test "${l}" && grep -qxF -- "${l}" <<<"$(labels_now)"; then return 1; fi; done; }

printf 'step\tcheck\tresult\n' >"${DATA}/checks.tsv"
echo 'promotion,from,to,pull_request,files_changed,lines_added,lines_removed,merge_to_detected_seconds,merge_to_converged_seconds' >"${DATA}/sequence.csv"
echo 'phase,environment,overlay_tag,deployment_tag,pod_image_digest,sync,health' >"${DATA}/running.csv"

cleanup() {
  local rc=$? e
  if git ls-remote --exit-code "${URL}" "refs/heads/${BASE}" >/dev/null 2>&1; then git -C "${TMP}/view" push -q origin --delete "${BASE}" 2>/dev/null || echo "WARNING: could not delete the branch ${BASE}" >&2; fi
  for b in $(git ls-remote --heads "${URL}" 'refs/heads/promote/*' | sed 's#.*refs/heads/##'); do git -C "${TMP}/view" push -q origin --delete "${b}" 2>/dev/null || echo "WARNING: could not delete ${b}" >&2; done
  remove_test_labels
  if [ "${KEEP}" = 0 ] && [ "${#OWNED[@]}" -gt 0 ]; then
    for e in "${OWNED[@]}"; do bash "${REPO}/kind/teardown-kind.sh" "${e}" >/dev/null 2>&1 || echo "WARNING: could not remove ${e}-cluster" >&2; done
  fi
  if [ "${rc}" -eq 0 ] && [ "${FAILED}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP#"${REPO}"/}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

echo "== promotion test (${ENVS[*]}), application ${APP}, base branch ${BASE}, ArgoCD v${ARGOCD_VERSION}, $(git -C "${REPO}" rev-parse --short HEAD) ($(date -u +%Y-%m-%dT%H:%MZ))"

step "0. a throw-away base branch with a baseline: dev runs the current ${APP}, qa and prod an older real release (${OLD_TAG})"
git clone -q "${URL}" "${TMP}/view"
git -C "${TMP}/view" checkout -q -b "${BASE}" origin/main
NEW_TAG="$(sed -n 's/^ *newTag: *"\{0,1\}\([^" #]*\).*/\1/p' "${TMP}/view/apps/${APP}/overlays/dev/kustomization.yaml" | head -1)"
check "the current tag of ${APP} in dev (${NEW_TAG}) is an immutable tag" bash -c "[[ '${NEW_TAG}' =~ ^sha-[0-9a-f]{7}\$ ]]"
check "the baseline tag ${OLD_TAG} differs from the current tag" bash -c "[ '${OLD_TAG}' != '${NEW_TAG}' ]"
for e in qa prod; do sed -i "s/^\( *newTag: *\)\"\{0,1\}[^\" #]*\"\{0,1\}/\1${OLD_TAG}/" "${TMP}/view/apps/${APP}/overlays/${e}/kustomization.yaml"; done
git -C "${TMP}/view" -c user.name=promotion-test -c user.email=promotion-test@users.noreply.github.com -c commit.gpgsign=false commit -q -am "test(007): baseline: qa and prod run an older release of ${APP}"
git -C "${TMP}/view" push -q origin "${BASE}"
check "the throw-away base branch ${BASE} exists on GitHub with qa and prod at ${OLD_TAG} and dev at ${NEW_TAG}" bash -c "[ \"\$(git ls-remote '${URL}' 'refs/heads/${BASE}' | wc -l)\" = 1 ]"
check "main is untouched (the base branch is a copy)" bash -c "[ \"\$(git ls-remote '${URL}' refs/heads/main | cut -f1)\" = \"\$(git -C '${TMP}/view' rev-parse origin/main)\" ]"

step "1. three clusters (spec 002), ArgoCD (spec 004) and the roots (spec 005) following ${BASE}"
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
  check "${e}: argocd/bootstrap.sh installs ArgoCD (exit 0)" same "${RC}" 0
  run bash "${HERE}/fixtures/no-platform.sh" --kubeconfig "${KIND_KUBECONFIG_DIR}/${e}-cluster.kubeconfig"
  check "${e}: the no-platform fixture installs the Gateway API CRDs and the test-only HTTPRoute health (exit 0)" same "${RC}" 0
  run bash "${ROOT}" --revision "${BASE}" --values ci/order-values.yaml --no-grafana-secret --timeout 900 "${e}"
  check "${e}: argocd/root.sh converges on ${BASE} (exit 0)" same "${RC}" 0
done
record baseline
check "baseline: dev runs ${NEW_TAG}" same "$(running dev tag)" "${NEW_TAG}"
check "baseline: qa and prod run ${OLD_TAG}" bash -c "[ '$(running qa tag)' = '${OLD_TAG}' ] && [ '$(running prod tag)' = '${OLD_TAG}' ]"
check "baseline: the image of dev is not the image of qa (different digests)" bash -c "[ '$(running dev digest)' != '$(running qa digest)' ]"

step "2. refusals: nothing is created"
fresh_clone "${TMP}/clone"
before="$(branches_left)"
run env -C "${TMP}/clone" bash "${OPENPR}" --from dev --to prod --applications all --base "${BASE}"
check "dev straight to prod: exit 2 and the message says why" rc_and_out 2 "not allowed"
run env -C "${TMP}/clone" bash "${OPENPR}" --from dev --to qa --applications nonexistent-app --base "${BASE}"
check "an unknown application: exit 2 and the message names it" rc_and_out 2 nonexistent-app
run env -C "${TMP}/clone" bash "${OPENPR}" --from dev --to qa --applications all --base no-such-branch
check "a base branch that does not exist: exit 2" rc_and_out 2 "does not exist"
check "no refused run created a branch" same "$(branches_left)" "${before}"

promote() { # FROM TO LABEL: open the PR, check its diff, merge it, wait for ArgoCD in the target cluster only
  local from="$1" to="$2" label="$3" url num files added removed t_merge secs merge_sha labels
  fresh_clone "${TMP}/clone"
  run env -C "${TMP}/clone" PROMOTE_GIT_NAME=promotion-test PROMOTE_GIT_EMAIL=promotion-test@users.noreply.github.com bash "${OPENPR}" --from "${from}" --to "${to}" --applications all --base "${BASE}"
  cp "${OUT}" "${DATA}/raw/open-pr-${label}.log"
  check "${label}: open-pr.sh exits 0 and opens a pull request" rc_and_out 0 "^RESULT opened"
  url="$(sed -n 's/^PR //p' "${OUT}" | head -1)"
  num="${url##*/}"
  check "${label}: the pull request targets ${BASE}, not main" same "$(gh pr view "${num}" --repo "${GITHUB_REPO}" --json baseRefName --jq .baseRefName)" "${BASE}"
  files="$(gh pr view "${num}" --repo "${GITHUB_REPO}" --json files --jq '[.files[].path] | sort | join(",")')"
  check "${label}: the pull request changes exactly the ${to} overlay of ${APP}" same "${files}" "apps/${APP}/overlays/${to}/kustomization.yaml"
  gh pr diff "${num}" --repo "${GITHUB_REPO}" >"${DATA}/prs/pr-${label}.diff"
  added="$(grep -c '^+ ' "${DATA}/prs/pr-${label}.diff")"
  removed="$(grep -c '^- ' "${DATA}/prs/pr-${label}.diff")"
  check "${label}: the diff is one line removed and one added: the newTag of ${APP}" bash -c "[ ${added} = 1 ] && [ ${removed} = 1 ] && grep -q '^-  newTag: ${OLD_TAG}\$' '${DATA}/prs/pr-${label}.diff' && grep -q '^+  newTag: ${NEW_TAG}\$' '${DATA}/prs/pr-${label}.diff'"
  gh pr view "${num}" --repo "${GITHUB_REPO}" --json number,title,baseRefName,headRefName,state,isDraft,labels --jq '{number,title,base:.baseRefName,head:.headRefName,state,draft:.isDraft,labels:[.labels[].name]}' >"${DATA}/prs/pr-${label}.json"
  labels="$(gh pr view "${num}" --repo "${GITHUB_REPO}" --json labels --jq '[.labels[].name] | sort | join(",")')"
  check "${label}: the pull request is labelled promotion and env:${to}" same "${labels}" "env:${to},promotion"
  check "${label}: before the merge the target cluster still runs the old release" same "$(running "${to}" tag)" "${OLD_TAG}"
  gh pr merge "${num}" --repo "${GITHUB_REPO}" --squash --delete-branch --subject "promote(${APP}): ${from} -> ${to} (#${num})" --body "Throw-away promotion test (spec 007) on the branch ${BASE}." >/dev/null
  t_merge="$(date +%s)"
  merge_sha="$(gh pr view "${num}" --repo "${GITHUB_REPO}" --json mergeCommit --jq .mergeCommit.oid)"
  check "${label}: the merge commit is the tip of ${BASE} on GitHub" same "${merge_sha}" "$(git ls-remote "${URL}" "refs/heads/${BASE}" | cut -f1)"
  echo "merged #${num} into ${BASE}; waiting for ArgoCD in ${to}-cluster to notice (its own polling, nothing is nudged; up to ${TIMEOUT}s)"
  secs="timeout"
  if wait_converged "${to}" "${NEW_TAG}" "${merge_sha}" "${t_merge}"; then secs="$(($(date +%s) - t_merge))"; fi
  printf '%s,%s,%s,%s,%s,%s,%s,%s,%s\n' "${label}" "${from}" "${to}" "${num}" "$(tr ',' '\n' <<<"${files}" | wc -l)" "${added}" "${removed}" "${DETECT_AT:-n/a}" "${secs}" >>"${DATA}/sequence.csv"
  check "${label}: the Application of ${to}-cluster compared the merge commit (it noticed the merge, ${DETECT_AT:-n/a}s after it)" bash -c "[ '${DETECT_AT}' != '' ]"
  check "${label}: ArgoCD converged in ${to}-cluster: ${APP} runs ${NEW_TAG}, Synced and Healthy (${secs}s after the merge)" bash -c "[ '${secs}' != timeout ]"
  record "after-${label}"
  check "${label}: the image running in ${to}-cluster is the image of dev (same digest)" same "$(running "${to}" digest)" "$(running dev digest)"
}

step "3. promote dev to qa: a pull request, a merge, ArgoCD converges in qa only"
promote dev qa dev-to-qa
check "dev is unchanged and prod still runs ${OLD_TAG}" bash -c "[ '$(running dev tag)' = '${NEW_TAG}' ] && [ '$(running prod tag)' = '${OLD_TAG}' ]"
check "the other applications of qa did not change (their overlays equal those of dev)" bash -c "git -C '${TMP}/view' fetch -q origin '${BASE}'; for a in app1 php-web-app; do [ \"\$(git -C '${TMP}/view' show origin/${BASE}:apps/\$a/overlays/qa/kustomization.yaml | grep newTag)\" = \"\$(git -C '${TMP}/view' show origin/${BASE}:apps/\$a/overlays/dev/kustomization.yaml | grep newTag)\" ] || exit 1; done"

step "4. promote qa to prod: the same, in prod"
promote qa prod qa-to-prod
check "after both promotions the three overlays carry the same tag" tags_equal
check "after both promotions the three clusters run the same image (same digest)" bash -c "[ '$(running dev digest)' = '$(running qa digest)' ] && [ '$(running qa digest)' = '$(running prod digest)' ]"

step "5. a repeat finds nothing to promote"
before="$(branches_left)"
fresh_clone "${TMP}/clone"
run env -C "${TMP}/clone" bash "${OPENPR}" --from dev --to qa --applications all --base "${BASE}"
check "a second dev to qa: exit 0 and nothing to promote" rc_and_out 0 "nothing to promote"
check "no branch and no pull request was created" same "$(branches_left)" "${before}"

step "6. nothing left behind"
for e in "${ENVS[@]}"; do
  if [ "${KEEP}" = 1 ]; then break; fi
  run bash "${TEARDOWN}" "${e}"
  check "${e}: argocd/teardown.sh exits 0" same "${RC}" 0
done
git -C "${TMP}/view" push -q origin --delete "${BASE}"
check "the throw-away base branch is deleted" same "$(git ls-remote "${URL}" "refs/heads/${BASE}" | wc -l)" 0
check "no promote/* branch is left" same "$(branches_left)" 0
remove_test_labels
check "the labels that the test caused to be created (promotion, env:qa, env:prod) are removed again" no_test_label_left
check "main is still untouched" bash -c "[ \"\$(git ls-remote '${URL}' refs/heads/main | cut -f1)\" = \"\$(git -C '${TMP}/view' rev-parse origin/main)\" ]"
check "the sandbox kubeconfig is byte-identical" same "$(sha256sum "${HOME}/.kube/config" | cut -d' ' -f1)" "${SANDBOX_SHA_BEFORE}"
check "the user's real ~/.kube/config is byte-identical" same "$(real_sha_now)" "${REAL_SHA_BEFORE}"

echo "== promotion test: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
