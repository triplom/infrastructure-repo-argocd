"""Static checks of the platform and monitoring layers of the root application (spec 008): chart entries against versions.env, the values files shared with the push scenario, the
order inside the layers, the projects' whitelists against the kinds that the pinned charts render, the vendored Gateway API bundle, the removed legacy parts, the bootstrap of the
Grafana Secret, the health of HTTPRoute objects.

Called by static_checks.py (run_checks). Renders with helm and kustomize from PATH; the charts come from the digest-verified cache that argocd/verify-charts.sh fills
(.tools/cache/charts, or ARGOCD_CHART_CACHE): a missing tool or chart is a failure, not a skip.
"""
import hashlib
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import yaml

import root_checks as rc

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CACHE = os.environ.get("ARGOCD_CHART_CACHE", os.path.join(REPO, ".tools", "cache", "charts"))
CRDS_DIR = "infrastructure/gateway-api-crds"
CRDS_FILE = f"{CRDS_DIR}/standard-install.yaml"
HEALTH_CM = "infrastructure/argocd/install/patches/argocd-cm.yaml"
ROUTE_KEY = "resource.customizations.health.gateway.networking.k8s.io_HTTPRoute"
WORKFLOW = ".github/workflows/argocd-platform.yaml"
CLUSTER_KINDS = {"Namespace", "CustomResourceDefinition", "ClusterRole", "ClusterRoleBinding", "MutatingWebhookConfiguration", "ValidatingWebhookConfiguration", "GatewayClass",
                 "ClusterIssuer", "APIService", "StorageClass", "PriorityClass", "IngressClass", "ValidatingAdmissionPolicy", "ValidatingAdmissionPolicyBinding"}
# kinds the live clusters needed beyond the offline render (none so far; every addition is justified in docs/decisions/008-platform-and-monitoring.md)
EXTRA_CLUSTER, EXTRA_NAMESPACED = set(), set()

PLATFORM = [
    dict(name="gateway-api-crds", path=CRDS_DIR, overlays=False, namespace="traefik", wave=0, ssa=True),
    dict(name="cert-manager", chart="cert-manager", prefix="CERT_MANAGER", values=["infrastructure/cert-manager/values.yaml"], namespace="cert-manager", wave=1, ssa=True),
    dict(name="issuers", path="infrastructure/cert-manager/issuers", overlays=False, namespace="cert-manager", wave=2, ssa=False),
    dict(name="traefik", chart="traefik", prefix="TRAEFIK", values=["infrastructure/traefik/values.yaml"], namespace="traefik", wave=3, ssa=False),
    dict(name="gateway", path="infrastructure/gateway", overlays=True, namespace="traefik", wave=4, ssa=False),
]
MONITORING = [
    dict(name="kube-prometheus-stack", chart="kube-prometheus-stack", prefix="KUBE_PROMETHEUS_STACK", values=["infrastructure/monitoring/values.yaml"], namespace="monitoring", wave=0, ssa=True),
    dict(name="metrics-server", chart="metrics-server", prefix="METRICS_SERVER", values=["infrastructure/monitoring/metrics-server-values.yaml"], namespace="kube-system", wave=0, ssa=False),
    dict(name="monitoring-manifests", path="infrastructure/monitoring/manifests", overlays=True, namespace="monitoring", wave=1, ssa=False),
    dict(name="argocd-metrics", path="infrastructure/argocd/monitoring", overlays=False, namespace="argocd", wave=2, ssa=False),
]
LAYER = {"platform": PLATFORM, "monitoring": MONITORING}
REMOVED = ("app-of-apps-infra", "app-of-apps-monitoring", "apps/prometheus", "apps/grafana", "apps/alertmanager", "infrastructure/ingress-nginx", "infrastructure/ingress-rules",
           "infrastructure/cert-manager/base", "infrastructure/cert-manager/overlays", "infrastructure/monitoring/base", "infrastructure/monitoring/overlays",
           ".github/workflows/deploy-infrastructure.yaml", ".github/workflows/deploy-monitoring.yaml")
NO_INGRESS_NGINX = ("root-app", "infrastructure", "apps", "argocd", "kind", ".github", "Makefile", "scripts")
FILES = (CRDS_FILE, f"{CRDS_DIR}/kustomization.yaml", "argocd/verify-charts.sh", "argocd/tests/verify_charts_test.py", "argocd/tests/platform.sh", "argocd/tests/platform_checks.py",
         "argocd/tests/ui_window.py", WORKFLOW, "docs/platform-argocd.md", "docs/decisions/008-platform-and-monitoring.md")
