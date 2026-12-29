#!/usr/bin/env bash
# Evidence of the thesis tooling (spec 012), from a clean committed tree (docs/evidence.md). No network.
#   E1: the tests and the deliberate defects of the builder, of the Markdown chapters, of the targeted edits, of the references, of the diagrams and of the audit, on
#   made-up documents.
#   E2, E3 (with --base, on the author's machine): the manifest of a real build and the audit of its result, hashes and counts only. The built
#   document, the PDF, the text difference and the full audit report quote the thesis: they stay in the build directory.
#
# Runs with the pinned libraries of thesis-tools/requirements.txt (a virtual environment first on PATH).
#   thesis-tools/tests/evidence.sh --out EVIDENCE_DIR [--base V13.docx --source CHAPTERS.docx --build BUILD_DIR [--text DIR] [--mendeley ITEMS.docx]
#                                  [--repo NAME=DIR=OWNER/REPOSITORY]...]
# With --text the chapters of that directory are written into the build, their tables and figures taken from the results of spec 011 and from docs/,
# and the audit of the build reads allow.tsv and accepted.tsv there. --repo names a repository whose files the appendices list (build.py --repo);
# the appendices are then checked against the tag thesis-v14 of those repositories (appendix_check.py). --mendeley is build.py --mendeley.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1
OUT="" BASE="" SOURCE="" BUILD="" TEXT="" MENDELEY=""
repos=() listed=()
usage="usage: $0 --out DIR [--base V13.docx --source CHAPTERS.docx --build DIR [--text DIR] [--mendeley ITEMS.docx] [--repo NAME=DIR=OWNER/REPOSITORY]...]"
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT="${2:-}"; shift 2 ;;
    --base) BASE="${2:-}"; shift 2 ;;
    --source) SOURCE="${2:-}"; shift 2 ;;
    --build) BUILD="${2:-}"; shift 2 ;;
    --text) TEXT="${2:-}"; shift 2 ;;
    --mendeley) MENDELEY="${2:-}"; shift 2 ;;
    --repo) repos+=(--repo "${2%=*}"); listed+=(--repo "${2:-}"); shift 2 ;;
    *) echo "${usage}" >&2; exit 2 ;;
  esac
done
[ -n "${OUT}" ] || { echo "${usage}" >&2; exit 2; }
if [ -n "${BASE}" ] && { [ -z "${SOURCE}" ] || [ -z "${BUILD}" ]; }; then echo "${usage}" >&2; exit 2; fi
if ! python3 -c 'import importlib.metadata as m, sys; sys.exit(any(m.version(n) != v for n, v in (l.strip().split("==") for l in open(sys.argv[1]) if l.strip())))' "${REPO}/thesis-tools/requirements.txt"; then
  echo "REFUSING to write evidence: the installed libraries are not those of thesis-tools/requirements.txt (use a virtual environment)." >&2; exit 2
fi
if [ -n "$(git -C "${REPO}" status --porcelain --untracked-files=no)" ]; then echo "REFUSING to write evidence: tracked files are modified. Commit first (docs/evidence.md, rule 2)." >&2; exit 2; fi
mkdir -p "${OUT}/raw"
OUT="$(cd "${OUT}" && pwd)"
python3 "${REPO}/scripts/evidence/env_manifest.py" --out "${OUT}/env-manifest.json"
python3 -c 'import docx, lxml.etree; print("python-docx", docx.__version__); print("lxml", lxml.etree.__version__)' >"${OUT}/raw/libraries.log"

