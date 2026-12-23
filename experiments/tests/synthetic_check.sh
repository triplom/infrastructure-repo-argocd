#!/usr/bin/env bash
# The synthetic applications of the scale scenarios, checked BEFORE any real run (spec 013d, evidence E3). Needs docker, a throw-away KIND cluster and the registry (the image of app1 is pulled);
# nothing is pushed to GitHub: the copies of the two repositories are made from their last commit, with a local bare repository as the origin of the push copy.
#
#   experiments/tests/synthetic_check.sh --push-repo DIR [--evidence DIR]
#
# 1. the ten applications of the largest scale (the three real ones and synth-01 to synth-07) are generated into a copy of the pull repository (and the entries of the list `apps:` of
#    root-app/values.yaml) and into a copy of the push repository, by the generator of the runner (experiments/xp/synthetic.py);
# 2. the generated files are equal in the two copies, the image tag masked; every overlay renders; the quality gates (kustomize, kubeconform, yamllint, helm), the static checks of the pull copy and
#    the static checks of the push copy pass on the copy, like the checks of `main` after the stimulus commit;
# 3. in a throw-away dev-cluster (spec 002 scripts, Gateway API CRDs and the stub of the ServiceMonitor CRD): the push apply (scripts/cd/apply-env.sh, with its guards, its dry runs and its rollout
#    wait) deploys ONE synthetic application to Ready with the baseline image, then all ten; the server dry run of the ten manifests of the PULL copy is accepted too.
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
  rm -rf "${EVID}/raw" "${EVID}/screenshots" "${EVID}/synthetic.tsv" "${EVID}/synthetic.log" "${EVID}/env-manifest.json"
  python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${EVID}/env-manifest.json"
fi

for t in docker kind kubectl kustomize kubeconform helm git python3 curl; do command -v "${t}" >/dev/null || { echo "ERROR: ${t} not found (scripts/ci/install-tools.sh all)" >&2; exit 2; }; done
if ! SAFETY="$(bash "${REPO}/kind/tests/static-checks.sh" 2>&1)"; then
  echo "REFUSING to run: kind/tests/static-checks.sh fails, so the cluster scripts could touch ~/.kube/config:" >&2
  grep '^FAIL' <<<"${SAFETY}" | head -10 >&2
  exit 2
fi
existing="$(kind get clusters 2>/dev/null)" || existing=""
if grep -qx "dev-cluster" <<<"${existing}"; then echo "ERROR: dev-cluster already exists; this check would delete it. Run kind/teardown-kind.sh first." >&2; exit 2; fi
avail="$(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)"
if [ "${avail}" -lt 5500 ]; then echo "ERROR: the host is not quiet (MemAvailable ${avail} MiB, 5500 MiB needed)" >&2; exit 2; fi

mkdir -p "${REPO}/.tools"
TMP="$(mktemp -d "${REPO}/.tools/synthetic.XXXXXX")"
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
TABLE="${TMP}/synthetic.tsv"
TRANSCRIPT="${TMP}/synthetic.log"
printf 'subject\tcheck\tresult\tdetail\n' >"${TABLE}"
say() { echo "$*"; echo "$*" >>"${TRANSCRIPT}"; }

cleanup() {
  local rc=$?
  if [ "${OWNED}" = 1 ]; then
    bash "${REPO}/kind/teardown-kind.sh" dev >"${TMP}/teardown.log" 2>&1 || { echo "WARNING: teardown failed, see ${TMP}/teardown.log" >&2; rc=1; }
  fi
  if [ -n "${EVID}" ]; then
    mkdir -p "${EVID}/raw"
    for f in "${TABLE}" "${TRANSCRIPT}" "${RAW}"/*; do
      sed -i -e "s#${TMP}#<tmp>#g" -e "s#${REPO}#<pull-repo>#g" -e "s#${PUSH}#<push-repo>#g" -e "s#${REAL_HOME}#<home>#g" "${f}" || rc=1
    done
    cp "${TABLE}" "${EVID}/synthetic.tsv" || rc=1
    cp "${TRANSCRIPT}" "${EVID}/synthetic.log" || rc=1
    if [ "${HAVE_PIL}" = yes ]; then
      HOME="${REAL_HOME}" python3 "${REPO}/scripts/evidence/term_shot.py" "${EVID}/synthetic.log" "${EVID}/screenshots/synthetic" --title "experiments/tests/synthetic_check.sh (${REPO##*/})" || rc=1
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
kc() { echo "${KIND_KUBECONFIG_DIR}/dev-cluster.kubeconfig"; }
k() { kubectl --kubeconfig "$(kc)" "$@"; }