_KINDS = {}


def versions_of(root):
    out = {}
    for line in rc.read(root, "versions.env").splitlines():
        m = re.match(r"^([A-Z0-9_]+)=(\S+)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def kinds_of(text):
    """{(group, kind)} of the top-level documents of a rendered manifest; test hooks of Helm are ignored by ArgoCD and are left out. Read by regex: the CRDs of the charts hold YAML that PyYAML refuses."""
    found = set()
    for doc in re.split(r"^---\s*$", text, flags=re.M):
        a, k = re.search(r"^apiVersion:\s*(\S+)", doc, re.M), re.search(r"^kind:\s*(\S+)", doc, re.M)
        if a and k and not re.search(r"helm\.sh/hook\"?:\s*\"?test", doc):
            found.add((a.group(1).split("/")[0] if "/" in a.group(1) else "", k.group(1)))
    return found


def namespaces_of(text):
    """Namespaces that the namespaced objects of a rendered manifest name explicitly (a chart that puts an object into another namespace than its release, such as the leader-election Roles of cert-manager in kube-system)."""
    found = set()
    for doc in re.split(r"^---\s*$", text, flags=re.M):
        if re.search(r"^kind:\s*CustomResourceDefinition", doc, re.M):
            continue
        meta = re.search(r"^metadata:\n((?:[ ]{2}.*\n|\n)*)", doc, re.M)
        n = re.search(r"^  namespace:\s*(\S+)", meta.group(1), re.M) if meta else None
        if n:
            found.add(n.group(1).strip("\"'"))
    return found


def chart_file(v, name, prefix):
    return os.path.join(CACHE, f"{name}-{v.get(prefix + '_CHART_VERSION', '?')}.tgz")


def ensure_charts(v):
    """The pinned charts in the cache, each with the SHA-256 of its pin; argocd/verify-charts.sh fills the cache (network)."""
    bad = []
    for e in PLATFORM + MONITORING:
        if "chart" not in e:
            continue
        f = chart_file(v, e["chart"], e["prefix"])
        if not os.path.exists(f):
            subprocess.run(["bash", os.path.join(REPO, "argocd", "verify-charts.sh"), "--versions", os.path.join(REPO, "versions.env"), "--dest", CACHE], capture_output=True, text=True)
        if not os.path.exists(f):
            bad.append(f"{e['chart']} is not in the cache {CACHE} (argocd/verify-charts.sh)")
        elif hashlib.sha256(open(f, "rb").read()).hexdigest() != v.get(e["prefix"] + "_CHART_SHA256"):
            bad.append(f"{e['chart']} in the cache has not the SHA-256 of its pin")
    return bad


_HELM = {}


def helm_kinds(root, e, v):
    values = [rc.read(root, f) for f in e["values"]]
    key = (e["chart"], v.get(e["prefix"] + "_CHART_VERSION"), tuple(values), e["namespace"])
    if key not in _HELM:
        args = ["helm", "template", e["chart"], chart_file(v, e["chart"], e["prefix"]), "--namespace", e["namespace"], "--include-crds"]
        for f in e["values"]:
            args += ["-f", os.path.join(root, f)]
        code, out, err = rc.run(args, root, timeout=180)
        _HELM[key] = (kinds_of(out), "" if code == 0 else err.strip()[:200], namespaces_of(out))
    return _HELM[key]


def path_kinds(root, e, env):
    path = e["path"] + (f"/overlays/{env}" if e["overlays"] else "")
    code, out, err = rc.run(["kustomize", "build", path], root)
    return kinds_of(out), "" if code == 0 else err.strip()[:200], namespaces_of(out)


def expected_kinds(root, layer, v):
    """(cluster kinds, namespaced kinds, errors, namespaces named explicitly) that the children of a layer render, offline, for dev (the overlays differ only in values)."""
    cluster, namespaced, errors, named = {("", "Namespace")}, set(), [], set()
    for e in LAYER[layer]:
        ks, err, ns = helm_kinds(root, e, v) if "chart" in e else path_kinds(root, e, "dev")
        if err:
            errors.append(f"{e['name']}: {err}")
        named |= ns
        for g, k in ks:
            (cluster if k in CLUSTER_KINDS else namespaced).add((g, k))
    return cluster | EXTRA_CLUSTER, namespaced | EXTRA_NAMESPACED, errors, named


def chart_source_ok(src, e, v, values_repo):
    bad = []
    if not isinstance(src, list) or len(src) != 2:
        return [f"{e['name']}: a chart child needs two sources (the chart and the values of this repository)"]
    c, r = src
    p = e["prefix"]
    if (c.get("repoURL"), c.get("chart"), c.get("targetRevision")) != (v.get(p + "_CHART_REPO"), e["chart"], v.get(p + "_CHART_VERSION")):
        bad.append(f"{e['name']}: chart source {c.get('repoURL')} {c.get('chart')}@{c.get('targetRevision')} differs from versions.env")
    helm = c.get("helm") or {}
    if helm.get("releaseName") != e["chart"] or helm.get("valueFiles") != [f"$values/{f}" for f in e["values"]]:
        bad.append(f"{e['name']}: helm {helm} must name release {e['chart']} and the shared values {e['values']}")
    if "values" in helm or "parameters" in helm:
        bad.append(f"{e['name']}: inline helm values or parameters (a second copy of the values; use the shared file)")
    if r.get("ref") != "values" or r.get("repoURL") != values_repo or r.get("targetRevision") != rc.REVISION:
        bad.append(f"{e['name']}: the values source must be ref 'values' of {values_repo}@{rc.REVISION} (got {r})")
    return bad


def check_children(root, res, v, rendered, values):
    for env, docs in rendered.items():
        apps = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "Application"}
        bad = []
        for layer, entries in LAYER.items():
            for e in entries:
                a = apps.get(f"{e['name']}-{env}")
                if a is None:
                    bad.append(f"{e['name']}-{env} is not rendered")
                    continue
                spec, md = a["spec"], a["metadata"]
                if spec.get("project") != layer:
                    bad.append(f"{e['name']}: project {spec.get('project')}")
                wave = str(int(rc.WAVES[layer]) + e["wave"])
                if (md.get("annotations") or {}).get("argocd.argoproj.io/sync-wave") != wave:
                    bad.append(f"{e['name']}: wave {(md.get('annotations') or {}).get('argocd.argoproj.io/sync-wave')}, expected {wave}")
                if (spec.get("destination") or {}).get("namespace") != e["namespace"]:
                    bad.append(f"{e['name']}: namespace {(spec.get('destination') or {}).get('namespace')}, expected {e['namespace']}")
                opts = (spec.get("syncPolicy") or {}).get("syncOptions") or []
                if ("ServerSideApply=true" in opts) != e["ssa"]:
                    bad.append(f"{e['name']}: ServerSideApply must be {e['ssa']} (CRD-heavy charts and the CRD bundle need it, the others do not)")
                if "chart" in e:
                    if "source" in spec:
                        bad.append(f"{e['name']}: a chart child has `sources`, not `source`")
                    bad += chart_source_ok(spec.get("sources"), e, v, values.get("repoURL"))
                else:
                    src = spec.get("source") or {}
                    path = e["path"] + (f"/overlays/{env}" if e["overlays"] else "")
                    if src.get("path") != path or src.get("targetRevision") != rc.REVISION or src.get("repoURL") != values.get("repoURL") or "sources" in spec:
                        bad.append(f"{e['name']}: source {src.get('path')}@{src.get('targetRevision')}, expected {path}@{rc.REVISION}")
                    if not os.path.isdir(os.path.join(root, path)):
                        bad.append(f"{e['name']}: path {path} does not exist")
        res.check(not bad, f"{env}: the platform and monitoring children are the pinned charts with the shared values and the paths of the shared manifests, in their waves and namespaces",
                  f"{env}: " + "; ".join(bad[:5]))
        order = sorted(((int(rc.WAVES[layer]) + e["wave"], e["name"]) for layer, entries in LAYER.items() for e in entries), key=lambda x: x)
        got = sorted(((int((apps[f"{e['name']}-{env}"]["metadata"].get("annotations") or {}).get("argocd.argoproj.io/sync-wave", "999")), e["name"])
                      for entries in LAYER.values() for e in entries if f"{e['name']}-{env}" in apps), key=lambda x: x)
        res.check(order == got, f"{env}: the order is CRDs, cert-manager, issuers, Traefik, Gateway, then the monitoring, then the applications", f"{env}: waves {got}, expected {order}")


