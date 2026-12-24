# shellcheck shell=bash
# What a failed install of ArgoCD leaves to read (issue #101). The tests keep the output of argocd/bootstrap.sh in a temporary file, which is gone with a hosted runner: without this, a failed run
# says only that the install failed. Sourced by the tests that install ArgoCD; it never stops the caller and never asks for a Secret.
#
#   diagnose_install ENV LOG KUBECONFIG
diagnose_install() {
  local e="$1" log="$2" kc="$3" pods pod
  ask() { kubectl --kubeconfig "${kc}" "$@"; }
  {
    echo "--- ${e}-cluster: argocd/bootstrap.sh failed; the last lines of its log ---"
    if [ -r "${log}" ]; then tail -n 40 "${log}"; else echo "(there is no log at ${log##*/})"; fi
    echo "--- the host: $(awk '/^MemAvailable/ {printf "%d MiB available", $2 / 1024}' /proc/meminfo), load $(cut -d' ' -f1 /proc/loadavg) ---"
    echo "--- ${e}-cluster: nodes ---"
    ask get nodes -o wide || echo "(the nodes could not be asked)"
    echo "--- ${e}-cluster: the pods of argocd ---"
    ask -n argocd get pods -o wide || echo "(the pods could not be listed)"
    echo "--- ${e}-cluster: the events of argocd ---"
    ask -n argocd get events --sort-by=.lastTimestamp | tail -n 40 || echo "(the events could not be read)"
    if ! pods="$(ask -n argocd get pods --no-headers)"; then
      echo "(which pods are not ready could not be asked)"
      pods=""
    fi
    for pod in $(awk '{split($2, a, "/"); if (a[1] != a[2] || $3 != "Running") print $1}' <<<"${pods}"); do
      echo "--- ${e}-cluster: pod ${pod} is not ready ---"
      ask -n argocd describe pod "${pod}" | tail -n 30 || echo "(it could not be described)"
      ask -n argocd logs "${pod}" --all-containers --prefix --tail=40 || echo "(its logs could not be read)"
    done
  } >&2
}