APPS_REAL=(app1 app2 php-web-app)
SYNTH=(synth-01 synth-02 synth-03 synth-04 synth-05 synth-06 synth-07)
ALL=("${APPS_REAL[@]}" "${SYNTH[@]}")

say "== synthetic applications check (spec 013d, E3)"
say "-- 1. copies of the last commit of both repositories, and the ten applications of scale-10 generated into them"
PULL_COPY="${TMP}/pull"
PUSH_COPY="${TMP}/push"
ORIGIN="${TMP}/push-origin.git"
mkdir -p "${PULL_COPY}" "${PUSH_COPY}"
git -C "${REPO}" archive HEAD | tar -x -C "${PULL_COPY}"
git -C "${PUSH}" archive HEAD | tar -x -C "${PUSH_COPY}"
ln -s "${REPO}/.tools" "${PULL_COPY}/.tools"
ln -s "${PUSH}/.tools" "${PUSH_COPY}/.tools"
git init -q --bare -b main "${ORIGIN}"
for c in "${PULL_COPY}" "${PUSH_COPY}"; do
  git -C "${c}" init -q -b main
  printf '/.tools\n' >>"${c}/.git/info/exclude"
  git -C "${c}" add -A
  git -C "${c}" -c user.name=check -c user.email=check@invalid commit -q -m "the last commit of the repository"
done
git -C "${PUSH_COPY}" remote add origin "${ORIGIN}"
git -C "${PUSH_COPY}" push -q origin main
echo "pull $(git -C "${REPO}" rev-parse HEAD)" >"${RAW}/copies.txt"
echo "push $(git -C "${PUSH}" rev-parse HEAD)" >>"${RAW}/copies.txt"

generate() { # COPY WITH_LIST LABEL: write the seven synthetic applications into COPY (and, with WITH_LIST=yes, their entries into root-app/values.yaml)
  PYTHONPATH="${REPO}/experiments" python3 - "$1" "$2" "$3" <<'PY'
import os
import sys
from xp import synthetic

copy, with_list, label = sys.argv[1:4]
source = synthetic.source_files(os.path.join(copy, "apps", "app1"))
names = synthetic.names(7)
files = {}
for name in names:
    files.update(synthetic.generate(source, name))
for rel, text in files.items():
    assert synthetic.is_synthetic_path(rel), rel
    target = os.path.join(copy, rel)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with open(target, "w") as f:
        f.write(text)
if with_list == "yes":
    path = os.path.join(copy, synthetic.APPS_LIST)
    with open(path) as f:
        text = f.read()
    with open(path, "w") as f:
        f.write(synthetic.add_apps(text, names))
print(f"{len(files)} files of {len(names)} applications written into the {label} copy")
PY
}
generate "${PULL_COPY}" yes pull >"${RAW}/generate-pull.txt"
generate "${PUSH_COPY}" no push >"${RAW}/generate-push.txt"
say "$(cat "${RAW}/generate-pull.txt")"
say "$(cat "${RAW}/generate-push.txt")"
for c in "${PULL_COPY}" "${PUSH_COPY}"; do
  git -C "${c}" add -A
  git -C "${c}" -c user.name=check -c user.email=check@invalid commit -q -m "test(013d): synthetic applications"
