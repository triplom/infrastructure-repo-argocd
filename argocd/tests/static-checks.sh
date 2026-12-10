#!/usr/bin/env bash
# Static checks of the ArgoCD bootstrap (spec 004). No cluster and no Docker needed.
#
#   argocd/tests/static-checks.sh [--root DIR]   check the repository (or a copy of it)
#   argocd/tests/static-checks.sh --self-test    prove every check fails on a deliberate drift
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/../.." && pwd)"
export PATH="${REPO}/.tools/bin:${PATH}"
PY="${REPO}/.tools/venv/bin/python"
[ -x "${PY}" ] || PY="$(command -v python3)"
exec "${PY}" "${HERE}/static_checks.py" "$@"
