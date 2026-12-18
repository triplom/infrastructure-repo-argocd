# File: Makefile

# Variables
SHELL := /bin/bash
CLUSTERS := dev-cluster qa-cluster prod-cluster

# Help target
.PHONY: help
help:
	@echo "GitOps Infrastructure Management"
	@echo ""
	@echo "Usage:"
	@echo "  make <target>"
	@echo ""
	@echo "Targets:"
	@echo "  setup-clusters      Create KIND clusters for all environments (same as kind-up)"
	@echo "  kind-up             Create the dev, qa and prod KIND clusters (idempotent)"
	@echo "  kind-verify         Check that the KIND clusters are healthy"
	@echo "  kind-down           Delete the KIND clusters and their kubeconfig files"
	@echo "  kind-test           Lifecycle test of the KIND scripts (ALL=1 for all three clusters)"
	@echo "  kind-evidence       Full lifecycle run that writes the thesis evidence (docs/evidence.md)"
	@echo "  images-plan         Which images would be built and which reused"
	@echo "  images-build        Build and smoke-test the missing images locally (no publish)"
	@echo "  images-test         Static checks, self-test and build-flow test of the image pipeline"
	@echo "  images-evidence     Thesis evidence of the image pipeline (docs/evidence.md)"
	@echo "  deps-evidence       Thesis evidence of the automated dependency updates (spec 003b)"
	@echo "  argocd-up           Install the pinned ArgoCD in the KIND clusters (ENVS="dev" for one; default all three)"
	@echo "  argocd-down         Remove ArgoCD from the KIND clusters (ENVS=...)"
	@echo "  argocd-test         Static checks and bootstrap test on dev (ALL=1 for all three clusters)"
	@echo "  argocd-evidence     Bootstrap test of all three clusters that writes the thesis evidence (docs/evidence.md)"
	@echo "  argocd-port-forward Port forward the ArgoCD UI of ENV (default dev) to http://127.0.0.1:8080"
	@echo "  argocd-root         Start the root application of each cluster (ENVS=...; REVISION=<pushed branch or tag>, default main)"
	@echo "  argocd-root-test    Static checks, self-test and acceptance test of the root application on a throw-away dev-cluster"
	@echo "  argocd-root-evidence  Acceptance test of all three clusters with the control, writing the thesis evidence"
	@echo "  detection-set       Variant A or B of the change detection (DETECTION=poll|webhook, ENVS=...)"
	@echo "  detection-status    JSON per cluster: recorded variant against the live settings"
	@echo "  detection-test      Static checks, stub test and acceptance test without GitHub (ALL=1 for three clusters)"
	@echo "  detection-evidence  The real GitHub run with the latency distributions (needs gh and the owner's go-ahead)"
	@echo "  promote-test        Static checks, unit tests, stub test of open-pr.sh and their self-tests (no GitHub, no cluster)"
	@echo "  promote-live        Live promotion dev>qa>prod through real pull requests on a throw-away branch (needs gh and the owner's go-ahead)"
	@echo "  promote-evidence    The same, writing the thesis evidence (docs/evidence.md)"
	@echo "  promote-gate        The REAL promote.yaml and the review gate on a protected throw-away branch (PHASE=gate|finish|abort; needs gh and the owner's go-ahead)"
	@echo "  github-setup	     Setup GitHub Container Registry access"
	@echo "  clean-clusters      Delete all KIND clusters (same as kind-down)"
	@echo "  platform-checks     Static checks of the platform and monitoring layers, the chart digests and their stub test (no cluster)"
	@echo "  platform-test       Live test of the platform and monitoring layers on a throw-away dev-cluster (ALL=1: dev, qa and prod, one after the other)"
	@echo "  platform-evidence   The same for dev, qa and prod one after the other, writing the thesis evidence (docs/evidence.md)"
	@echo "  port-forward-grafana  Port forward the Grafana of ENV (default dev) to http://127.0.0.1:3000"
	@echo "  gates               Install pinned tools and run the quality gates (also: make test)"

# KIND clusters (spec 002): pinned versions, idempotent, one kubeconfig per cluster under .kube/, ~/.kube/config untouched
.PHONY: kind-up kind-down kind-verify kind-test kind-evidence
kind-up:
	./scripts/ci/install-tools.sh smoke
	./kind/setup-kind.sh

kind-verify:
	./kind/setup-kind.sh --verify

kind-down:
	./kind/teardown-kind.sh

# Create, verify, re-run and delete dev-cluster (needs Docker; refuses to run if dev-cluster exists). make kind-test ALL=1 tests all three.
kind-test:
	./scripts/ci/install-tools.sh smoke
	bash kind/tests/lifecycle.sh $(if $(ALL),--all,)

