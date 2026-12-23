#!/usr/bin/env bash
# Evidence of the tests of the experiment runner (spec 013a to 013e, E1 to E3): the catalogue, every case of the runner's tests, the deliberate defects of the runner and of the repository and that each is
# caught, from a clean committed tree. No cluster, no network, no GitHub.
#
#   experiments/tests/evidence.sh --out DIR
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="${2:-}"; shift 2 ;;
    *) echo "usage: $0 --out DIR" >&2; exit 2 ;;
  esac
done
[ -n "${OUT}" ] || { echo "usage: $0 --out DIR" >&2; exit 2; }
if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
mkdir -p "${OUT}"
OUT="$(cd "${OUT}" && pwd)"
python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${OUT}/env-manifest.json"
rm -rf "${OUT}"/{raw,cases.tsv,cases-runner.tsv,defects.tsv,catalogue.md,tables.md,SHA256SUMS,evidence.log,exit-codes.tsv}
rm -f "${OUT}"/screenshots/runner-tests-*.png
mkdir -p "${OUT}/raw"

printf 'suite\texit\n' >"${OUT}/exit-codes.tsv"
run() { # NAME LOGFILE COMMAND...: the exit code is recorded, the log kept
  local name="$1" log="$2" rc=0
  shift 2
  "$@" >"${OUT}/raw/${log}" 2>&1 || rc=$?
  printf '%s\t%s\n' "${name}" "${rc}" >>"${OUT}/exit-codes.tsv"
  echo "${name}: exit ${rc}"
}
run "matrix and document agree" matrix-check.log python3 "${REPO}/experiments/matrix_tables.py" --check
run "runner tests" runner-tests.log python3 "${REPO}/experiments/tests/runner_test.py" --report "${OUT}/cases-runner.tsv"
run "runner self-test" runner-selftest.log python3 "${REPO}/experiments/tests/runner_test.py" --self-test
run "workflow-prs stub test" workflow-prs-test.log python3 "${REPO}/argocd/tests/workflow_prs_test.py"
run "workflow-prs self-test" workflow-prs-selftest.log python3 "${REPO}/argocd/tests/workflow_prs_test.py" --self-test
run "static checks" static-checks.log "${REPO}/argocd/tests/static-checks.sh"
run "static checks self-test" static-selftest.log "${REPO}/argocd/tests/static-checks.sh" --self-test
python3 "${REPO}/experiments/matrix_tables.py" --print >"${OUT}/catalogue.md"
python3 "${HERE}/test_tables.py" "${OUT}"
{ echo "== experiments/tests/evidence.sh: exit codes"; cat "${OUT}/exit-codes.tsv"; echo; echo "== the tests of the runner"; tail -n 4 "${OUT}/raw/runner-tests.log"; echo "== the deliberate defects of the runner"; grep -c "^ok " "${OUT}/raw/runner-selftest.log" | sed 's/$/ defects caught/'; grep "^FAIL" "${OUT}/raw/runner-selftest.log" || echo "none missed"; echo "== the static checks"; tail -n 1 "${OUT}/raw/static-checks.log"; echo "== the static checks, deliberate drifts"; tail -n 3 "${OUT}/raw/static-selftest.log"; } >"${OUT}/evidence.log"
if python3 -c 'import PIL' 2>/dev/null; then
  mkdir -p "${OUT}/screenshots"
  python3 "${REPO}/scripts/evidence/term_shot.py" "${OUT}/evidence.log" "${OUT}/screenshots/runner-tests" --title "experiments/tests/evidence.sh (${REPO##*/})"
fi
# nothing of the host or of the user may be in the evidence (docs/evidence.md): a warning of a test once printed the path of the checkout
if grep -rIlF -e "${HOME}" -e "$(id -un)" -e "$(hostname)" "${OUT}"; then echo "REFUSING: the files above hold the home directory, the user or the host name (docs/evidence.md)" >&2; exit 1; fi
(cd "${OUT}" && find . -type f ! -name SHA256SUMS ! -path './real/*' | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
echo "evidence written to ${OUT}"
