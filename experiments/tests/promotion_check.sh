#!/usr/bin/env bash
# The promotion scenario, checked BEFORE any real run (spec 013e, evidence E3). Needs docker, a throw-away KIND cluster and the registry (the images of app1, app2 and php-web-app are pulled);
# nothing is pushed to GitHub: the copies of the two repositories are made from their last commit, each with a local bare repository as its origin.
#
#   experiments/tests/promotion_check.sh --push-repo DIR [--evidence DIR]
#
# 1. the preparation of the scenario (the qa tag of app2 one release behind dev) is made in each copy by the runner's own code (Work.commit_lag and publish_lag): to main of the push copy, to a
#    base branch of the pull copy; it is one commit of one file and two lines, the overlay renders with the old tag, the old tag and the tag of dev exist in the registry;
# 2. the plan of the promotion script from the prepared state (promote.py --dry-run) is exactly one change in each copy, and the script itself, run for real, gives back the tree before the
#    preparation (the promotion undoes it);
# 3. EVERY step of the workflows that a push of that commit to main starts in each repository (checks of the pipeline, quality gates, static checks of the root application) is run in the prepared
#    copy: the run: commands of the workflow files, without the self-test halves (they mutate copies of the code and do not depend on the overlay) and without the steps that create a cluster
#    or install the pinned tools; the lesson of 013d is that a check that was not run here turned red on the real commit;
# 4. the root application of the pull chart renders for qa although the fixture of its CI values names dev (the root application overrides the environment);
# 5. in a throw-away qa-cluster: the push apply (scripts/cd/apply-env.sh) deploys the prepared state, then scripts/cd/promote-apply.sh, the script the workflow promote-apps runs, promotes dev to qa
#    against the local origin and applies it: one commit of the bot on top of the preparation, the tree before the preparation, app2 on the tag of dev, the other applications not restarted.
#
# Safety (constitution IX): a sandbox HOME with a fake kubeconfig, KUBECONFIG unset, `--kubeconfig` everywhere, a cluster of our own that is removed, the real ~/.kube/config compared by checksum.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"

EVID=""
PUSH=""
while [ $# -gt 0 ]; do
  case "$1" in
    --evidence) [ -n "${2:-}" ] || { echo "usage: --evidence DIR" >&2; exit 2; }; mkdir -p "$2"; EVID="$(cd "$2" && pwd)"; shift 2 ;;
    --push-repo) [ -d "${2:-}" ] || { echo "usage: --push-repo DIR (the checkout of the push repository)" >&2; exit 2; }; PUSH="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "usage: $0 --push-repo DIR [--evidence DIR]" >&2; exit 2 ;;
  esac
done
[ -n "${PUSH}" ] || { echo "usage: $0 --push-repo DIR [--evidence DIR]" >&2; exit 2; }