def check_projects(root, res, v, rendered, kinds):
    for env, docs in rendered.items():
        projects = {d["metadata"]["name"]: d["spec"] for d in docs if d.get("kind") == "AppProject"}
        bad = []
        for layer in LAYER:
            spec = projects.get(layer) or {}
            repos = sorted({rc.load(root, "root-app/values.yaml").get("repoURL")} | {v.get(e["prefix"] + "_CHART_REPO") for e in LAYER[layer] if "chart" in e})
            if sorted(spec.get("sourceRepos") or []) != repos:
                bad.append(f"{layer}: sourceRepos {spec.get('sourceRepos')}, expected {repos}")
            cluster, namespaced, errors, named = kinds[layer]
            bad += [f"{layer}: render failed: {m}" for m in errors]
            want_ns = {e["namespace"] for e in LAYER[layer]} | named
            got_ns = {d.get("namespace") for d in spec.get("destinations") or []}
            if want_ns != got_ns:
                bad.append(f"{layer}: destinations {sorted(got_ns)}, expected the namespaces of its children and the namespaces its objects name {sorted(want_ns)}")
            got_c = {(w.get("group", ""), w.get("kind")) for w in spec.get("clusterResourceWhitelist") or []}
            got_n = {(w.get("group", ""), w.get("kind")) for w in spec.get("namespaceResourceWhitelist") or []}
            for what, want, got in (("cluster", cluster, got_c), ("namespaced", namespaced, got_n)):
                if want - got:
                    bad.append(f"{layer}: the {what} kinds {sorted(want - got)[:3]} are rendered but not whitelisted")
                if got - want:
                    bad.append(f"{layer}: the {what} kinds {sorted(got - want)[:3]} are whitelisted but nothing renders them")
        res.check(not bad, f"{env}: the platform and monitoring projects list exactly the kinds that their pinned charts and paths render, from the pinned repositories only", f"{env}: " + "; ".join(bad[:4]))


