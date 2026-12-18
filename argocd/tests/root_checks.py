"""Static checks of the root application (spec 005): the chart rendered for every environment, the projects, the bootstrap objects, the overlays.

Called by static_checks.py (run_checks). Renders with helm and kustomize from PATH (scripts/ci/install-tools.sh gates|all); both are
required, a missing tool is a failure, not a skip.
"""
import json
import os
import re
import shutil
import subprocess

from concurrent.futures import ThreadPoolExecutor

import yaml

ENVS = ("dev", "qa", "prod")
CHART = "root-app"
SERVER = "https://kubernetes.default.svc"
REVISION = "main"
LAYERS = ("platform", "monitoring", "apps")
WAVES = {"projects": "-20", "platform": "-10", "monitoring": "0", "apps": "10"}
LEGACY = ("app-of-apps", "root-app/templates/app-of-apps.yaml", "root-app/templates/app-of-apps-infra.yaml", "root-app/templates/app-of-apps-monitoring.yaml",
          "infrastructure/argocd/applications/root.yaml", "infrastructure/argocd/projects/applications.yaml", "infrastructure/argocd/projects/default.yaml")
CHART_FILES = ("Chart.yaml", "values.yaml", "values.schema.json", "templates/_helpers.tpl", "templates/projects.yaml", "templates/applications.yaml",
               "ci/default-values.yaml", "ci/order-values.yaml", "ci/fixtures/platform", "ci/fixtures/monitoring")
ROOT_FILES = ("argocd/root.sh", "argocd/root/project.yaml", "argocd/root/application.yaml", "argocd/root/default-project.yaml")


def tool(name):
    return shutil.which(name)


def run(args, cwd, timeout=120):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def helm_render(root, sets=(), values=()):
    args = ["helm", "template", "root", CHART]
    for v in values:
        args += ["-f", v]
    for s in sets:
        args += ["--set-string", s]
    rc, out, err = run(args, root)
    if rc != 0:
        return None, err
    try:
        return [d for d in yaml.safe_load_all(out) if d], ""
    except yaml.YAMLError as e:
        return None, f"rendered output is not YAML: {e}"


