#!/usr/bin/env bash
# set-detection.sh - switch how ArgoCD learns about Git changes (spec 006): variant A "poll" or variant B "webhook".
#
#   argocd/set-detection.sh [--fallback DURATION] [--no-github-hook] <poll|webhook> [dev|qa|prod ...]
#   argocd/set-detection.sh --status [dev|qa|prod ...]       JSON per cluster; exit 1 when the recorded variant and the live settings disagree
#   argocd/set-detection.sh --cleanup-hooks [--yes]           list (and with --yes delete) the webhooks of this repository that point at a quick tunnel
#
# poll     ArgoCD AS INSTALLED: argocd-cm has no timeout.reconciliation and no jitter, so the defaults of each component apply (controller 120 s + up to 60 s
#          jitter, repo-server revision cache 180 s: argocd/versions.env); no webhook secret, no relay, no GitHub webhook.
# webhook  the polling interval becomes a long fallback (default WEBHOOK_FALLBACK, --fallback); a path-gating relay (infrastructure/argocd/detection/relay) is
#          deployed, a GitHub webhook to its quick-tunnel URL is created and ArgoCD gets the webhook secret. The secret is generated per cluster
#          (or taken from DETECTION_WEBHOOK_SECRET in tests), travels only on standard input and is never an argument, a file or a message.
#          --no-github-hook leaves GitHub alone (the CI test sends a signed push to the public URL itself).
# The controller and the repo-server read the interval at start: both are restarted. The variant is recorded in the ConfigMap `detection`.
# Exit codes: 0 ok | 1 a step failed or the result is not consistent | 2 usage or pre-flight failure (nothing was changed).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
. "${SCRIPT_DIR}/lib/common.sh"

RELAY_DIR="${REPO_ROOT}/infrastructure/argocd/detection/relay"
GITHUB_REPO="${DETECTION_REPO:-triplom/infrastructure-repo-argocd}"
RELAY_WAIT="${DETECTION_RELAY_WAIT:-120}"
# A NEW quick-tunnel name reaches the public resolvers 75 to 130 s after the tunnel is created (measured on 2026-12-16: 1.1.1.1 answered after 76 s, the authoritative server after 132 s), so the
# public URL gets much longer than the tunnel itself needs to register.
DNS_WAIT="${DETECTION_DNS_WAIT:-300}"
FALLBACK="${WEBHOOK_FALLBACK}"
FALLBACK_GIVEN=0
NO_HOOK=0
MODE=switch
YES=0
VARIANT=""

# gh_logged_in: a real API call. `gh auth status` exits 0 even for an invalid token (gh 2.45), which would let a run start and fail half way.
gh_logged_in() { gh api user --jq .login >/dev/null 2>&1; }

usage() {
  sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --fallback) [ -n "${2:-}" ] || die 2 "--fallback needs a duration such as 3600s"; FALLBACK="$2"; FALLBACK_GIVEN=1; shift 2 ;;
    --no-github-hook) NO_HOOK=1; shift ;;
    --status) MODE=status; shift ;;
    --cleanup-hooks) MODE=cleanup; shift ;;
    --yes) YES=1; shift ;;
    -h | --help) usage; exit 0 ;;
    -*) usage >&2; die 2 "unknown option $1" ;;
    *) args+=("$1"); shift ;;
  esac
done

if [ "${MODE}" = switch ]; then
  [ "${#args[@]}" -gt 0 ] || die 2 "no variant given: poll or webhook"
  VARIANT="${args[0]}"
  args=("${args[@]:1}")
  case "${VARIANT}" in poll | webhook) ;; *) die 2 "unknown variant '${VARIANT}': poll or webhook" ;; esac
  [[ "${FALLBACK}" =~ ^[0-9]+s$ ]] || die 2 "--fallback '${FALLBACK}' is not a duration in seconds such as 3600s"
  if [ "${VARIANT}" = poll ] && [ "${FALLBACK_GIVEN}" = 1 ]; then die 2 "--fallback only applies to the webhook variant"; fi
  [ "${FALLBACK%s}" -ge 600 ] || die 2 "--fallback ${FALLBACK} is too short: at least 600s (0 or a short interval would hide whether the webhook works)"