def check_values_and_pins(root, res, v):
    values = rc.load(root, "root-app/values.yaml") or {}
    for layer, entries in LAYER.items():
        got = values.get(layer) or []
        bad = []
        if [g.get("name") for g in got] != [e["name"] for e in entries]:
            bad.append(f"entries {[g.get('name') for g in got]}")
        for g, e in zip(got, entries):
            if g.get("wave", 0) != e["wave"] or g.get("namespace") != e["namespace"] or bool(g.get("serverSideApply")) != e["ssa"]:
                bad.append(f"{e['name']}: wave/namespace/serverSideApply {g.get('wave', 0)}/{g.get('namespace')}/{g.get('serverSideApply')}")
            if "chart" in e:
                c = g.get("chart") or {}
                want = {"name": e["chart"], "repo": v.get(e["prefix"] + "_CHART_REPO"), "version": v.get(e["prefix"] + "_CHART_VERSION"), "releaseName": e["chart"], "values": e["values"]}
                if c != want:
                    bad.append(f"{e['name']}: chart {c} must be {want} (versions.env)")
                for f in e["values"]:
                    if not rc.exists(root, f):
                        bad.append(f"{e['name']}: values file {f} does not exist")
            elif g.get("path") != e["path"] or bool(g.get("overlays", True)) != e["overlays"]:
                bad.append(f"{e['name']}: path/overlays {g.get('path')}/{g.get('overlays', True)}")
        res.check(not bad, f"root-app/values.yaml: the {layer} layer lists " + ", ".join(e["name"] for e in entries) + " with the pins of versions.env", f"root-app/values.yaml {layer}: " + "; ".join(bad[:4]))
    parity = rc.read(root, "scripts/parity-files.txt") if rc.exists(root, "scripts/parity-files.txt") else ""
    shared = [f for entries in LAYER.values() for e in entries for f in e.get("values", [])]
    res.check(all(any(line.strip() and (f == line.strip() or f.startswith(line.strip())) for line in parity.splitlines() if not line.startswith("#")) for f in shared),
              "the values files of the charts are shared files of the parity check (the same bytes in both scenarios)", "the values files of the chart children must be listed in scripts/parity-files.txt")


