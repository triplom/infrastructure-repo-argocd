#!/usr/bin/env bash
# open-pr.sh - open a promotion pull request (spec 007): a branch with the promoted tags, a pull request to the base branch, nothing merged.
#
#   scripts/promote/open-pr.sh --from dev --to qa --applications all [--base main]
#   scripts/promote/open-pr.sh --from qa --to prod --applications app1,app2 --base main
#
# Run in a CLEAN checkout of the base branch (the workflow does: actions/checkout of the base); the repository is the one of the current directory. It runs scripts/promote/promote.py with --verify-registry, commits
# only apps/<app>/overlays/<to>/kustomization.yaml, pushes the promotion branch `promote/<to>-<apps>-<run>` (never the base) and opens the pull request with
# `gh` (GH_TOKEN: the workflow token, or a person's token on the host), labelled `promotion` and `env:<to>` (the labels are created when missing). Nothing to promote:
# no branch, no pull request, no label, exit 0.
# Environment: GH_TOKEN (required), PROMOTE_GIT_NAME / PROMOTE_GIT_EMAIL (default: github-actions[bot]), GITHUB_RUN_ID (branch suffix; default: the time).
# Exit codes: 0 pull request opened or nothing to promote | 1 a step failed | 2 usage or pre-flight failure (nothing was changed).
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

die() { echo "ERROR: $2" >&2; exit "$1"; }

SRC="" DST="" APPS="" BASE="main"
while [ $# -gt 0 ]; do
  case "$1" in
    --from) SRC="${2:-}"; shift 2 ;;
    --to) DST="${2:-}"; shift 2 ;;
    --applications) APPS="${2:-}"; shift 2 ;;
    --base) BASE="${2:-}"; shift 2 ;;
    -h | --help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) die 2 "unknown option $1" ;;
  esac
done