fi
if [ "${MODE}" = cleanup ]; then
  command -v gh >/dev/null || die 2 "gh not found"
  gh_logged_in || die 2 "gh is not logged in (gh auth login)"
  hooks="$(gh api "repos/${GITHUB_REPO}/hooks" --jq '.[] | "\(.id) \(.config.url)"')" || die 1 "cannot list the webhooks of ${GITHUB_REPO}"
  found=0
  while read -r id url; do
    [ -n "${id}" ] || continue
    case "${url}" in
      https://*.trycloudflare.com/api/webhook)
        found=$((found + 1))
        if [ "${YES}" = 1 ]; then gh api -X DELETE "repos/${GITHUB_REPO}/hooks/${id}" >/dev/null || die 1 "cannot delete webhook ${id}"; log "deleted webhook ${id} (${url})"; else log "webhook ${id} points at ${url} (add --yes to delete)"; fi ;;
    esac
  done <<<"${hooks}"
  log "RESULT ${found} webhook(s) of ${GITHUB_REPO} point at a quick tunnel$([ "${YES}" = 1 ] && echo ' (deleted)')"
  exit 0
fi

parse_envs "${args[@]}"
for t in kubectl kustomize curl python3; do command -v "${t}" >/dev/null || die 2 "${t} not found (scripts/ci/install-tools.sh all)"; done
if [ "${MODE}" = switch ] && [ "${VARIANT}" = webhook ]; then
  command -v openssl >/dev/null || die 2 "openssl not found"
  if [ "${NO_HOOK}" = 0 ]; then
    command -v gh >/dev/null || die 2 "gh not found (needed to create the GitHub webhook; --no-github-hook skips it)"
    gh_logged_in || die 2 "gh is not logged in (gh auth login with the repo scope); --no-github-hook skips the GitHub side"
  fi
  if [ -n "${DETECTION_WEBHOOK_SECRET:-}" ]; then [[ "${DETECTION_WEBHOOK_SECRET}" =~ ^[A-Za-z0-9._~-]{32,}$ ]] || die 2 "DETECTION_WEBHOOK_SECRET must be 32 or more characters of A-Za-z0-9._~-"; fi
fi
for e in "${ENVS[@]}"; do
  require_kubeconfig "${e}"
  kctl "${e}" get node "${e}-cluster-control-plane" >/dev/null 2>&1 || die 2 "the kubeconfig of ${e} does not belong to ${e}-cluster (no node ${e}-cluster-control-plane)"
  kctl "${e}" -n argocd rollout status statefulset/argocd-application-controller --timeout=20s >/dev/null 2>&1 || die 2 "${e}-cluster: ArgoCD is not running (argocd/bootstrap.sh ${e})"
done

apply_settings() { # ENV INTERVAL JITTER: the two values of argocd-cm, under their own field manager (variant webhook only)
  printf 'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: argocd-cm\n  namespace: argocd\ndata:\n  timeout.reconciliation: %s\n  timeout.reconciliation.jitter: %s\n' "$2" "$3" |
    kctl "$1" apply --server-side --force-conflicts --field-manager argocd-detection -f - >/dev/null || die 1 "$1-cluster: the polling settings could not be applied"
}
clear_settings() { # ENV: remove the two keys again, so that ArgoCD's own defaults apply (variant poll)
  local keys ops="" k
  keys="$(kctl "$1" -n argocd get configmap argocd-cm -o go-template='{{range $k, $v := .data}}{{$k}}{{"\n"}}{{end}}')" || die 1 "$1-cluster: argocd-cm could not be read"
  for k in timeout.reconciliation timeout.reconciliation.jitter; do
    if grep -qx "${k}" <<<"${keys}"; then ops="${ops:+${ops},}{\"op\":\"remove\",\"path\":\"/data/${k}\"}"; fi
  done
  if [ -n "${ops}" ]; then kctl "$1" -n argocd patch configmap argocd-cm --type=json -p "[${ops}]" >/dev/null || die 1 "$1-cluster: the polling settings could not be removed"; fi
}
restart_argocd() { # ENV: the interval is read at start by the controller and the repo-server
  kctl "$1" -n argocd rollout restart statefulset/argocd-application-controller deployment/argocd-repo-server >/dev/null || die 1 "$1-cluster: the restart could not be requested"
  kctl "$1" -n argocd rollout status statefulset/argocd-application-controller --timeout="${ARGOCD_TIMEOUT}s" >/dev/null || die 1 "$1-cluster: the controller did not become Ready within ${ARGOCD_TIMEOUT}s"
  kctl "$1" -n argocd rollout status deployment/argocd-repo-server --timeout="${ARGOCD_TIMEOUT}s" >/dev/null || die 1 "$1-cluster: the repo-server did not become Ready within ${ARGOCD_TIMEOUT}s"
}
secret_key_present() { # ENV: key names only, the values are never printed
  local keys
  keys="$(kctl "$1" -n argocd get secret argocd-secret -o go-template='{{range $k, $v := .data}}{{$k}}{{"\n"}}{{end}}')" || return 1
  grep -qx 'webhook.github.secret' <<<"${keys}"
}
relay_present() { kctl "$1" -n argocd get deployment webhook-relay >/dev/null 2>&1; }
state_get() { kctl "$1" -n argocd get configmap detection -o jsonpath="{.data.$2}" 2>/dev/null; }
state_write() { # ENV VARIANT INTERVAL URL HOOK_ID
  printf 'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: detection\n  namespace: argocd\n  labels:\n    app.kubernetes.io/part-of: argocd-detection\ndata:\n  variant: "%s"\n  interval: "%s"\n  tunnel_url: "%s"\n  hook_id: "%s"\n  applied_at: "%s"\n' \
    "$2" "$3" "$4" "$5" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" |
    kctl "$1" apply --server-side --force-conflicts --field-manager argocd-detection -f - >/dev/null || die 1 "$1-cluster: the record of the variant could not be written"
}
live_env() { # ENV WORKLOAD VAR
  kctl "$1" -n argocd exec "$2" -- printenv "$3" 2>/dev/null || echo "-"
}

