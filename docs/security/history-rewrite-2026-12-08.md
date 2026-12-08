# Git history rewrite of 2026-12-08 (secrets removal)

Tracked by issue #32 (finding L-15). This file lists classes of findings and counts only, never secret values.

## What was found
The first run of the `gitleaks` quality gate (spec 001) found 16 findings in the public history of this repository:

| Class | Count | Where | Date |
|---|---|---|---|
| GitHub personal access token hard-coded in a script | 1 | `setup-multi-cluster.sh` | 2025-10-12 (removed in the next commit) |
| OpenSSH private key pasted in a setup guide | 1 | `GITHUB-ACTIONS-SETUP-GUIDE.md` | 2025-10-12 |
| n8n stack Secret manifest (database and redis passwords) | 1 | `apps/n8n-waha-automation/base/secrets.yaml` | 2026-04-02 |
| ArgoCD admin password of a local KIND cluster | 3 | three report files | 2025-08-30 |
| Default Grafana credentials in a `curl` call | 1 | `access-thesis-dashboard.sh` | 2025-10-12 |
| Placeholder token in a `curl` authorization header | 1 | `GITHUB-ACTIONS-SETUP.md` | 2025-08-28 |
| KIND kubeconfig client private key | 8 | `dev-cluster-kubeconfig`, `qa-cluster-kubeconfig`, `prod-cluster-kubeconfig` | 2025-04-23 |

GitHub secret scanning also raised alert #1 (GitHub token, created 2025-10-12, push protection had been bypassed). It stays open until the
token is revoked.

The findings were on `main` and on the stale branch `update-app-image`. The current tree was already clean, apart from a hard-coded
fallback password for a local cluster in `argocd-sync-resolver.sh`, which is now `REDACTED_PASSWORD`.

## What was done
- `git filter-repo` on a fresh clone: removed the files listed above from all history and replaced GitHub token patterns, PEM private-key blocks and the one leftover password literal with `REDACTED_*` markers.
- Deleted the branch `update-app-image`, which also carried the findings.
- Force-pushed `main` and recreated the tags `thesis-v13-baseline` and `thesis-v14-pre-remediation` on the rewritten commits.
- The tree of `main` differs from before by one line (the fallback password in `argocd-sync-resolver.sh`). One commit became empty and was pruned (203 to 202 commits).
- `.gitleaksignore` is now empty. It must stay empty for any secret that is still valid.
- Secret scanning and push protection are enabled on the repository.

Every commit SHA changed. The old-to-new map and bundles of the old history are kept offline by the owner and are not published.
The thesis cites repository URLs, not SHAs.

## What the rewrite does not do
Pull request refs (`refs/pull/*`) cannot be removed by a force-push, and they keep the old commits reachable by SHA. The old
content therefore stays retrievable until GitHub Support purges it. Treat every credential listed above as compromised.

## Owner checklist
- [ ] Revoke the GitHub token at https://github.com/settings/tokens, then close secret-scanning alert #1 as "revoked".
- [ ] Delete the SSH public key that matches the private key in the old setup guide at https://github.com/settings/keys, and remove it from any `authorized_keys`.
- [ ] Rotate the n8n database and redis passwords if they were reused anywhere.
- [ ] Ask GitHub Support to remove cached views and `refs/pull/*` references to the old commits ("Remove sensitive data" request).
- [ ] The ArgoCD password and kubeconfig keys belonged to local KIND clusters; recreate those clusters if any still exists.

## Verify
```bash
git clone https://github.com/triplom/infrastructure-repo-argocd.git && cd infrastructure-repo-argocd
make test        # gitleaks gate scans the whole history with an empty .gitleaksignore
```

## If you have an older clone
Do not merge or push from it, because that would reintroduce the old history. Make a fresh clone.