# Thesis evidence of spec 002 (docs/evidence.md): all three clusters from zero, 60 s idle sample, full transcript, tables, screenshots.
# Run from a clean, committed tree. OTHER=<path of the other scenario repository> records its commit in the manifest.
kind-evidence:
	./scripts/ci/install-tools.sh all
	bash kind/tests/lifecycle.sh --all --settle 60 --evidence specs/002-kind-cluster-provisioning/evidence $(if $(OTHER),--other $(OTHER),)

# Setup all clusters
.PHONY: setup-clusters
setup-clusters: kind-up

# ArgoCD (spec 004): pinned install per KIND cluster, by kubeconfig file only (never the current context). See docs/argocd.md.
ENVS ?=
ENV ?= dev
.PHONY: argocd-up argocd-down argocd-test argocd-evidence argocd-port-forward
argocd-up:
	./scripts/ci/install-tools.sh all
	./argocd/bootstrap.sh $(ENVS)

argocd-down:
	./scripts/ci/install-tools.sh smoke
	./argocd/teardown.sh $(ENVS)

argocd-test:
	./scripts/ci/install-tools.sh all
	./argocd/tests/static-checks.sh
	./argocd/tests/static-checks.sh --self-test
	./argocd/tests/bootstrap.sh $(if $(ALL),--all,)

# Thesis evidence of spec 004 (docs/evidence.md): needs a clean committed tree and no existing cluster. OTHER=<other scenario repository>.
ARGOCD_EVIDENCE_DIR ?= specs/004-argocd-bootstrap/evidence
argocd-evidence:
	./scripts/ci/install-tools.sh all
	./argocd/tests/bootstrap.sh --all --evidence $(ARGOCD_EVIDENCE_DIR) --settle 60 $(if $(OTHER),--other $(OTHER),)

argocd-port-forward:
	@echo "ArgoCD of $(ENV)-cluster on http://127.0.0.1:8080 (login: docs/argocd.md)"
	kubectl --kubeconfig .kube/$(ENV)-cluster.kubeconfig -n argocd port-forward --address 127.0.0.1 svc/argocd-server 8080:80

# Root application (spec 005): the chart root-app/ for the environment of each cluster. ArgoCD reads GitHub, so REVISION must be pushed. See docs/argocd.md.
REVISION ?= main
.PHONY: argocd-root argocd-root-test argocd-root-evidence
argocd-root:
	./scripts/ci/install-tools.sh smoke
	./argocd/root.sh --revision $(REVISION) $(ENVS)

argocd-root-test:
	./scripts/ci/install-tools.sh all
	./argocd/tests/static-checks.sh
	./argocd/tests/static-checks.sh --self-test
	./argocd/tests/root.sh --revision $(REVISION) $(if $(ALL),--all,) $(if $(CONTROL),--control,)

# Change detection (spec 006): variant A (poll) or B (webhook through a relay). See docs/detection.md.
DETECTION ?= poll
.PHONY: detection-set detection-status detection-test detection-evidence
detection-set:
	./scripts/ci/install-tools.sh smoke
	./argocd/set-detection.sh $(DETECTION) $(ENVS)

detection-status:
	./argocd/set-detection.sh --status $(ENVS)

# Without GitHub (what CI runs). ALL=1 for three clusters. The real GitHub run: make detection-evidence (needs gh, the owner's go-ahead).
detection-test:
	./scripts/ci/install-tools.sh all
	./argocd/tests/static-checks.sh
	./argocd/tests/static-checks.sh --self-test
	./argocd/tests/detection_stub_test.sh
	./argocd/tests/detection.sh $(if $(ALL),--all,)