def check_bundle(root, res, v):
    f = os.path.join(root, CRDS_FILE)
    text = open(f, "rb").read() if os.path.exists(f) else b""
    ok = hashlib.sha256(text).hexdigest() == v.get("GATEWAY_CRDS_SHA256")
    res.check(ok, f"{CRDS_FILE} has the SHA-256 of GATEWAY_CRDS_SHA256 (the bundle the push scenario verifies at deploy time)", f"{CRDS_FILE} must be byte-identical to the pinned bundle (SHA-256 {v.get('GATEWAY_CRDS_SHA256')}, {v.get('GATEWAY_CRDS_VERSION')})")
    res.check(f"bundle-version: {v.get('GATEWAY_CRDS_VERSION')}".encode() in text, f"{CRDS_FILE} is the version {v.get('GATEWAY_CRDS_VERSION')}", f"{CRDS_FILE} must carry the annotation bundle-version: {v.get('GATEWAY_CRDS_VERSION')}")
    k = rc.load(root, f"{CRDS_DIR}/kustomization.yaml") or {}
    res.check(k.get("resources") == ["standard-install.yaml"], f"{CRDS_DIR}/kustomization.yaml lists the bundle and nothing else", f"{CRDS_DIR}/kustomization.yaml must have exactly the resource standard-install.yaml")


def check_removed(root, res):
    back = [p for p in REMOVED if rc.exists(root, p)]
    res.check(not back, "the duplicate and the retired parts are gone (app-of-apps-infra and -monitoring, the hand-written Prometheus, Grafana and Alertmanager, ingress-nginx, the legacy layouts and workflows)",
              f"must stay removed (finding L-09, P-26): {back}")
    named = []
    for top in NO_INGRESS_NGINX:
        base = os.path.join(root, top)
        paths = [base] if os.path.isfile(base) else [os.path.join(d, f) for d, _, fs in os.walk(base) for f in fs] if os.path.isdir(base) else []
        for p in paths:
            if "__pycache__" in p or "/.tools/" in p or p.endswith("known-failures.txt") or "/tests/" in p:
                continue
            try:
                if any("ingress-nginx" in line and "retired" not in line for line in open(p, encoding="utf-8").read().splitlines()):
                    named.append(os.path.relpath(p, root))
            except (UnicodeDecodeError, OSError):
                continue
    res.check(not named, "no manifest, script or workflow installs or names ingress-nginx (retired upstream; the platform is the Gateway API with Traefik; a line may say that it is retired)", f"ingress-nginx is named in {named[:4]}")


def check_secret_step(root, res):
    t = rc.read(root, "argocd/root.sh") if rc.exists(root, "argocd/root.sh") else ""
    call = re.search(r'^\s*bash "\$\{REPO_ROOT\}/scripts/platform/grafana-admin-secret\.sh" --kubeconfig ', t, re.M)
    apply_root = re.search(r'^\s*render_root "\$\{e\}" \| kctl', t, re.M)
    res.check(call is not None and apply_root is not None and call.start() < apply_root.start() and "--no-grafana-secret" in t,
              "root.sh creates the Grafana admin Secret with the shared script (explicit kubeconfig) before the root application is applied, unless --no-grafana-secret",
              "argocd/root.sh must run scripts/platform/grafana-admin-secret.sh --kubeconfig <file> before it applies the root application (and offer --no-grafana-secret for fixtures)")
    res.check(not re.search(r"(password|adminPassword)\s*[:=]\s*\S*admin", t, re.I), "root.sh holds no password", "argocd/root.sh must not hold a password")


def check_root_sources(root, res):
    t = rc.read(root, "argocd/root.sh") if rc.exists(root, "argocd/root.sh") else ""
    res.check("{.spec.source}{.spec.sources}" in t and "{.status.sync.comparedTo.source}{.status.sync.comparedTo.sources}" in t and 'gsub(/\\{"repoURL":""\\}/, "", $5)' in t,
              "root.sh compares the sources of a child with the sources it was last compared to, for `source` and for the `sources` of a chart child (whose comparedTo.source is the empty object)",
              "argocd/root.sh must read .spec.sources and .status.sync.comparedTo.sources too and drop the empty comparedTo.source {\"repoURL\":\"\"} of a chart child: otherwise a chart child never counts as ready (found by the live runs)")


def check_route_health(root, res):
    cm = rc.load(root, HEALTH_CM) or {}
    lua = (cm.get("data") or {}).get(ROUTE_KEY)
    res.check(lua is None or "Accepted" in lua, "argocd-cm: HTTPRoute health is the upstream check or reads the Accepted condition of the Gateway (no longer 'Healthy once it exists')",
              f"{HEALTH_CM}: the HTTPRoute override must be removed or read status.parents[].conditions Accepted (the Gateway exists now)")