# verify_live ENV VARIANT INTERVAL: the live settings agree with the variant; prints one problem per line, none when consistent. Under poll the
# variables must be ABSENT in the running pods ("-"): that is what "as installed" means.
verify_live() {
  local e="$1" variant="$2" interval="$3" c_int c_jit r_int want_int="$3" want_jit="${ARGOCD_DEFAULT_RECONCILIATION_JITTER}"
  c_int="$(live_env "${e}" statefulset/argocd-application-controller ARGOCD_RECONCILIATION_TIMEOUT)"
  c_jit="$(live_env "${e}" statefulset/argocd-application-controller ARGOCD_RECONCILIATION_JITTER)"
  r_int="$(live_env "${e}" deployment/argocd-repo-server ARGOCD_RECONCILIATION_TIMEOUT)"
  if [ "${variant}" = poll ]; then want_int="-"; want_jit="-"; fi
  [ "${c_int}" = "${want_int}" ] || echo "controller interval ${c_int}, expected ${want_int/#-/unset}"
  [ "${r_int}" = "${want_int}" ] || echo "repo-server interval ${r_int}, expected ${want_int/#-/unset}"
  [ "${c_jit}" = "${want_jit}" ] || echo "controller jitter ${c_jit}, expected ${want_jit/#-/unset}"
  if [ "${variant}" = poll ]; then
    if secret_key_present "${e}"; then echo "webhook secret present"; fi
    if relay_present "${e}"; then echo "relay present"; fi
  else
    secret_key_present "${e}" || echo "webhook secret missing"
    relay_present "${e}" || echo "relay missing"
  fi
}

github_delete_hook() { # ENV
  local id
  id="$(state_get "$1" hook_id)" || id=""
  if [ -n "${id}" ] && [ "${NO_HOOK}" = 0 ]; then
    gh api -X DELETE "repos/${GITHUB_REPO}/hooks/${id}" >/dev/null 2>&1 || log "note: webhook ${id} could not be deleted (already gone?)"
  fi
}