[ -n "${SRC}" ] || die 2 "--from is required (dev or qa)"
[ -n "${DST}" ] || die 2 "--to is required (qa or prod)"
case "${SRC}:${DST}" in dev:qa | qa:prod) ;; *) die 2 "promotion ${SRC} -> ${DST} is not allowed: only dev -> qa and qa -> prod (target prod needs the review of the owner)" ;; esac
[[ "${BASE}" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] && [ "${BASE}" != HEAD ] || die 2 "--base '${BASE}' is not a plain branch name"
[ -n "${APPS}" ] || die 2 "--applications is required: all, or names separated by commas"
if [ "${APPS}" != all ]; then [[ "${APPS}" =~ ^[a-z0-9][a-z0-9-]*(,[a-z0-9][a-z0-9-]*)*$ ]] || die 2 "--applications '${APPS}' is not 'all' or a comma-separated list of application names"; fi
[ -n "${GH_TOKEN:-}" ] || die 2 "GH_TOKEN is not set (the workflow token, or gh auth token on the host)"
for t in git gh python3; do command -v "${t}" >/dev/null || die 2 "${t} not found"; done

# the repository is the one of the current directory (the workflow's checkout, or a clone), not the one that holds this script
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || die 2 "run inside a git checkout of the base branch"
cd "${REPO_ROOT}"
[ -z "$(git status --porcelain --untracked-files=no)" ] || die 2 "the checkout is not clean: run in a clean checkout of ${BASE}"
LOCAL="$(git rev-parse HEAD)"
START="$(git symbolic-ref -q --short HEAD || git rev-parse HEAD)" # the branch (or commit) to return to
REMOTE="$(git ls-remote origin "refs/heads/${BASE}" | cut -f1)"
[ -n "${REMOTE}" ] || die 2 "the base branch ${BASE} does not exist on origin"
[ "${LOCAL}" = "${REMOTE}" ] || die 2 "HEAD (${LOCAL:0:7}) is not the tip of ${BASE} on origin (${REMOTE:0:7}): run in an up-to-date checkout of ${BASE}"

SEL=(--all)
if [ "${APPS}" != all ]; then
  SEL=()
  IFS=',' read -ra names <<<"${APPS}"
  for n in "${names[@]}"; do SEL+=(--app "${n}"); done
fi

# 1. dry run: the checks (order, tag rule, registry) before anything is created
PLAN="$(python3 "${HERE}/promote.py" --from "${SRC}" --to "${DST}" "${SEL[@]}" --verify-registry --dry-run)" || exit "$?"
if grep -q '^RESULT nothing to promote' <<<"${PLAN}"; then
  echo "${PLAN}"
  echo "RESULT nothing to promote: ${DST} already has the tags of ${SRC}; no branch and no pull request"
  exit 0
fi

SLUG="all"
if [ "${APPS}" != all ]; then SLUG="${APPS//,/-}"; fi
BRANCH="promote/${DST}-${SLUG}-${GITHUB_RUN_ID:-$(date -u +%Y%m%d%H%M%S)}"
[ -z "$(git ls-remote --heads origin "refs/heads/${BRANCH}")" ] || die 2 "the branch ${BRANCH} exists already"

# the labels exist (created when missing) before anything is created, so that a failure here leaves nothing behind
EXISTING="$(gh label list --limit 200 --json name --jq '.[].name')" || die 1 "the labels of the repository could not be listed"
for label in promotion "env:${DST}"; do
  if ! grep -qxF -- "${label}" <<<"${EXISTING}"; then
    gh label create "${label}" --color 0e8a16 --description "Promotion pull request (spec 007)" >/dev/null || die 1 "the label '${label}' could not be created"
  fi
done

NAME="${PROMOTE_GIT_NAME:-github-actions[bot]}"
EMAIL="${PROMOTE_GIT_EMAIL:-41898282+github-actions[bot]@users.noreply.github.com}"

# 2. the promotion on its own branch
git checkout -q -b "${BRANCH}"
CHANGES="$(python3 "${HERE}/promote.py" --from "${SRC}" --to "${DST}" "${SEL[@]}" --verify-registry)" || { git checkout -q "${START}"; git branch -q -D "${BRANCH}"; exit 1; }
mapfile -t FILES < <(sed -n 's/^CHANGE \([^ ]*\) .*/apps\/\1\/overlays\/'"${DST}"'\/kustomization.yaml/p' <<<"${CHANGES}" | sort -u)
[ "${#FILES[@]}" -gt 0 ] || die 1 "the promotion reported changes but no file"
git add -- "${FILES[@]}"
STAGED="$(git diff --cached --name-only | sort)"
[ "${STAGED}" = "$(printf '%s\n' "${FILES[@]}")" ] || die 1 "the staged files (${STAGED//$'\n'/, }) are not exactly the promoted overlays"
[ -z "$(git diff --name-only)" ] || die 1 "unstaged changes remain after the promotion"

LIST="$(sed -n 's/^CHANGE \(.*\)$/- `\1`/p' <<<"${CHANGES}")"
TAGS="$(sed -n 's/^CHANGE [^ ]* [^ ]* [^ ]* -> \(.*\)$/\1/p' <<<"${CHANGES}" | sort -u | paste -sd' ' -)"
TITLE="promote(${SLUG}): ${SRC} -> ${DST} (${TAGS})"
MSG="$(printf '%s\n\nPromotion of %s from %s to %s. Only the newTag lines of the %s overlays change.\n\n%s\n' "${TITLE}" "${APPS}" "${SRC}" "${DST}" "${DST}" "$(sed -n 's/^CHANGE \(.*\)$/\1/p' <<<"${CHANGES}")")"
git -c "user.name=${NAME}" -c "user.email=${EMAIL}" -c commit.gpgsign=false commit -q -m "${MSG}"
git push -q origin "${BRANCH}:refs/heads/${BRANCH}"

# 3. the pull request
REVIEW="No review is required by the rules for ${DST}: merge when the checks above are satisfied."
if [ "${DST}" = prod ]; then REVIEW="**Production: this pull request touches apps/*/overlays/prod/, which CODEOWNERS assigns to the owner. It cannot be merged without the owner's approval.**"; fi
BODY="$(mktemp)"
trap 'rm -f "${BODY}"' EXIT
cat >"${BODY}" <<BODYEOF
Promotion of **${APPS}** from **${SRC}** to **${DST}** (spec 007). Base branch: \`${BASE}\`.

${LIST}

## What this does and does not do
- Copies the image tags of the \`${SRC}\` overlay to the \`${DST}\` overlay. Only the \`newTag\` lines of the \`${DST}\` overlays change; \`scripts/promote/promote.py\` refused anything else and checked that every promoted tag is immutable (\`sha-<7 hex>\`) and exists in GHCR.
- ArgoCD in the ${DST} cluster follows \`${BASE}\`: after the merge it notices the change and applies it. This workflow holds no cluster credential and calls no cluster.
- The pull request is opened by the workflow token: GitHub creates its pull-request workflow runs, but they end as failed runs without running a job (observed, spec 007), so no CI result is attached to it; a person can start them again from the Actions tab. The checks of the script above and the review are its checks.

## Review
${REVIEW}
BODYEOF
if ! URL="$(gh pr create --base "${BASE}" --head "${BRANCH}" --title "${TITLE}" --body-file "${BODY}" --label promotion --label "env:${DST}")"; then
  # nothing is left behind: the pushed branch is removed again (the usual cause: the repository does not allow workflows to create pull requests)
  if ! gh api -X DELETE "repos/{owner}/{repo}/git/refs/heads/${BRANCH}" >/dev/null 2>&1; then echo "WARNING: the branch ${BRANCH} could not be removed; delete it by hand" >&2; fi
  die 1 "the pull request could not be created (the branch ${BRANCH} was removed again)"
fi
git checkout -q "${START}"
printf '%s\n' "${CHANGES}"
echo "PR ${URL}"
echo "RESULT opened ${URL} branch=${BRANCH} base=${BASE} from=${SRC} to=${DST} apps=${APPS}"
