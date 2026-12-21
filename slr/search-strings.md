# Search strings

Date range filter in every database: 2019-2026. Fields: title, abstract, keywords (adapt to each database syntax).

## S1 core
```
("GitOps" OR "Argo CD" OR "ArgoCD" OR "Argo-CD" OR "Flux CD" OR "FluxCD" OR "OpenGitOps") AND ("Kubernetes" OR "cloud-native" OR "cloud native" OR "container orchestration")
```

## S2 DevOps / continuous deployment
```
("GitOps" OR "Argo CD" OR "ArgoCD") AND ("DevOps" OR "continuous deployment" OR "continuous delivery" OR "CI/CD")
```

## S3 pull vs push
```
("GitOps" OR "Argo CD" OR "ArgoCD") AND ("pull-based" OR "pull based" OR "push-based" OR "push based" OR "pull model" OR "push model")
```

## S4 drift and self-healing
```
("GitOps" OR "Argo CD" OR "ArgoCD") AND ("drift" OR "configuration drift" OR "self-healing" OR "reconciliation")
```

## S5 security
```
("GitOps" OR "Argo CD" OR "ArgoCD") AND ("security" OR "supply chain" OR "secrets" OR "least privilege")
```

## S6 scalability and performance
```
("GitOps" OR "Argo CD" OR "ArgoCD") AND ("scalability" OR "multi-cluster" OR "performance" OR "latency" OR "synchronization time")
```

## S7 OpenGitOps principles
```
("OpenGitOps" OR "GitOps principles" OR "declarative desired state") AND ("Kubernetes" OR "infrastructure as code")
```

## Portuguese (PT-PT; Scopus and Google Scholar only)
```
("GitOps" OR "Argo CD") AND ("entrega contínua" OR "implantação contínua" OR "automação" OR "Kubernetes")
```
```
"GitOps" AND ("infraestrutura como código" OR "deriva de configuração" OR "implantação baseada em pull")
```

## Database syntax notes
- **Scopus:** `TITLE-ABS-KEY( ... ) AND PUBYEAR > 2018 AND PUBYEAR < 2027`
- **IEEE Xplore:** Command Search: `("All Metadata":GitOps OR "All Metadata":"Argo CD") AND ...`; filter years 2019-2026
- **ACM DL:** Advanced search, Abstract/Title/Keyword; Publication Date 2019-2026
- **Web of Science:** `TS=( ... )`; Timespan 2019-2026
- **SpringerLink:** simple query, Date published 2019-2026; note the 1000-result display cap and export in chunks
- **Google Scholar:** no parenthesis support for long queries; split by OR group and record both parts; custom range 2019-2026