printf 'step\texit\n' >"${OUT}/exit-codes.tsv"
run() { # NAME LOGFILE EXPECTED COMMAND...: the exit code is recorded, the log kept
  local name="$1" log="$2" expected="$3" rc=0
  shift 3
  "$@" >"${OUT}/raw/${log}" 2>&1 || rc=$?
  printf '%s\t%s\n' "${name}" "${rc}" >>"${OUT}/exit-codes.tsv"
  echo "${name}: exit ${rc}"
  case " ${expected} " in
    *" ${rc} "*) ;;
    *) echo "FAILED: ${name} (raw/${log})" >&2; exit 1 ;;
  esac
}
run "builder tests" build-test.log 0 python3 "${HERE}/build_test.py"
run "builder self-test" build-selftest.log 0 python3 "${HERE}/build_test.py" --self-test
run "chapter tests" chapters-test.log 0 python3 "${HERE}/chapters_test.py"
run "chapter self-test" chapters-selftest.log 0 python3 "${HERE}/chapters_test.py" --self-test
run "edit tests" edits-test.log 0 python3 "${HERE}/edits_test.py"
run "edit self-test" edits-selftest.log 0 python3 "${HERE}/edits_test.py" --self-test
run "reference tests" bibliography-test.log 0 python3 "${HERE}/bibliography_test.py"
run "reference self-test" bibliography-selftest.log 0 python3 "${HERE}/bibliography_test.py" --self-test
run "diagram tests" diagrams-test.log 0 python3 "${HERE}/diagrams_test.py"
run "diagram self-test" diagrams-selftest.log 0 python3 "${HERE}/diagrams_test.py" --self-test
run "audit tests" audit-test.log 0 python3 "${HERE}/audit_test.py"
run "audit self-test" audit-selftest.log 0 python3 "${HERE}/audit_test.py" --self-test
run "appendix check tests" appendix-check-test.log 0 python3 "${HERE}/appendix_check_test.py"
run "appendix check self-test" appendix-check-selftest.log 0 python3 "${HERE}/appendix_check_test.py" --self-test
run "layout tests" layout-test.log 0 python3 "${HERE}/layout_test.py"
run "layout self-test" layout-selftest.log 0 python3 "${HERE}/layout_test.py" --self-test
run "static checks" static-checks.log 0 "${REPO}/argocd/tests/static-checks.sh"

if [ -n "${BASE}" ]; then
  results="${REPO}/specs/011-analysis-and-figures/evidence/results"
  chapters=()
  [ -z "${TEXT}" ] || chapters=(--text "${TEXT}" --data "${results}" --data "${REPO}/docs")
  [ -z "${MENDELEY}" ] || chapters+=(--mendeley "${MENDELEY}")
  run "real build" real-build.log 0 python3 "${REPO}/thesis-tools/build.py" --base "${BASE}" --source "${SOURCE}" --out "${BUILD}" "${chapters[@]}" "${repos[@]}" --pdf
  cp "${BUILD}/manifest.json" "${OUT}/build-manifest.json"
  [ -z "${TEXT}" ] || [ "${#listed[@]}" -eq 0 ] || run "appendices against the tag" appendix-check.log 0 python3 "${REPO}/thesis-tools/appendix_check.py" --text "${TEXT}" --tag thesis-v14 "${listed[@]}"
  built="$(find "${BUILD}" -maxdepth 1 -name '*-v14.docx' -print -quit)" # the build directory may hold other documents
  # the numbers from elsewhere and the findings kept on purpose are lists beside the text
  lists=()
  [ ! -f "${TEXT}/allow.tsv" ] || lists+=(--allow "${TEXT}/allow.tsv")
  [ ! -f "${TEXT}/accepted.tsv" ] || lists+=(--accept "${TEXT}/accepted.tsv")
  # exit 1 is a finding, not a failure of the tool: the state of the document is the evidence
  run "audit of the build" audit-build.log "0 1" python3 "${REPO}/thesis-tools/audit.py" "${built}" --base "${BASE}" --numbers "${results}"/*.csv "${results}/tables.md" \
    "${lists[@]}" --report "${BUILD}/audit.md" --counts "${OUT}/audit-counts-v14.tsv"
  run "audit of the base" audit-base.log "0 1" python3 "${REPO}/thesis-tools/audit.py" "${BASE}" --numbers "${results}"/*.csv "${results}/tables.md" \
    --report "${BUILD}/audit-base.md" --counts "${OUT}/audit-counts-v13.tsv"
fi

find "${REPO}/thesis-tools" -name __pycache__ -type d -prune -exec rm -rf {} +
# nothing of the host or of the user may be in the evidence (docs/evidence.md)
forbidden=(-e "${HOME}" -e "$(id -un)" -e "$(hostname)")
if command -v powershell.exe >/dev/null; then # the render runs on Windows, where the user has another name
  # shellcheck disable=SC2016 # a variable of PowerShell
  windows_user="$(powershell.exe -NoProfile -NonInteractive -Command '$env:USERNAME' | tr -d '\r\n')"
  [ -z "${windows_user}" ] || forbidden+=(-e "${windows_user}")
fi
if grep -rIlF "${forbidden[@]}" "${OUT}"; then echo "REFUSING: the files above hold the home directory, the user or the host name (docs/evidence.md)" >&2; exit 1; fi
(cd "${OUT}" && find . -type f ! -name SHA256SUMS ! -name figure-map.md | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
echo "evidence written to ${OUT}"
