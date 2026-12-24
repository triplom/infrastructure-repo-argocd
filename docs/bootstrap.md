# Bootstrap from an empty host

The commands that build the whole `dev` environment (cluster, ArgoCD, platform, monitoring, applications) from nothing. The scenario `bootstrap` of the runner (spec 013f) clones this repository, checks that the block of its treatment below names exactly the commands it is about to run, runs them one by one and times them: a change here is a change of what is measured.

## The host
Linux with Docker, `git`, `curl`, `python3`, `tar`, `sha256sum`, `awk`, `sed` and the coreutils. Nothing of the cluster is needed beforehand: `install-tools.sh` downloads the pinned kind, kubectl and kustomize into `.tools/bin` of the clone and the scripts use them. `pull-webhook` also needs `openssl`, `jq` and a `gh` login with admin rights on the repository.

## pull-polling (ArgoCD as installed)
<!-- bootstrap:pull-polling -->
```bash
git clone https://github.com/triplom/infrastructure-repo-argocd.git
cd infrastructure-repo-argocd
scripts/ci/install-tools.sh smoke
kind/setup-kind.sh dev
argocd/bootstrap.sh dev
argocd/root.sh --revision main dev
```

No GitHub login is needed: the repository and the images are public.

## pull-webhook
<!-- bootstrap:pull-webhook -->
```bash
git clone https://github.com/triplom/infrastructure-repo-argocd.git
cd infrastructure-repo-argocd
scripts/ci/install-tools.sh smoke
kind/setup-kind.sh dev
argocd/bootstrap.sh dev
argocd/root.sh --revision main dev
DETECTION_DNS_WAIT=720 argocd/set-detection.sh webhook dev
```

The last command creates a webhook of the repository that points at a public quick tunnel of the cluster ([detection.md](detection.md)); `DETECTION_DNS_WAIT` allows for the late DNS records of new quick tunnels (issue #74). `argocd/set-detection.sh poll dev` removes it again.

## Afterwards
The applications answer at `https://app1-dev.gitops.local:8443` (and `app2-dev`, `php-web-app-dev`, `grafana-dev`) with the certificate of the cluster's own CA. Remove the cluster with `kind/teardown-kind.sh dev`.