done
git -C "${PUSH_COPY}" push -q origin main
files_pull="$(git -C "${PULL_COPY}" show --name-only --format= HEAD | wc -l)"
files_push="$(git -C "${PUSH_COPY}" show --name-only --format= HEAD | wc -l)"
check stimulus "the stimulus commit of pull is 57 files (the 56 of the seven applications and the list of the root chart); that of push is the 56 files" "pull ${files_pull}, push ${files_push}" test "${files_pull}" = 57 -a "${files_push}" = 56
git -C "${PULL_COPY}" show --name-only --format= HEAD | grep -v '^apps/synth-' >"${RAW}/pull-stimulus-other-paths.txt" || echo none >"${RAW}/pull-stimulus-other-paths.txt"
check stimulus "the only path of the pull stimulus that is not a synthetic application is root-app/values.yaml" "$(cat "${RAW}/pull-stimulus-other-paths.txt")" test "$(cat "${RAW}/pull-stimulus-other-paths.txt")" = root-app/values.yaml
git -C "${PULL_COPY}" diff HEAD~1 HEAD -- root-app/values.yaml >"${RAW}/pull-values.diff"
check stimulus "the edit of root-app/values.yaml is seven added lines and nothing else" "$(grep -c '^[+-][^+-]' "${RAW}/pull-values.diff") changed lines" test "$(grep -c '^+  - name: synth-' "${RAW}/pull-values.diff")" = 7 -a "$(grep -c '^[+-][^+-]' "${RAW}/pull-values.diff")" = 7

say "-- 2. equal in both copies, rendered, and through the gates and the static checks of both repositories"
equal=1
for a in "${SYNTH[@]}"; do
  diff -r -I '^ *newTag:' "${PULL_COPY}/apps/${a}" "${PUSH_COPY}/apps/${a}" >>"${RAW}/pull-push-diff.txt" 2>&1 || equal=0
done
check parity "the seven synthetic applications are the same files in both copies (the image tag masked, as scripts/parity-files.txt masks it)" "diff -r -I newTag" test "${equal}" = 1
printf 'application\tobjects\tnamespaces\timages\n' >"${RAW}/rendered.tsv"
rendered_ok=1
for copy in "${PULL_COPY}" "${PUSH_COPY}"; do
  label="${copy##*/}"
  for a in "${ALL[@]}"; do
    if ! kustomize build "${copy}/apps/${a}/overlays/dev" >"${TMP}/${label}-${a}.yaml" 2>"${TMP}/${label}-${a}.err"; then rendered_ok=0; continue; fi
    printf '%s/%s\t%s\t%s\t%s\n' "${label}" "${a}" "$(grep -c '^kind:' "${TMP}/${label}-${a}.yaml")" "$(awk '/^  namespace:/ {print $2}' "${TMP}/${label}-${a}.yaml" | sort -u | tr '\n' ' ')" \
      "$(awk '/^[ -]+image:/ {print $NF}' "${TMP}/${label}-${a}.yaml" | sort -u | tr '\n' ' ')" >>"${RAW}/rendered.tsv"
  done
done
check render "the dev overlay of each of the ten applications renders with kustomize in both copies" "$(($(wc -l <"${RAW}/rendered.tsv") - 1)) renders" test "${rendered_ok}" = 1 -a "$(($(wc -l <"${RAW}/rendered.tsv") - 1))" = 20
bad_ns="$(awk -F'\t' 'NR > 1 && $1 ~ /synth-/ {split($1, p, "/"); if ($3 != p[2] "-dev ") print $1 ": " $3}' "${RAW}/rendered.tsv")"
check render "every object of a synthetic application is in the namespace <name>-dev" "${bad_ns:-none wrong}" test -z "${bad_ns}"
bad_img="$(awk -F'\t' 'NR > 1 && $1 ~ /synth-/ && $4 !~ /^ghcr.io\/triplom\/app1:sha-[0-9a-f]{7} $/ {print $1 ": " $4}' "${RAW}/rendered.tsv")"
check render "a synthetic application runs the image of app1 at an immutable tag (ghcr.io/triplom/app1:sha-<7 hex>)" "${bad_img:-none wrong}" test -z "${bad_img}"
foreign=""
for a in "${SYNTH[@]}"; do
  for copy in "${PULL_COPY}" "${PUSH_COPY}"; do
    for found in $(grep -o 'synth-[0-9][0-9]' "${TMP}/${copy##*/}-${a}.yaml" | sort -u); do
      if [ "${found}" != "${a}" ]; then foreign="${foreign} ${copy##*/}/${a}:${found}"; fi
    done
  done
