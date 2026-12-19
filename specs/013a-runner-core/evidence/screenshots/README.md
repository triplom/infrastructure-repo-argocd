# Screenshots (spec 013a, infrastructure-repo-argocd)

| Image | Shows | Source | Captured | Redactions |
|---|---|---|---|---|
| `runner-tests-01.png` | Terminal rendering of `../evidence.log`: the exit codes of the suites, the number of test cases, the deliberate defects caught and the static checks | `experiments/tests/evidence.sh` (`scripts/evidence/term_shot.py`) | 2026-12-19 | none needed: the log holds no host name, user name or path (the leak scan of the evidence found none) |

The images are presentation only; the evidence is the data they show (`tables.md` and the files it names).
