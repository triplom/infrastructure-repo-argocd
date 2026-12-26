#!/usr/bin/env bash
# Evidence of the tests of the experiment runner (spec 013a to 013f, E1 to E3; of 013f also E5 and E7) and of the analysis (spec 011, E1): the catalogue, every case of the runner's tests, the deliberate defects of the runner and of the
# repository and that each is caught, the matrix and the defects register against what they are made from, and parity in both directions; from a clean committed tree. No cluster, no network, no
# GitHub. The push repository must be next to this checkout (or named by PUSH_REPO).
#
#   experiments/tests/evidence.sh --out DIR
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
PUSH="${PUSH_REPO:-${REPO}/../../push-based/infrastructure-repo}"
[ -f "${PUSH}/scripts/parity-check.sh" ] || { echo "REFUSING: no push repository at ${PUSH} (set PUSH_REPO)" >&2; exit 2; }
PUSH="$(cd "${PUSH}" && pwd)"
export PUSH_REPO="${PUSH}" PYTHONDONTWRITEBYTECODE=1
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
python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${OUT}/env-manifest.json" --other "${PUSH}"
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
run "final pass tests" final-pass-test.log python3 "${REPO}/experiments/tests/final_pass_test.py"
run "final pass self-test" final-pass-selftest.log python3 "${REPO}/experiments/tests/final_pass_test.py" --self-test
run "analysis tests" analysis-test.log python3 "${REPO}/experiments/tests/analysis_test.py"
run "analysis self-test" analysis-selftest.log python3 "${REPO}/experiments/tests/analysis_test.py" --self-test
run "the tables of spec 011 are what the data gives" analysis-check.log python3 "${REPO}/experiments/analysis.py" --check
run "workflow-prs stub test" workflow-prs-test.log python3 "${REPO}/argocd/tests/workflow_prs_test.py"
run "workflow-prs self-test" workflow-prs-selftest.log python3 "${REPO}/argocd/tests/workflow_prs_test.py" --self-test
run "static checks" static-checks.log "${REPO}/argocd/tests/static-checks.sh"
run "static checks self-test" static-selftest.log "${REPO}/argocd/tests/static-checks.sh" --self-test
run "validation/matrix.md is what is generated" matrix-results.log python3 "${REPO}/experiments/matrix_tables.py" --results --check
run "defects register" defects-check.log python3 "${REPO}/experiments/defects_check.py" --push "${PUSH}"
find "${REPO}" "${PUSH}" -name __pycache__ -type d -prune -exec rm -rf {} +
run "parity, seen from this repository" parity-from-pull.log bash "${REPO}/scripts/parity-check.sh" --other "${PUSH}"
run "parity, seen from the push repository" parity-from-push.log bash "${PUSH}/scripts/parity-check.sh" --other "${REPO}"
python3 "${REPO}/experiments/matrix_tables.py" --print >"${OUT}/catalogue.md"
python3 "${HERE}/test_tables.py" "${OUT}"
{ echo "== experiments/tests/evidence.sh: exit codes"; cat "${OUT}/exit-codes.tsv"; echo; echo "== the tests of the runner"; tail -n 4 "${OUT}/raw/runner-tests.log"; echo "== the deliberate defects of the runner"; grep -c "^ok " "${OUT}/raw/runner-selftest.log" | sed 's/$/ defects caught/'; grep "^FAIL" "${OUT}/raw/runner-selftest.log" || echo "none missed"; echo "== the analysis of spec 011"; tail -n 1 "${OUT}/raw/analysis-selftest.log"; echo "== the static checks"; tail -n 1 "${OUT}/raw/static-checks.log"; echo "== the static checks, deliberate drifts"; tail -n 3 "${OUT}/raw/static-selftest.log"; echo "== the defects register"; tail -n 1 "${OUT}/raw/defects-check.log"; echo "== parity, both directions"; tail -n 1 "${OUT}/raw/parity-from-pull.log"; tail -n 1 "${OUT}/raw/parity-from-push.log"; } >"${OUT}/evidence.log"
if python3 -c 'import PIL' 2>/dev/null; then
  mkdir -p "${OUT}/screenshots"
  python3 "${REPO}/scripts/evidence/term_shot.py" "${OUT}/evidence.log" "${OUT}/screenshots/runner-tests" --title "experiments/tests/evidence.sh (${REPO##*/})"
fi
# nothing of the host or of the user may be in the evidence (docs/evidence.md): a warning of a test once printed the path of the checkout
if grep -rIlF -e "${HOME}" -e "$(id -un)" -e "$(hostname)" "${OUT}"; then echo "REFUSING: the files above hold the home directory, the user or the host name (docs/evidence.md)" >&2; exit 1; fi
(cd "${OUT}" && find . -type f ! -name SHA256SUMS ! -path './real/*' | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
echo "evidence written to ${OUT}"