def check_app_health(root, res):
    cm = rc.load(root, HEALTH_CM) or {}
    lua = (cm.get("data") or {}).get("resource.customizations.health.argoproj.io_Application", "")
    res.check('sync.status ~= "Synced"' in lua and 'operationState.phase == "Running"' in lua,
              "argocd-cm: a child Application is Healthy for the root only when it is Synced and no operation of it is running (the next wave waits for the whole chart, not for its CRDs)",
              f"{HEALTH_CM}: the health of argoproj.io/Application must be Progressing while status.sync.status is not Synced or an operation is Running (found by the live run: the monitoring manifests and the applications were created while kube-prometheus-stack was still installing, because its CRDs were Healthy)")


def check_ui_window(root, res):
    f = "argocd/tests/ui_window.py"
    src = rc.read(root, f) if rc.exists(root, f) else ""
    shown = [ln.strip() for ln in src.splitlines() if re.match(r"\s*(print|sys\.stderr\.write)\(", ln) and re.search(r"password|token|inject|auth", ln, re.I) and "ERROR" not in ln and "REFUSING" not in ln]
    res.check(src != "" and "is not loopback" in src and "port must be between 1024 and 65000" in src and not shown,
              f"{f}: the window to ArgoCD and to Grafana through the Gateway refuses a non-loopback API server and a privileged port, and prints no password or token",
              f"{f} must refuse a kubeconfig whose API server is not loopback and a port below 1024, and must never print a password, a token or the injected header ({shown[:2]})")
    res.check("limit.daemon = True" in src and "threading.Timer(a.seconds, stop)" in src,
              f"{f}: the timer that limits the window is a daemon thread (the process ends when the server stops)",
              f"{f}: the Timer that enforces --seconds must be a daemon thread, otherwise the process lives on after SIGTERM until the timer fires (found when the screenshots were taken)")
    res.check("argocd-initial-admin-secret" in src and "grafana-admin" in src and "gitops-gateway-tls" in src and "create_default_context(cadata=ca)" in src,
              f"{f}: the passwords are read from the Secrets inside the process, and Grafana is reached through the Gateway with the CA of the cluster verified",
              f"{f} must read argocd-initial-admin-secret and grafana-admin in-process and verify the Gateway certificate against the ca.crt of gitops-gateway-tls")


def check_evidence_collection(root, res):
    sh = rc.read(root, "argocd/tests/platform.sh") if rc.exists(root, "argocd/tests/platform.sh") else ""
    gen = rc.read(root, "argocd/tests/platform_evidence_tables.py") if rc.exists(root, "argocd/tests/platform_evidence_tables.py") else ""
    needed = ("offline static-checks ", "offline static-selftest ", "offline verify-charts ", "offline quality-gates ", "offline parity ", "known-failures-before.txt", "changed-files.tsv")
    missing = [n for n in needed if n not in sh]
    res.check(not missing and "static_tables(raw, add)" in gen,
              "platform.sh collects the offline evidence (static checks and self-test, chart digests, quality gates, parity, what was removed and the ratchet) before any cluster exists, and the tables are generated from it",
              f"argocd/tests/platform.sh must run and keep the offline checks (missing {missing}) and platform_evidence_tables.py must build their tables (static_tables)")
    res.check("sleep 10" in sh and "MemAvailable" in sh.split("offline() {")[1].split("PLATFORM_TEST_CHILD=1")[0],
              "platform.sh waits for a quiet host after the offline checks and before the first cluster (the self-test loads every CPU for minutes)",
              "argocd/tests/platform.sh must wait (load below 3, 5500 MiB available) between the offline checks and the child run: otherwise the child refuses the busy host that the offline checks made (found by the second evidence run)")
    res.check("sed -e \"s#${REPO}#<repo>#g\" -e \"s#${HOME}#~#g\"" in sh and 'tail -n +2 "${DATA}/raw/${e}-httproutes.csv" >>"${DATA}/httproutes.csv"' in sh,
              "platform.sh removes the repository and home paths from the offline logs and writes the header of httproutes.csv once",
              "argocd/tests/platform.sh must redact ${REPO} and ${HOME} in the offline logs and append the HTTPRoute rows without a second header (found by the first evidence run)")