tunnel_url() { # ENV: the quick-tunnel URL from the log of the tunnel container, once the tunnel has REGISTERED a connection (looking the name up earlier can cache a "no such host" in the resolver)
  local url="" registered=no waited=0 logs
  while { [ -z "${url}" ] || [ "${registered}" != yes ]; } && [ "${waited}" -lt "${RELAY_WAIT}" ]; do
    logs="$(kctl "$1" -n argocd logs deployment/webhook-relay -c tunnel 2>/dev/null)" || logs=""
    url="$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' <<<"${logs}" | head -1)" || url=""
    if grep -q 'Registered tunnel connection' <<<"${logs}"; then registered=yes; fi
    if [ -z "${url}" ] || [ "${registered}" != yes ]; then sleep 2; waited=$((waited + 2)); fi
  done
  [ -n "${url}" ] || die 1 "$1-cluster: no quick-tunnel URL in the log of the tunnel within ${RELAY_WAIT}s"
  [ "${registered}" = yes ] || die 1 "$1-cluster: the tunnel ${url} never registered a connection within ${RELAY_WAIT}s"
  echo "${url}"
}
wait_tunnel_reachable() { # URL: the gate answers 404 for / through the public URL (DNS and edge need a few seconds)
  local waited=0 code="" out="" detail=""
  while [ "${code}" != 404 ] && [ "${waited}" -lt "${DNS_WAIT}" ]; do
    # with -sS a failure prints the reason (could not resolve host, TLS, timeout) on standard error and 000 last on standard output: keep both for the message
    out="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$1/" 2>&1)" || out="${out:-curl failed 000}"
    code="${out: -3}"
    detail="$(tr '\n' ' ' <<<"${out%???}" | sed 's/ *$//')"
    [ "${code}" = 404 ] || { sleep 5; waited=$((waited + 5)); }
  done
  [ "${code}" = 404 ] || die 1 "the quick tunnel $1 does not answer through the gate within ${DNS_WAIT}s (last status '${code}'${detail:+, curl said: ${detail}})"
}

to_poll() { # ENV
  local e="$1" problems
  clear_settings "${e}"
  if secret_key_present "${e}"; then
    kctl "${e}" -n argocd patch secret argocd-secret --type=json -p '[{"op":"remove","path":"/data/webhook.github.secret"}]' >/dev/null || die 1 "${e}-cluster: the webhook secret could not be removed"
  fi
  github_delete_hook "${e}"
  kustomize build "${RELAY_DIR}" | kctl "${e}" delete --ignore-not-found --wait=true --timeout=120s -f - >/dev/null || die 1 "${e}-cluster: the relay could not be removed"
  restart_argocd "${e}"
  state_write "${e}" poll "default" "" ""
  problems="$(verify_live "${e}" poll "default")"
  [ -z "${problems}" ] || die 1 "${e}-cluster: variant poll is not consistent: ${problems//$'\n'/; }"
}

to_webhook() { # ENV
  local e="$1" url hook problems WEBHOOK_SECRET
  WEBHOOK_SECRET="${DETECTION_WEBHOOK_SECRET:-$(openssl rand -hex 32)}"
  apply_settings "${e}" "${FALLBACK}" "${ARGOCD_DEFAULT_RECONCILIATION_JITTER}"
  printf '{"stringData":{"webhook.github.secret":"%s"}}' "${WEBHOOK_SECRET}" | kctl "${e}" -n argocd patch secret argocd-secret --type=merge --patch-file /dev/stdin >/dev/null || die 1 "${e}-cluster: the webhook secret could not be set"
  kustomize build "${RELAY_DIR}" | kctl "${e}" apply --server-side --force-conflicts --field-manager argocd-detection -f - >/dev/null || die 1 "${e}-cluster: the relay could not be applied"
  kctl "${e}" -n argocd rollout status deployment/webhook-relay --timeout="${ARGOCD_TIMEOUT}s" >/dev/null || die 1 "${e}-cluster: the relay did not become Ready within ${ARGOCD_TIMEOUT}s"
  url="$(tunnel_url "${e}")"
  wait_tunnel_reachable "${url}"
  hook=""
  if [ "${NO_HOOK}" = 0 ]; then
    hook="$(state_get "${e}" hook_id)" || hook=""
    if [ -n "${hook}" ]; then
      printf '{"active":true,"events":["push"],"config":{"url":"%s/api/webhook","content_type":"json","insecure_ssl":"0","secret":"%s"}}' "${url}" "${WEBHOOK_SECRET}" |
        gh api -X PATCH "repos/${GITHUB_REPO}/hooks/${hook}" --input - --jq .id >/dev/null 2>&1 || hook=""
    fi
    if [ -z "${hook}" ]; then
      hook="$(printf '{"name":"web","active":true,"events":["push"],"config":{"url":"%s/api/webhook","content_type":"json","insecure_ssl":"0","secret":"%s"}}' "${url}" "${WEBHOOK_SECRET}" |
        gh api -X POST "repos/${GITHUB_REPO}/hooks" --input - --jq .id)" || die 1 "${e}-cluster: the GitHub webhook could not be created"
    fi
  fi
  restart_argocd "${e}"
  state_write "${e}" webhook "${FALLBACK}" "${url}" "${hook}"
  if [ -n "${hook}" ]; then
    gh api -X POST "repos/${GITHUB_REPO}/hooks/${hook}/pings" >/dev/null || die 1 "${e}-cluster: GitHub could not be asked to ping the webhook"
    local waited=0 last=""
    while [ "${last}" != "ping 200" ] && [ "${waited}" -lt 60 ]; do
      last="$(gh api "repos/${GITHUB_REPO}/hooks/${hook}/deliveries" --jq '.[0] | "\(.event) \(.status_code)"' 2>/dev/null)" || last=""
      [ "${last}" = "ping 200" ] || { sleep 3; waited=$((waited + 3)); }
    done
    [ "${last}" = "ping 200" ] || die 1 "${e}-cluster: GitHub's ping of the webhook was not answered with 200 within 60s (last delivery '${last}')"
  fi
  problems="$(verify_live "${e}" webhook "${FALLBACK}")"
  [ -z "${problems}" ] || die 1 "${e}-cluster: variant webhook is not consistent: ${problems//$'\n'/; }"
  log "tunnel ${url}"
}

