# ArgoCD UI capture (spec 004)

Session of 2026-12-09 (about 18:05 UTC), separate from the acceptance test run: three KIND clusters from `kind/setup-kind.sh`, ArgoCD from `argocd/bootstrap.sh`, each UI through a loopback `kubectl port-forward`, login pages captured with headless Chromium (1600x900). The clusters were deleted afterwards; `~/.kube/config` was byte-identical before and after (sha256 prefix recorded in the session log).

Lines of the session (tool output, verbatim):

```
RESULT dev-cluster argocd installed elapsed=47s version=v3.4.16
RESULT qa-cluster argocd installed elapsed=64s version=v3.4.16
RESULT prod-cluster argocd installed elapsed=65s version=v3.4.16
```

The three `api version` lines of the session were: v3.4.16 (dev), v3.4.16 (qa), v3.4.16 (prod), read from `/api/version` of each forwarded port.
