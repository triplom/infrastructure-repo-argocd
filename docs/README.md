# Documentation index

The pull scenario of the thesis: ArgoCD reconciles each KIND cluster from this repository. The push scenario lives in `infrastructure-repo`; the files both share are listed in [parity.md](parity.md).

| Document | What it says |
|---|---|
| [research-design.md](research-design.md) | The research design of thesis v14: questions, scenarios, what is measured |
| [kind-clusters.md](kind-clusters.md) | The three KIND clusters, their ports and kubeconfig files (spec 002) |
| [images.md](images.md), [app-contract.md](app-contract.md) | Content-addressed images and the contract an application meets (specs 003, 006a) |
| [argocd.md](argocd.md) | ArgoCD v3.4.16, the bootstrap and the root application (specs 004, 005) |
| [platform-argocd.md](platform-argocd.md) | The platform and the monitoring stack through ArgoCD: what is installed, in which order, how it is tested (spec 008) |
| [detection.md](detection.md) | Change detection: polling as installed, or a webhook through a relay (spec 006) |
| [promotion.md](promotion.md) | Promotion dev, qa, prod by pull request (spec 007) |
| [events.md](events.md) | The timing events of a change, `gitops-events/1`, shared with the push scenario |
| [versions.md](versions.md) | Every pinned version, generated from `versions.env` |
| [ci-gates.md](ci-gates.md), [CONTRIBUTING.md](CONTRIBUTING.md) | The quality gates and how to contribute |
| [evidence.md](evidence.md) | What evidence is kept for the thesis and how it is produced |
| [decisions/](decisions/) | One record per design decision: 005 Helm-rendered Applications, 006 detection, 007 promotion, 008 platform and monitoring |
| [security/](security/) | The history rewrite of 2026-12-08 |
| [KIND-NETWORK-FIX-REPORT.md](KIND-NETWORK-FIX-REPORT.md) | The report on the first network problems of the KIND clusters (historical) |

The specifications and their evidence are in `specs/`.
