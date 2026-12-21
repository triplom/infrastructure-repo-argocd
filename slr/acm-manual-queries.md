# ACM Digital Library - manual searches (Cloudflare blocks automation)

Open https://dl.acm.org/search/advanced, connect the ISCTE VPN, set Publication Date to 2019-2026 and paste each query into Advanced Search (Title OR Abstract OR Keywords).
Record the hit counts in `search-log.csv` and export the results (BibTeX/RIS) to `exports/`.

## S1
```
[[Title: ("GitOps" OR "Argo CD" OR "ArgoCD" OR "Argo-CD" OR "Flux CD" OR "FluxCD" OR "OpenGitOps") AND ("Kubernetes" OR "cloud-native" OR "cloud native" OR "container orchestration")] OR [Abstract: ("GitOps" OR "Argo CD" OR "ArgoCD" OR "Argo-CD" OR "Flux CD" OR "FluxCD" OR "OpenGitOps") AND ("Kubernetes" OR "cloud-native" OR "cloud native" OR "container orchestration")] OR [Keywords: ("GitOps" OR "Argo CD" OR "ArgoCD" OR "Argo-CD" OR "Flux CD" OR "FluxCD" OR "OpenGitOps") AND ("Kubernetes" OR "cloud-native" OR "cloud native" OR "container orchestration")]]
```

## S2
```
[[Title: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("DevOps" OR "continuous deployment" OR "continuous delivery" OR "CI/CD")] OR [Abstract: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("DevOps" OR "continuous deployment" OR "continuous delivery" OR "CI/CD")] OR [Keywords: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("DevOps" OR "continuous deployment" OR "continuous delivery" OR "CI/CD")]]
```

## S3
```
[[Title: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("pull-based" OR "pull based" OR "push-based" OR "push based" OR "pull model" OR "push model")] OR [Abstract: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("pull-based" OR "pull based" OR "push-based" OR "push based" OR "pull model" OR "push model")] OR [Keywords: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("pull-based" OR "pull based" OR "push-based" OR "push based" OR "pull model" OR "push model")]]
```

## S4
```
[[Title: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("drift" OR "configuration drift" OR "self-healing" OR "reconciliation")] OR [Abstract: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("drift" OR "configuration drift" OR "self-healing" OR "reconciliation")] OR [Keywords: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("drift" OR "configuration drift" OR "self-healing" OR "reconciliation")]]
```

## S5
```
[[Title: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("security" OR "supply chain" OR "secrets" OR "least privilege")] OR [Abstract: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("security" OR "supply chain" OR "secrets" OR "least privilege")] OR [Keywords: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("security" OR "supply chain" OR "secrets" OR "least privilege")]]
```

## S6
```
[[Title: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("scalability" OR "multi-cluster" OR "performance" OR "latency" OR "synchronization time")] OR [Abstract: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("scalability" OR "multi-cluster" OR "performance" OR "latency" OR "synchronization time")] OR [Keywords: ("GitOps" OR "Argo CD" OR "ArgoCD") AND ("scalability" OR "multi-cluster" OR "performance" OR "latency" OR "synchronization time")]]
```

## S7
```
[[Title: ("OpenGitOps" OR "GitOps principles" OR "declarative desired state") AND ("Kubernetes" OR "infrastructure as code")] OR [Abstract: ("OpenGitOps" OR "GitOps principles" OR "declarative desired state") AND ("Kubernetes" OR "infrastructure as code")] OR [Keywords: ("OpenGitOps" OR "GitOps principles" OR "declarative desired state") AND ("Kubernetes" OR "infrastructure as code")]]
```

## P1
```
[[Title: ("GitOps" OR "Argo CD") AND ("entrega contínua" OR "implantação contínua" OR "automação" OR "Kubernetes")] OR [Abstract: ("GitOps" OR "Argo CD") AND ("entrega contínua" OR "implantação contínua" OR "automação" OR "Kubernetes")] OR [Keywords: ("GitOps" OR "Argo CD") AND ("entrega contínua" OR "implantação contínua" OR "automação" OR "Kubernetes")]]
```

## P2
```
[[Title: "GitOps" AND ("infraestrutura como código" OR "deriva de configuração" OR "implantação baseada em pull")] OR [Abstract: "GitOps" AND ("infraestrutura como código" OR "deriva de configuração" OR "implantação baseada em pull")] OR [Keywords: "GitOps" AND ("infraestrutura como código" OR "deriva de configuração" OR "implantação baseada em pull")]]
```

