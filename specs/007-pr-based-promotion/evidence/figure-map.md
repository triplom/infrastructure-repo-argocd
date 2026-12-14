# Figure map: promotion by pull request (spec 007, infrastructure-repo-argocd)

Maps every evidence artefact to its place in the thesis and the claim it supports (`docs/evidence.md`, rule 6). Numbers are never typed here: each claim refers to a table or file generated from raw data.
Thesis locations follow the issue "Thesis impact" (Ch. 5 §5.8.7 and §5.9.4, Ch. 6 methodology and threats to validity, Appendix B.10) and are confirmed when v14 is written (`ws:thesis` issues). The evidence plan (E1 to E8) is in `../plan.md`.

| Artefact | Plan | Thesis location | Claim it supports |
|---|---|---|---|
| `tables.md` unit-test and self-test tables; `raw/unit-report.json`, `raw/unit-selftest.log` | E1 | Ch. 5 §5.8.7; Appendix B.10 | A promotion is a defined, idempotent, minimal Git change (only the `newTag` lines of the target overlay); only dev to qa and qa to prod; only immutable tags; each of eight deliberate defects of the script is caught |
| `tables.md` sequence and running tables; `sequence.csv`, `running.csv` | E2 | Ch. 5 §5.9.4; Ch. 6 §6.1.2 | After each merge only the target cluster moves; at the end the three overlays and the three running digests agree; the minutes between merge and deployment are ArgoCD's polling, the apply takes seconds |
| `tables.md` pull-request table; `prs/pr-*.json`, `prs/pr-*.diff` | E3 | Ch. 5 §5.8.7 | The promotion is a reviewable pull request that changes one line (the target overlay's `newTag`) and carries the labels `promotion` and `env:<to>` |
| `tables.md` static-properties table; `raw/static-checks.log` | E4 | Ch. 5 §5.8.7; Ch. 6 threats to validity | The workflow holds no cluster credential (no kubeconfig, no ArgoCD CLI, no context switch, no masked failure, no `[skip ci]`, no secret but its own token, pinned actions, inputs through the environment) |
| `gate/tables.md` (tables 1 to 5); `gate/checks.tsv`, `gate/ci/run-*/`, `gate/prs/pr-*.json`, `gate/raw/settings-*/`, `gate/raw/pr-runs.json`, `gate/screenshots/gate-*.png` | E5 | Ch. 5 §5.9.4; Ch. 6 threats to validity | The REAL workflow on GitHub: with "workflows may create pull requests" off it fails loudly and removes its branch; its token holds only `Contents: write` and `PullRequests: write`; its pull requests are opened by the bot, labelled, one line; on a protected throw-away branch a qa pull request is mergeable at once while the prod pull request is BLOCKED (a normal merge is refused) until the code owner approves in the UI, after which it merges; the settings are reverted. By the owner's decision `main` is NOT protected (so that `ci-pipeline.yaml` keeps committing dev tags): the gate is demonstrated, not enforced on `main` (stated limit) |
| `tables.md` negative and stub-test tables; `checks.tsv`, `raw/stub-test.log`, `raw/stub-selftest.log` | E6 | Appendix B.10 | `open-pr.sh` fails loudly and leaves nothing behind (a refused pull request removes the pushed branch; a failed check creates no label, no branch; no local branch is left); every pre-flight refusal; eight deliberate defects of the script are caught |
| `../../../docs/promotion.md`, `../../../docs/decisions/007-promotion-pull-request.md` | E7 | Ch. 5; Ch. 6 threats to validity | Why a pull request opened by the workflow token with a code-owner gate, rather than a stored token or a direct commit; the trade-off of letting a workflow create pull requests; why `main` is left unprotected |
| `screenshots/promotion-*.png`, `promotion.log`, `ci/` , `screenshots/ci-promotion-checks-01.png` | E8 | Appendix B (cited, not printed) | Terminal rendering and complete transcript of the live test; the static checks, unit tests and stub test on a hosted runner |
| `env-manifest.json` | E1 | Ch. 4 §4.x environment | Tool versions, pins and commit of the run |
| `screenshots/README.md`, `SHA256SUMS` | - | Appendix E | What each image shows; integrity of the evidence files |

## Notes
- **Merge to Healthy** has two parts: the time until the Application of the target cluster *compared the merge commit* (ArgoCD's own polling, variant A of spec 006; the test nudges nothing) and the time from then until the application is Synced and Healthy. The resolution is 5 s (the test polls every 5 s). One sample per promotion: a demonstration of the mechanism, not a latency distribution (the distribution of the polling delay is in spec 006).
- **The baseline** of the live test is a real older release (`app2:sha-9422a87`, built in 2025, answers `/health` with 200) in `qa` and `prod`, with the current tag in `dev`: no image was built and no tag invented. The base branch of the test is a copy of `main` (`promo-test-<time>`) that the roots followed and that was deleted at the end; `main` was not touched.
- **The pull requests of the test were opened by the experimenter's token**, not by the workflow token (the workflow cannot be dispatched before it is on `main`); `open-pr.sh` is the same script the workflow runs. What the workflow adds (its permissions, the absence of credentials) is shown by the static checks; its real run follows the merge.
- **The gate evidence (`gate/`) took three runs**: the first was stopped by a transient network timeout after it had already shown the workflow failing loudly with the setting off (it reverted everything by itself); the second failed two checks that expected the wrong GitHub signal (the review decision stays empty when the branch requires no approving review by count; the block is the merge state BLOCKED); the third, kept, passed (26 checks in phase 1, 12 in phase 2). The traces of the earlier runs on the public repository are closed pull requests (#57 to #59) on deleted branches. The approval of the production pull request was made by the owner in the GitHub UI; the script never approves and never uses `--admin`.
- **Not tested**: that an approval by `github-actions[bot]` does not satisfy the code-owner rule (it would need a second workflow that approves); it follows from CODEOWNERS naming a user, and is stated as a design property.
- **First run superseded**: an earlier run of the same test (48 checks) showed that the promotion pull requests had no labels because the labels did not exist; that is fixed and recorded in the checklist (finding 4).
- Everything the test created on GitHub (the base branch, the promotion branches, the labels) and the clusters were removed at its end; the checks assert it.

## Reproduce

```bash
git checkout <commit in env-manifest.json>
gh auth login -s repo        # the experimenter's login stays on the host
make promote-evidence OTHER=<path of the push repository>      # needs the owner's go-ahead (a throw-away branch and two pull requests on the public repository); about 35 minutes
sha256sum -c specs/007-pr-based-promotion/evidence/SHA256SUMS
```