for r in "${REPO}" "${PUSH}"; do
  if [ -n "${EVID}" ] && [ -n "$(git -C "${r}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files of ${r##*/} are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
done
if [ -n "${EVID}" ]; then
  rm -rf "${EVID}/raw" "${EVID}/screenshots" "${EVID}/promotion.tsv" "${EVID}/promotion.log" "${EVID}/env-manifest.json"
  python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${EVID}/env-manifest.json"
fi

for t in docker kind kubectl kustomize kubeconform helm git python3 curl; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }; done
if ! SAFETY="$(bash "${REPO}/kind/tests/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: kind/tests/static-checks.sh fails, so the cluster scripts could touch ~/.kube/config:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -10 >&2
  exit 2
fi
existing="$(kind get clusters 2>/dev/null)" || existing=""
if grep -qx "qa-cluster" <<<"${existing}"; then echo "ERROR: qa-cluster already exists; this check would delete it. Run kind/teardown-kind.sh qa first." >&2; exit 2; fi
avail="$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)"
if [ "${avail}" -lt 5500 ]; then echo "ERROR: the host is not quiet (MemAvailable ${avail} MiB, 5500 MiB needed)" >&2; exit 2; fi

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/promotion.XXXXXX")"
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
CHECKS=0
FAILED=0
RAW="${TMP}/raw"
mkdir -p "${RAW}"
TABLE="${TMP}/promotion.tsv"
TRANSCRIPT="${TMP}/promotion.log"
printf 'subject\tcheck\tresult\tdetail\n' >"${TABLE}"
say() { echo "$*"; echo "$*" >>"${TRANSCRIPT}"; }

cleanup() {
  local rc=$?
  if [ "${OWNED}" = 1 ]; then
    bash "${REPO}/kind/teardown-kind.sh" qa >"${TMP}/teardown.log" 2>&1 || { echo "WARNING: teardown failed, see ${TMP}/teardown.log" >&2; rc=1; }
  fi
  if [ -n "${EVID}" ]; then
    mkdir -p "${EVID}/raw"
    for f in "${TABLE}" "${TRANSCRIPT}" "${RAW}"/*; do
      sed -i -e "s#${TMP}#<tmp>#g" -e "s#${REPO}#<pull-repo>#g" -e "s#${PUSH}#<push-repo>#g" -e "s#${REAL_HOME}#<home>#g" "${f}" || rc=1
    done
    cp "${TABLE}" "${EVID}/promotion.tsv" || rc=1
    cp "${TRANSCRIPT}" "${EVID}/promotion.log" || rc=1
    if [ "${HAVE_PIL}" = yes ]; then
      HOME="${REAL_HOME}" python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/promotion.log" "${EVID}/screenshots/promotion" --title "experiments/tests/promotion_check.sh (${REPO##*/})" || rc=1
    fi
    cp "${RAW}"/* "${EVID}/raw/" || rc=1
  fi
  if [ "${rc}" -eq 0 ]; then rm -rf "${TMP}"; else echo "logs kept in ${TMP}" >&2; fi
  exit "${rc}"
}
trap cleanup EXIT

check() { # SUBJECT DESCRIPTION DETAIL CMD...
  local subj="$1" desc="$2" detail="$3"
  shift 3
  CHECKS=$((CHECKS + 1))
  if "$@" >/dev/null 2>&1; then
    say "ok   ${subj}: ${desc}"
    printf '%s\t%s\tok\t%s\n' "${subj}" "${desc}" "${detail}" >>"${TABLE}"
  else
    say "FAIL ${subj}: ${desc}"
    printf '%s\t%s\tFAIL\t%s\n' "${subj}" "${desc}" "${detail}" >>"${TABLE}"
    FAILED=$((FAILED + 1))
  fi
}
kc() { echo "${KIND_KUBECONFIG_DIR}/qa-cluster.kubeconfig"; }
k() { kubectl --kubeconfig "$(kc)" "$@"; }
gitc() { git -c user.name=check -c user.email=check@invalid -c commit.gpgsign=false "$@"; }

LAG_APP=app2
LAG_TAG="$(PYTHONPATH="${REPO}/experiments" python3 -c 'from xp import scenarios; print(scenarios.PROMOTION_LAG_TAG)')"
BRANCH="promo-check"
dev_tag() { sed -n 's#^ *newTag: *\(sha-[0-9a-f]*\).*#\1#p' "$1/apps/$2/overlays/dev/kustomization.yaml"; }

say "== promotion check (spec 013e, E3)"
say "-- 1. copies of the last commit of both repositories with a local origin each, and the preparation made by the runner's own code"
mkdir -p "${TMP}/pull-copy" "${TMP}/push-copy"
git -C "${REPO}" archive HEAD | tar -x -C "${TMP}/pull-copy"
git -C "${PUSH}" archive HEAD | tar -x -C "${TMP}/push-copy"
echo "pull $(git -C "${REPO}" rev-parse HEAD)" >"${RAW}/copies.txt"
echo "push $(git -C "${PUSH}" rev-parse HEAD)" >>"${RAW}/copies.txt"
for label in pull push; do
  git init -q --bare -b main "${TMP}/${label}-origin.git"
  git -C "${TMP}/${label}-copy" init -q -b main
  gitc -C "${TMP}/${label}-copy" add -A
  gitc -C "${TMP}/${label}-copy" commit -q -m "the last commit of the repository"
  git -C "${TMP}/${label}-copy" remote add origin "${TMP}/${label}-origin.git"
  git -C "${TMP}/${label}-copy" push -q origin main
done

prepare() { # LABEL BRANCH-OR-EMPTY: the preparation of the scenario in a clone of the origin, by Work.commit_lag and Work.publish_lag; prints one JSON line
  PYTHONPATH="${REPO}/experiments" python3 - "${TMP}/$1-origin.git" "${TMP}/$1-work" "$2" <<'PY'
import json
import sys

from xp import core, gitops, scenarios

origin, clone, branch = sys.argv[1], sys.argv[2], sys.argv[3] or None
work = gitops.Work(core.Sh(), origin, clone)
work.clone()
base, base_tree = work.head(), work.tree_of("main")
prep = work.commit_lag(scenarios.PROMOTION_LAG_APP, "qa", scenarios.PROMOTION_LAG_TAG, scenarios.LAG_MESSAGE, branch)
files, lines = work.numstat(prep)
changed = work.changed_files(prep)
work.publish_lag(branch)
print(json.dumps({"base": base, "base_tree": base_tree, "prep": prep, "files": files, "lines": lines, "changed": changed, "branch": branch}))
PY
}
prepare push "" >"${RAW}/prepare-push.json"
prepare pull "${BRANCH}" >"${RAW}/prepare-pull.json"
for label in pull push; do
  ln -s "${REPO}/.tools" "${TMP}/${label}-work/.tools"
  printf '/.tools\n' >>"${TMP}/${label}-work/.git/info/exclude"
done
git -C "${TMP}/pull-work" checkout -q "${BRANCH}"
field() { python3 -c 'import json, sys; v = json.load(open(sys.argv[1]))[sys.argv[2]]; print(" ".join(v) if isinstance(v, list) else v)' "$1" "$2"; }
OVERLAY="apps/${LAG_APP}/overlays/qa/kustomization.yaml"
for label in push pull; do
  w="${TMP}/${label}-work"
  j="${RAW}/prepare-${label}.json"
  check "${label}" "the preparation is one commit of one file (${OVERLAY}) and two lines, by the runner" "$(field "${j}" files) file, $(field "${j}" lines) lines: $(field "${j}" changed)" \
    test "$(field "${j}" files)" = 1 -a "$(field "${j}" lines)" = 2 -a "$(field "${j}" changed)" = "${OVERLAY}" -a "$(git -C "${w}" log -1 --format=%an)" = experiment-runner
  check "${label}" "the commit message neither skips CI nor imitates the commit of the build pipeline's bot" "$(git -C "${w}" log -1 --format=%s)" \
    bash -c '! git -C "$1" log -1 --format=%B | grep -Eiq "skip[ -]?ci|ci[ -]?skip|update dev image tags"' _ "${w}"
  check "${label}" "the published state of the origin names ${LAG_TAG} for ${LAG_APP} in qa and the tag of dev in dev" "qa ${LAG_TAG}, dev $(dev_tag "${w}" "${LAG_APP}")" \
    bash -c 'grep -q "newTag: *$2" "$1/apps/$3/overlays/qa/kustomization.yaml" && grep -q "newTag: *$4" "$1/apps/$3/overlays/dev/kustomization.yaml"' _ "${w}" "${LAG_TAG}" "${LAG_APP}" "$(dev_tag "${w}" "${LAG_APP}")"
  kustomize build "${w}/apps/${LAG_APP}/overlays/qa" >"${RAW}/render-${label}-qa.yaml"
  check "${label}" "the qa overlay of ${LAG_APP} renders with kustomize and runs ghcr.io/triplom/${LAG_APP}:${LAG_TAG}" "kustomize build" grep -q "image: ghcr.io/triplom/${LAG_APP}:${LAG_TAG}$" "${RAW}/render-${label}-qa.yaml"
done
for tag in "${LAG_TAG}" "$(dev_tag "${TMP}/push-work" "${LAG_APP}")"; do
  rc=0
  bash "${REPO}/scripts/images/registry-exists.sh" "${LAG_APP}" "${tag}" >"${RAW}/registry-${tag}.txt" 2>&1 || rc=$?
  check registry "the image ${LAG_APP}:${tag} exists in the registry (the cluster can pull it)" "exit ${rc}" test "${rc}" = 0
done

say "-- 2. the plan of the promotion from the prepared state, and the promotion itself: the tree before the preparation"
for label in push pull; do
  w="${TMP}/${label}-work"
  j="${RAW}/prepare-${label}.json"
  rc=0
  (cd "${w}" && python3 scripts/promote/promote.py --from dev --to qa --all --dry-run) >"${RAW}/plan-${label}.txt" 2>"${RAW}/plan-${label}.err" || rc=$?
  check "${label}" "promote.py --dry-run plans exactly one change: ${LAG_APP} ${LAG_TAG} -> the tag of dev" "$(grep -c '^CHANGE' "${RAW}/plan-${label}.txt") CHANGE lines, exit ${rc}" \
    test "${rc}" = 0 -a "$(grep -c '^CHANGE' "${RAW}/plan-${label}.txt")" = 1 -a "$(sed -n 's/^CHANGE \([^ ]*\) [^ ]* \([^ ]*\) -> \(.*\)$/\1 \2 \3/p' "${RAW}/plan-${label}.txt")" = "${LAG_APP} ${LAG_TAG} $(dev_tag "${w}" "${LAG_APP}")"
  (cd "${w}" && python3 scripts/promote/promote.py --from dev --to qa --all) >"${RAW}/promote-${label}.txt" 2>&1
  check "${label}" "promote.py run for real changes only ${OVERLAY} and the files are those of the commit before the preparation" "git diff against $(field "${j}" base | cut -c1-7)" \
    bash -c 'cd "$1" && [ "$(git diff --name-only | tr "\n" " ")" = "$2 " ] && git diff --quiet "$3" -- . ' _ "${w}" "${OVERLAY}" "$(field "${j}" base)"
  git -C "${w}" checkout -q -- .
done

say "-- 3. every step of the workflows that the push of the preparation to main starts, run in the prepared copy (the self-test halves and the steps that need a cluster are left out)"
python3 - "${TMP}" <<'PY'
import os
import re
import sys

import yaml

tmp = sys.argv[1]
WANTED = {"push": (("cd-checks.yaml", "cd-checks"), ("quality-gates.yaml", "gates")),
          "pull": (("promotion-checks.yaml", "promotion-checks"), ("quality-gates.yaml", "gates"), ("argocd-root.yaml", "argocd-root"))}
SKIP_STEP = re.compile(r"install-tools\.sh|GITHUB_PATH")
SKIP_LINE = re.compile(r"--self-test|acceptance\.sh|argocd/tests/root\.sh")
for label, jobs in WANTED.items():
    out = []
    for workflow, job in jobs:
        with open(os.path.join(tmp, f"{label}-work", ".github", "workflows", workflow)) as f:
            data = yaml.safe_load(f)
        for step in data["jobs"][job]["steps"]:
            run = step.get("run")
            if not run or SKIP_STEP.search(run):
                continue
            lines = [line for line in run.strip().splitlines() if not SKIP_LINE.search(line)]
            if not [x for x in lines if x.strip() and not x.strip().startswith("#")]:
                continue
            out.append((f"{workflow}: {step.get('name', 'step')}", "\n".join(lines)))
    for i, (name, script) in enumerate(out):
        with open(os.path.join(tmp, f"{label}-steps-{i:02d}.sh"), "w") as f:
            f.write(f"# {name}\nset -euo pipefail\n{script}\n")
    print(f"{label}: {len(out)} steps")
PY
for label in push pull; do
  w="${TMP}/${label}-work"
  for s in "${TMP}/${label}-steps-"*.sh; do
    name="$(sed -n '1s/^# //p' "${s}")"
    rc=0
    (cd "${w}" && timeout 1800 bash "${s}") >"${RAW}/ci-${label}-$(basename "${s}" .sh).log" 2>&1 || rc=$?
    check "ci-${label}" "${name}" "exit ${rc}" test "${rc}" = 0
    if [ "${rc}" != 0 ]; then say "     $(tail -n 3 "${RAW}/ci-${label}-$(basename "${s}" .sh).log" | tr '\n' ' ' | cut -c1-300)"; fi
  done
done

say "-- 4. the root application of the pull chart for qa: its CI fixture names dev, the root application overrides it"
helm template root-check "${TMP}/pull-work/root-app" -f "${TMP}/pull-work/root-app/ci/order-values.yaml" --set-string environment=qa --set-string targetRevision="${BRANCH}" >"${RAW}/root-render-qa.yaml" 2>"${RAW}/root-render-qa.err"
check root "the fixture of the CI values says environment: dev" "root-app/ci/order-values.yaml" grep -q '^environment: dev$' "${TMP}/pull-work/root-app/ci/order-values.yaml"
check root "rendered with environment=qa every child application is a -qa application, follows the base branch of the run and reads apps/<app>/overlays/qa" \
  "$(grep -c '^kind: Application$' "${RAW}/root-render-qa.yaml") Applications" \
  bash -c 'f="$1"; [ "$(grep -c "^  name: .*-dev$" "$f")" = 0 ] && [ "$(grep -c "^  name: \(app1\|app2\|php-web-app\)-qa$" "$f")" = 3 ] && [ "$(grep -c "path: apps/.*/overlays/qa$" "$f")" = 3 ] && [ "$(grep -c "targetRevision: $2$" "$f")" -ge 3 ]' _ "${RAW}/root-render-qa.yaml" "${BRANCH}"

