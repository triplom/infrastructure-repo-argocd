# Screenshots (spec 007, infrastructure-repo-argocd)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `promotion-01.png`, `promotion-02.png` | Terminal rendering of `../promotion.log`, the complete live test (throw-away base branch, three clusters, refusals, the two promotion pull requests, the merges, ArgoCD converging, the repeat, the cleanup) | `scripts/evidence/term_shot.py` from the log | by the test itself, `argocd/tests/promotion.sh --evidence` | none needed: the log holds repository-relative paths only |
| `ci-promotion-checks-01.png` | The workflow `promotion-checks.yaml` on a GitHub-hosted runner: static checks, unit tests, stub test and their self-tests, green | the run page, anonymous headless Chromium | see `../ci/promotion-checks/run.json` | the account avatar and the name of the person who opened the pull request were hidden in the page before capture |

The pull requests themselves are recorded as data, not as screenshots: `../prs/pr-<promotion>.json` and `.diff` are read through the API (number, title, base, head, labels, the diff), because the pull requests were opened against a throw-away branch that was deleted afterwards.
The images are presentation only; the evidence is the text they were made from.
