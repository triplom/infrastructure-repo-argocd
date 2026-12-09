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
	@echo "  setup-argocd        Install ArgoCD on current cluster"
	@echo "  bootstrap-argocd    Bootstrap ArgoCD with root application"
	@echo "  get-argocd-password Get the ArgoCD admin password"
	@echo "  port-forward-argocd Port forward ArgoCD UI to localhost:8080"
	@echo "  github-setup	     Setup GitHub Container Registry access"
	@echo "  clean-clusters      Delete all KIND clusters (same as kind-down)"
	@echo "  setup-monitoring    Setup monitoring stack on current cluster"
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

# ArgoCD setup
.PHONY: setup-argocd
setup-argocd:
	@echo "Installing ArgoCD..."
	kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
	kubectl apply -n argocd -k infrastructure/argocd/base
	@echo "ArgoCD installed successfully!"

# Bootstrap ArgoCD with root application
.PHONY: bootstrap-argocd
bootstrap-argocd:
	@echo "Bootstrapping ArgoCD with root application..."
	kubectl apply -f infrastructure/argocd/applications/root.yaml
	@echo "Bootstrapping complete! Check ArgoCD UI for progress."

# Get ArgoCD admin password
.PHONY: get-argocd-password
get-argocd-password:
	@echo "ArgoCD initial admin password:"
	@kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d
	@echo ""

# Port forward ArgoCD UI
.PHONY: port-forward-argocd
port-forward-argocd:
	@echo "Port forwarding ArgoCD server to http://localhost:8080"
	kubectl port-forward svc/argocd-server -n argocd 8080:443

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

# Setup monitoring
.PHONY: setup-monitoring
setup-monitoring:
	@echo "Setting up monitoring stack..."
	kubectl create namespace monitoring --dry-run=client -o yaml | kubectl apply -f -
	kubectl apply -k infrastructure/monitoring/overlays/dev
	@echo "Monitoring stack installed!"

# Setup ingress
.PHONY: setup-ingress
setup-ingress:
	@echo "Setting up ingress controller..."
	kubectl apply -k infrastructure/ingress-nginx/overlays/dev
	@echo "Ingress controller installed!"

# Setup cert-manager
.PHONY: setup-cert-manager
setup-cert-manager:
	@echo "Setting up cert-manager..."
	kubectl apply -k infrastructure/cert-manager/overlays/dev
	@echo "Cert-manager installed!"

# Setup all infrastructure on current cluster
.PHONY: setup-infra
setup-infra: setup-ingress setup-cert-manager setup-monitoring setup-argocd
	@echo "All infrastructure components installed!"

# Port forward Grafana
.PHONY: port-forward-grafana
port-forward-grafana:
	@echo "Port forwarding Grafana to http://localhost:3000"
	kubectl port-forward svc/monitoring-grafana -n monitoring 3000:80

# Port forward application for testing
.PHONY: port-forward-app
port-forward-app:
	@echo "Port forwarding app1 to http://localhost:8081"
	kubectl port-forward svc/app1 -n app1-dev 8081:80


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