say "-- 5. a throw-away qa-cluster: the push apply of the prepared state, then the promotion script of the workflow against the local origin"
OWNED=1
if bash "${REPO}/kind/setup-kind.sh" qa >"${TMP}/setup.log" 2>&1; then say "ok   cluster created"; else say "FAIL cluster created"; tail -20 "${TMP}/setup.log"; exit 1; fi
bash "${REPO}/scripts/platform/gateway-api-crds.sh" --apply "$(kc)" >"${RAW}/gateway-api.log" 2>&1
k apply -f "${PUSH}/scripts/cd/tests/fixtures/servicemonitor-crd.yaml" >"${RAW}/servicemonitor-crd.log" 2>&1
check cluster "the Gateway API CRDs and the stub of the ServiceMonitor CRD are installed" "HTTPRoute, ServiceMonitor" k get crd httproutes.gateway.networking.k8s.io servicemonitors.monitoring.coreos.com
PW="${TMP}/push-work"
rc=0
(cd "${PW}" && bash scripts/cd/apply-env.sh --env qa --all --kubeconfig "$(kc)" --rollout-timeout 240 --verify-registry) >"${RAW}/apply-baseline.log" 2>&1 || rc=$?
check push-apply "scripts/cd/apply-env.sh --env qa --all applies the prepared state: the guards, the dry runs, the apply and the rollout wait pass" "exit ${rc}" test "${rc}" = 0
tag_of() { k -n "$1-qa" get deployment "$1" -o jsonpath='{.spec.template.spec.containers[0].image}' | sed 's/.*://'; }
uids() { k -n "$1-qa" get pods -o jsonpath='{range .items[*]}{.metadata.uid}{"\n"}{end}' | sort | paste -sd, -; }
check push-apply "${LAG_APP} runs ${LAG_TAG} in qa: the baseline of the scenario is the prepared state" "$(tag_of "${LAG_APP}")" test "$(tag_of "${LAG_APP}")" = "${LAG_TAG}"
for a in app1 php-web-app; do uids "${a}" >"${RAW}/uids-before-${a}.txt"; done
uids "${LAG_APP}" >"${RAW}/uids-before-${LAG_APP}.txt"
DEV_TAG="$(dev_tag "${PW}" "${LAG_APP}")"
PREP="$(field "${RAW}/prepare-push.json" prep)"
rc=0
(cd "${PW}" && bash scripts/cd/promote-apply.sh --from dev --to qa --applications all --kubeconfig "$(kc)" --rollout-timeout 300 --verify-registry) >"${RAW}/promote-apply.log" 2>&1 || rc=$?
check push-promote "scripts/cd/promote-apply.sh --from dev --to qa --applications all (the command of the workflow promote-apps) exits 0" "exit ${rc}" test "${rc}" = 0
git -C "${TMP}/push-origin.git" log --format='%H|%an|%s' "${PREP}..main" >"${RAW}/promotion-commits.txt"
check push-promote "origin main is exactly one commit above the preparation, made by github-actions[bot]" "$(cut -d'|' -f2 "${RAW}/promotion-commits.txt" | tr '\n' ' ')" \
  test "$(wc -l <"${RAW}/promotion-commits.txt")" = 1 -a "$(cut -d'|' -f2 "${RAW}/promotion-commits.txt")" = "github-actions[bot]"
