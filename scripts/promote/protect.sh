#!/usr/bin/env bash
# protect.sh - the repository settings the production review gate needs (spec 007), read, applied and reverted, with the state captured before and after.
#
#   scripts/promote/protect.sh --repo OWNER/NAME --branch BRANCH --status [--out DIR]
#   scripts/promote/protect.sh --repo OWNER/NAME --branch BRANCH --apply --yes [--out DIR]
#   scripts/promote/protect.sh --repo OWNER/NAME --branch BRANCH --revert --yes [--out DIR]
#
# apply   branch protection on BRANCH: pull requests only, code-owner review required (.github/CODEOWNERS names the owner of apps/*/overlays/prod/), stale
#         approvals dismissed, no force push, no deletion, administrators NOT enforced (the owner can still administer); the repository setting "workflows may
#         create pull requests" (can_approve_pull_request_reviews) switched ON, because a workflow can only open a pull request with it, and the same setting
#         lets a workflow approve one: the gate is the CODEOWNERS review, which a bot's approval does not satisfy; the labels `promotion`, `env:qa`, `env:prod`.
# revert  the protection removed, the setting switched OFF again (the labels stay).
# Needs `gh` logged in with administration rights on the repository. Applying and reverting need --yes: they change the settings of a public repository.
# --out DIR receives settings-<phase>.json (before and after). Exit codes: 0 ok | 1 a call failed | 2 usage or pre-flight failure (nothing was changed).
set -euo pipefail

die() { echo "ERROR: $2" >&2; exit "$1"; }

REPO="" BRANCH="" MODE="" YES=0 OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --repo) REPO="${2:-}"; shift 2 ;;
    --branch) BRANCH="${2:-}"; shift 2 ;;
    --status) MODE=status; shift ;;
    --apply) MODE=apply; shift ;;
    --revert) MODE=revert; shift ;;
    --yes) YES=1; shift ;;
    --out) OUT="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die 2 "unknown option $1" ;;
  esac
done
[[ "${REPO}" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] || die 2 "--repo must be OWNER/NAME"
[[ "${BRANCH}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || die 2 "--branch must be a plain branch name"
[ -n "${MODE}" ] || die 2 "choose --status, --apply or --revert"
if [ "${MODE}" != status ] && [ "${YES}" != 1 ]; then die 2 "--${MODE} changes the settings of ${REPO}: add --yes to confirm"; fi
command -v gh >/dev/null || die 2 "gh not found"
command -v python3 >/dev/null || die 2 "python3 not found"
gh api user --jq .login >/dev/null 2>&1 || die 2 "gh is not logged in (gh auth login)"
if [ -n "${OUT}" ]; then mkdir -p "${OUT}"; fi

ENC="$(python3 -c 'import sys,urllib.parse; print(urllib.parse.quote(sys.argv[1], safe=""))' "${BRANCH}")"

capture() { # PHASE: the settings that matter, as JSON on standard output (and in --out)
  local prot wf labels json
  if prot="$(gh api "repos/${REPO}/branches/${ENC}/protection" 2>/dev/null)"; then :; else prot="null"; fi
  wf="$(gh api "repos/${REPO}/actions/permissions/workflow")" || die 1 "cannot read the workflow permissions"
  labels="$(gh api "repos/${REPO}/labels?per_page=100" --jq '[.[].name]')" || die 1 "cannot read the labels"
  json="$(python3 - "${REPO}" "${BRANCH}" "$1" "${prot}" "${wf}" "${labels}" <<'PYEOF'
import json, sys
repo, branch, phase, prot, wf, labels = sys.argv[1:7]
prot, wf, labels = json.loads(prot), json.loads(wf), json.loads(labels)
r = (prot or {}).get("required_pull_request_reviews") or {}
print(json.dumps({"repository": repo, "branch": branch, "phase": phase,
                  "branch_protection": None if prot is None else {"require_code_owner_reviews": r.get("require_code_owner_reviews"), "required_approving_review_count": r.get("required_approving_review_count"),
                                                                  "dismiss_stale_reviews": r.get("dismiss_stale_reviews"), "enforce_admins": (prot.get("enforce_admins") or {}).get("enabled"),
                                                                  "allow_force_pushes": (prot.get("allow_force_pushes") or {}).get("enabled"), "allow_deletions": (prot.get("allow_deletions") or {}).get("enabled")},
                  "workflows_may_create_pull_requests": wf.get("can_approve_pull_request_reviews"), "default_workflow_permissions": wf.get("default_workflow_permissions"),
                  "labels_present": sorted(l for l in labels if l in ("promotion", "env:qa", "env:prod"))}, indent=1, sort_keys=True))
PYEOF
)"
  if [ -n "${OUT}" ]; then printf '%s\n' "${json}" >"${OUT}/settings-$1.json"; fi
  printf '%s\n' "${json}"
}

case "${MODE}" in
  status) capture status ;;
  apply)
    capture before >/dev/null
    gh api -X GET "repos/${REPO}/branches/${ENC}" --jq .name >/dev/null 2>&1 || die 1 "the branch ${BRANCH} does not exist in ${REPO}"
    printf '%s' '{"required_status_checks":null,"enforce_admins":false,"required_pull_request_reviews":{"dismiss_stale_reviews":true,"require_code_owner_reviews":true,"required_approving_review_count":0},"restrictions":null,"allow_force_pushes":false,"allow_deletions":false}' |
      gh api -X PUT "repos/${REPO}/branches/${ENC}/protection" --input - >/dev/null || die 1 "the branch protection could not be applied"
    printf '%s' '{"default_workflow_permissions":"read","can_approve_pull_request_reviews":true}' | gh api -X PUT "repos/${REPO}/actions/permissions/workflow" --input - >/dev/null || die 1 "the workflow permission could not be set"
    for l in promotion env:qa env:prod; do gh label create "${l}" --repo "${REPO}" --color 0e8a16 --description "Promotion pull request (spec 007)" --force >/dev/null || die 1 "the label ${l} could not be created"; done
    capture after
    ;;
  revert)
    capture before >/dev/null
    if gh api "repos/${REPO}/branches/${ENC}/protection" >/dev/null 2>&1; then gh api -X DELETE "repos/${REPO}/branches/${ENC}/protection" >/dev/null || die 1 "the branch protection could not be removed"; fi
    printf '%s' '{"default_workflow_permissions":"read","can_approve_pull_request_reviews":false}' | gh api -X PUT "repos/${REPO}/actions/permissions/workflow" --input - >/dev/null || die 1 "the workflow permission could not be reset"
    capture after
    ;;
esac