def stars(obj):
    """Every string equal to or containing '*' in a nested structure."""
    if isinstance(obj, dict):
        return [s for k, v in obj.items() for s in stars(k) + stars(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in stars(v)]
    return [obj] if isinstance(obj, str) and "*" in obj else []


def read(root, rel):
    with open(os.path.join(root, rel), encoding="utf-8") as f:
        return f.read()


def exists(root, rel):
    return os.path.exists(os.path.join(root, rel))


def load(root, rel):
    try:
        return yaml.safe_load(read(root, rel))
    except (OSError, yaml.YAMLError):
        return None


def check_root(root, res):
    missing = [f for f in CHART_FILES if not exists(root, f"{CHART}/{f}")]
    res.check(not missing, f"{CHART}/ holds the chart, its schema, the CI values and the fixtures", f"{CHART}/ is missing {missing}")
    for t in ("helm", "kustomize"):
        res.check(tool(t) is not None, f"{t} is available", f"{t} not found on PATH (scripts/ci/install-tools.sh gates)")
    if missing or tool("helm") is None or tool("kustomize") is None:
        return

    values = load(root, f"{CHART}/values.yaml") or {}
    schema = {}
    try:
        schema = json.loads(read(root, f"{CHART}/values.schema.json"))
    except (OSError, ValueError):
        pass
    res.check("environment" not in values and "targetRevision" not in values,
              "values.yaml gives no default to environment and targetRevision (a missing value must fail, not deploy dev or HEAD)",
              "values.yaml must not define environment or targetRevision: they are required (a default would deploy the wrong environment or a floating revision)")
    res.check({k: str(v) for k, v in (values.get("waves") or {}).items()} == WAVES, f"waves: projects {WAVES['projects']}, platform {WAVES['platform']}, monitoring {WAVES['monitoring']}, apps {WAVES['apps']}",
              f"values.yaml waves must be {WAVES} (got {values.get('waves')})")
    res.check({"environment", "targetRevision", "repoURL"} <= set(schema.get("required", [])), "the schema requires environment, targetRevision and repoURL", "values.schema.json must require environment, targetRevision and repoURL")

    # every render at once: helm needs about half a second to start, and the self-test runs this many times
    refusals = (("environment outside dev, qa, prod", ["environment=staging", f"targetRevision={REVISION}"], "environment"),
                ("environment missing", [f"targetRevision={REVISION}"], "environment"),
                ("targetRevision HEAD", ["environment=dev", "targetRevision=HEAD"], "targetRevision"),
                ("targetRevision with a wildcard", ["environment=dev", "targetRevision=release-*"], "targetRevision"),
                ("targetRevision missing", ["environment=dev"], "targetRevision"))
    with ThreadPoolExecutor(max_workers=10) as ex:
        f_refusals = [ex.submit(helm_render, root, sets) for _, sets, _ in refusals]
        f_envs = {env: ex.submit(helm_render, root, [f"environment={env}", f"targetRevision={REVISION}"]) for env in ENVS}
        f_ci = {vf: ex.submit(helm_render, root, ["environment=dev", f"targetRevision={REVISION}"], [f"{CHART}/ci/{vf}-values.yaml"]) for vf in ("default", "order")}

    # refusals of the schema
    for (desc, sets, word), fut in zip(refusals, f_refusals):
        out, err = fut.result()
        res.check(out is None and "schema" in err and word in err, f"the chart refuses {desc}", f"the chart must refuse {desc} through its schema (rendered: {out is not None}; error: {err.strip()[:120]!r})")

    # every environment
    rendered = {}
    for env in ENVS:
        docs, err = f_envs[env].result()
        if docs is None:
            res.check(False, "", f"{CHART} does not render for {env}: {err.strip()[:200]}")
            continue
        rendered[env] = docs
    if not rendered:
        return
    values_apps = [a.get("name") for a in values.get("apps", [])]
    offsets = {e["name"]: e.get("wave", 0) for layer in LAYERS for e in values.get(layer, [])}  # spec 008: the order inside a layer
    chart_repos = {layer: sorted({e["chart"]["repo"] for e in values.get(layer, []) if e.get("chart")}) for layer in LAYERS}
    for env, docs in rendered.items():
        apps = [d for d in docs if d.get("kind") == "Application"]
        projects = {d["metadata"]["name"]: d for d in docs if d.get("kind") == "AppProject"}
        names = [a["metadata"]["name"] for a in apps]
        want = [f"{n}-{env}" for n in values_apps] + [f"{e['name']}-{env}" for layer in ("platform", "monitoring") for e in values.get(layer, [])]
        res.check(sorted(names) == sorted(want), f"{env}: the children are exactly {sorted(want)}", f"{env}: children are {sorted(names)}, expected {sorted(want)}")
        res.check(len(names) == len(set(names)) and all(n.endswith(f"-{env}") for n in names), f"{env}: every child name ends with -{env} (no other environment)", f"{env}: a child name does not end with -{env} or is duplicated: {names}")
        res.check(sorted(projects) == sorted(LAYERS), f"{env}: AppProjects {', '.join(LAYERS)} are rendered", f"{env}: AppProjects must be {LAYERS} (got {sorted(projects)})")
        bad = []
        for a in apps:
            spec, md = a["spec"], a["metadata"]
            layer = (md.get("labels") or {}).get("gitops.thesis/layer")
            src, dest = (spec.get("sources") or [{}])[-1] if "sources" in spec else spec.get("source", {}), spec.get("destination", {})  # a chart child: its last source is this repository (ref values)
            sync = spec.get("syncPolicy", {})
            path = src.get("path", "")
            if layer not in LAYERS or spec.get("project") != layer:
                bad.append(f"{md['name']}: project {spec.get('project')!r} is not its layer {layer!r}")
            wave = str(int(WAVES.get(layer, "0")) + offsets.get(md["name"][:-len(env) - 1], 0))
            if (md.get("annotations") or {}).get("argocd.argoproj.io/sync-wave") != wave:
                bad.append(f"{md['name']}: sync wave {(md.get('annotations') or {}).get('argocd.argoproj.io/sync-wave')!r}, expected {wave!r}")
            if src.get("targetRevision") != REVISION or src.get("repoURL") != values.get("repoURL"):
                bad.append(f"{md['name']}: source is {src.get('repoURL')}@{src.get('targetRevision')}")
            if dest.get("server") != SERVER or not dest.get("namespace"):
                bad.append(f"{md['name']}: destination {dest}")
            if layer == "apps" and (path != f"apps/{md['name'][:-len(env) - 1]}/overlays/{env}" or dest.get("namespace") != md["name"]):
                bad.append(f"{md['name']}: apps child must use apps/<app>/overlays/{env} and namespace {md['name']} (got {path}, {dest.get('namespace')})")
            if "sources" not in spec and (not path or not os.path.isdir(os.path.join(root, path))):
                bad.append(f"{md['name']}: path {path!r} does not exist in the repository")
            if "directory" in src or "recurse" in json.dumps(src):
                bad.append(f"{md['name']}: directory recursion")
            auto = sync.get("automated") or {}
            if auto.get("prune") is not True or auto.get("selfHeal") is not True or "CreateNamespace=true" not in (sync.get("syncOptions") or []) or not sync.get("retry"):
                bad.append(f"{md['name']}: syncPolicy must be automated with prune, selfHeal, CreateNamespace=true and retry")
            if "resources-finalizer.argocd.argoproj.io" not in (md.get("finalizers") or []):
                bad.append(f"{md['name']}: no resources finalizer (children would be orphaned)")
        res.check(not bad, f"{env}: every child has its layer's project and wave (plus the offset of its entry), the pinned revision, an existing path or a pinned chart, automated sync with prune and selfHeal", f"{env}: " + "; ".join(bad[:4]))
        waves = {n: (p.get("metadata", {}).get("annotations") or {}).get("argocd.argoproj.io/sync-wave") for n, p in projects.items()}
        res.check(all(w == WAVES["projects"] for w in waves.values()), f"{env}: the projects are created first (wave {WAVES['projects']})", f"{env}: project waves are {waves}, expected {WAVES['projects']}")
        pbad = []
        for n, p in projects.items():
            spec = p["spec"]
            if stars(spec):
                pbad.append(f"{n}: wildcard {stars(spec)[:2]}")
            if sorted(spec.get("sourceRepos") or []) != sorted([values.get("repoURL")] + chart_repos.get(n, [])):
                pbad.append(f"{n}: sourceRepos {spec.get('sourceRepos')}")
            layer_ns = sorted({a["spec"]["destination"]["namespace"] for a in apps if a["spec"]["project"] == n} | set((values.get("projects", {}).get(n) or {}).get("extraNamespaces") or []))
            got = sorted(d.get("namespace") for d in spec.get("destinations", []))
            if got != layer_ns or any(d.get("server") != SERVER for d in spec.get("destinations", [])):
                pbad.append(f"{n}: destinations {got}, expected the namespaces of its children and its extraNamespaces {layer_ns}")
            if not isinstance(spec.get("clusterResourceWhitelist"), list) or not spec.get("namespaceResourceWhitelist"):
                pbad.append(f"{n}: explicit cluster and namespace resource whitelists are required")
        res.check(not pbad, f"{env}: projects have this repository and the chart repositories of their entries as sources, destinations derived from their children, explicit kinds and no wildcard", f"{env}: " + "; ".join(pbad[:4]))
        # the kinds the overlays render must be inside the whitelist of the apps project
        wl = projects.get("apps", {}).get("spec", {})
        allowed_ns = {(w.get("group", ""), w.get("kind")) for w in wl.get("namespaceResourceWhitelist", [])}
        obad = []
        for a in apps:
            if a["spec"]["project"] != "apps":
                continue
            rc, out, err = run(["kustomize", "build", a["spec"]["source"]["path"]], root)
            if rc != 0:
                obad.append(f"{a['metadata']['name']}: kustomize build failed: {err.strip()[:100]}")
                continue
            for d in (x for x in yaml.safe_load_all(out) if x):
                grp = d["apiVersion"].split("/")[0] if "/" in d["apiVersion"] else ""
                key = (grp, d["kind"])
                ns = (d.get("metadata") or {}).get("namespace")
                if key not in allowed_ns:
                    obad.append(f"{a['metadata']['name']}: {d['kind']} ({grp or 'core'}) is not in the apps project whitelist")
                if ns not in (None, a["spec"]["destination"]["namespace"]):
                    obad.append(f"{a['metadata']['name']}: {d['kind']}/{d['metadata']['name']} sets namespace {ns}, the child deploys into {a['spec']['destination']['namespace']}")
        res.check(not obad, f"{env}: every kind the app overlays render is in the apps project whitelist and stays in the child's namespace", f"{env}: " + "; ".join(sorted(set(obad))[:4]))

    # the three environments differ only where they must
    if len(rendered) == 3:
        norm = {env: re.sub(rf"\b{env}\b", "ENV", yaml.safe_dump(docs, sort_keys=True)) for env, docs in rendered.items()}
        res.check(len(set(norm.values())) == 1, "the three environments render identically apart from the environment name", "the rendered environments differ in more than the environment name")

    # the CI values and the fixture
    for vf in ("default", "order"):
        docs, err = f_ci[vf].result()
        res.check(docs is not None, f"ci/{vf}-values.yaml renders", f"ci/{vf}-values.yaml does not render: {err.strip()[:150]}")
        if docs is not None and vf == "order":
            layers = {(a["metadata"].get("labels") or {}).get("gitops.thesis/layer") for a in docs if a.get("kind") == "Application"}
            paths = [a["spec"]["source"]["path"] for a in docs if a.get("kind") == "Application" and a["spec"]["project"] in ("platform", "monitoring")]
            res.check(layers == set(LAYERS) and paths and all(os.path.isdir(os.path.join(root, p)) for p in paths), "the order fixture adds a platform and a monitoring child with existing paths", f"ci/order-values.yaml must add platform and monitoring children with existing paths (layers {layers}, paths {paths})")

    fx = []
    for dirpath, _, files in os.walk(os.path.join(root, CHART, "ci/fixtures")):
        for f in files:
            fx += re.findall(r"^\s*image:\s*(\S+)\s*$", open(os.path.join(dirpath, f), encoding="utf-8").read(), re.M)
    app1 = re.findall(r"newTag:\s*(\S+)", read(root, "apps/app1/overlays/dev/kustomization.yaml")) if exists(root, "apps/app1/overlays/dev/kustomization.yaml") else []
    res.check(bool(fx) and all(re.fullmatch(r"ghcr\.io/triplom/app1:sha-[0-9a-f]{7}", i) and i.endswith(":" + (app1[0] if app1 else "?")) for i in fx),
              "fixture images are the immutable app1 image of the dev overlay", f"fixture images must be ghcr.io/triplom/app1:<the tag of apps/app1/overlays/dev> (got {fx}, overlay {app1})")

    check_bootstrap_objects(root, res, values)
    check_workflow(root, res)
    check_overlays(root, res)
    for rel in LEGACY:
        res.check(not exists(root, rel), f"legacy {rel} is removed", f"legacy {rel} must be removed (competing root, wildcard project)")


def check_bootstrap_objects(root, res, values):
    for rel in ROOT_FILES:
        res.check(exists(root, rel), f"{rel} exists", f"{rel} is missing")
    proj = load(root, "argocd/root/project.yaml") or {}
    spec = proj.get("spec", {})
    res.check(proj.get("metadata", {}).get("name") == "root" and spec.get("sourceRepos") == [values.get("repoURL")] and [d.get("namespace") for d in spec.get("destinations", [])] == ["argocd"]
              and not spec.get("clusterResourceWhitelist") and {w.get("kind") for w in spec.get("namespaceResourceWhitelist", [])} == {"Application", "AppProject"} and not stars(spec),
              "the root project: this repository only, namespace argocd only, Application and AppProject only, nothing cluster-wide, no wildcard",
              "argocd/root/project.yaml must allow only this repository, the argocd namespace, Application and AppProject, no cluster-scoped kind and no wildcard")
    dflt = load(root, "argocd/root/default-project.yaml") or {}
    ds = dflt.get("spec", {})
    res.check(dflt.get("metadata", {}).get("name") == "default" and not ds.get("sourceRepos") and not ds.get("destinations") and not ds.get("clusterResourceWhitelist") and not stars(ds),
              "the default project is locked down (no sources, no destinations, no wildcard)", "argocd/root/default-project.yaml must lock the default project: no sources, no destinations, no cluster kinds, no wildcard")
    text = read(root, "argocd/root/application.yaml") if exists(root, "argocd/root/application.yaml") else ""
    app = {}
    try:
        app = yaml.safe_load(text.replace("@ENVIRONMENT@", "dev").replace("@REVISION@", REVISION)) or {}
    except yaml.YAMLError:
        pass
    s = app.get("spec", {})
    params = {p.get("name"): p for p in (s.get("source", {}).get("helm", {}).get("parameters") or [])}
    res.check("@ENVIRONMENT@" in text and "@REVISION@" in text and s.get("project") == "root" and s.get("source", {}).get("path") == CHART and s.get("source", {}).get("targetRevision") == REVISION
              and set(params) == {"environment", "targetRevision"} and all(p.get("forceString") is True for p in params.values()) and "HEAD" not in "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#")),
              "the root Application: project root, path root-app, revision and environment passed as string parameters, no HEAD",
              "argocd/root/application.yaml must use project root, path root-app, targetRevision @REVISION@ and the string parameters environment and targetRevision, and never HEAD")
    sh = read(root, "argocd/root.sh") if exists(root, "argocd/root.sh") else ""
    for desc, args, word in (("--revision HEAD", ["--revision", "HEAD", "dev"], "HEAD"), ("--revision with a wildcard", ["--revision", "rel*", "dev"], "revision"),
                             ("an unknown environment", ["staging"], "staging"), ("--values outside the chart", ["--values", "../secrets.yaml", "dev"], "values")):
        if not sh:
            res.check(False, "", f"argocd/root.sh is missing, cannot test its refusal of {desc}")
            continue
        env = dict(os.environ, KIND_KUBECONFIG_DIR=os.path.join(root, ".tools/no-such-dir"))
        p = subprocess.run(["bash", os.path.join(root, "argocd/root.sh"), *args], cwd=root, capture_output=True, text=True, env=env, timeout=60)
        res.check(p.returncode == 2 and word in p.stderr, f"argocd/root.sh refuses {desc} with exit 2 before any cluster call", f"argocd/root.sh must refuse {desc} with exit 2 and a message naming it (exit {p.returncode}: {p.stderr.strip()[:100]!r})")
    cm = load(root, "infrastructure/argocd/install/patches/argocd-cm.yaml") or {}
    lua = (cm.get("data") or {}).get("resource.customizations.health.argoproj.io_Application", "")
    route = (cm.get("data") or {}).get("resource.customizations.health.gateway.networking.k8s.io_HTTPRoute")
    res.check(route is None, "argocd-cm has no override of the HTTPRoute health (the check of the pinned ArgoCD reads the status of the Gateway; spec 008, decision D7)",
              "the argocd-cm patch must not override resource.customizations.health.gateway.networking.k8s.io_HTTPRoute: the Gateway exists now, a route is Healthy when it is accepted (a test-only override lives in argocd/tests/fixtures)")
    fx = read(root, "argocd/tests/fixtures/argocd-cm-httproute-healthy.yaml") if exists(root, "argocd/tests/fixtures/argocd-cm-httproute-healthy.yaml") else ""
    nop = read(root, "argocd/tests/fixtures/no-platform.sh") if exists(root, "argocd/tests/fixtures/no-platform.sh") else ""
    res.check("TEST FIXTURE" in fx and "gateway.networking.k8s.io_HTTPRoute" in fx and "argocd-cm-httproute-healthy.yaml" in nop and re.search(r'scripts/platform/gateway-api-crds\.sh"\s+--apply', nop) is not None,
              "argocd/tests/fixtures/no-platform.sh installs the pinned Gateway API CRDs and the test-only HTTPRoute health (the clusters of specs 005 and 007 have no Gateway controller)",
              "argocd/tests/fixtures/no-platform.sh must run scripts/platform/gateway-api-crds.sh --apply and apply the marked test-only HTTPRoute health: without them the applications render HTTPRoutes that nothing accepts")
    for test in ("root.sh", "promotion.sh"):
        rt = read(root, f"argocd/tests/{test}") if exists(root, f"argocd/tests/{test}") else ""
        res.check("fixtures/no-platform.sh" in rt, f"argocd/tests/{test} prepares every cluster with the no-platform fixture", f"argocd/tests/{test} must run fixtures/no-platform.sh on every cluster before the root Application (the applications render HTTPRoutes)")
    res.check("obj.status.health" in lua and "hs.status" in lua, "argocd-cm assesses the health of child Applications (needed for sync waves between layers)",
              "the argocd-cm patch must define resource.customizations.health.argoproj.io_Application (upstream removed it in 1.8; without it a wave does not wait for the previous one)")


