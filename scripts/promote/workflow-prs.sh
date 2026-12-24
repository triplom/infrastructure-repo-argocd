#!/usr/bin/env bash
# workflow-prs.sh - the one repository setting a promotion pull request needs (spec 013e, e4): read, switched on, switched off.
#
#   scripts/promote/workflow-prs.sh --repo OWNER/NAME --status [--out FILE]
#   scripts/promote/workflow-prs.sh --repo OWNER/NAME --on --yes [--out FILE]
#   scripts/promote/workflow-prs.sh --repo OWNER/NAME --off --yes [--out FILE]
#
# The setting is "Allow GitHub Actions to create and approve pull requests" (can_approve_pull_request_reviews of actions/permissions/workflow). A workflow can open a pull request only while it
# is ON, and the same setting lets a workflow APPROVE one: docs/promotion.md says why a run switches it ON for the time it needs and not longer. This script reads and sets that one field and
# nothing else (no branch protection, no default permission of the token: protect.sh is the script of the review gate). A change is made only when the setting is not as wanted, is read
# back, and when it cannot be confirmed the setting is put back OFF. The state after the call is printed as one JSON line and written to --out when it is given.
# Needs `gh` logged in with administration rights on the repository. Exit codes: 0 ok | 1 a call failed | 2 usage or pre-flight failure (nothing was called).
set -euo pipefail

die() { echo "ERROR: $2" >&2; exit "$1"; }

REPO="" MODE="" YES=0 OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) [ $# -ge 2 ] || die 2 "--repo needs OWNER/NAME"; REPO="$2"; shift 2 ;;
    --status | --on | --off)
      [ -z "${MODE}" ] || die 2 "choose one of --status, --on and --off"
      MODE="${1#--}"; shift ;;
    --yes) YES=1; shift ;;
    --out) [ $# -ge 2 ] || die 2 "--out needs a file"; OUT="$2"; shift 2 ;;
    -h | --help) sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die 2 "unknown option $1" ;;
  esac
done
[[ "${REPO}" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || die 2 "--repo must be OWNER/NAME"
[ -n "${MODE}" ] || die 2 "choose one of --status, --on and --off"
if [ "${MODE}" != status ] && [ "${YES}" != 1 ]; then die 2 "--${MODE} changes a setting of ${REPO}: add --yes to confirm"; fi
command -v gh >/dev/null || die 2 "gh not found"
command -v python3 >/dev/null || die 2 "python3 not found"

read_state() {
  local json
  json="$(gh api "repos/${REPO}/actions/permissions/workflow")" || return 1
  python3 -c 'import json, sys
v = json.load(sys.stdin)["can_approve_pull_request_reviews"]
sys.exit(1) if v not in (True, False) else print("true" if v else "false")' <<<"${json}"
}

put() { gh api -X PUT "repos/${REPO}/actions/permissions/workflow" -F "can_approve_pull_request_reviews=$1" >/dev/null; }

NOW="$(read_state)" || die 1 "the setting of ${REPO} could not be read"
AFTER="${NOW}"
if [ "${MODE}" != status ]; then
  WANT=false
  if [ "${MODE}" = on ]; then WANT=true; fi
  if [ "${NOW}" != "${WANT}" ]; then
    if ! put "${WANT}"; then
      # a request that failed may still have been applied: never leave it ON
      if [ "${WANT}" = true ] && [ "$(read_state || echo unknown)" != false ]; then put false || echo "WARNING: the setting of ${REPO} may be ON: switch it off with --off --yes" >&2; fi
      die 1 "the setting of ${REPO} could not be changed"
    fi
    AFTER="$(read_state || echo unknown)"
    if [ "${AFTER}" != "${WANT}" ]; then
      if [ "${WANT}" = true ]; then put false || echo "WARNING: the setting of ${REPO} may be ON: switch it off with --off --yes" >&2; fi
      die 1 "the change of the setting of ${REPO} did not take effect (read back: ${AFTER})"
    fi
  fi
fi
LINE="$(printf '{"repository":"%s","can_approve_pull_request_reviews":%s}' "${REPO}" "${AFTER}")"
printf '%s\n' "${LINE}"
if [ -n "${OUT}" ]; then printf '%s\n' "${LINE}" >"${OUT}"; fi
