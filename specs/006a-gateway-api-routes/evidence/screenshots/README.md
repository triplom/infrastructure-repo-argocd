# Screenshots (spec 006a, pull)

| Image | Shows | Source | Redactions |
|---|---|---|---|
| `root-01.png` to `root-03.png` | Terminal rendering of the root test on three real clusters (80 checks, 0 failed) | `scripts/evidence/term_shot.py` from `../root.log` | none needed (paths are redacted in the log) |
| `ci-argocd-root-01.png` | The hosted `argocd-root` run of this pull request: Success | the run page, anonymous headless Chromium | the account avatar and the name of the person who triggered the run were hidden before capture |

The runs themselves are recorded as data: `ci/*/run.json`.
