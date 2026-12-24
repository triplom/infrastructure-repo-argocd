# The defects register (spec 013f)

Every finding of the two baselines (`specs/000-sdd-bootstrap/baseline.md` of each repository), once, with what became of it. **closed**: fixed, with where to see it (`push:` is a path of the push repository). **accepted**: kept on purpose, with what it means for the thesis. **carried**: to the named spec or issue. Each row was checked against `main` of both repositories on 2026-12-24, after the unused leftovers were removed (#98, push#66). `experiments/defects_check.py` and the static checks refuse a missing or repeated finding and a path that is not there.

| ID | Status | Why | Evidence | Threat, or carried to |
|---|---|---|---|---|
| L-01 | closed | One pipeline publishes images (`build-images.yaml`, called by the CI pipeline), to GHCR only. | `specs/003-ghcr-ci-pipeline/evidence/checks.tsv`, `scripts/images/static_checks.py` |  |
| L-02 | closed | Images are tagged `sha-` and the tree hash of their sources; the lint refuses `latest`. | `specs/003-ghcr-ci-pipeline/evidence/tags.tsv`, `scripts/ci/quality_gates.py` |  |
| L-03 | closed | Every overlay holds an immutable tag; promotion moves it by pull request. | `specs/007-pr-based-promotion/evidence/tables.md`, `scripts/images/static_checks.py` |  |
| L-04 | closed | No workflow of the pull treatment holds credentials of an experiment cluster. | `specs/007-pr-based-promotion/evidence/checks.tsv`, `scripts/images/static_checks.py` |  |
| L-05 | closed | No simulation mode and no masked failure; the last ones were in unused registry scripts (#98). | `scripts/ci/quality_gates.py`, `.quality-gates/known-failures.txt` |  |
| L-06 | closed | Tools, charts and images are pinned with their checksums or digests. | `versions.env`, `.quality-gates/known-failures.txt` |  |
| L-07 | closed | Each AppProject names its repositories, destinations and kinds; no wildcard. | `specs/005-app-of-apps-redesign/evidence/tables.md`, `argocd/tests/platform_checks.py` |  |
| L-08 | closed | One root application renders the children; the old charts and ApplicationSets are gone. | `specs/005-app-of-apps-redesign/evidence/converge.csv`, `argocd/tests/root_checks.py` |  |
| L-09 | closed | One monitoring definition (kube-prometheus-stack, applied by ArgoCD). | `specs/008-platform-and-monitoring/evidence/tables.md`, `argocd/tests/platform_checks.py` |  |
| L-10 | closed | Both repositories keep the same sources in `src/`, byte for byte. | `specs/003-ghcr-ci-pipeline/evidence/parity.txt`, `scripts/parity-files.txt` |  |
| L-11 | closed | The children follow an explicit revision and belong to the project of their layer. | `specs/005-app-of-apps-redesign/evidence/tables.md`, `root-app/templates/_helpers.tpl` |  |
| L-12 | closed | Quality gates and static checks run in CI; the helper scripts in the root are gone. | `.github/workflows/quality-gates.yaml`, `specs/008-platform-and-monitoring/evidence/raw/known-failures-after.txt` |  |
| L-13 | closed | The pull treatment records the events of the shared schema. | `specs/009-pull-instrumentation/evidence/tables.md`, `specs/009-pull-instrumentation/evidence/real-polling` |  |
| L-14 | closed | The pull treatment uses no self-hosted runner; its registration script is removed (#98). | `scripts/images/static_checks.py` |  |
| L-15 | accepted | The history was rewritten and the credentials are revoked or unused (#32). GitHub still serves the old commits by SHA until its support purges them. | `docs/security/history-rewrite-2026-12-08.md` | The public repository still serves revoked credentials by SHA: the thesis must not say its history is free of secrets, and cites commits of the rewritten history only. |
| L-16 | closed | No script or workflow switches the current context; the lint refuses it. | `scripts/ci/quality_gates.py`, `.quality-gates/known-failures.txt` |  |
| L-17 | closed | Every kustomization builds. | `scripts/ci/quality_gates.py`, `.quality-gates/known-failures.txt` |  |
| L-18 | accepted | CustomResourceDefinitions have no published schema, so kubeconform skips them. | `scripts/ci/quality_gates.py` | The gates do not validate CustomResourceDefinitions; only the API server does, at installation. |
| L-19 | closed | Every YAML file passes yamllint with the configuration of the repository. | `.yamllint.yaml`, `.quality-gates/known-failures.txt` |  |
| L-20 | closed | shellcheck passes; the last warning was in an unused registry script (#98). | `scripts/ci/quality_gates.py`, `.quality-gates/known-failures.txt` |  |
| L-21 | closed | actionlint passes, including the shell steps of the workflows. | `scripts/ci/quality_gates.py`, `.quality-gates/known-failures.txt` |  |
| L-22 | closed | No configuration mounts a file of the host. | `specs/002-kind-cluster-provisioning/evidence/checks.tsv`, `kind/tests/static-checks.sh` |  |
| L-23 | closed | The script of the clusters was rewritten and is the same in both repositories. | `specs/002-kind-cluster-provisioning/evidence/checks.tsv`, `scripts/parity-files.txt` |  |
| L-24 | closed | The configuration of the learning cluster is removed. | `specs/002-kind-cluster-provisioning/evidence/checks.tsv`, `kind/tests/static-checks.sh` |  |
| L-25 | closed | Actions are pinned by commit SHA. | `scripts/images/static_checks.py` |  |
| L-26 | closed | One program per application, the same in both repositories. | `specs/003-ghcr-ci-pipeline/evidence/parity.txt`, `scripts/parity-files.txt` |  |
| L-27 | accepted | The PHP application of the thesis v13 could not be built as an immutable image pair; a small PHP application stands in for it. | `docs/app-contract.md`, `src/php-web-app` | The third application is a small PHP stand-in without a database: the results say nothing about a large application such as the Sylius one of the thesis v13. |
| L-28 | closed | Every overlay sets its image and an immutable tag; the bases name no tag. | `specs/003-ghcr-ci-pipeline/evidence/tags.tsv`, `scripts/images/static_checks.py` |  |
| L-29 | closed | Gateway API (Traefik) and cert-manager replace ingress-nginx. | `specs/008-platform-and-monitoring/evidence/https.csv`, `specs/008-platform-and-monitoring/evidence/tables.md` |  |
| P-01 | closed | Images go to GHCR only. | `push:specs/003-ghcr-image-pipeline/evidence/registry-facts.jsonl`, `scripts/images/static_checks.py` |  |
| P-02 | closed | The tag is the tree hash of the sources, computed once and applied as computed. | `push:specs/003-ghcr-image-pipeline/evidence/tags.tsv`, `push:specs/005-push-cd-workflows/evidence/checks.tsv` |  |
| P-03 | closed | The jobs that reach a cluster run on the self-hosted runner. | `push:specs/004-runner-and-credentials/evidence/checks.tsv` |  |
| P-04 | closed | No simulation mode: a missing kubeconfig fails the job. | `push:specs/005-push-cd-workflows/evidence/negative.csv`, `push:scripts/ci/quality_gates.py` |  |
| P-05 | closed | No masked failure; the last ones were in unused registry scripts (push#66). | `push:specs/005-push-cd-workflows/evidence/negative.csv`, `push:.quality-gates/known-failures.txt` |  |
| P-06 | closed | One kubeconfig file per environment on the runner; no secret holds one. | `push:specs/004-runner-and-credentials/evidence/checks.tsv` |  |
| P-07 | closed | The workflow commits the new tags before it applies them. | `push:specs/005-push-cd-workflows/evidence/sequence.csv` |  |
| P-08 | closed | Tools, charts and images are pinned; the last mutable references were in unused files (push#66). | `push:versions.env`, `push:.quality-gates/known-failures.txt` |  |
| P-09 | closed | The platform is applied from the repository, pinned, by a workflow. | `push:specs/006-platform-components/evidence/real` |  |
| P-10 | carried | The host ports of the repositories differ from those of the thesis v13 appendix. | `push:docs/kind-clusters.md` | #24 (appendices regenerated from the release tag) |
| P-11 | closed | `make test` runs the gates and the static checks and masks nothing. | `push:Makefile` |  |
| P-12 | closed | The applications are app1, app2 and php-web-app. | `push:specs/003-ghcr-image-pipeline/evidence/tags.tsv`, `docs/app-contract.md` |  |
| P-13 | closed | The push treatment records the events of the shared schema. | `push:specs/008-push-instrumentation/evidence/tables.md`, `push:specs/008-push-instrumentation/evidence/real` |  |
| P-14 | closed | The runner lives outside the checkout, under an account of its own. | `push:specs/004-runner-and-credentials/evidence/isolation-gh-runner.csv`, `push:specs/004-runner-and-credentials/evidence/decommission.md` |  |
| P-15 | accepted | The history was rewritten and the credentials are revoked or dead (push#12). GitHub still serves the old commits by SHA until its support purges them. | `push:docs/security/history-rewrite-2026-12-08.md` | The public repository still serves revoked credentials by SHA: the thesis must not say its history is free of secrets, and cites commits of the rewritten history only. |
| P-16 | closed | Every overlay builds. | `push:specs/005-push-cd-workflows/evidence/checks.tsv`, `push:.quality-gates/known-failures.txt` |  |
| P-17 | closed | Every YAML file passes yamllint with the configuration of the repository. | `push:.yamllint.yaml`, `push:.quality-gates/known-failures.txt` |  |
| P-18 | closed | shellcheck passes; the last warning was in an unused registry script (push#66). | `push:.quality-gates/known-failures.txt` |  |
| P-19 | closed | actionlint passes, including the shell steps of the workflows. | `push:scripts/ci/quality_gates.py`, `push:.quality-gates/known-failures.txt` |  |
| P-20 | closed | No script, workflow or make target switches the current context; `make deploy` is removed (push#66). | `push:Makefile`, `push:.quality-gates/known-failures.txt` |  |
| P-21 | closed | The script of the clusters was rewritten: no sudo, pinned tools, a kubeconfig file per cluster. | `push:specs/002-kind-cluster-provisioning/evidence/checks.tsv`, `push:kind/setup-kind.sh` |  |
| P-22 | closed | Actions are pinned by commit SHA. | `scripts/images/static_checks.py` |  |
| P-23 | closed | One program per application, the same in both repositories. | `push:specs/003-ghcr-image-pipeline/evidence/parity.txt`, `scripts/parity-files.txt` |  |
| P-24 | accepted | As L-27: a small PHP application stands in for the one of the thesis v13. | `docs/app-contract.md` | The third application is a small PHP stand-in without a database: the results say nothing about a large application such as the Sylius one of the thesis v13. |
| P-25 | closed | Every overlay sets its image and an immutable tag; the bases name no tag. | `push:specs/003-ghcr-image-pipeline/evidence/tags.tsv`, `scripts/images/static_checks.py` |  |
| P-26 | closed | Gateway API (Traefik) and cert-manager replace ingress-nginx. | `push:specs/006-platform-components/evidence/real`, `push:specs/006a-gateway-api-routes/evidence/tables.md` |  |
