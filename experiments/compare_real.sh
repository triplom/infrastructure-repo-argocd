#!/usr/bin/env bash
# The comparison of the runs of the runner with the earlier runs of specs 008 (push) and 009 (pull) that measured the same quantity (spec 013a, E5): the earlier intervals.csv files are copied next to
# the new ones, with the commit that last changed them, and the table is generated from the raw files.
#
#   experiments/compare_real.sh --dir DIR --push-repo DIR   (DIR holds push/, pull-polling/ and pull-webhook/, each a finished run of experiments/run.py)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/.." && pwd)"
DIR="" PUSH=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR="${2:-}"; shift 2 ;;
    --push-repo) PUSH="${2:-}"; shift 2 ;;
    *) echo "usage: $0 --dir DIR --push-repo DIR" >&2; exit 2 ;;
  esac
done
[ -d "${DIR}" ] && [ -d "${PUSH}" ] || { echo "usage: $0 --dir DIR --push-repo DIR" >&2; exit 2; }
DIR="$(cd "${DIR}" && pwd)"
rm -rf "${DIR}/earlier" "${DIR}/tables.md"
mkdir -p "${DIR}/earlier"
printf 'treatment\tspec\trepository\tpath\tcommit\n' >"${DIR}/earlier/SOURCES.tsv"
copy() { # TREATMENT SPEC REPOSITORY-DIRECTORY REPOSITORY-NAME PATH
  local treatment="$1" spec="$2" repo="$3" name="$4" rel="$5"
  cp "${repo}/${rel}" "${DIR}/earlier/${treatment}.csv"
  printf '%s\t%s\t%s\t%s\t%s\n' "${treatment}" "${spec}" "${name}" "${rel}" "$(git -C "${repo}" log -1 --format=%H -- "${rel}")" >>"${DIR}/earlier/SOURCES.tsv"
}
copy push "spec 008" "${PUSH}" "infrastructure-repo" "specs/008-push-instrumentation/evidence/real/intervals.csv"
copy pull-polling "spec 009" "${REPO}" "infrastructure-repo-argocd" "specs/009-pull-instrumentation/evidence/real-polling/intervals.csv"
copy pull-webhook "spec 009" "${REPO}" "infrastructure-repo-argocd" "specs/009-pull-instrumentation/evidence/real-webhook/intervals.csv"
python3 "${HERE}/cell_tables.py" compare "${DIR}"
(cd "${DIR}" && { echo tables.md; find earlier -type f; } | LC_ALL=C sort | xargs sha256sum >SHA256SUMS)