DETECTION_EVIDENCE_DIR ?= specs/006-change-detection-variants/evidence
detection-evidence:
	./scripts/ci/install-tools.sh all
	./argocd/tests/detection.sh --github --evidence $(DETECTION_EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

# Promotion by pull request (spec 007). See docs/promotion.md.
.PHONY: promote-test promote-live promote-evidence promote-gate
promote-test:
	./scripts/ci/install-tools.sh all
	./argocd/tests/static-checks.sh
	./argocd/tests/static-checks.sh --self-test
	python3 scripts/promote/tests/test_promote.py
	python3 scripts/promote/tests/test_promote.py --self-test
	python3 argocd/tests/promotion_stub_test.py
	python3 argocd/tests/promotion_stub_test.py --self-test

# Opens real pull requests against a throw-away branch of the repository (main is never touched); needs the owner's go-ahead.
promote-live:
	./scripts/ci/install-tools.sh all
	./argocd/tests/promotion.sh --github

# The real workflow and the review gate (spec 007): changes repository settings for the duration of the run and reverts them; the owner approves the
# production pull request in the GitHub UI between PHASE=gate and PHASE=finish. main is never protected.
PROMOTION_GATE_EVIDENCE_DIR ?= specs/007-pr-based-promotion/evidence/gate
PHASE ?= gate
promote-gate:
	./scripts/ci/install-tools.sh gates
	./argocd/tests/promotion_gate.sh --github --evidence $(PROMOTION_GATE_EVIDENCE_DIR) --phase $(PHASE) $(if $(OTHER),--other $(OTHER),)

PROMOTION_EVIDENCE_DIR ?= specs/007-pr-based-promotion/evidence
promote-evidence:
	./scripts/ci/install-tools.sh all
	./argocd/tests/promotion.sh --github --evidence $(PROMOTION_EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

# Thesis evidence of spec 005 (docs/evidence.md): clean committed and pushed tree, no existing cluster. OTHER=<other scenario repository>.
ROOT_EVIDENCE_DIR ?= specs/005-app-of-apps-redesign/evidence
argocd-root-evidence:
	./scripts/ci/install-tools.sh all
	./argocd/tests/root.sh --all --control --revision $(REVISION) --evidence $(ROOT_EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

# Setup GitHub Container Registry
.PHONY: github-setup
setup-registry:
	@if [ -z "$$GITHUB_PAT" ]; then \
		echo "Error: GITHUB_PAT environment variable not set"; \
		echo "Usage: GITHUB_PAT=<your_token> make setup-registry"; \
		exit 1; \
	fi
	@echo "Setting up GitHub Container Registry..."
	@chmod +x infrastructure/github-registry/setup-registry.sh
	@./infrastructure/github-registry/setup-registry.sh
	@echo "Registry setup complete!"

# Clean all clusters
.PHONY: clean-clusters
clean-clusters: kind-down

# Platform and monitoring through ArgoCD (spec 008): pinned charts, vendored Gateway API CRDs. See docs/platform-argocd.md.
PLATFORM_EVIDENCE_DIR ?= specs/008-platform-and-monitoring/evidence
.PHONY: platform-checks platform-test platform-evidence
platform-checks:
	./scripts/ci/install-tools.sh gates
	./argocd/tests/static-checks.sh
	./argocd/tests/static-checks.sh --self-test
	./argocd/verify-charts.sh
	python3 argocd/tests/verify_charts_test.py
	python3 argocd/tests/verify_charts_test.py --self-test

platform-test:
	./scripts/ci/install-tools.sh all
	./argocd/tests/platform.sh --revision $(REVISION) $(if $(ALL),--all,)

platform-evidence:
	./scripts/ci/install-tools.sh all
	./argocd/tests/platform.sh --all --control --revision $(REVISION) --evidence $(PLATFORM_EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

# Port forward Grafana (the password is in the Secret grafana-admin of the namespace monitoring; docs/platform-argocd.md)
.PHONY: port-forward-grafana
port-forward-grafana:
	@echo "Grafana of $(ENV)-cluster on http://127.0.0.1:3000"
	kubectl --kubeconfig .kube/$(ENV)-cluster.kubeconfig -n monitoring port-forward --address 127.0.0.1 svc/kube-prometheus-stack-grafana 3000:80

# Port forward application for testing
.PHONY: port-forward-app
port-forward-app:
	@echo "app1 of $(ENV)-cluster on http://127.0.0.1:8081"
	kubectl --kubeconfig .kube/$(ENV)-cluster.kubeconfig -n app1-$(ENV) port-forward --address 127.0.0.1 svc/app1 8081:80


# Images (spec 003): content-addressed tags, build what is missing, smoke-test, never publish from here (CI publishes). See docs/images.md.
.PHONY: images-plan images-build images-test images-evidence deps-evidence
images-plan:
	bash scripts/images/build.sh --plan

images-build:
	bash scripts/images/build.sh

images-test:
	bash scripts/images/static-checks.sh
	bash scripts/images/static-checks.sh --self-test
	bash scripts/images/tests/build-flow.sh
	bash scripts/images/tests/overlay-commit.sh

# Thesis evidence of spec 003 (docs/evidence.md): needs published images and a clean committed tree. OTHER=<other scenario repository>.
EVIDENCE_DIR ?= specs/003-ghcr-ci-pipeline/evidence
images-evidence:
	./scripts/ci/install-tools.sh all
	bash scripts/images/tests/images-evidence.sh --evidence $(EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

DEPS_EVIDENCE_DIR ?= specs/003b-dependency-updates/evidence
deps-evidence:
	./scripts/ci/install-tools.sh all
	bash scripts/images/tests/deps-evidence.sh --evidence $(DEPS_EVIDENCE_DIR) $(if $(OTHER),--other $(OTHER),)

# Quality gates (constitution principle VI, spec 001). Failures are never masked.
.PHONY: gates test
gates:
	./scripts/ci/install-tools.sh gates
	python3 scripts/ci/quality_gates.py

# No application unit tests exist yet (documented gap, spec 001): tests = gates + static checks of the KIND toolkit (spec 002).
test: gates
	bash kind/tests/static-checks.sh
	bash kind/tests/static-checks.sh --self-test
	bash scripts/images/static-checks.sh
	bash scripts/images/static-checks.sh --self-test
	bash scripts/parity-check.sh --self-test