def check_files_and_ci(root, res):
    missing = [f for f in FILES if not rc.exists(root, f)]
    res.check(not missing, "the files of spec 008 exist (bundle, verification of the charts and its test, live test, checks, workflow, documents)", f"missing: {missing}")
    wf = rc.read(root, WORKFLOW) if rc.exists(root, WORKFLOW) else ""
    doc = yaml.safe_load(wf) if wf else {}
    res.check(all(s in wf for s in ("argocd/tests/static-checks.sh", "argocd/verify-charts.sh", "argocd/tests/verify_charts_test.py --self-test")) and "KUBECONFIG" not in wf and "self-hosted" not in wf and (doc or {}).get("permissions") == {"contents": "read"},
              f"{WORKFLOW}: runs the static checks, the verification of the chart digests and its test with self-test; hosted runner, read-only, no kubeconfig", f"{WORKFLOW} must run static-checks.sh, verify-charts.sh and verify_charts_test.py --self-test on a hosted runner with contents: read and no kubeconfig")
    unpinned = [m for m in re.findall(r"uses:\s*([^\s@]+)@(\S+)", wf) if not re.fullmatch(r"[0-9a-f]{40}", m[1]) and not m[0].startswith("./")]
    res.check(not unpinned, f"{WORKFLOW}: actions pinned by commit SHA", f"{WORKFLOW}: unpinned actions {unpinned}")


def check_platform(root, res):
    check_removed(root, res)
    check_files_and_ci(root, res)
    check_secret_step(root, res)
    check_root_sources(root, res)
    check_route_health(root, res)
    check_app_health(root, res)
    check_ui_window(root, res)
    check_evidence_collection(root, res)
    if not rc.exists(root, "versions.env") or not rc.exists(root, "root-app/values.yaml"):
        res.check(False, "", "versions.env and root-app/values.yaml are required")
        return
    v = versions_of(root)
    check_bundle(root, res, v)
    check_values_and_pins(root, res, v)
    values = rc.load(root, "root-app/values.yaml") or {}
    errors = ensure_charts(v)
    res.check(not errors, "the pinned charts are in the cache with the SHA-256 of their pins (argocd/verify-charts.sh)", "; ".join(errors))
    if errors or rc.tool("helm") is None or rc.tool("kustomize") is None:
        return
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {env: ex.submit(rc.helm_render, root, [f"environment={env}", f"targetRevision={rc.REVISION}"]) for env in rc.ENVS}
        kinds = {layer: ex.submit(expected_kinds, root, layer, v) for layer in LAYER}
    rendered = {}
    for env, f in futs.items():
        docs, err = f.result()
        if docs is None:
            res.check(False, "", f"{env}: root-app does not render: {err.strip()[:200]}")
        else:
            rendered[env] = docs
    check_children(root, res, v, rendered, values)
    check_projects(root, res, v, rendered, {layer: f.result() for layer, f in kinds.items()})