done
check render "no rendering of a synthetic application names another one (names, namespaces, labels and host names are the copy's own)" "${foreign:-none foreign}" test -z "${foreign}"
hosts="$(for a in "${SYNTH[@]}"; do grep -h 'gitops.local' "${TMP}/pull-${a}.yaml"; done | sort | uniq -d)"
check render "no host name is shared by two synthetic applications" "${hosts:-none shared}" test -z "${hosts}"

for copy in "${PULL_COPY}" "${PUSH_COPY}"; do
  label="${copy##*/}"
  rc=0
  (cd "${copy}" && python3 "${REPO}/scripts/ci/quality_gates.py" --root "${copy}" --gate kustomize --gate kubeconform --gate yamllint --gate helm --report "${TMP}/gates-${label}.json") >"${RAW}/gates-${label}.log" 2>&1 || rc=$?
  check gates "the gates kustomize, kubeconform, yamllint and helm pass on the ${label} copy with the ten applications (the ratchet of the repository)" "exit ${rc}" test "${rc}" = 0
done
rc=0
(cd "${PULL_COPY}" && bash argocd/tests/static-checks.sh) >"${RAW}/static-checks-pull.log" 2>&1 || rc=$?
# the root chart renders a child for every environment, and a synthetic application has a dev overlay only (it is never in qa or prod): the one failure the pull checks are expected to report
python3 - "${RAW}/static-checks-pull.log" >"${RAW}/static-checks-pull-failures.txt" <<'PY'
import re
import sys

expected, other = 0, []
for line in open(sys.argv[1]):
    if not line.startswith("FAIL"):
        continue
    for part in re.sub(r"^FAIL (?:dev|qa|prod): ", "", line.strip()).split("; "):
        if re.match(r"^synth-\d\d-(?:qa|prod): ", part):
            expected += 1
        else:
            other.append(part[:160])
print(f"expected {expected}")
print(f"other {len(other)}")
for o in other:
    print(o)
PY
check static "the static checks of the pull copy report no failure of the dev environment or of a real application, only that the synthetic applications have no qa and prod overlay (why the stimulus of pull never goes to main)" "$(head -n 2 "${RAW}/static-checks-pull-failures.txt" | tr '\n' ' ')" test "$(sed -n 2p "${RAW}/static-checks-pull-failures.txt")" = "other 0" -a "${rc}" != 0
rc=0
(cd "${PUSH_COPY}" && bash scripts/cd/tests/static-checks.sh) >"${RAW}/static-checks-push.log" 2>&1 || rc=$?
check static "the static checks of the push copy pass with ten applications" "exit ${rc}" test "${rc}" = 0
rc=0
helm template root-check "${PULL_COPY}/root-app" -f "${PULL_COPY}/root-app/ci/order-values.yaml" >"${RAW}/root-render.yaml" 2>"${RAW}/root-render.err" || rc=$?
children="$(grep -c '^kind: Application$' "${RAW}/root-render.yaml")"
named="$(for a in "${ALL[@]}"; do grep -c "^  name: ${a}-dev$" "${RAW}/root-render.yaml"; done | awk '{s += $1} END {print s}')"
check root "the root chart renders with the list of ten applications: every application has its child ${ALL[0]}-dev ... ${ALL[9]}-dev (the platform and monitoring fixtures come with them)" "exit ${rc}, ${children} Applications, ${named} of the ten named" test "${rc}" = 0 -a "${named}" = 10