check push-promote "the promotion commit changes ${OVERLAY} only, two lines" "$(git -C "${TMP}/push-origin.git" show --numstat --format= main | tr '\t\n' '  ')" \
  test "$(git -C "${TMP}/push-origin.git" show --name-only --format= main)" = "${OVERLAY}" -a "$(git -C "${TMP}/push-origin.git" show --numstat --format= main | awk '{print $1 + $2}')" = 2
check push-promote "the tree of origin main is the tree before the preparation: the promotion undid it" "$(field "${RAW}/prepare-push.json" base_tree | cut -c1-7)" \
  test "$(git -C "${TMP}/push-origin.git" rev-parse 'main^{tree}')" = "$(field "${RAW}/prepare-push.json" base_tree)"
check push-promote "${LAG_APP} runs the tag of dev (${DEV_TAG}) in qa" "$(tag_of "${LAG_APP}")" test "$(tag_of "${LAG_APP}")" = "${DEV_TAG}"
for a in app1 php-web-app; do
  check push-promote "${a} was not restarted (the same pods)" "$(uids "${a}" | cut -c1-20)" test "$(uids "${a}")" = "$(cat "${RAW}/uids-before-${a}.txt")"
done
check push-promote "${LAG_APP} was restarted by the promotion: its pods are new" "rollout" test "$(uids "${LAG_APP}")" != "$(cat "${RAW}/uids-before-${LAG_APP}.txt")"
k get pods -A --no-headers | awk '$1 ~ /-qa$/' >"${RAW}/pods.txt"
notready="$(awk '{split($3, r, "/"); if ($4 != "Running" || r[1] != r[2]) print $1 "/" $2}' "${RAW}/pods.txt")"
check push-promote "every pod of the applications is Running with all its containers ready" "$(wc -l <"${RAW}/pods.txt") pods, ${notready:-none} not ready" test -z "${notready}"
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' qa-cluster-control-plane qa-cluster-worker qa-cluster-worker2 >"${RAW}/docker-stats.txt" 2>&1
free -m >"${RAW}/free-m.txt"

say "-- 6. tear down and check the user's kubeconfig"
bash "${REPO}/kind/teardown-kind.sh" qa >"${TMP}/teardown.log" 2>&1 && OWNED=0
check cleanup "the cluster is deleted" "qa-cluster" test "${OWNED}" = 0
check cleanup "the real ~/.kube/config is byte-identical" "sha256" test "${REAL_SHA_BEFORE}" = "$(
  if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi
)"

say "== promotion check: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