def mutations(sub, append, create, remove):
    V = "root-app/values.yaml"
    return [
        ("cert-manager's chart version differs from versions.env", sub(V, r"version: v1\.20\.5", "version: v1.20.4")),
        ("Traefik's chart repository differs from versions.env", sub(V, r"repo: https://traefik\.github\.io/charts", "repo: https://example.invalid/charts")),
        ("a chart child loses its shared values file", sub(V, r"values: \[infrastructure/traefik/values\.yaml\]", "values: []")),
        ("a chart child takes another values file", sub(V, r"values: \[infrastructure/monitoring/metrics-server-values\.yaml\]", "values: [infrastructure/monitoring/values.yaml]")),
        ("Traefik starts before cert-manager", sub(V, r"(- name: traefik\n    wave: )3", r"\g<1>0")),
        ("the Gateway starts before the issuers", sub(V, r"(- name: gateway\n    wave: )4", r"\g<1>1")),
        ("cert-manager loses server-side apply", sub(V, r"(- name: cert-manager\n(?:    .*\n)*?)    serverSideApply: true\n", r"\g<1>")),
        ("the monitoring manifests start with the chart", sub(V, r"(- name: monitoring-manifests\n    wave: )1", r"\g<1>0")),
        ("the stack is deployed into another namespace", sub(V, r"(- name: kube-prometheus-stack\n(?:    .*\n)*?    namespace: )monitoring", r"\g<1>observability")),
        ("a wildcard kind in the platform project", sub(V, r"(  platform:\n(?:.*\n)*?    clusterResources:\n)", r"\g<1>      - {group: '*', kind: '*'}\n")),
        ("the platform project cannot create a ClusterIssuer", sub(V, r"\n      - \{group: cert-manager\.io, kind: ClusterIssuer\}", "")),
        ("the platform project cannot deploy into kube-system (cert-manager's leader election)", sub(V, r"    extraNamespaces: \[kube-system\]\n", "")),
        ("the platform project may create a StatefulSet", sub(V, r"(  platform:\n(?:.*\n)*?    namespacedResources:\n)", r"\g<1>      - {group: apps, kind: StatefulSet}\n")),
        ("the root chart loses the chart repositories of the projects", sub("root-app/templates/projects.yaml", r"(  sourceRepos:\n    - \{\{ \$\.Values\.repoURL \}\}\n)(?:.*\n)*?  destinations:", r"\g<1>  destinations:")),
        ("the vendored Gateway API bundle is altered", append(CRDS_FILE, "\n# altered\n")),
        ("the vendored bundle is not listed", sub(f"{CRDS_DIR}/kustomization.yaml", r"- standard-install\.yaml", "- other.yaml")),
        ("ingress-nginx comes back as a directory", create("infrastructure/ingress-nginx/base/kustomization.yaml", "resources: []\n")),
        ("the legacy app-of-apps-infra comes back", create("app-of-apps-infra/Chart.yaml", "name: x\n")),
        ("the hand-written Prometheus comes back", create("apps/prometheus/base/kustomization.yaml", "resources: []\n")),
        ("a workflow installs ingress-nginx", append(".github/workflows/argocd-root.yaml", "\n# helm install ingress-nginx ingress-nginx/ingress-nginx\n")),
        ("root.sh forgets the Grafana Secret", sub("argocd/root.sh", r"grafana-admin-secret\.sh", "grafana-secret-later.sh", count=0)),
        ("root.sh ignores the sources of a chart child", sub("argocd/root.sh", r"\{\.spec\.source\}\{\.spec\.sources\}", "{.spec.source}")),
        ("root.sh does not drop the empty comparedTo.source of a chart child", sub("argocd/root.sh", r'\{ gsub\(/\\\{"repoURL":""\\\}/, "", \$5\) \} ', "")),
        ("a child Application is Healthy for the root while its sync is not finished", sub(HEALTH_CM, r'obj\.status\.sync\.status ~= "Synced"', 'false')),
        ("a child Application is Healthy for the root while an operation of it is running", sub(HEALTH_CM, r'obj\.status\.operationState\.phase == "Running"', 'false')),
        ("the window prints the injected header", append("argocd/tests/ui_window.py", "\nprint(inject)\n")),
        ("the window timer keeps the process alive after the stop", sub("argocd/tests/ui_window.py", r"    limit\.daemon = True[^\n]*\n", "")),
        ("the window does not verify the Gateway certificate", sub("argocd/tests/ui_window.py", r"create_default_context\(cadata=ca\)", "_create_unverified_context()")),
        ("the live test forgets the self-test of the static checks", sub("argocd/tests/platform.sh", r"offline static-selftest ", "offline static-selftest-skipped ")),
        ("the live test does not wait for a quiet host after the offline checks", sub("argocd/tests/platform.sh", r"      sleep 10\n", "      :\n")),
        ("the live test keeps the home path in the offline logs", sub("argocd/tests/platform.sh", r' -e "s#\$\{HOME\}#~#g"', "")),
        ("root.sh holds a password", append("argocd/root.sh", "\nadminPassword=admin\n")),
        ("the HTTPRoute health is 'Healthy once it exists' again", sub(HEALTH_CM, r"^data:\n", "data:\n  resource.customizations.health.gateway.networking.k8s.io_HTTPRoute: |\n    hs = {}\n    hs.status = \"Healthy\"\n    return hs\n")),
        ("the workflow forgets the chart digests", sub(WORKFLOW, r"argocd/verify-charts\.sh", "echo skipped", count=0)),
        ("the workflow holds a kubeconfig", append(WORKFLOW, "\n# KUBECONFIG: ${{ secrets.KUBECONFIG }}\n")),
        ("the decision record is missing", remove("docs/decisions/008-platform-and-monitoring.md")),
        ("the verification of the charts is missing", remove("argocd/verify-charts.sh")),
        ("versions.env digest of a chart differs", sub("versions.env", r"^TRAEFIK_CHART_SHA256=[0-9a-f]{4}", "TRAEFIK_CHART_SHA256=0000")),
        ("a child source has inline Helm values", sub("root-app/templates/_helpers.tpl", r"valueFiles:", "values: |\n          x: 1\n        valueFiles:")),
    ]


if __name__ == "__main__":
    sys.exit("run argocd/tests/static-checks.sh")