def check_workflow(root, res):
    wf = ".github/workflows/argocd-root.yaml"
    if not exists(root, wf):
        res.check(False, "", f"{wf} is missing")
        return
    text = read(root, wf)
    doc = load(root, wf) or {}
    res.check("self-hosted" not in text and "KUBECONFIG" not in text, "argocd-root.yaml: GitHub-hosted runner, no kubeconfig secret", "argocd-root.yaml must run on a GitHub-hosted runner without a kubeconfig secret")
    res.check((doc.get("permissions") or {}) == {"contents": "read"}, "argocd-root.yaml: permissions contents: read", "argocd-root.yaml: workflow permissions must be exactly contents: read")
    res.check("argocd/tests/root.sh" in text and "argocd/tests/static-checks.sh" in text, "argocd-root.yaml: runs the static checks and argocd/tests/root.sh", "argocd-root.yaml must run argocd/tests/static-checks.sh and argocd/tests/root.sh")
    res.check("${{ github.head_ref" not in "\n".join(l for l in text.splitlines() if l.strip().startswith(("run:", "- ")) or "root.sh" in l), "argocd-root.yaml: the branch name reaches the script through an environment variable, not through the script text",
              "argocd-root.yaml: never put ${{ github.head_ref }} in a script (script injection); pass it as an environment variable")
    unpinned = [m for m in re.findall(r"uses:\s*([^\s@]+)@(\S+)", text) if not re.fullmatch(r"[0-9a-f]{40}", m[1]) and not m[0].startswith("./")]
    res.check(not unpinned, "argocd-root.yaml: actions pinned by commit SHA", f"argocd-root.yaml: unpinned actions {unpinned}")


def check_overlays(root, res):
    for env in ENVS:
        p = load(root, f"apps/php-web-app/overlays/{env}/php-patch.yaml") or {}
        envs = {e.get("name"): e.get("value") for c in p.get("spec", {}).get("template", {}).get("spec", {}).get("containers", []) for e in c.get("env", [])}
        res.check(envs.get("ENVIRONMENT") == env, f"php-web-app {env}: the page shows ENVIRONMENT={env}", f"apps/php-web-app/overlays/{env}/php-patch.yaml must set ENVIRONMENT={env} (got {envs.get('ENVIRONMENT')!r})")
        k = read(root, f"apps/php-web-app/overlays/{env}/kustomization.yaml") if exists(root, f"apps/php-web-app/overlays/{env}/kustomization.yaml") else ""
        res.check("patchesStrategicMerge" not in k, f"php-web-app {env}: no deprecated patchesStrategicMerge", f"apps/php-web-app/overlays/{env}/kustomization.yaml uses the deprecated patchesStrategicMerge (use patches:)")