say "-- 3. a throw-away dev-cluster: the push apply of one synthetic application, then of all ten"
OWNED=1
if bash "${REPO}/kind/setup-kind.sh" dev >"${TMP}/setup.log" 2>&1; then say "ok   cluster created"; else say "FAIL cluster created"; tail -20 "${TMP}/setup.log"; exit 1; fi
bash "${REPO}/scripts/platform/gateway-api-crds.sh" --apply "$(kc)" >"${RAW}/gateway-api.log" 2>&1
k apply -f "${REPO}/root-app/ci/fixtures/monitoring/servicemonitor-crd.yaml" >"${RAW}/servicemonitor-crd.log" 2>&1
check cluster "the Gateway API CRDs and the stub of the ServiceMonitor CRD are installed (the objects of the applications are known to the API server)" "HTTPRoute, ServiceMonitor" k get crd httproutes.gateway.networking.k8s.io servicemonitors.monitoring.coreos.com
rc=0
(cd "${PUSH_COPY}" && bash scripts/cd/apply-env.sh --env dev --app synth-01 --kubeconfig "$(kc)" --rollout-timeout 240) >"${RAW}/apply-one.log" 2>&1 || rc=$?
check push-apply "scripts/cd/apply-env.sh --env dev --app synth-01: the guards, the dry runs, the apply and the rollout wait pass" "exit ${rc}" test "${rc}" = 0
image="$(k -n synth-01-dev get deployment synth-01 -o jsonpath='{.spec.template.spec.containers[0].image} available={.status.availableReplicas}')"
echo "${image}" >"${RAW}/synth-01-deployment.txt"
check push-apply "synth-01 runs the image of app1 with an available replica" "${image}" test "${image}" = "$(sed -n 's#^ *newTag: \(sha-[0-9a-f]*\)#ghcr.io/triplom/app1:\1 available=1#p' "${PUSH_COPY}/apps/synth-01/overlays/dev/kustomization.yaml" | head -n 1)"
rc=0
(cd "${PUSH_COPY}" && bash scripts/cd/apply-env.sh --env dev --all --kubeconfig "$(kc)" --rollout-timeout 300) >"${RAW}/apply-all.log" 2>&1 || rc=$?
check push-apply "scripts/cd/apply-env.sh --env dev --all deploys the ten applications (exit 0)" "exit ${rc}" test "${rc}" = 0
k get deployments -A -o jsonpath='{range .items[*]}{.metadata.namespace}{"\t"}{.metadata.name}{"\t"}{.status.availableReplicas}{"\t"}{.spec.replicas}{"\n"}{end}' | awk -F'\t' '$1 ~ /-dev$/' | sort >"${RAW}/deployments.tsv"
wanted="$(cat "${TMP}"/push-*.yaml | grep -c '^kind: Deployment$')"
check push-apply "every Deployment that the ten overlays render exists in its namespace <app>-dev and has all its replicas available (php-web-app has two Deployments: eleven for ten applications)" "$(wc -l <"${RAW}/deployments.tsv") of ${wanted} Deployments" test "$(wc -l <"${RAW}/deployments.tsv")" = "${wanted}" -a "$(awk -F'\t' '$3 == $4' "${RAW}/deployments.tsv" | wc -l)" = "${wanted}"
k get pods -A --no-headers | awk '$1 ~ /-dev$/' >"${RAW}/pods.txt"
notready="$(awk '{split($3, r, "/"); if ($4 != "Running" || r[1] != r[2]) print $1 "/" $2}' "${RAW}/pods.txt")"
check push-apply "every pod of the ten applications is Running with all its containers ready" "$(wc -l <"${RAW}/pods.txt") pods, ${notready:-none} not ready" test -z "${notready}"
rc=0
for a in "${ALL[@]}"; do
  k apply -n "${a}-dev" --server-side --dry-run=server --field-manager=check-dry-run --force-conflicts -f "${TMP}/pull-${a}.yaml" >>"${RAW}/pull-server-dry-run.log" 2>&1 || rc=$?
done
check pull-render "the server dry run of the rendering of the ten applications of the PULL copy is accepted" "exit ${rc}" test "${rc}" = 0
k top nodes >"${RAW}/top-nodes.txt" 2>&1 || echo "metrics are not installed in the throw-away cluster" >"${RAW}/top-nodes.txt"
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' dev-cluster-control-plane dev-cluster-worker dev-cluster-worker2 >"${RAW}/docker-stats.txt" 2>&1
free -m >"${RAW}/free-m.txt"

say "-- 4. tear down and check the user's kubeconfig"
bash "${REPO}/kind/teardown-kind.sh" dev >"${TMP}/teardown.log" 2>&1 && OWNED=0
check cleanup "the cluster is deleted" "dev-cluster" test "${OWNED}" = 0
check cleanup "the real ~/.kube/config is byte-identical" "sha256" test "${REAL_SHA_BEFORE}" = "$(
  if [ -f "${REAL_KUBECONFIG}" ]; then sha256sum "${REAL_KUBECONFIG}" | cut -d' ' -f1; else echo absent; fi
)"

say "== synthetic applications check: ${CHECKS} checks, ${FAILED} failed"
[ "${FAILED}" -eq 0 ]