status_one() { # ENV: JSON on standard output, returns 1 when inconsistent
  local e="$1" rec interval url hook problems ready=false hook_state="none" c_int c_jit r_int secret=false relay=false
  rec="$(state_get "${e}" variant)" || rec=""
  interval="$(state_get "${e}" interval)" || interval=""
  url="$(state_get "${e}" tunnel_url)" || url=""
  hook="$(state_get "${e}" hook_id)" || hook=""
  if relay_present "${e}"; then ready="$(kctl "${e}" -n argocd get deployment webhook-relay -o jsonpath='{.status.readyReplicas}' 2>/dev/null)"; [ "${ready:-0}" = 1 ] && ready=true || ready=false; fi
  if [ -n "${hook}" ] && command -v gh >/dev/null && gh_logged_in; then
    hook_state="$(gh api "repos/${GITHUB_REPO}/hooks/${hook}" --jq '"active=\(.active) url_matches=\(.config.url == "'"${url}"'/api/webhook")"' 2>/dev/null)" || hook_state="missing"
  fi
  c_int="$(live_env "${e}" statefulset/argocd-application-controller ARGOCD_RECONCILIATION_TIMEOUT)"
  c_jit="$(live_env "${e}" statefulset/argocd-application-controller ARGOCD_RECONCILIATION_JITTER)"
  r_int="$(live_env "${e}" deployment/argocd-repo-server ARGOCD_RECONCILIATION_TIMEOUT)"
  if secret_key_present "${e}"; then secret=true; fi
  if relay_present "${e}"; then relay=true; fi
  if [ -z "${rec}" ]; then problems="no record of a variant (set-detection.sh was never run on this cluster)"; else problems="$(verify_live "${e}" "${rec}" "${interval}")"; fi
  if [ "${rec}" = webhook ] && [ -n "${hook}" ] && [ "${hook_state}" = missing ]; then problems="${problems}"$'\n'"GitHub webhook ${hook} is missing"; fi
  python3 - "${e}" "${rec}" "${interval}" "${url}" "${hook}" "${hook_state}" "${ready}" "${problems}" "${c_int}" "${c_jit}" "${r_int}" "${secret}" "${relay}" <<'PYEOF'
import json, sys
e, rec, interval, url, hook, hook_state, ready, problems, c_int, c_jit, r_int, secret, relay = sys.argv[1:14]
p = [x for x in problems.split("\n") if x]
print(json.dumps({"environment": e, "recorded_variant": rec or None, "interval": interval or None, "tunnel_url": url or None, "github_hook": hook or None,
                  "github_hook_state": hook_state, "relay_ready": ready == "true", "live_controller_interval": c_int, "live_controller_jitter": c_jit,
                  "live_repo_server_interval": r_int, "webhook_secret_present": secret == "true", "relay_present": relay == "true", "consistent": not p, "problems": p}, sort_keys=True))
sys.exit(0 if not p else 1)
PYEOF
}

if [ "${MODE}" = status ]; then
  rc=0
  for e in "${ENVS[@]}"; do status_one "${e}" || rc=1; done
  exit "${rc}"
fi

for e in "${ENVS[@]}"; do
  start="$(date +%s)"
  if [ "${VARIANT}" = poll ]; then to_poll "${e}"; else to_webhook "${e}"; fi
  log "RESULT ${e}-cluster detection ${VARIANT} interval=$([ "${VARIANT}" = poll ] && echo default || echo "${FALLBACK}") elapsed=$(($(date +%s) - start))s"
done
